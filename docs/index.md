# muffin-mcp

MCP (Model Context Protocol) server for the [Muffin](https://github.com/klen/muffin) framework.

Expose your application's tools and resources to AI agents over Streamable HTTP (JSON-response
mode), embedded in your Muffin application at a configurable prefix.

## Quick start

```python
from muffin import Application
from muffin_mcp import MCPRequest, Plugin

app = Application()
mcp = Plugin(app)


@mcp.tool(input_schema={
    "type": "object",
    "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
})
async def add(req: MCPRequest):
    """Sum two numbers."""
    return req.params["a"] + req.params["b"]
```

Connect an MCP client to `POST /mcp`.

## Typed tools

```python
from dataclasses import dataclass

from mashumaro.mixins.json import DataClassJSONMixin


@dataclass
class Point(DataClassJSONMixin):
    x: int
    y: int


@mcp.tool(input_type=Point)
async def norm(p: Point):
    return p.x + p.y
```

See the [README](https://github.com/klen/muffin-mcp#readme) for the full API.
