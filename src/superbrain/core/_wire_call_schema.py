"""The argument schema shown to agents, made from the canonical one.

Hosts turn a schema into what their model reads. Codex was seen to show ``prepare_task`` as ``args: unknown``
(2026-12-24), because it was only ``oneOf`` over ``$ref``: it reads no fields beside a top-level ``oneOf`` and drops
``$defs`` from a schema over 5,000 bytes. So the fields stand at the top, small definitions are written in place, and
rules between fields are left to the descriptions. The daemon checks every call against the full rules, and nothing
they accept is refused here, except the identity fields, which a client never needs to send.
"""

from __future__ import annotations

import copy
import json

from superbrain.core.jsonvalue import JsonValue

SERVER_FILLED_FIELDS = frozenset({"principal_id", "owner_id", "harness_id", "machine_id"})
_IN_PLACE_BYTES = 1_500
_REF = "#/$defs/"

Schema = dict[str, JsonValue]


def _object(value: JsonValue) -> Schema:
    return value if isinstance(value, dict) else {}


def _names(value: JsonValue) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _refs(node: JsonValue) -> set[str]:
    if isinstance(node, list):
        return set().union(*map(_refs, node)) if node else set()
    if not isinstance(node, dict):
        return set()
    ref = node.get("$ref")
    own = {ref.removeprefix(_REF)} if isinstance(ref, str) else set()
    return own.union(*(_refs(child) for child in node.values()))


def _in_place(node: JsonValue, defs: Schema) -> JsonValue:
    """``node`` with every definition that is small and names no other one written where it is used."""
    if isinstance(node, list):
        return [_in_place(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str):
        target = _in_place(copy.deepcopy(defs[ref.removeprefix(_REF)]), defs) if ref not in _seen(defs, ref) else None
        if isinstance(target, dict) and not _refs(target) and len(json.dumps(target)) <= _IN_PLACE_BYTES:
            return {**target, **{key: value for key, value in node.items() if key != "$ref"}}
        return dict(node)
    return {key: _in_place(value, defs) for key, value in node.items()}


def _seen(defs: Schema, ref: str) -> set[str]:
    """The definitions reachable from ``ref``, so that one which contains itself is never written in place."""
    reached: set[str] = set()
    waiting = _refs(defs[ref.removeprefix(_REF)])
    while waiting:
        name = waiting.pop()
        if name not in reached:
            reached.add(name)
            waiting |= _refs(defs[name])
    return {_REF + name for name in reached}


def _either(first: JsonValue, second: JsonValue) -> JsonValue:
    """One field that takes what either of two forms of the call takes."""
    if first == second:
        return first
    left, right = _object(first), _object(second)
    words: list[JsonValue] = []
    for side in (left, right):
        said = side.get("enum", [side["const"]] if "const" in side else None)
        if not isinstance(said, list):
            return {"anyOf": [first, second]}
        words += [word for word in said if word not in words]
    kept = {key: value for key, value in {**right, **left}.items() if key not in ("const", "enum")}
    return {**kept, "enum": words}


def call_schema(canonical: Schema) -> Schema:
    """``canonical`` as one object with all its fields at the top."""
    defs = _object(canonical.get("$defs"))
    forms = [canonical]
    if "properties" not in canonical:
        choices = canonical.get("oneOf")
        refs = [_object(choice).get("$ref") for choice in choices] if isinstance(choices, list) else []
        forms = [_object(defs[ref.removeprefix(_REF)]) for ref in refs if isinstance(ref, str)]
    properties: Schema = {}
    for form in forms:
        for name, field in _object(form.get("properties")).items():
            if name not in SERVER_FILLED_FIELDS:
                shown = _in_place(field, defs)
                properties[name] = _either(properties[name], shown) if name in properties else shown
    required = [name for name in _names(forms[0].get("required"))
                if all(name in _names(form.get("required")) for form in forms)]
    body: Schema = {
        "type": "object", "additionalProperties": False, "required": list[JsonValue](required),
        "properties": properties,
    }
    needed = _refs(properties)
    for name in tuple(needed):
        needed |= {ref.removeprefix(_REF) for ref in _seen(defs, _REF + name)}
    schema = {"$schema": canonical["$schema"], **body}
    return {**schema, "$defs": {name: copy.deepcopy(defs[name]) for name in sorted(needed)}} if needed else schema


__all__ = ["SERVER_FILLED_FIELDS", "call_schema"]
