"""Setup the MCP plugin."""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable
from importlib import metadata
from typing import Any, Callable, ClassVar

from muffin import Application, Request, Response, ResponseJSON
from muffin.plugins import BasePlugin

from .serializers import MashumaroSerializer, Serializer
from .types import MCPErrorData, MCPRequest, TAuth

__all__ = ("MCPError", "Plugin")

VERSION = metadata.version("muffin-mcp")
PROTOCOL_VERSION = "2025-11-25"

# JSON-RPC error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

TTool = Callable[..., Awaitable[Any]]
TResource = Callable[[], Awaitable[Any]]


class MCPError(Exception):
    """An MCP JSON-RPC error, returned as an HTTP JSON-RPC error response."""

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


def takes_auth(func: Callable[..., Any]) -> bool:
    """True if the function declares a keyword-only ``auth`` parameter."""
    param = inspect.signature(func).parameters.get("auth")
    return param is not None and param.kind is inspect.Parameter.KEYWORD_ONLY


class Plugin(BasePlugin):
    """Expose Muffin application tools and resources over MCP (Streamable HTTP)."""

    name = "mcp"
    defaults: ClassVar = {
        "prefix": "/mcp",
        "name": None,
        "version": None,
        "instructions": None,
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
        ``output_type`` serializes the tool result. Both use ``serializer`` (defaults to
        the plugin's ``serializer``).
        """

        def decorator(func: TTool) -> TTool:
            ser = serializer or self.serializer
            self.tools[name or func.__name__] = {
                "func": func,
                "description": (description or (func.__doc__ or "")).strip(),
                "input_schema": input_schema
                or (ser.schema(input_type) if input_type else {"type": "object", "properties": {}}),
                "input_type": input_type,
                "output_type": output_type,
                "serializer": ser,
                "takes_auth": takes_auth(func),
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
        """Register an authorization function; its result is passed to tools as ``req.auth``."""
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
            result = await self.run(req)
        except MCPError as exc:
            return ResponseJSON(
                jsonrpc_error(req.id, exc.code, exc.message, data=exc.data),
                status_code=exc.status_code,
            )
        except Exception as exc:  # noqa: BLE001
            return ResponseJSON(
                jsonrpc_error(req.id, INTERNAL_ERROR, "Internal error", data=str(exc)),
                status_code=500,
            )

        return ResponseJSON({"jsonrpc": "2.0", "id": req.id, "result": result})

    async def run(self, req: MCPRequest) -> Any:
        """Dispatch a request to its handler."""
        match req.method:
            case "initialize":
                return self._initialize()
            case "ping":
                return {}
            case "tools/list":
                return {"tools": [self._tool_info(n, t) for n, t in self.tools.items()]}
            case "tools/call":
                return await self._call_tool(req)
            case "resources/list":
                return {"resources": [self._resource_info(u, r) for u, r in self.resources.items()]}
            case "resources/read":
                return await self._read_resource(req)
            case _:
                raise MCPError(METHOD_NOT_FOUND, "Method not found", data=req.method)

    # Handlers
    # --------

    def _initialize(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {
                "name": self.cfg.name or self.app.cfg.name,
                "version": self.cfg.version or VERSION,
            },
        }
        if self.cfg.instructions:
            result["instructions"] = self.cfg.instructions
        return result

    def _tool_info(self, name: str, info: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": name,
            "description": info["description"],
            "inputSchema": info["input_schema"],
        }

    async def _call_tool(self, req: MCPRequest) -> dict[str, Any]:
        params = req.params or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(arguments, dict):
            raise MCPError(INVALID_PARAMS, "Invalid params", data=params)

        tool = self.tools.get(name)
        if tool is None:
            raise MCPError(METHOD_NOT_FOUND, "Method not found", data=name)

        result = await self._invoke_tool(tool, name, arguments, req.auth)
        return {"content": [{"type": "text", "text": to_text(result)}], "isError": False}

    async def _invoke_tool(
        self,
        tool: dict[str, Any],
        name: str,
        arguments: dict[str, Any],
        auth: Any,
    ) -> Any:
        """Call a tool, applying its input/output serializer."""
        func = tool["func"]
        input_type = tool["input_type"]
        output_type = tool["output_type"]
        serializer = tool["serializer"]

        if input_type is not None:
            args = (serializer.loads(arguments, input_type),)
        else:
            args = (MCPRequest(method=name, params=arguments, auth=auth),)

        kwargs = {"auth": auth} if tool["takes_auth"] else {}

        result = await func(*args, **kwargs)

        if output_type is not None:
            result = serializer.dumps(result, output_type)

        return result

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
            raise MCPError(METHOD_NOT_FOUND, "Method not found", data=uri)

        content = await resource["func"]()
        return {
            "contents": [{"uri": uri, "mimeType": resource["mime_type"], "text": to_text(content)}],
        }
