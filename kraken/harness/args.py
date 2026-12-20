"""Validate a tool call's arguments against the schema it declared.

docs/13: "Validasi argumen sebelum eksekusi". A call that does not match its
declaration is refused before approval and before any process starts: the
schema is the only thing the model was shown, so a call that does not fit it
is a call the engine got wrong, not a tool that failed.

The validator covers what the catalog actually declares: type, required,
additionalProperties, properties, enum, minimum, maximum, items, and nested
objects. A keyword the catalog never uses is ignored rather than guessed at.
"""

from __future__ import annotations

import json
from collections.abc import Mapping


def _jsontype(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _matches_type(expected: str, value: object) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        # bool is an int subclass; `true` for an integer field is not an int.
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    return True


def _same_value(left: object, right: object) -> bool:
    """Enum membership without Python's `True == 1` surprise."""
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return left == right


def _check(schema: Mapping[str, object], value: object, where: str) -> str | None:
    expected = schema.get("type")
    if isinstance(expected, str) and not _matches_type(expected, value):
        return f"{where}: expected {expected}, got {_jsontype(value)}"

    enum = schema.get("enum")
    if isinstance(enum, list) and not any(_same_value(value, item) for item in enum):
        return f"{where}: must be one of {json.dumps(enum)}"
    if isinstance(enum, list):
        return None

    if expected == "integer" or expected == "number":
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if isinstance(minimum, int | float) and isinstance(value, int | float):
            if not isinstance(value, bool) and value < minimum:
                return f"{where}: must be at least {minimum}"
        if isinstance(maximum, int | float) and isinstance(value, int | float):
            if not isinstance(value, bool) and value > maximum:
                return f"{where}: must be at most {maximum}"
        return None

    if expected == "object" and isinstance(value, dict):
        required = schema.get("required")
        if isinstance(required, list):
            for name in required:
                if isinstance(name, str) and name not in value:
                    return f"{where}: missing required property {name!r}"
        properties = schema.get("properties")
        known = properties if isinstance(properties, dict) else {}
        for name, item in value.items():
            if name in known and isinstance(known[name], dict):
                problem = _check(known[name], item, f"{where}.{name}")
                if problem is not None:
                    return problem
                continue
            if name in known:
                continue
            extra = schema.get("additionalProperties", True)
            if extra is False:
                return f"{where}: unexpected property {name!r}"
            if isinstance(extra, dict):
                problem = _check(extra, item, f"{where}.{name}")
                if problem is not None:
                    return problem
        return None

    if expected == "array" and isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                problem = _check(items, item, f"{where}[{index}]")
                if problem is not None:
                    return problem
    return None


def validate_arguments(schema: object, arguments: object) -> str | None:
    """The first problem with `arguments` for `schema`, or None when it fits.

    A spec with no schema (or a schema with no `type`) accepts anything: only
    what the declaration states can be enforced, and inventing rules for an
    undeclared tool would make the harness stricter than the catalog.
    """
    if not isinstance(schema, Mapping) or not schema:
        return None
    if not isinstance(arguments, dict):
        return f"arguments: expected object, got {_jsontype(arguments)}"
    if schema.get("type") not in (None, "object"):
        return None
    return _check(schema, arguments, "arguments")
