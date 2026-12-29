"""MCP protocol types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, NotRequired, TypedDict

from muffin import Request

# A function that authorizes a request; its truthy result is passed to tools as ``req.auth``.
TAuth = Callable[[Request], Awaitable[Any]]


class MCPErrorData(TypedDict):
    """A JSON-RPC error object."""

    code: int
    message: str
    data: NotRequired[Any]


@dataclass
class MCPRequest:
    """An MCP JSON-RPC request.

    Tools receive one of these: ``params`` holds the tool arguments, ``auth``
    holds the result of the ``authorize`` function (``None`` when not set).
    """

    method: str
    id: int | str | None = None
    params: dict[str, Any] | None = None
    auth: Any = None
