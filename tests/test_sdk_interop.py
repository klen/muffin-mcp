"""Integration tests against the official MCP Python SDK (asyncio only).

These verify that the hand-rolled protocol implementation interoperates with the
reference `mcp` client over Streamable HTTP.
"""

from dataclasses import dataclass

import httpx2
import pytest
from mashumaro.mixins.json import DataClassJSONMixin
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp_types import TextContent, TextResourceContents

from muffin_mcp import Plugin


@pytest.fixture
def aiolib():
    return ("asyncio", {"loop_factory": None})


@dataclass
class Point(DataClassJSONMixin):
    x: int
    y: int


@dataclass
class Sum(DataClassJSONMixin):
    value: int


async def test_sdk_discover_tools_and_resources(app):
    mcp = Plugin(app)

    @mcp.tool()
    async def add(a: int, b: int):
        """Sum two numbers."""
        return a + b

    @mcp.resource("config://app")
    async def config():
        return {"debug": True}

    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:  # noqa: SIM117
        async with streamable_http_client("http://test/mcp", http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                discover = await session.discover()
                assert discover.supported_versions == ["2026-07-28"]
                assert session.protocol_version == "2026-07-28"
                assert session.server_info is not None
                assert session.server_info.name == "muffin"

                tools = await session.list_tools()
                assert [t.name for t in tools.tools] == ["add"]

                result = await session.call_tool("add", {"a": 2, "b": 3})
                assert result.is_error is False
                content = result.content[0]
                assert isinstance(content, TextContent)
                assert content.text == "5"

                resources = await session.list_resources()
                assert [r.uri for r in resources.resources] == ["config://app"]

                resource = await session.read_resource("config://app")
                contents = resource.contents[0]
                assert isinstance(contents, TextResourceContents)
                assert contents.uri == "config://app"
                assert '"debug": true' in contents.text


async def test_sdk_typed_tool_structured_content(app):
    mcp = Plugin(app)

    @mcp.tool(input_type=Point, output_type=Sum)
    async def add(p: Point):
        """Sum two points."""
        return Sum(value=p.x + p.y)

    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:  # noqa: SIM117
        async with streamable_http_client("http://test/mcp", http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.discover()

                result = await session.call_tool("add", {"x": 2, "y": 3})
                assert result.is_error is False
                assert result.structured_content == {"value": 5}


async def test_sdk_sse_response(app):
    mcp = Plugin(app, sse=True)

    @mcp.tool()
    async def add(a: int, b: int):
        """Sum two numbers."""
        return a + b

    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:  # noqa: SIM117
        async with streamable_http_client("http://test/mcp", http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.discover()

                result = await session.call_tool("add", {"a": 2, "b": 3})
                assert result.is_error is False
                content = result.content[0]
                assert isinstance(content, TextContent)
                assert content.text == "5"
