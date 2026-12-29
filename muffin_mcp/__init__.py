"""MCP (Model Context Protocol) plugin for Muffin Framework."""

from .errors import MCPError
from .plugin import Plugin
from .serializers import MashumaroSerializer, Serializer
from .types import MCPErrorData, MCPRequest, TAuth

__all__ = (
    "MCPError",
    "MCPErrorData",
    "MCPRequest",
    "MashumaroSerializer",
    "Plugin",
    "Serializer",
    "TAuth",
)
