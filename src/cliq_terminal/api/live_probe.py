from __future__ import annotations

from typing import Any


def shape_summary(value: Any, *, max_depth: int = 4) -> Any:
    if max_depth <= 0:
        return _type_name(value)
    if isinstance(value, dict):
        return {key: shape_summary(item, max_depth=max_depth - 1) for key, item in value.items()}
    if isinstance(value, list):
        if not value:
            return []
        return [shape_summary(value[0], max_depth=max_depth - 1)]
    return _type_name(value)


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    return type(value).__name__
