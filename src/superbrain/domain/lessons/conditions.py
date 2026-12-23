"""Comparing where two lessons apply (spec 8.3): when in doubt, they overlap."""

from __future__ import annotations

import re

from superbrain.ports.lessons import LessonConditions

_PLAIN_VERSION_RE = re.compile(r"[0-9]+(?:\.[0-9]+)*")


def _split_tool(tool: str) -> tuple[str, str | None]:
    """``name@version`` in two parts; a leading ``@`` belongs to the name (``@scope/package``)."""
    name, _, version = tool.rpartition("@")
    return (name, version) if name else (tool, None)


def _version_parts(version: str) -> tuple[int, ...] | None:
    if not _PLAIN_VERSION_RE.fullmatch(version):
        return None
    return tuple(int(part) for part in version.split("."))


def _tools_may_match(a: str, b: str) -> bool:
    (name_a, version_a), (name_b, version_b) = _split_tool(a), _split_tool(b)
    if name_a != name_b:
        return False
    if version_a is None or version_b is None:
        return True
    parts_a, parts_b = _version_parts(version_a), _version_parts(version_b)
    if parts_a is None or parts_b is None:
        return True
    shared = min(len(parts_a), len(parts_b))
    return parts_a[:shared] == parts_b[:shared]


def _tool_covers(wide: str, narrow: str) -> bool:
    if wide == narrow:
        return True
    (wide_name, wide_version), (narrow_name, narrow_version) = _split_tool(wide), _split_tool(narrow)
    if wide_name != narrow_name:
        return False
    if wide_version is None:
        return True
    if narrow_version is None:
        return False
    wide_parts, narrow_parts = _version_parts(wide_version), _version_parts(narrow_version)
    return wide_parts is not None and narrow_parts is not None and narrow_parts[: len(wide_parts)] == wide_parts


def conditions_may_overlap(a: LessonConditions, b: LessonConditions) -> bool:
    """False only when both lessons state the same dimension and those statements have nothing in common.

    The answer is as good as the words used: two names for one topic or tool look like different ones.
    """
    if a.repo_id is not None and b.repo_id is not None and a.repo_id != b.repo_id:
        return False
    if a.os_families and b.os_families and not set(a.os_families) & set(b.os_families):
        return False
    if a.topics and b.topics and not set(a.topics) & set(b.topics):
        return False
    return not (a.tools and b.tools) or any(_tools_may_match(x, y) for x in a.tools for y in b.tools)


def is_narrower(old: LessonConditions, new: LessonConditions) -> bool:
    """True when ``new`` applies nowhere that ``old`` did not, and not the other way round.

    Two spellings of the same conditions, such as ``python@3.11`` and ``python@03.11``, are therefore not narrower.
    """
    return _covers(old, new) and not _covers(new, old)


def _covers(wide: LessonConditions, narrow: LessonConditions) -> bool:
    return (
        (wide.repo_id is None or narrow.repo_id == wide.repo_id)
        and _subset(wide.os_families, narrow.os_families)
        and _subset(wide.topics, narrow.topics)
        and set(wide.other) <= set(narrow.other)
        and (
            not wide.tools
            or (bool(narrow.tools) and all(any(_tool_covers(w, n) for w in wide.tools) for n in narrow.tools))
        )
    )


def _subset(old: tuple[str, ...], new: tuple[str, ...]) -> bool:
    return not old or (bool(new) and set(new) <= set(old))
