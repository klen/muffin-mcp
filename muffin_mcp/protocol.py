"""MCP protocol constants and Streamable HTTP transport validation."""

from __future__ import annotations

import base64
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from .errors import MCPError

if TYPE_CHECKING:
    from muffin import Request

    from .types import MCPRequest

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


def accepts_event_stream(request: Request) -> bool:
    """True if the request's Accept header lists ``text/event-stream``."""
    return "text/event-stream" in request.headers.get("Accept", "")


def validate_metadata(req: MCPRequest) -> str:
    """Validate per-request ``_meta`` and return the declared protocol version."""
    meta = req.params.get("_meta") if isinstance(req.params, dict) else None
    if not isinstance(meta, dict):
        raise MCPError(
            INVALID_PARAMS,
            "Missing required metadata: protocolVersion",
            status_code=400,
        )
    version = meta.get(META_PROTOCOL_VERSION)
    if not isinstance(version, str):
        raise MCPError(
            INVALID_PARAMS,
            "Missing required metadata: protocolVersion",
            status_code=400,
        )
    if not isinstance(meta.get(META_CLIENT_CAPABILITIES), dict):
        raise MCPError(
            INVALID_PARAMS,
            "Missing required metadata: clientCapabilities",
            status_code=400,
        )
    return version


def validate_headers(request: Request, req: MCPRequest, version: str) -> None:
    """Validate the required transport headers against the request body."""
    header_version = request.headers.get("MCP-Protocol-Version")
    if header_version != version:
        raise MCPError(
            HEADER_MISMATCH,
            f"Header mismatch: MCP-Protocol-Version header value {header_version!r} "
            f"does not match body value {version!r}",
            status_code=400,
        )
    if version not in SUPPORTED_VERSIONS:
        raise MCPError(
            UNSUPPORTED_VERSION,
            "Unsupported protocol version",
            data={"supported": list(SUPPORTED_VERSIONS), "requested": version},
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
