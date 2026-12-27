"""The public skill bundle (spec 8.7): names, addresses, the manifest, and what must never be in one."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

MANIFEST_FILE, BUNDLE_LICENSE_FILE = "manifest.json", "LICENSE"
MANIFEST_FORMAT = 1
MAX_PUBLISHED_SKILLS = 20
MAX_BUNDLE_FILES = 1_000
MAX_PUBLIC_IDS = 1_024
"""Of everything ever published. One JSON array of a message or a manifest holds no more."""
_PART_CHARS = 16_000
STATEMENT = "I have the right to distribute every file below under the licence written next to it."
OWN_LICENSE = "MIT"
_PUBLIC_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*@sha256:[0-9a-f]{64}")
_ID_RE = re.compile(
    r"(?<![0-9a-fA-F])[0-9a-fA-F]{8}(-?)[0-9a-fA-F]{4}\1[0-9a-fA-F]{4}\1[0-9a-fA-F]{4}\1[0-9a-fA-F]{12}(?![0-9a-fA-F])"
)
_LABEL_REST = r"(?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST_RE = re.compile(rf"((?:[a-z0-9]{_LABEL_REST}\.)+[a-z]{_LABEL_REST})\.?(?::[0-9]{{1,5}})?")
_ESCAPE_RE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|(.))", re.DOTALL)
_LOCAL_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".corp", ".intranet", ".home.arpa")
_LICENSE_TEXT = """MIT License

Copyright (c) {year} the publisher of this bundle

A skill that has its own LICENSE.txt is covered by that file instead.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


@dataclass(frozen=True)
class PublicSkill:
    """One skill as strangers get it. ``files`` holds the exact bytes of the store, ``SKILL.md`` first."""

    name: str
    digest: str
    summary: str
    license: str
    files: tuple[tuple[str, bytes], ...]

    @property
    def public_id(self) -> str:
        return f"{self.name}@{self.digest}"

    def path(self, file: str) -> str:
        return f"skills/{self.name}/{file}"


def public_name(title: str) -> str:
    """``[a-z0-9-]``, at most 64 characters, or empty when the title has no such character."""
    plain = unicodedata.normalize("NFKD", title.casefold().replace("đ", "d"))
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:64].strip("-")


def is_public_address(address: str) -> bool:
    """``https://`` to a named public host, with no login, query or fragment that could carry something else.

    A host written as a number is refused, public or not: ``127.1`` and ``0x7f.1`` are addresses too.
    """
    if not address.isascii() or any(char.isspace() or not char.isprintable() or char == "\\" for char in address):
        return False
    try:
        parts = urlsplit(address)
        host, _port = _HOST_RE.fullmatch(parts.netloc.lower()), parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or host is None or "?" in address or "#" in address or len(address) > 500:
        return False
    return len(host[1]) <= 253 and not host[1].endswith(_LOCAL_SUFFIXES)


def readings(text: str) -> tuple[str, ...]:
    """``text`` as written, and as a reader of JSON, of source code or of an address sees it.

    A name after ``\\n`` or ``%20`` is a word of its own only once those are read.
    """
    def read(found: re.Match[str]) -> str:
        return chr(int(found[1], 16)) if found[1] else " " if found[2] in "nrtbf" else found[2]

    return tuple(dict.fromkeys((text, _ESCAPE_RE.sub(read, text), unquote(text))))


def internal_reference(text: str, names: Iterable[str]) -> bool:
    """Whether ``text`` has something shaped like an ID of the brain, or one of ``names`` as a word of its own.

    ``names`` are the IDs, names and paths of everything the brain is or was connected to. Either slash matches.
    """
    if _ID_RE.search(text) is not None:
        return True
    folded = text.casefold().replace("\\\\", "/").replace("\\", "/")
    for name in names:
        wanted = name.casefold().replace("\\", "/").rstrip("/")
        if wanted and re.search(rf"(?<![^\W_]){re.escape(wanted)}(?![^\W_])", folded) is not None:
            return True
    return False


def text_parts(text: str) -> list[JsonValue]:
    """One string of a message holds at most 64 KiB, and a manifest can be longer."""
    return [text[at:at + _PART_CHARS] for at in range(0, len(text), _PART_CHARS)]


def bundle_license(created_at: str) -> bytes:
    return _LICENSE_TEXT.format(year=created_at[:4]).encode("utf-8")


def build_manifest(
    *, recipient: str, created_at: str, skills: Iterable[PublicSkill], revoked: Collection[str]
) -> bytes:
    listed: list[JsonValue] = [
        {
            "public_id": skill.public_id, "name": skill.name, "summary": skill.summary, "license": skill.license,
            "files": [{"name": name, "digest": digest_bytes(data)} for name, data in skill.files],
        }
        for skill in skills
    ]
    return canonical_json({
        "format": MANIFEST_FORMAT, "recipient": recipient, "created_at": created_at, "skills": listed,
        "revoked": sorted(revoked),
    })


def published_ids(manifest: object) -> frozenset[str]:
    """Every public ID a published manifest names, still offered or already withdrawn."""
    if not isinstance(manifest, Mapping) or manifest.get("format") != MANIFEST_FORMAT:
        raise _invalid()
    skills, revoked = manifest.get("skills"), manifest.get("revoked")
    if not isinstance(skills, list) or not isinstance(revoked, list):
        raise _invalid()
    named = [item.get("public_id") if isinstance(item, Mapping) else None for item in skills]
    return checked_public_ids([*named, *revoked])


def checked_public_ids(raw: object) -> frozenset[str]:
    if not isinstance(raw, list) or len(raw) > MAX_PUBLIC_IDS:
        raise _invalid()
    found = frozenset(item for item in raw if isinstance(item, str) and _PUBLIC_ID_RE.fullmatch(item))
    if len(found) != len(set(map(str, raw))):
        raise _invalid()
    return found


def _invalid() -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, "invalid input")


__all__ = [
    "BUNDLE_LICENSE_FILE",
    "MANIFEST_FILE",
    "MAX_BUNDLE_FILES",
    "MAX_PUBLIC_IDS",
    "MAX_PUBLISHED_SKILLS",
    "OWN_LICENSE",
    "STATEMENT",
    "PublicSkill",
    "build_manifest",
    "bundle_license",
    "checked_public_ids",
    "internal_reference",
    "is_public_address",
    "public_name",
    "published_ids",
    "readings",
    "text_parts",
]
