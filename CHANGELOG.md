# Changelog

## [Unreleased]

### Features

- Initial release: `Plugin` with `tool`/`resource`/`authorize` decorators, JSON-RPC 2.0
  `tools/list`, `tools/call`, `resources/list`, `resources/read`.
- Serializer integration: `Serializer` protocol, `MashumaroSerializer` (extra
  `muffin-mcp[mashumaro]`), typed tool input/output with auto-generated `inputSchema`.
- Auto-generated input schema from function type hints.
- `structuredContent` + `outputSchema` for typed tool results.
- Business errors (`MCPError` in a tool) are returned as `isError`; internal errors are logged
  server-side and never leak details to the client.
- Protocol version 2026-07-28: `server/discover`, per-request `_meta` negotiation, required
  `MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name` headers (with Base64-sentinel value
  encoding), `resultType` on every result, and caching hints (`ttlMs` / `cacheScope`).
- SSE response streaming (`sse=True`): answer `text/event-stream` when the client accepts it.
- Public `run()` method for programmatic (non-HTTP) dispatch.
