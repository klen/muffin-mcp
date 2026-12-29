from muffin_mcp import MCPError, MCPRequest, Plugin


async def test_plugin(app):
    assert app
    mcp = Plugin(app)
    assert mcp
    assert mcp.name == "mcp"
    assert mcp.cfg.prefix == "/mcp"


async def test_initialize(app, client):
    Plugin(app)

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert res.status_code == 200
    data = await res.json()
    assert data["id"] == 1
    assert data["result"]["protocolVersion"]
    assert data["result"]["serverInfo"]["name"]
    assert data["result"]["serverInfo"]["version"]
    assert "tools" in data["result"]["capabilities"]


async def test_ping(app, client):
    Plugin(app)

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "ping"})
    data = await res.json()
    assert data == {"jsonrpc": "2.0", "id": 2, "result": {}}


async def test_tools(app, client):
    mcp = Plugin(app)

    @mcp.tool(input_schema={"type": "object", "properties": {}})
    async def add(req: MCPRequest):
        """Sum two numbers."""
        assert req.params is not None
        return req.params["a"] + req.params["b"]

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    data = await res.json()
    assert data["result"]["tools"] == [
        {
            "name": "add",
            "description": "Sum two numbers.",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]

    res = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "add", "arguments": {"a": 2, "b": 3}},
        },
    )
    data = await res.json()
    assert data["result"] == {
        "content": [{"type": "text", "text": "5"}],
        "isError": False,
    }


async def test_resources(app, client):
    mcp = Plugin(app)

    @mcp.resource("config://app", description="App config")
    async def config():
        return {"debug": True}

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 5, "method": "resources/list"})
    data = await res.json()
    assert data["result"]["resources"] == [
        {
            "uri": "config://app",
            "name": "config://app",
            "mimeType": "text/plain",
            "description": "App config",
        },
    ]

    res = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 6,
            "method": "resources/read",
            "params": {"uri": "config://app"},
        },
    )
    data = await res.json()
    assert data["result"]["contents"][0]["uri"] == "config://app"
    assert '"debug": true' in data["result"]["contents"][0]["text"]


async def test_parse_error(app, client):
    Plugin(app)

    res = await client.post("/mcp", data="{invalid", headers={"Content-Type": "application/json"})
    assert res.status_code == 400
    data = await res.json()
    assert data["error"]["code"] == -32700


async def test_invalid_request(app, client):
    Plugin(app)

    res = await client.post("/mcp", json={"foo": "bar"})
    data = await res.json()
    assert data["error"]["code"] == -32600


async def test_method_not_found(app, client):
    Plugin(app)

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 7, "method": "nope"})
    data = await res.json()
    assert data["error"]["code"] == -32601


async def test_tool_invalid_params(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def greet(req: MCPRequest):
        assert req.params is not None
        return f"Hello {req.params['name']}!"

    res = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {}},
    )
    data = await res.json()
    assert data["error"]["code"] == -32602


async def test_tool_crash(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def crash(req: MCPRequest):
        msg = "boom"
        raise RuntimeError(msg)

    res = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "crash", "arguments": {}},
        },
    )
    assert res.status_code == 200
    data = await res.json()
    assert data["result"] == {
        "content": [{"type": "text", "text": "Internal error"}],
        "isError": True,
    }


async def test_notification(app, client):
    Plugin(app)

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert res.status_code == 202
    assert await res.text() == ""


async def test_authorize(app, client):
    mcp = Plugin(app)

    @mcp.authorize
    async def authorize(request):
        return request.headers.get("Authorization") == "Bearer token"

    @mcp.tool()
    async def who(req: MCPRequest):
        return "ok"

    res = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "who", "arguments": {}},
        },
    )
    assert res.status_code == 401
    assert (await res.json())["error"]["code"] == -32600

    res = await client.post(
        "/mcp",
        headers={"Authorization": "Bearer token"},
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "who", "arguments": {}},
        },
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "ok"


async def test_tool_error(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def boom(req: MCPRequest):
        raise MCPError(-32000, "Server error")

    res = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "boom", "arguments": {}},
        },
    )
    data = await res.json()
    assert data["result"] == {
        "content": [{"type": "text", "text": "Server error"}],
        "isError": True,
    }


async def test_falsy_arguments(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def noop(req: MCPRequest):
        return None

    for bad in ([], False, 0, ""):
        res = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "noop", "arguments": bad},
            },
        )
        data = await res.json()
        assert data["error"]["code"] == -32602


async def test_auto_schema(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def get_order(order_id: int, *, auth=None):
        """Get order by ID."""
        return {"id": order_id, "user": auth}

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 14, "method": "tools/list"})
    data = await res.json()
    assert data["result"]["tools"][0]["inputSchema"] == {
        "type": "object",
        "properties": {"order_id": {"type": "integer"}},
        "required": ["order_id"],
    }

    res = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 15,
            "method": "tools/call",
            "params": {"name": "get_order", "arguments": {"order_id": 42}},
        },
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == '{"id": 42, "user": null}'


async def test_auto_schema_optional_default(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def search(query: str, limit: int = 10, tag: str | None = None):
        return [query, limit, tag]

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 16, "method": "tools/list"})
    schema = (await res.json())["result"]["tools"][0]["inputSchema"]
    assert schema["required"] == ["query"]
    assert schema["properties"]["query"] == {"type": "string"}
    assert schema["properties"]["limit"] == {"type": "integer", "default": 10}
    assert schema["properties"]["tag"] == {
        "anyOf": [{"type": "string"}, {"type": "null"}],
        "default": None,
    }
