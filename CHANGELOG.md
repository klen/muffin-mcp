# Changelog

## [Unreleased]

### Features

- Initial release: `Plugin` with `tool`/`resource`/`authorize` decorators, JSON-RPC 2.0
  `initialize`, `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/read`.
- Serializer integration: `Serializer` protocol, `MashumaroSerializer` (extra
  `muffin-mcp[mashumaro]`), typed tool input/output with auto-generated `inputSchema`.
