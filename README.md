# muffin-mcp

MCP (Model Context Protocol) server for the [Muffin](https://github.com/klen/muffin) framework.

Expose your application's tools and resources to AI agents over Streamable HTTP (JSON-response
mode), embedded in your Muffin application at a configurable prefix.

## Installation

```bash
uv add muffin-mcp
```

## Usage

```python
from muffin import Application
from muffin_mcp import MCPRequest, Plugin

app = Application()
mcp = Plugin(app)


@mcp.tool(
    input_schema={
        "type": "object",
        "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
    }
)
async def add(req: MCPRequest):
    """Sum two numbers."""
    return req.params["a"] + req.params["b"]


@mcp.resource("config://app", description="Application config")
async def app_config():
    return {"debug": app.cfg.DEBUG}


@mcp.authorize
async def authorize(request):
    return request.headers.get("Authorization") == "Bearer secret"
```

Connect an MCP client to `POST /mcp` (streamable HTTP). Supported methods: `initialize`, `ping`,
`tools/list`, `tools/call`, `resources/list`, `resources/read`, and the
`notifications/initialized` notification.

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

If `input_type` is omitted, a tool still receives an `MCPRequest` (raw mode). A typed tool may
declare a keyword-only `auth` parameter to receive the `authorize` result.

## Configuration

The plugin reads the usual Muffin config (prefixed with `mcp_`):

| Option         | Default     | Description                                     |
| -------------- | ----------- | ----------------------------------------------- |
| `prefix`       | `/mcp`      | HTTP endpoint path                              |
| `name`         | app name    | `serverInfo.name` in `initialize`               |
| `version`      | pkg version | `serverInfo.version` in `initialize`            |
| `instructions` | `None`      | optional `instructions` string in `initialize`  |

## Limitations

JSON-response mode only: no SSE streaming or session management. JSON-RPC batch requests are not
supported. Upgrade to the official `mcp` SDK if you need those.
