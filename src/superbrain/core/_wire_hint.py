"""Say what is wrong with the arguments of a refused tool call, from the published schema of the tool.

The text goes back only to the caller that sent the arguments. It names fields and rules, never a value, and it is
not logged. It explains a refusal that already happened; it never decides one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from itertools import islice

from superbrain.core._wire_call_schema import SERVER_FILLED_FIELDS, call_schema
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.wire import load_catalog

_MAX_PROBLEMS = 6
_MAX_NAME = 64
_MAX_DEPTH = 12
_MAX_HINT = 1_200
_MAX_VALUES = 5_000  # values looked at for one hint; a call can carry a million bytes
_JSON_TYPES: Mapping[str, tuple[type, ...]] = {
    "object": (dict,), "array": (list,), "string": (str,), "boolean": (bool,), "integer": (int,),
    "number": (int, float), "null": (type(None),),
}

Schema = dict[str, JsonValue]
_FORBIDDEN = "may not be sent in this form of the call"


def _dict(value: JsonValue) -> Schema:
    return value if isinstance(value, dict) else {}


def _dicts(value: JsonValue) -> list[Schema]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _names(value: JsonValue) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _is_type(value: JsonValue, name: JsonValue) -> bool:
    if not isinstance(name, str) or name not in _JSON_TYPES:
        return True
    return isinstance(value, _JSON_TYPES[name]) and (name == "boolean" or not isinstance(value, bool))


def _shown(name: str) -> str:
    return name if len(name) <= _MAX_NAME else name[:_MAX_NAME] + "..."


def _required_in(schema: JsonValue) -> list[str]:
    if isinstance(schema, list):
        return [name for item in schema for name in _required_in(item)]
    if not isinstance(schema, dict):
        return []
    found = _names(schema.get("required"))
    return found + [name for word in ("anyOf", "allOf", "oneOf") for name in _required_in(schema.get(word))]


class _TooMuch(Exception):
    """The arguments are too large to explain."""


class _Checker:
    def __init__(self, defs: Schema) -> None:
        self._defs = defs
        self._left = _MAX_VALUES

    def _resolve(self, schema: Schema) -> Schema:
        ref = schema.get("$ref")
        return _dict(self._defs.get(ref.removeprefix("#/$defs/"))) if isinstance(ref, str) else schema

    def problems(self, schema: Schema, value: JsonValue, path: str = "", depth: int = 0) -> list[str]:
        """What breaks ``schema``, first things first. Rules this does not know are passed over."""
        self._left -= 1
        if self._left < 0:
            raise _TooMuch
        schema = self._resolve(schema)
        if depth > _MAX_DEPTH:
            return []
        here = path or "the arguments"
        if not _is_type(value, schema.get("type")):
            return [f"{here} must be of type {schema['type']}"]
        found: list[str] = []
        if "const" in schema and value != schema["const"]:
            found.append(f"{here} must be {json.dumps(schema['const'])}")
        allowed = schema.get("enum")
        if isinstance(allowed, list) and value not in allowed:
            found.append(f"{here} must be one of {', '.join(map(str, allowed))}")
        if isinstance(value, str):
            found += self._text(schema, value, here)
        elif isinstance(value, dict):
            found += self._object(schema, value, path, depth)
        elif isinstance(value, list):
            found += self._array(schema, value, here, path, depth)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            low, high = schema.get("minimum"), schema.get("maximum")
            if (isinstance(low, (int, float)) and value < low) or (isinstance(high, (int, float)) and value > high):
                found.append(f"{here} is out of range (minimum {low}, maximum {high})")
        return found + self._combined(schema, value, path, depth)

    def _text(self, schema: Schema, value: str, here: str) -> list[str]:
        low, high, pattern = schema.get("minLength"), schema.get("maxLength"), schema.get("pattern")
        if isinstance(low, int) and len(value) < low:
            return [f"{here} needs at least {low} characters"]
        if isinstance(high, int) and len(value) > high:
            return [f"{here} may have at most {high} characters"]
        if isinstance(pattern, str) and re.search(pattern, value) is None:
            return [f"{here} must match {pattern}"]
        return []

    def _object(self, schema: Schema, value: Schema, path: str, depth: int) -> list[str]:
        at = f"{path}." if path else ""
        found = self.fields(schema, value, path)
        properties, extra = _dict(schema.get("properties")), schema.get("additionalProperties")
        for name, item in value.items():
            if name in properties or isinstance(extra, dict):
                field = _dict(properties.get(name, extra))
                found += self.problems(field, item, at + _shown(name), depth + 1)
        return found

    def fields(self, schema: Schema, value: Schema, path: str = "") -> list[str]:
        """Names that are missing or do not belong, without looking into any value."""
        at = f"{path}." if path else ""
        properties = _dict(schema.get("properties"))
        found = [f"{at}{name} is missing" for name in _names(schema.get("required")) if name not in value]
        for name, needed in _dict(schema.get("dependentRequired")).items():
            if name in value:
                found += [f"{at}{other} is missing ({name} needs it)" for other in _names(needed) if other not in value]
        banned = _names(_dict(_dict(schema.get("propertyNames")).get("not")).get("enum"))
        found += [f"{at}{name} may not be sent" for name in banned if name in value]
        if schema.get("additionalProperties") is False:
            strange = [at + _shown(name) for name in islice((name for name in value if name not in properties), 6)]
            if strange:
                known = ", ".join(name for name in properties if name not in SERVER_FILLED_FIELDS)
                verb = "is not a field" if len(strange) == 1 else "are not fields"
                found.append(f"{', '.join(strange)} {verb} here (known fields: {known})")
        low = schema.get("minProperties")
        if isinstance(low, int) and len(value) < low:
            found.append(f"{path or 'the arguments'} may not be empty")
        return found

    def _array(self, schema: Schema, value: list[JsonValue], here: str, path: str, depth: int) -> list[str]:
        low, high = schema.get("minItems"), schema.get("maxItems")
        if isinstance(low, int) and len(value) < low:
            return [f"{here} needs at least {low} items"]
        if isinstance(high, int) and len(value) > high:
            return [f"{here} may have at most {high} items"]
        items = _dict(schema.get("items"))
        each = (found for index, item in enumerate(value)
                for found in self.problems(items, item, f"{path}[{index}]", depth + 1))
        return list(islice(each, _MAX_PROBLEMS))

    def _combined(self, schema: Schema, value: JsonValue, path: str, depth: int) -> list[str]:
        found: list[str] = []
        for part in _dicts(schema.get("allOf")):
            found += self.problems(part, value, path, depth + 1)
        if isinstance(schema.get("if"), dict) and "then" in schema:
            if not self.problems(_dict(schema["if"]), value, path, depth + 1):
                found += self.problems(_dict(schema["then"]), value, path, depth + 1)
        refused = schema.get("not")
        if isinstance(refused, dict) and not self.problems(refused, value, path, depth + 1):
            named = [name for name in _required_in(refused) if isinstance(value, dict) and name in value]
            found.append(f"{', '.join(named) or path or 'the arguments'} {_FORBIDDEN}")
        for word in ("oneOf", "anyOf"):
            choices = [self._resolve(choice) for choice in _dicts(schema.get(word))]
            tried = [(self._other_kind(choice, value), self.problems(choice, value, path, depth + 1))
                     for choice in choices]
            if tried and all(problems for _, problems in tried):
                found += self._nearest(tried)
        return found

    def _nearest(self, tried: list[tuple[int, list[str]]]) -> list[str]:
        """What to change to fit one of the choices: the one the caller meant, and rather add a field than drop one."""
        def cost(problems: list[str]) -> int:
            return sum(problem.endswith(_FORBIDDEN) for problem in problems)

        least = min(wrong for wrong, _ in tried)
        meant = [problems for wrong, problems in tried if wrong == least]
        cheapest = min(map(cost, meant))
        meant = [problems for problems in meant if cost(problems) == cheapest]
        shared = [problem for problem in meant[0] if all(problem in problems for problems in meant)]
        rest = [", ".join(problem for problem in problems if problem not in shared) for problems in meant]
        if len(meant) == 2 and all(rest):
            return [*shared, f"either {rest[0]}, or {rest[1]}"]
        return min(meant, key=len)

    def _other_kind(self, choice: Schema, value: JsonValue) -> int:
        """How many fixed words, such as ``mode`` or ``artifact_kind``, ``value`` lacks or has differently."""
        if not isinstance(value, dict):
            return 0
        required, wrong = _names(choice.get("required")), 0
        for name, field in _dict(choice.get("properties")).items():
            said = self._resolve(_dict(field))
            words = said.get("enum", [said["const"]] if "const" in said else None)
            if isinstance(words, list) and (value[name] not in words if name in value else name in required):
                wrong += 1
        return wrong


def describe_refused_call(tool: str, arguments: Mapping[str, JsonValue]) -> str | None:
    """One line for the caller, or ``None`` when the schema finds nothing wrong."""
    spec = load_catalog().tools.get(tool)
    if spec is None:
        return None
    values, found = dict(arguments), list[str]()
    for form in (call_schema(spec.input_schema), spec.input_schema):  # what the agent has read, then the full rules
        checker = _Checker(_dict(form.get("$defs")))
        try:
            found = checker.problems(form, values)
        except _TooMuch:
            found = checker.fields(form, values)
        if found:
            break
    if not found:
        return None
    found = list(dict.fromkeys(found))
    more = f"; and {len(found) - _MAX_PROBLEMS} more" if len(found) > _MAX_PROBLEMS else ""
    return ("; ".join(found[:_MAX_PROBLEMS]) + more)[:_MAX_HINT]


__all__ = ["describe_refused_call"]
