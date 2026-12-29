"""MCP (Model Context Protocol) plugin for Muffin Framework."""

from .plugin import MCPError, Plugin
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
