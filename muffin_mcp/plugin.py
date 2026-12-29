"""Setup the MCP plugin."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Awaitable
from contextlib import suppress
from importlib import metadata
from typing import Any, Callable, ClassVar

from muffin import Application, Request, Response, ResponseJSON, ResponseSSE
from muffin.plugins import BasePlugin

from .autoschema import build_input_schema, takes_auth
from .errors import MCPError
from .protocol import (
    CACHEABLE_METHODS,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    META_SERVER_INFO,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    SUPPORTED_VERSIONS,
    accepts_event_stream,
    validate_headers,
    validate_metadata,
)
from .serializers import MashumaroSerializer, Serializer
from .types import MCPErrorData, MCPRequest, TAuth

__all__ = ("MCPError", "Plugin")

VERSION = metadata.version("muffin-mcp")

TTool = Callable[..., Awaitable[Any]]
TResource = Callable[[], Awaitable[Any]]


def jsonrpc_error(
    msg_id: int | str | None,
    code: int,
    message: str,
    *,
    data: Any = None,
) -> dict[str, Any]:
    """Build a JSON-RPC error object."""
    error: MCPErrorData = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": error}


def to_text(content: Any) -> str:
    """Serialize a tool/resource result to a text string."""
    if content is None:
        return ""
    if isinstance(content, bytes):
        return content.decode()
    if isinstance(content, str):
        return content
    return json.dumps(content, default=str)


class Plugin(BasePlugin):
    """Expose Muffin application tools and resources over MCP (Streamable HTTP)."""

    name = "mcp"
    defaults: ClassVar = {
        "prefix": "/mcp",
        "name": None,
        "version": None,
        "instructions": None,
        "ttl_ms": 0,
        "cache_scope": "private",
        "sse": False,
    }

    def __init__(self, app: Application | None = None, **options: Any) -> None:
        self.tools: dict[str, dict[str, Any]] = {}
        self.resources: dict[str, dict[str, Any]] = {}
        self._authorize: TAuth | None = None
        self.serializer: Serializer = MashumaroSerializer()
        super().__init__(app, **options)

    def setup(self, app: Application, *, name: str | None = None, **options: Any) -> bool:
        """Initialize the plugin and register the MCP endpoint."""
        if not super().setup(app, name=name, **options):
            return False

        self.cfg.update(prefix=self.cfg.prefix.rstrip("/"))

        @app.route(self.cfg.prefix, methods=["POST"])
        async def mcp_endpoint(request: Request) -> Response:
            return await self.handle(request)

        return True

    # Registration API
    # ----------------

    def tool(  # noqa: PLR0913
        self,
        name: str | None = None,
        *,
        description: str | None = None,
        title: str | None = None,
        annotations: dict[str, Any] | None = None,
        input_schema: dict[str, Any] | None = None,
        input_type: type[Any] | None = None,
        output_type: type[Any] | None = None,
        serializer: Serializer | None = None,
    ) -> Callable[[TTool], TTool]:
        """Register a tool (its docstring is used as description when not given).

        ``title`` and ``annotations`` are exposed in ``tools/list`` as-is.
        ``input_type`` deserializes the tool arguments and generates the input schema;
        ``output_type`` serializes the tool result (``structuredContent`` + ``outputSchema``).
        When neither is given, the input schema is derived from the function's type hints:
        ``async def tool(order_id: int, *, auth)``.
        """

        def decorator(func: TTool) -> TTool:
            ser = serializer or self.serializer

            if input_type is not None:
                schema = input_schema or ser.schema(input_type)
                takes_request = False
                params = None
            elif input_schema is not None:
                schema = input_schema
                takes_request = True
                params = None
            else:
                schema, takes_request, params = build_input_schema(func, ser)

            output_schema = None
            if output_type is not None:
                with suppress(Exception):
                    output_schema = ser.schema(output_type)

            self.tools[name or func.__name__] = {
                "func": func,
                "description": (description or (func.__doc__ or "")).strip(),
                "title": title,
                "annotations": annotations,
                "input_schema": schema,
                "output_schema": output_schema,
                "input_type": input_type,
                "output_type": output_type,
                "serializer": ser,
                "takes_request": takes_request,
                "takes_auth": takes_auth(func),
                "params": params or [],
            }
            return func

        return decorator

    def resource(
        self,
        uri: str,
        *,
        name: str | None = None,
        description: str | None = None,
        mime_type: str = "text/plain",
    ) -> Callable[[TResource], TResource]:
        """Register a resource."""

        def decorator(func: TResource) -> TResource:
            self.resources[uri] = {
                "func": func,
                "name": name,
                "description": description,
                "mime_type": mime_type,
            }
            return func

        return decorator

    def authorize(self, fn: TAuth) -> TAuth:
        """Register an authorization function; its result is passed to tools as ``auth``."""
        self._authorize = fn
        return fn

    # Request handling
    # ----------------

    async def handle(self, request: Request) -> Response:  # noqa: PLR0911
        """Parse and dispatch a JSON-RPC request."""
        try:
            data = await request.json()
        except ValueError as exc:
            return ResponseJSON(
                jsonrpc_error(None, PARSE_ERROR, "Parse error", data=str(exc)),
                status_code=400,
            )

        if not isinstance(data, dict) or data.get("jsonrpc") != "2.0":
            return ResponseJSON(
                jsonrpc_error(None, INVALID_REQUEST, "Invalid request", data=data),
                status_code=400,
            )

        method = data.get("method")
        msg_id = data.get("id")
        params = data.get("params")
        if not isinstance(method, str) or (
            msg_id is not None and not isinstance(msg_id, (int, str))
        ):
            return ResponseJSON(
                jsonrpc_error(None, INVALID_REQUEST, "Invalid request", data=data),
                status_code=400,
            )

        req = MCPRequest(
            method=method,
            id=msg_id,
            params=params if isinstance(params, dict) else None,
        )

        # Notifications carry no id and expect no response.
        if req.id is None:
            return Response(b"", status_code=202)

        if self._authorize is not None:
            req.auth = await self._authorize(request)
            if not req.auth:
                return ResponseJSON(
                    jsonrpc_error(req.id, INVALID_REQUEST, "Unauthorized"),
                    status_code=401,
                )

        try:
            result = await self._handle_request(request, req)
        except MCPError as exc:
            return ResponseJSON(
                jsonrpc_error(req.id, exc.code, exc.message, data=exc.data),
                status_code=exc.status_code,
            )
        except Exception:
            self.app.logger.exception("MCP request %r failed", req.method)
            return ResponseJSON(
                jsonrpc_error(req.id, INTERNAL_ERROR, "Internal error"),
                status_code=500,
            )

        payload = {"jsonrpc": "2.0", "id": req.id, "result": result}
        if self.cfg.sse and accepts_event_stream(request):
            return self._sse_response(payload)
        return ResponseJSON(payload)

    def _sse_response(self, payload: dict[str, Any]) -> ResponseSSE:
        """Wrap a JSON-RPC response in a single-event SSE stream."""

        async def stream() -> AsyncGenerator[dict[str, str], None]:
            yield {"event": "message", "data": json.dumps(payload, default=str)}

        return ResponseSSE(stream(), headers={"X-Accel-Buffering": "no"})

    async def _handle_request(self, request: Request, req: MCPRequest) -> dict[str, Any]:
        """Validate per-request metadata/headers and dispatch."""
        version = validate_metadata(req)
        validate_headers(request, req, version)
        return await self.run(req)

    async def run(self, req: MCPRequest) -> dict[str, Any]:
        """Dispatch a request and return its finalized result.

        The programmatic entry point: call tools and resources without HTTP, e.g.
        ``await mcp.run(MCPRequest(method="tools/list"))``. ``handle`` layers transport
        validation and authorization on top of it.
        """
        result = await self._dispatch(req)
        return self._finalize_result(result, cacheable=req.method in CACHEABLE_METHODS)

    async def _dispatch(self, req: MCPRequest) -> dict[str, Any]:
        """Dispatch a request to its handler."""
        match req.method:
            case "server/discover":
                return self._discover_result()
            case "tools/list":
                return {"tools": [self._tool_info(n, t) for n, t in self.tools.items()]}
            case "tools/call":
                return await self._call_tool(req)
            case "resources/list":
                return {"resources": [self._resource_info(u, r) for u, r in self.resources.items()]}
            case "resources/read":
                return await self._read_resource(req)
            case _:
                raise MCPError(
                    METHOD_NOT_FOUND, "Method not found", data=req.method, status_code=404
                )

    def _finalize_result(self, result: dict[str, Any], *, cacheable: bool) -> dict[str, Any]:
        """Add the resultType, server info, and caching hints."""
        result = dict(result)
        result["resultType"] = "complete"
        result.setdefault("_meta", {})[META_SERVER_INFO] = self._server_info()
        if cacheable:
            result["ttlMs"] = self.cfg.ttl_ms
            result["cacheScope"] = self.cfg.cache_scope
        return result

    # Handlers
    # --------

    def _server_info(self) -> dict[str, str]:
        return {
            "name": self.cfg.name or self.app.cfg.name,
            "version": self.cfg.version or VERSION,
        }

    def _discover_result(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "supportedVersions": list(SUPPORTED_VERSIONS),
            "capabilities": {"tools": {}, "resources": {}},
        }
        if self.cfg.instructions:
            result["instructions"] = self.cfg.instructions
        return result

    def _tool_info(self, name: str, info: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {
            "name": name,
            "description": info["description"],
            "inputSchema": info["input_schema"],
        }
        if info.get("title"):
            result["title"] = info["title"]
        if info.get("annotations"):
            result["annotations"] = info["annotations"]
        if info["output_schema"] is not None:
            result["outputSchema"] = info["output_schema"]
        return result

    async def _call_tool(self, req: MCPRequest) -> dict[str, Any]:
        params = req.params or {}
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            raise MCPError(INVALID_PARAMS, "Invalid params", data=params)

        tool = self.tools.get(name)
        if tool is None:
            raise MCPError(METHOD_NOT_FOUND, "Method not found", data=name)

        return await self._run_tool(tool, name, arguments, req.auth)

    async def _run_tool(
        self,
        tool: dict[str, Any],
        name: str,
        arguments: dict[str, Any],
        auth: Any,
    ) -> dict[str, Any]:
        """Execute a tool and build its CallToolResult."""
        func = tool["func"]
        input_type = tool["input_type"]
        output_type = tool["output_type"]
        serializer = tool["serializer"]

        # Deserialize arguments (client-caused -> JSON-RPC invalid params).
        if input_type is not None:
            try:
                value = serializer.loads(arguments, input_type)
            except Exception as exc:
                raise MCPError(INVALID_PARAMS, "Invalid params", data=str(exc)) from exc
            args = (value,)
            kwargs: dict[str, Any] = {}
        elif tool["takes_request"]:
            args = (MCPRequest(method=name, params=arguments, auth=auth),)
            kwargs = {}
        else:
            args = ()
            kwargs = {k: v for k, v in arguments.items() if k in tool["params"]}

        if tool["takes_auth"]:
            kwargs["auth"] = auth

        # Execute. Business errors (MCPError) surface as isError; unexpected ones are
        # hidden and logged to avoid leaking internals.
        try:
            result = await func(*args, **kwargs)
            if output_type is not None:
                result = serializer.dumps(result, output_type)
        except MCPError as exc:
            return {"content": [{"type": "text", "text": exc.message}], "isError": True}
        except Exception:
            self.app.logger.exception("MCP tool %r failed", name)
            return {"content": [{"type": "text", "text": "Internal error"}], "isError": True}

        result_dict: dict[str, Any] = {
            "content": [{"type": "text", "text": to_text(result)}],
            "isError": False,
        }
        if output_type is not None and isinstance(result, dict):
            result_dict["structuredContent"] = result
        return result_dict

    def _resource_info(self, uri: str, info: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {
            "uri": uri,
            "name": info["name"] or uri,
            "mimeType": info["mime_type"],
        }
        if info["description"]:
            result["description"] = info["description"]
        return result

    async def _read_resource(self, req: MCPRequest) -> dict[str, Any]:
        params = req.params or {}
        uri = params.get("uri")
        if not isinstance(uri, str):
            raise MCPError(INVALID_PARAMS, "Invalid params", data=params)

        resource = self.resources.get(uri)
        if resource is None:
            raise MCPError(INVALID_PARAMS, "Resource not found", data=uri)

        content = await resource["func"]()
        return {
            "contents": [{"uri": uri, "mimeType": resource["mime_type"], "text": to_text(content)}],
        }
