"""Serializer integration for MCP tools."""

from __future__ import annotations

from typing import Any, Protocol


class Serializer(Protocol):
    """Convert tool arguments/results between dicts and typed models.

    Implement this protocol to plug any serialization library (pydantic,
    msgspec, marshmallow, ...).
    """

    def loads(self, data: dict[str, Any], cls: type[Any]) -> Any:
        """Deserialize ``data`` into an instance of ``cls``."""
        ...

    def dumps(self, obj: Any, cls: type[Any]) -> Any:
        """Serialize ``obj`` (an instance of ``cls``) to a JSON-able value."""
        ...

    def schema(self, cls: type[Any]) -> dict[str, Any]:
        """Build a JSON Schema for ``cls``."""
        ...


class MashumaroSerializer:
    """Serializer for mashumaro dataclasses.

    ``loads``/``dumps`` duck-type on the ``from_dict``/``to_dict`` mixin methods;
    ``schema`` delegates to ``mashumaro.jsonschema.build_json_schema`` (lazy import,
    so mashumaro is only required when generating schemas).
    """

    def loads(self, data: dict[str, Any], cls: type[Any]) -> Any:
        return cls.from_dict(data)

    def dumps(self, obj: Any, cls: type[Any]) -> Any:
        return obj.to_dict()

    def schema(self, cls: type[Any]) -> dict[str, Any]:
        from mashumaro.jsonschema import build_json_schema

        return build_json_schema(cls).to_dict()
