"""A small, dependency-free JSON Schema validator (draft-07 subset).

Supported keywords: ``type`` (string or list), ``enum``, ``const``, ``required``,
``properties``, ``additionalProperties`` (boolean or schema), ``items``,
``minItems``, ``maxItems``, ``minimum``, ``maximum``, ``exclusiveMinimum``,
``exclusiveMaximum``, ``minLength``, ``maxLength``, ``pattern``.

This covers the structured-output checks agents are typically evaluated on
without pulling in a third-party validator. Unsupported keywords are ignored,
and the supported subset is documented in the README.
"""

from __future__ import annotations

import re
from typing import Any

_TYPE_MAP: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "boolean": (bool,),
    "null": (type(None),),
}


def _type_matches(instance: Any, type_name: str) -> bool:
    if type_name == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if type_name == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    expected = _TYPE_MAP.get(type_name)
    if expected is None:
        return True
    return isinstance(instance, expected)


def validate_json_schema(instance: Any, schema: Any, path: str = "$") -> list[str]:
    """Validate ``instance`` against ``schema`` and return a list of errors.

    An empty list means the instance is valid. ``schema`` may be a boolean
    (``true`` accepts everything, ``false`` rejects everything).
    """
    errors: list[str] = []
    if schema is True:
        return errors
    if schema is False:
        return [f"{path}: schema is false, nothing is valid"]
    if not isinstance(schema, dict):
        return [f"{path}: schema must be an object or boolean"]

    if "type" in schema:
        raw_type = schema["type"]
        type_names = raw_type if isinstance(raw_type, list) else [raw_type]
        if not any(isinstance(name, str) and _type_matches(instance, name) for name in type_names):
            errors.append(f"{path}: expected type {raw_type!r}, got {type(instance).__name__}")
            return errors

    if "enum" in schema:
        enum = schema["enum"]
        if not isinstance(enum, list) or instance not in enum:
            errors.append(f"{path}: value {instance!r} not in enum {enum!r}")
    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: value {instance!r} != const {schema['const']!r}")

    if isinstance(instance, str):
        min_length = schema.get("minLength")
        max_length = schema.get("maxLength")
        if isinstance(min_length, int) and len(instance) < min_length:
            errors.append(f"{path}: length {len(instance)} < minLength {min_length}")
        if isinstance(max_length, int) and len(instance) > max_length:
            errors.append(f"{path}: length {len(instance)} > maxLength {max_length}")
        pattern = schema.get("pattern")
        if isinstance(pattern, str) and re.search(pattern, instance) is None:
            errors.append(f"{path}: value {instance!r} does not match pattern {pattern!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        exclusive_min = schema.get("exclusiveMinimum")
        exclusive_max = schema.get("exclusiveMaximum")
        if isinstance(minimum, (int, float)) and instance < minimum:
            errors.append(f"{path}: {instance} < minimum {minimum}")
        if isinstance(maximum, (int, float)) and instance > maximum:
            errors.append(f"{path}: {instance} > maximum {maximum}")
        if isinstance(exclusive_min, (int, float)) and instance <= exclusive_min:
            errors.append(f"{path}: {instance} <= exclusiveMinimum {exclusive_min}")
        if isinstance(exclusive_max, (int, float)) and instance >= exclusive_max:
            errors.append(f"{path}: {instance} >= exclusiveMaximum {exclusive_max}")

    if isinstance(instance, dict):
        required = schema.get("required", [])
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in instance:
                    errors.append(f"{path}: missing required property {key!r}")
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for key, sub_schema in properties.items():
                if key in instance:
                    errors.extend(validate_json_schema(instance[key], sub_schema, f"{path}.{key}"))
        additional = schema.get("additionalProperties")
        if isinstance(properties, dict) and additional is not None:
            extra_keys = [key for key in instance if key not in properties]
            if additional is False:
                for key in extra_keys:
                    errors.append(f"{path}: additional property {key!r} not allowed")
            elif isinstance(additional, dict):
                for key in extra_keys:
                    errors.extend(
                        validate_json_schema(instance[key], additional, f"{path}.{key}")
                    )

    if isinstance(instance, list):
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if isinstance(min_items, int) and len(instance) < min_items:
            errors.append(f"{path}: {len(instance)} items < minItems {min_items}")
        if isinstance(max_items, int) and len(instance) > max_items:
            errors.append(f"{path}: {len(instance)} items > maxItems {max_items}")
        items = schema.get("items")
        if items is not None:
            for index, item in enumerate(instance):
                errors.extend(validate_json_schema(item, items, f"{path}[{index}]"))

    return errors