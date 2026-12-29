from dataclasses import dataclass

from mashumaro.mixins.json import DataClassJSONMixin

from muffin_mcp import MashumaroSerializer, MCPRequest, Plugin, Serializer

from .conftest import mcp_request


@dataclass
class Point(DataClassJSONMixin):
    x: int
    y: int


@dataclass
class Sum(DataClassJSONMixin):
    value: int


class RawSerializer(Serializer):
    """A proof-of-extensibility serializer: passes dicts through unchanged."""

    def loads(self, data, cls):
        return cls(**data)

    def dumps(self, obj, cls):
        return obj.to_dict()

    def schema(self, cls):
        return {"type": "object", "properties": {}}


async def test_mashumaro_input_and_output(app, client):
    mcp = Plugin(app)

    @mcp.tool(input_type=Point, output_type=Sum)
    async def add(p: Point):
        """Sum two numbers."""
        return Sum(value=p.x + p.y)

    res = await mcp_request(client, "tools/list")
    data = await res.json()
    assert data["result"]["tools"][0]["inputSchema"]["type"] == "object"
    assert data["result"]["tools"][0]["inputSchema"]["required"] == ["x", "y"]

    res = await mcp_request(
        client,
        "tools/call",
        name="add",
        params={"name": "add", "arguments": {"x": 2, "y": 3}},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == '{"value": 5}'


async def test_typed_tool_receives_instance(app, client):
    mcp = Plugin(app)

    @mcp.tool(input_type=Point)
    async def point(p: Point):
        return p.x * 10 + p.y

    res = await mcp_request(
        client,
        "tools/call",
        name="point",
        params={"name": "point", "arguments": {"x": 4, "y": 1}},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "41"


async def test_typed_tool_auth_kwarg(app, client):
    mcp = Plugin(app)

    @mcp.authorize
    async def authorize(request):
        return request.headers.get("Authorization")

    @mcp.tool(input_type=Point)
    async def point(p: Point, *, auth):
        return f"{p.x}+{p.y} for {auth}"

    res = await mcp_request(
        client,
        "tools/call",
        name="point",
        params={"name": "point", "arguments": {"x": 1, "y": 2}},
        headers={"Authorization": "alice"},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "1+2 for alice"


async def test_custom_serializer(app, client):
    mcp = Plugin(app)

    @mcp.tool(input_type=Point, serializer=RawSerializer())
    async def point(p: Point):
        return p.x + p.y

    res = await mcp_request(
        client,
        "tools/call",
        name="point",
        params={"name": "point", "arguments": {"x": 5, "y": 6}},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "11"


async def test_plugin_default_serializer(app, client):
    mcp = Plugin(app)
    mcp.serializer = RawSerializer()

    @mcp.tool(input_type=Point)
    async def point(p: Point):
        return p.x - p.y

    res = await mcp_request(
        client,
        "tools/call",
        name="point",
        params={"name": "point", "arguments": {"x": 9, "y": 4}},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "5"


async def test_raw_tool_still_receives_request(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def echo(req: MCPRequest):
        assert req.params is not None
        return req.params["text"]

    res = await mcp_request(
        client,
        "tools/call",
        name="echo",
        params={"name": "echo", "arguments": {"text": "hi"}},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "hi"


def test_mashumaro_serializer_direct():
    ser = MashumaroSerializer()
    p = ser.loads({"x": 1, "y": 2}, Point)
    assert ser.dumps(p, Point) == {"x": 1, "y": 2}
    assert ser.schema(Point)["type"] == "object"


async def test_deserialization_error(app, client):
    mcp = Plugin(app)

    @mcp.tool(input_type=Point)
    async def point(p: Point):
        return p.x + p.y

    res = await mcp_request(
        client,
        "tools/call",
        name="point",
        params={"name": "point", "arguments": {"x": "not-an-int"}},
    )
    data = await res.json()
    assert data["error"]["code"] == -32602


async def test_structured_content_and_output_schema(app, client):
    mcp = Plugin(app)

    @mcp.tool(input_type=Point, output_type=Sum)
    async def add(p: Point):
        return Sum(value=p.x + p.y)

    res = await mcp_request(client, "tools/list")
    tool = (await res.json())["result"]["tools"][0]
    assert tool["outputSchema"]["type"] == "object"

    res = await mcp_request(
        client,
        "tools/call",
        name="add",
        params={"name": "add", "arguments": {"x": 2, "y": 3}},
    )
    data = await res.json()
    assert data["result"]["structuredContent"] == {"value": 5}
    assert data["result"]["content"][0]["text"] == '{"value": 5}'
