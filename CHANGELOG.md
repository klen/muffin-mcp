# Changelog

## [Unreleased]

### Features

- Initial release: `Plugin` with `tool`/`resource`/`authorize` decorators, JSON-RPC 2.0
  `initialize`, `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/read`.
- Serializer integration: `Serializer` protocol, `MashumaroSerializer` (extra
  `muffin-mcp[mashumaro]`), typed tool input/output with auto-generated `inputSchema`.
- Auto-generated input schema from function type hints.
- `structuredContent` + `outputSchema` for typed tool results.
- Business errors (`MCPError` in a tool) are returned as `isError`; internal errors are logged
  server-side and never leak details to the client.
