from muffin_mcp import MCPError, MCPRequest, Plugin

from .conftest import mcp_request


async def test_plugin(app):
    assert app
    mcp = Plugin(app)
    assert mcp
    assert mcp.name == "mcp"
    assert mcp.cfg.prefix == "/mcp"


async def test_discover(app, client):
    Plugin(app, instructions="Use the tools.")

    res = await mcp_request(client, "server/discover")
    assert res.status_code == 200
    data = await res.json()
    result = data["result"]
    assert result["resultType"] == "complete"
    assert result["supportedVersions"] == ["2026-07-28"]
    assert result["capabilities"] == {"tools": {}, "resources": {}}
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"]
    assert result["instructions"] == "Use the tools."
    assert result["ttlMs"] == 0
    assert result["cacheScope"] == "private"


async def test_tools(app, client):
    mcp = Plugin(app)

    @mcp.tool(input_schema={"type": "object", "properties": {}})
    async def add(req: MCPRequest):
        """Sum two numbers."""
        assert req.params is not None
        return req.params["a"] + req.params["b"]

    res = await mcp_request(client, "tools/list")
    data = await res.json()
    result = data["result"]
    assert result["resultType"] == "complete"
    assert result["ttlMs"] == 0
    assert result["cacheScope"] == "private"
    assert result["tools"] == [
        {
            "name": "add",
            "description": "Sum two numbers.",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]

    res = await mcp_request(
        client, "tools/call", name="add", params={"name": "add", "arguments": {"a": 2, "b": 3}}
    )
    data = await res.json()
    assert data["result"]["content"] == [{"type": "text", "text": "5"}]
    assert data["result"]["isError"] is False


async def test_tool_metadata(app, client):
    mcp = Plugin(app)

    @mcp.tool(
        title="Add numbers",
        annotations={"readOnlyHint": True, "idempotentHint": False},
    )
    async def add(req: MCPRequest):
        return 0

    res = await mcp_request(client, "tools/list")
    tools = (await res.json())["result"]["tools"]
    assert tools == [
        {
            "name": "add",
            "title": "Add numbers",
            "annotations": {"readOnlyHint": True, "idempotentHint": False},
            "description": "",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]


async def test_resources(app, client):
    mcp = Plugin(app)

    @mcp.resource("config://app", description="App config")
    async def config():
        return {"debug": True}

    res = await mcp_request(client, "resources/list")
    data = await res.json()
    result = data["result"]
    assert result["resultType"] == "complete"
    assert result["resources"] == [
        {
            "uri": "config://app",
            "name": "config://app",
            "mimeType": "text/plain",
            "description": "App config",
        },
    ]

    res = await mcp_request(
        client, "resources/read", name="config://app", params={"uri": "config://app"}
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

    res = await mcp_request(client, "nope")
    assert res.status_code == 404
    data = await res.json()
    assert data["error"]["code"] == -32601


async def test_ping_removed(app, client):
    Plugin(app)

    res = await mcp_request(client, "ping")
    assert res.status_code == 404
    assert (await res.json())["error"]["code"] == -32601


async def test_tool_invalid_params(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def greet(req: MCPRequest):
        assert req.params is not None
        return f"Hello {req.params['name']}!"

    res = await mcp_request(client, "tools/call")
    data = await res.json()
    assert data["error"]["code"] == -32602


async def test_tool_crash(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def crash(req: MCPRequest):
        msg = "boom"
        raise RuntimeError(msg)

    res = await mcp_request(
        client, "tools/call", name="crash", params={"name": "crash", "arguments": {}}
    )
    assert res.status_code == 200
    data = await res.json()
    assert data["result"]["isError"] is True
    assert data["result"]["content"] == [{"type": "text", "text": "Internal error"}]
    assert data["result"]["resultType"] == "complete"


async def test_notification(app, client):
    Plugin(app)

    res = await client.post("/mcp", json={"jsonrpc": "2.0", "method": "some/notification"})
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

    res = await mcp_request(
        client, "tools/call", name="who", params={"name": "who", "arguments": {}}
    )
    assert res.status_code == 401
    assert (await res.json())["error"]["code"] == -32600

    res = await mcp_request(
        client,
        "tools/call",
        name="who",
        params={"name": "who", "arguments": {}},
        headers={"Authorization": "Bearer token"},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "ok"


async def test_tool_error(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def boom(req: MCPRequest):
        raise MCPError(-32000, "Server error")

    res = await mcp_request(
        client, "tools/call", name="boom", params={"name": "boom", "arguments": {}}
    )
    data = await res.json()
    assert data["result"]["isError"] is True
    assert data["result"]["content"] == [{"type": "text", "text": "Server error"}]


async def test_falsy_arguments(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def noop(req: MCPRequest):
        return None

    for bad in ([], False, 0, ""):
        res = await mcp_request(
            client, "tools/call", name="noop", params={"name": "noop", "arguments": bad}
        )
        data = await res.json()
        assert data["error"]["code"] == -32602


async def test_auto_schema(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def get_order(order_id: int, *, auth=None):
        """Get order by ID."""
        return {"id": order_id, "user": auth}

    res = await mcp_request(client, "tools/list")
    data = await res.json()
    assert data["result"]["tools"][0]["inputSchema"] == {
        "type": "object",
        "properties": {"order_id": {"type": "integer"}},
        "required": ["order_id"],
    }

    res = await mcp_request(
        client,
        "tools/call",
        name="get_order",
        params={"name": "get_order", "arguments": {"order_id": 42}},
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == '{"id": 42, "user": null}'


async def test_auto_schema_optional_default(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def search(query: str, limit: int = 10, tag: str | None = None):
        return [query, limit, tag]

    res = await mcp_request(client, "tools/list")
    schema = (await res.json())["result"]["tools"][0]["inputSchema"]
    assert schema["required"] == ["query"]
    assert schema["properties"]["query"] == {"type": "string"}
    assert schema["properties"]["limit"] == {"type": "integer", "default": 10}
    assert schema["properties"]["tag"] == {
        "anyOf": [{"type": "string"}, {"type": "null"}],
        "default": None,
    }


async def test_missing_protocol_version_header(app, client):
    Plugin(app)

    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/list",
        "params": {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }
    res = await client.post("/mcp", json=body, headers={"Mcp-Method": "tools/list"})
    assert res.status_code == 400
    assert (await res.json())["error"]["code"] == -32020


async def test_unsupported_version(app, client):
    Plugin(app)

    res = await mcp_request(
        client,
        "tools/list",
        headers={"MCP-Protocol-Version": "1900-01-01"},
        meta={"io.modelcontextprotocol/protocolVersion": "1900-01-01"},
    )
    assert res.status_code == 400
    data = await res.json()
    assert data["error"]["code"] == -32022
    assert data["error"]["data"]["supported"] == ["2026-07-28"]
    assert data["error"]["data"]["requested"] == "1900-01-01"


async def test_header_mismatch_method(app, client):
    Plugin(app)

    res = await mcp_request(client, "tools/list", headers={"Mcp-Method": "tools/call"})
    assert res.status_code == 400
    assert (await res.json())["error"]["code"] == -32020


async def test_mcp_name_mismatch(app, client):
    mcp = Plugin(app)

    @mcp.tool()
    async def add(req: MCPRequest):
        return 0

    res = await mcp_request(
        client, "tools/call", name="wrong", params={"name": "add", "arguments": {}}
    )
    assert res.status_code == 400
    assert (await res.json())["error"]["code"] == -32020


async def test_mcp_name_base64(app, client):
    mcp = Plugin(app)

    @mcp.tool(name="hello world")
    async def hello(req: MCPRequest):
        return "hi"

    import base64

    encoded = "=?base64?" + base64.b64encode(b"hello world").decode() + "?="
    res = await mcp_request(
        client, "tools/call", name=encoded, params={"name": "hello world", "arguments": {}}
    )
    data = await res.json()
    assert data["result"]["content"][0]["text"] == "hi"


async def test_missing_metadata(app, client):
    Plugin(app)

    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    res = await client.post(
        "/mcp",
        json=body,
        headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"},
    )
    assert res.status_code == 400
    assert (await res.json())["error"]["code"] == -32602


async def test_missing_client_capabilities(app, client):
    Plugin(app)

    res = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/list",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}},
        },
        headers={"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"},
    )
    assert res.status_code == 400
    assert (await res.json())["error"]["code"] == -32602


async def test_resource_not_found(app, client):
    Plugin(app)

    res = await mcp_request(
        client, "resources/read", name="missing://x", params={"uri": "missing://x"}
    )
    assert res.status_code == 400
    assert (await res.json())["error"]["code"] == -32602


async def test_caching_config(app, client):
    Plugin(app, ttl_ms=5000, cache_scope="public")

    res = await mcp_request(client, "tools/list")
    result = (await res.json())["result"]
    assert result["ttlMs"] == 5000
    assert result["cacheScope"] == "public"


async def test_sse_response(app, client):
    Plugin(app, sse=True)

    res = await mcp_request(
        client, "tools/list", headers={"Accept": "application/json, text/event-stream"}
    )
    assert res.headers.get("content-type", "").startswith("text/event-stream")
    text = await res.text()
    assert text.startswith("event: message\n")
    assert '"resultType": "complete"' in text


async def test_sse_disabled_by_default(app, client):
    Plugin(app)

    res = await mcp_request(
        client, "tools/list", headers={"Accept": "application/json, text/event-stream"}
    )
    assert res.headers.get("content-type", "").startswith("application/json")
