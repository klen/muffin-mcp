import pytest
from muffin import Application, TestClient


@pytest.fixture(
    params=["trio", "curio", pytest.param(("asyncio", {"loop_factory": None}), id="asyncio")]
)
def aiolib(request):
    return request.param


@pytest.fixture
def app():
    return Application(debug=True)


@pytest.fixture
def client(app):
    return TestClient(app)


def mcp_request(  # noqa: PLR0913
    client, method, *, msg_id=1, params=None, name=None, headers=None, meta=None
):
    """Send a conforming 2026-07-28 Streamable HTTP request."""
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    meta_data = {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    if meta:
        meta_data.update(meta)
    p = dict(params or {})
    p["_meta"] = meta_data
    body["params"] = p

    hdrs = {
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": method,
    }
    if name is not None:
        hdrs["Mcp-Name"] = name
    if headers:
        hdrs.update(headers)

    return client.post("/mcp", json=body, headers=hdrs)
