# Agent Notes

## Fast Setup

- Use `uv` for everything; this repo is configured around `uv.lock` and `uv_build`.
- First-time local setup: `make` (runs `uv sync` and installs pre-commit hooks).
- CI-equivalent dependency sync: `uv sync --locked --all-extras --dev`.

## Verify Changes

- Preferred local order matches CI/Makefile:
  `uv run pyrefly check` -> `uv run ruff check` -> `uv run pytest`.
- `make lint` runs typecheck + lint; `make test` runs the full suite.
- Pytest defaults from `pyproject.toml` are `-xsv tests` (stop on first failure, verbose,
  only `tests/`).
- Focused run example: `uv run pytest tests/test_mcp.py::test_tools`.

## Hooks And Commit Constraints

- Pre-commit includes: `ruff format`, `ruff check`, `pyrefly check`, and `uv-lock --check`.
- If dependency metadata changes, run `uv lock` before committing or hook will fail.
- Commit messages are validated against conventional commit types in `.git-commits.yaml`.
- Pre-push hook runs full `uv run pytest`.

## Codebase Map

- `muffin_mcp/plugin.py` -> `Plugin` (the MCP plugin) and `run` (programmatic dispatch).
- `muffin_mcp/protocol.py` -> protocol constants and Streamable HTTP transport validation.
- `muffin_mcp/errors.py` -> `MCPError`.
- `muffin_mcp/serializers.py` -> `Serializer` protocol and `MashumaroSerializer`.
- `muffin_mcp/autoschema.py` -> `build_input_schema` / `type_to_schema` (type-hint -> JSON Schema).
- `muffin_mcp/types.py` -> `MCPRequest` (passed to raw tools) and `MCPErrorData`.

## Repo-Specific Gotchas

- The plugin is a hand-rolled JSON-RPC 2.0 server in JSON-response mode (no SSE/sessions),
  implementing protocol version 2026-07-28. Protocol methods live in `Plugin._dispatch`;
  `Plugin.run` is the programmatic entry point; the HTTP entrypoint is `Plugin.handle`.
- Test imports go at the module top. Do not add imports inside test functions or fixtures.
  `tests/conftest.py` has `mcp_request(...)` that sends conforming 2026-07-28 requests
  (headers + `_meta`).
- Tests run under an asyncio/trio/curio matrix via the `aiolib` fixture in `conftest.py`.
  `tests/test_sdk_interop.py` pins to asyncio (the official `mcp` SDK client) and is an
  integration test, not a unit test.
