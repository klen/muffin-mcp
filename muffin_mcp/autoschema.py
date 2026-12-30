"""Generate tool input schemas from function signatures."""

from __future__ import annotations

import inspect
import types
from contextlib import suppress
from dataclasses import is_dataclass
from enum import Enum
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

from .types import MCPRequest


def takes_auth(func: Any) -> bool:
    """True if the function declares a keyword-only ``auth`` parameter."""
    param = inspect.signature(func).parameters.get("auth")
    return param is not None and param.kind is inspect.Parameter.KEYWORD_ONLY


def build_input_schema(func: Any, serializer: Any) -> tuple[dict[str, Any], bool, list[str] | None]:
    """Infer a tool's calling convention from its signature.

    Returns ``(schema, takes_request, params)``. A raw tool (its first argument is
    ``MCPRequest``) gets an empty object schema and ``takes_request=True``; otherwise
    ``params`` lists the argument names and the schema is derived from their type hints.
    """
    sig = inspect.signature(func)
    try:
        hints = get_type_hints(func, include_extras=True)
    except (NameError, TypeError):
        hints = {}

    properties: dict[str, Any] = {}
    required: list[str] = []
    params: list[str] = []
    takes_request = False

    for name, p in sig.parameters.items():
        if p.kind is inspect.Parameter.KEYWORD_ONLY and name == "auth":
            continue

        annotation = hints.get(name, p.annotation)
        if annotation is MCPRequest:
            takes_request = True
            continue

        params.append(name)
        properties[name] = type_to_schema(annotation, serializer)
        if p.default is inspect.Parameter.empty:
            required.append(name)
        else:
            properties[name].setdefault("default", p.default)

    if takes_request:
        return {"type": "object", "properties": {}}, True, None

    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema, False, params


def type_to_schema(tp: Any, serializer: Any) -> dict[str, Any]:  # noqa: C901, PLR0911
    """Map a Python type annotation to a JSON Schema fragment."""
    if tp is None or tp is inspect.Parameter.empty or tp is Any:
        return {}

    origin = get_origin(tp)
    args = get_args(tp)

    # Optional and union types
    if origin in (Union, types.UnionType):
        non_none = [a for a in args if a is not type(None)]
        if len(non_none) == 1:
            return {"anyOf": [type_to_schema(non_none[0], serializer), {"type": "null"}]}
        return {"anyOf": [type_to_schema(a, serializer) for a in args]}

    # Literal values
    if origin is Literal:
        return {"enum": list(args)}

    # Enums
    if isinstance(tp, type) and issubclass(tp, Enum):
        return {"enum": [m.value for m in tp]}

    # Collections
    if origin in (list, set, frozenset) or (
        isinstance(tp, type) and issubclass(tp, (list, set, frozenset))
    ):
        return {"type": "array", "items": type_to_schema(args[0], serializer) if args else {}}

    if origin is tuple or (isinstance(tp, type) and issubclass(tp, tuple)):
        return {"type": "array"}

    if origin is dict or (isinstance(tp, type) and issubclass(tp, dict)):
        return {"type": "object"}

    # Primitives (bool before int — bool subclasses int)
    if tp is bool:
        return {"type": "boolean"}

    if tp is int:
        return {"type": "integer"}

    if tp is float:
        return {"type": "number"}

    if tp is str:
        return {"type": "string"}

    if tp is bytes:
        return {"type": "string", "contentEncoding": "base64"}

    # Dataclasses / models via the serializer
    if is_dataclass(tp) or (isinstance(tp, type) and hasattr(tp, "from_dict")):
        with suppress(Exception):
            return serializer.schema(tp)

        return {}

    return {}
