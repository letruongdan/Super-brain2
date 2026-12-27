"""Third-party skills the owner imports by hand (spec 8.7, 14.1): what an entry holds and why one is refused.

The licence is confirmed by the owner, who signs the list. The code only refuses an entry that lacks the evidence. The
licence text and the origin are kept as two files of the skill, so its digest covers them and a copy never loses them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from superbrain.core._kernel_skills import (
    MAX_L0_SUMMARY_BYTES,
    MAX_RESOURCE_BYTES,
    MAX_SKILL_MD_BYTES,
    compute_skill_closure_digest,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

MAX_IMPORTED_SKILLS = 20
MAX_FIELD_CHARS = 500
MAX_CHANGES_CHARS = 2_000
LICENSE_FILE = "LICENSE.txt"
ORIGIN_FILE = "ORIGIN.json"
ENTRY_FIELDS = frozenset(
    {"name", "summary", "text", "source", "version", "license", "license_text", "changes"}
)
_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
LICENSES = {
    "MIT": ("Permission is hereby granted, free of charge",),
    "Apache-2.0": ("Apache License", "Version 2.0"),
}


@dataclass(frozen=True)
class CatalogSkill:
    """One entry of the list, exactly as the owner sees and signs it."""

    name: str
    summary: str
    text: str
    source: str
    version: str
    license: str
    license_text: str
    changes: str

    @property
    def text_bytes(self) -> bytes:
        return self.text.encode("utf-8")

    @property
    def files(self) -> tuple[tuple[str, bytes], ...]:
        origin: dict[str, JsonValue] = {
            "name": self.name, "summary": self.summary, "source": self.source, "version": self.version,
            "license": self.license, "changes": self.changes, "text_digest": digest_bytes(self.text_bytes),
        }
        return ((LICENSE_FILE, self.license_text.encode("utf-8")), (ORIGIN_FILE, canonical_json(origin)))

    @property
    def digest(self) -> str:
        """Covers every field."""
        return compute_skill_closure_digest(self.text_bytes, self.files)[0]

    def problems(self) -> tuple[str, ...]:
        """Why this entry cannot be imported. Whether it holds a secret or is a script is looked at elsewhere."""
        marks = LICENSES.get(self.license)
        found = {
            "name_not_valid": len(self.name) > 64 or _NAME_RE.fullmatch(self.name) is None,
            "summary_missing_or_too_long": not _fits(self.summary, MAX_L0_SUMMARY_BYTES),
            "text_missing_or_too_long": not _fits(self.text, MAX_SKILL_MD_BYTES),
            "source_missing": not self.source.startswith("https://") or len(self.source) > MAX_FIELD_CHARS,
            "version_missing": not self.version.strip() or len(self.version) > MAX_FIELD_CHARS,
            "license_not_allowed": marks is None,
            "license_text_does_not_match": marks is not None and not all(m in self.license_text for m in marks),
            "license_text_too_long": len(self.license_text.encode("utf-8")) > MAX_RESOURCE_BYTES,
            "changes_too_long": len(self.changes) > MAX_CHANGES_CHARS,
        }
        return tuple(name for name, wrong in found.items() if wrong)


def _fits(text: str, limit: int) -> bool:
    return bool(text.strip()) and len(text.encode("utf-8")) <= limit


def parse_catalog(raw: object) -> tuple[CatalogSkill, ...]:
    """The entries of a list. A list of another shape is refused as a whole."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_IMPORTED_SKILLS:
        raise _invalid()
    skills = tuple(_entry(item) for item in raw)
    if len({item.name for item in skills}) != len(skills):
        raise _invalid()
    return skills


def _entry(raw: object) -> CatalogSkill:
    if not isinstance(raw, Mapping) or set(raw) != ENTRY_FIELDS:
        raise _invalid()
    fields = {str(name): value for name, value in raw.items() if isinstance(value, str) and "\x00" not in value}
    if len(fields) != len(ENTRY_FIELDS):
        raise _invalid()
    try:
        "".join(fields.values()).encode("utf-8")
    except UnicodeEncodeError as err:
        raise _invalid() from err
    return CatalogSkill(**fields)


def _invalid() -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, "invalid input")


__all__ = [
    "ENTRY_FIELDS",
    "LICENSES",
    "LICENSE_FILE",
    "MAX_IMPORTED_SKILLS",
    "ORIGIN_FILE",
    "CatalogSkill",
    "parse_catalog",
]
