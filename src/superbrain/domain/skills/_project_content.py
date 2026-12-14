"""Pure section 8.7 project-content & filename sanitization rules for SP4-4 promotion gates."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Protocol

from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.skills._md_path_scan import scan_text_for_paths_and_idents

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_SECRET_TOKEN_RE = re.compile(
    r"(?:\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{35}\b|\bsk-[A-Za-z0-9_-]{16,}\b|"
    r"\bgh[pousr]_[A-Za-z0-9_]{16,}\b|-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----)"
)


class ResourceContentLike(Protocol):
    """Minimal resource interface required for project-content scanning."""

    @property
    def name(self) -> str: ...

    @property
    def content(self) -> bytes: ...


PrivacyPayloadCheck = Callable[[dict[str, JsonValue], dict[str, JsonValue]], tuple[int, int]]


def _builtin_sensitive_hits(name: str, text: str) -> list[str]:
    hits: list[str] = []
    if _EMAIL_RE.search(text) or _IPV4_RE.search(text) or _SECRET_TOKEN_RE.search(text):
        hits.append("privacy_filter_redacted")
    if _SECRET_TOKEN_RE.search(name):
        hits.append("privacy_filter_redacted")
    return hits


def check_project_content(
    resources: Sequence[ResourceContentLike],
    *,
    forbidden_identifiers: frozenset[str] = frozenset(),
    privacy_check: PrivacyPayloadCheck | None = None,
) -> tuple[str, ...]:
    """Scan resource names and UTF-8 bodies for project paths, identifiers, and P1-P5 secrets."""
    hits: list[str] = []
    payload_map: dict[str, JsonValue] = {}
    name_map: dict[str, JsonValue] = {}
    for res in resources:
        hits.extend(scan_text_for_paths_and_idents(res.name, res.name, forbidden_identifiers))
        name_map[res.name] = res.name
        try:
            text = res.content.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            hits.append(f"{res.name}:invalid_utf8")
            continue
        payload_map[res.name] = text
        hits.extend(scan_text_for_paths_and_idents(res.name, text, forbidden_identifiers))
        if privacy_check is None:
            hits.extend(_builtin_sensitive_hits(res.name, text))
    if privacy_check is not None:
        try:
            redacted, stripped = privacy_check({"resources": payload_map, "resource_names": name_map}, {})
        except BrainError:
            hits.append("privacy_filter_rejected")
        else:
            if redacted > 0 or stripped > 0:
                hits.append("privacy_filter_redacted")
    return tuple(dict.fromkeys(hits))
