"""Setup the MCP plugin."""

from __future__ import annotations

import base64
import json
from collections.abc import Awaitable
from contextlib import suppress
from importlib import metadata
from typing import Any, Callable, ClassVar

from muffin import Application, Request, Response, ResponseJSON
from muffin.plugins import BasePlugin

from .autoschema import build_input_schema, takes_auth
from .serializers import MashumaroSerializer, Serializer
from .types import MCPErrorData, MCPRequest, TAuth

__all__ = ("MCPError", "Plugin")

VERSION = metadata.version("muffin-mcp")
PROTOCOL_VERSION = "2026-07-28"
SUPPORTED_VERSIONS = (PROTOCOL_VERSION,)

# JSON-RPC error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
HEADER_MISMATCH = -32020
UNSUPPORTED_VERSION = -32022

# Reserved _meta keys
META_PROTOCOL_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"

# Results that MUST carry caching hints (ttlMs/cacheScope).
CACHEABLE_METHODS = frozenset({"server/discover", "tools/list", "resources/list", "resources/read"})

TTool = Callable[..., Awaitable[Any]]
TResource = Callable[[], Awaitable[Any]]


class MCPError(Exception):
    """An MCP JSON-RPC error.

    Raised by the plugin for protocol errors (returned as a JSON-RPC error) and by tools
    for business errors (returned as an ``isError`` tool result with this message).
    """

    def __init__(
        self,
        code: int,
        message: str,
        *,
        data: Any = None,
        status_code: int = 400,
    ) -> None:
        self.code = code
        self.message = message
        self.data = data
        self.status_code = status_code
        super().__init__(message)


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


def decode_header_value(value: str) -> str:
    """Decode a Base64-sentinel header value, returning plain values unchanged."""
    if value.startswith("=?base64?") and value.endswith("?="):
        payload = value[len("=?base64?") : -len("?=")]
        with suppress(Exception):
            return base64.b64decode(payload).decode("utf-8")
    return value


def expected_name(method: str, params: dict[str, Any] | None) -> str | None:
    """Return the body value that must mirror the ``Mcp-Name`` header, if any."""
    if not isinstance(params, dict):
        return None
    if method in ("tools/call", "prompts/get"):
        return params.get("name")
    if method == "resources/read":
        return params.get("uri")
    return None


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
        input_schema: dict[str, Any] | None = None,
        input_type: type[Any] | None = None,
        output_type: type[Any] | None = None,
        serializer: Serializer | None = None,
    ) -> Callable[[TTool], TTool]:
        """Register a tool (its docstring is used as description when not given).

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
            result = await self._handle_modern(request, req)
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

        return ResponseJSON({"jsonrpc": "2.0", "id": req.id, "result": result})

    async def _handle_modern(self, request: Request, req: MCPRequest) -> dict[str, Any]:
        """Validate per-request metadata/headers and dispatch statelessly."""
        meta = req.params.get("_meta") if isinstance(req.params, dict) else None
        if not isinstance(meta, dict):
            raise MCPError(
                INVALID_PARAMS, "Missing required metadata: protocolVersion", status_code=400
            )
        meta_version = meta.get(META_PROTOCOL_VERSION)
        if not isinstance(meta_version, str):
            raise MCPError(
                INVALID_PARAMS, "Missing required metadata: protocolVersion", status_code=400
            )
        if not isinstance(meta.get(META_CLIENT_CAPABILITIES), dict):
            raise MCPError(
                INVALID_PARAMS,
                "Missing required metadata: clientCapabilities",
                status_code=400,
            )

        self._validate_headers(request, req, meta_version)

        result = await self._dispatch(req)
        return self._finalize_result(result, cacheable=req.method in CACHEABLE_METHODS)

    def _validate_headers(self, request: Request, req: MCPRequest, meta_version: str) -> None:
        """Validate the required transport headers against the request body."""
        header_version = request.headers.get("MCP-Protocol-Version")
        if header_version != meta_version:
            raise MCPError(
                HEADER_MISMATCH,
                f"Header mismatch: MCP-Protocol-Version header value {header_version!r} "
                f"does not match body value {meta_version!r}",
                status_code=400,
            )
        if meta_version not in SUPPORTED_VERSIONS:
            raise MCPError(
                UNSUPPORTED_VERSION,
                "Unsupported protocol version",
                data={"supported": list(SUPPORTED_VERSIONS), "requested": meta_version},
                status_code=400,
            )

        method_header = request.headers.get("Mcp-Method")
        if method_header != req.method:
            raise MCPError(
                HEADER_MISMATCH,
                f"Header mismatch: Mcp-Method header value {method_header!r} "
                f"does not match body value {req.method!r}",
                status_code=400,
            )

        name = expected_name(req.method, req.params)
        if name is not None:
            name_header = request.headers.get("Mcp-Name")
            if name_header is None or decode_header_value(name_header) != name:
                raise MCPError(
                    HEADER_MISMATCH,
                    f"Header mismatch: Mcp-Name header value {name_header!r} "
                    f"does not match body value {name!r}",
                    status_code=400,
                )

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
