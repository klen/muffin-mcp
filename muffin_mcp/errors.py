"""MCP error types."""

from __future__ import annotations

from typing import Any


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
