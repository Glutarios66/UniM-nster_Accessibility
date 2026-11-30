from __future__ import annotations

import copy
from typing import Any

_SUBSCHEMA_LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")
_SUBSCHEMA_MAPS = ("properties", "$defs", "definitions", "patternProperties")


def _is_object(node: dict[str, Any]) -> bool:
    t = node.get("type")
    return t == "object" or (isinstance(t, list) and "object" in t) or "properties" in node


def _walk(node: Any, fn) -> None:
    """Applies ``fn`` to every subschema (a dict that is a schema, not a name-to-schema mapping)."""
    if not isinstance(node, dict):
        return
    fn(node)
    for key in _SUBSCHEMA_MAPS:
        for sub in (node.get(key) or {}).values():
            _walk(sub, fn)
    for key in _SUBSCHEMA_LISTS:
        for sub in node.get(key) or []:
            _walk(sub, fn)
    for key in ("items", "not", "if", "then", "else"):
        if isinstance(node.get(key), dict):
            _walk(node[key], fn)
    if isinstance(node.get("additionalProperties"), dict):
        _walk(node["additionalProperties"], fn)


def closed_objects(schema: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Copy of ``schema`` with ``additionalProperties: false`` on every object; returns the copy and the number of
    objects that were changed. The input is not modified."""
    out = copy.deepcopy(schema)
    changed = 0

    def close(node: dict[str, Any]) -> None:
        nonlocal changed
        if _is_object(node) and node.get("additionalProperties") is not False:
            node["additionalProperties"] = False
            changed += 1

    _walk(out, close)
    return out, changed


def openai_strict(schema: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """``closed_objects`` plus all properties required (OpenAI ``strict: true``); an optional property becomes
    nullable. Returns the copy and the number of changes (objects closed plus properties made required)."""
    out, changed = closed_objects(schema)

    def require_all(node: dict[str, Any]) -> None:
        nonlocal changed
        props = node.get("properties")
        if not isinstance(props, dict):
            return
        req = list(node.get("required") or [])
        for name, sub in props.items():
            if name in req:
                continue
            req.append(name)
            changed += 1
            if isinstance(sub, dict):
                t = sub.get("type")
                if isinstance(t, str) and t != "null":
                    sub["type"] = [t, "null"]
                elif isinstance(t, list) and "null" not in t:
                    sub["type"] = [*t, "null"]
                elif t is None:
                    props[name] = {"anyOf": [sub, {"type": "null"}]}
        node["required"] = req

    _walk(out, require_all)
    return out, changed
