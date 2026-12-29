# muffin-mcp

MCP (Model Context Protocol) server for the [Muffin](https://github.com/klen/muffin) framework.

Expose your application's tools and resources to AI agents over Streamable HTTP (JSON-response
mode), embedded in your Muffin application at a configurable prefix.

Implements protocol version **2026-07-28** (`server/discover`, per-request `_meta`, required
`MCP-Protocol-Version`/`Mcp-Method`/`Mcp-Name` headers, caching hints).

## Installation

```bash
uv add muffin-mcp
```

## Usage

For simple tools, the input schema is derived from the function's type hints — no models or
JSON Schema needed:

```python
from muffin import Application
from muffin_mcp import Plugin

app = Application()
mcp = Plugin(app)


@mcp.tool()
async def get_order(order_id: int, *, auth=None):
    """Get order by ID."""
    return await Order.get_by_id(order_id)
```

The keyword-only `auth` parameter receives the `authorize` result. A function whose first
argument is `MCPRequest` is a raw tool receiving the parsed request instead:

```python
from muffin_mcp import MCPRequest


@mcp.tool()
async def add(req: MCPRequest):
    """Sum two numbers."""
    return req.params["a"] + req.params["b"]
```

Tool metadata can be passed to `tools/list` via `title` and `annotations`:

```python
@mcp.tool(title="Search orders", annotations={"readOnlyHint": True})
async def search_orders(query: str):
    """Search orders by query."""
    return []
```

Business errors are returned as `isError` results so the model can correct its call:

```python
from muffin_mcp import MCPError


@mcp.tool()
async def get_order(order_id: int):
    order = await Order.get_by_id(order_id)
    if order is None:
        raise MCPError(-32000, "Order not found")
    return order
```

Connect an MCP client to `POST /mcp` (streamable HTTP). Supported methods: `server/discover`,
`tools/list`, `tools/call`, `resources/list`, `resources/read`. Clients may call

Tools and resources can also be invoked programmatically, without HTTP:

```python
from muffin_mcp import MCPRequest

result = await mcp.run(MCPRequest(method="tools/list"))
```
`server/discover` first to learn the server's supported versions, capabilities, and identity.

Every request must carry the protocol version in its `_meta` and the
`MCP-Protocol-Version`, `Mcp-Method` headers (`Mcp-Name` for `tools/call` and
`resources/read`):

```json
POST /mcp
MCP-Protocol-Version: 2026-07-28
Mcp-Method: tools/list

{"jsonrpc": "2.0", "id": 1, "method": "tools/list",
 "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                     "io.modelcontextprotocol/clientCapabilities": {}}}}
```

## Serializers

Tools can declare typed input/output. The arguments are deserialized into a model and passed as
the first argument; the result is serialized back, and `tools/list` reports an auto-generated
`inputSchema`.

mashumaro works out of the box (`uv add muffin-mcp[mashumaro]`):

```python
from dataclasses import dataclass

from mashumaro.mixins.json import DataClassJSONMixin

from muffin_mcp import Plugin

app = Application()
mcp = Plugin(app)


@dataclass
class Point(DataClassJSONMixin):
    x: int
    y: int


@dataclass
class Sum(DataClassJSONMixin):
    value: int


@mcp.tool(input_type=Point, output_type=Sum)
async def add(p: Point):
    """Sum two numbers."""
    return Sum(value=p.x + p.y)
```

Any other library plugs in by implementing `muffin_mcp.Serializer` (`loads`/`dumps`/`schema`)
and passing it per-tool or setting `mcp.serializer`:

```python
from muffin_mcp import Serializer


class PydanticSerializer(Serializer):
    def loads(self, data, cls):
        return cls.model_validate(data)

    def dumps(self, obj, cls):
        return obj.model_dump()

    def schema(self, cls):
        return cls.model_json_schema()


mcp.serializer = PydanticSerializer()
```

`output_type` also exposes the result as `structuredContent` and reports an `outputSchema` in
`tools/list`.

If `input_type` is omitted, a tool receives an `MCPRequest` (raw mode). A typed tool may
declare a keyword-only `auth` parameter to receive the `authorize` result.

## Configuration

The plugin reads the usual Muffin config (prefixed with `mcp_`):

| Option        | Default     | Description                                                    |
| ------------- | ----------- | -------------------------------------------------------------- |
| `prefix`      | `/mcp`      | HTTP endpoint path                                             |
| `name`        | app name    | `serverInfo.name`                                              |
| `version`     | pkg version | `serverInfo.version`                                           |
| `instructions` | `None`      | optional `instructions` string in `server/discover`           |
| `ttl_ms`      | `0`         | caching freshness hint (ms) on cacheable results               |
| `cache_scope` | `private`   | caching scope (`public` or `private`) on cacheable results     |
| `sse`         | `False`     | answer with `text/event-stream` when the client accepts it     |

## Limitations

JSON-response mode by default; enable `sse=True` to answer `text/event-stream` when the client
accepts it. JSON-RPC batch requests and `subscriptions/listen` streaming are not supported. Only
protocol version 2026-07-28 is accepted.
