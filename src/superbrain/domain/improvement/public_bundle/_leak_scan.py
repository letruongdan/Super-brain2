"""Static outbound leak, secret-pattern, path, and forbidden-key scanner for public bundles."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

_FORBIDDEN_JSON_KEYS: frozenset[str] = frozenset({
    "skill_id", "skillid", "revision_epoch", "revisionepoch", "internal_revision", "owner_id", "ownerid", "repo_id",
    "repoid", "checkout_id", "checkoutid", "task_id", "taskid", "episode_id", "episodeid", "evidence", "evidence_id",
    "evidence_ids", "evidence_refs", "handoff_id", "handoff_revision", "session_id", "session_ref", "machine_id",
    "principal_id", "store_id", "lineage", "lineage_refs", "source_snapshot_id", "delivery_id", "served_receipt_id",
    "sp5_inventory_ref", "password", "passwd", "secret", "api_key", "access_token", "private_key",
})
_PRIVATE_TAG_RE = re.compile(r"</?private>", re.IGNORECASE)
_SECRET_VALUE_RE = re.compile(
    r"(?:-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bgh[pousr]_[A-Za-z0-9_]{16,}|\bsk-[A-Za-z0-9_-]{16,}|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}|\bAIza[0-9A-Za-z_-]{35}"
    r"|\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"
    r"|(?i:\b(?:authorization|proxy-authorization)\s*[:=]\s*[^\r\n,;]+)"
    r"|(?i:\b(?:password|passwd|pwd|passphrase|secret|api[_-]?key|access[_-]?token|private[_-]?key)\s*[=:]\s*\S+))"
)
_BLOCKED_SECRET_FILENAME_RE = re.compile(
    r"(?:(?<![A-Za-z0-9._-])(?:\.env(?:\.[A-Za-z0-9._-]+)?|\.npmrc|\.pypirc|\.netrc|\.pgpass|\.htpasswd)"
    r"(?![A-Za-z0-9._-])"
    r"|\b(?:id_rsa|id_dsa|id_ecdsa|id_ed25519|credentials\.json|secrets\.(?:json|ya?ml)"
    r"|service[-_]?account\.json)\b)",
    re.IGNORECASE,
)


def _is_scheme_char(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch in "+.-")


def _has_url_userinfo(text: str) -> bool:
    """Linear-time scan matching SP1 userinfo rules (``user:pass@host`` or ``token@host``)."""
    n = len(text)
    pos = 0
    while pos < n:
        sep = text.find("://", pos)
        if sep < 0:
            return False
        scheme_start = sep
        while scheme_start > 0 and _is_scheme_char(text[scheme_start - 1]):
            scheme_start -= 1
        has_valid_scheme = scheme_start < sep and text[scheme_start].isascii() and text[scheme_start].isalpha()
        start = sep + 3
        seg_end = start
        while seg_end < n and not text[seg_end].isspace():
            seg_end += 1
        if has_valid_scheme and seg_end > start:
            seg_last_at = text.rfind("@", start, seg_end)
            if seg_last_at > start:
                colon = text.find(":", start, seg_end)
                has_cred_colon = colon > start and not any(ch in "/?#" for ch in text[start:colon])
                if has_cred_colon:
                    if seg_last_at > colon + 1 and seg_last_at + 1 < seg_end and text[seg_last_at + 1] not in "/?#":
                        return True
                else:
                    stop = seg_end
                    for ch in ("/", "?", "#"):
                        idx = text.find(ch, start, stop)
                        if idx != -1:
                            stop = idx
                    at = text.rfind("@", start, stop)
                    if at > start and at + 1 < stop:
                        return True
        pos = max(seg_end, start)
    return False
_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'<>]+|\\\\[A-Za-z0-9._-]+\\[^\s\"'<>]+"
    r"|(?<![A-Za-z0-9._-])/(?:Users|home|var|tmp|etc|opt)/[^\s\"'<>]+|file:///)"
)
_INTERNAL_REF_MARKER_RE = re.compile(
    r"\b(?:skill_id|revision_epoch|task_id|checkout_id|evidence_id|evidence_refs?|handoff_id"
    r"|session_id|session_ref|owner_id|repo_id|source_snapshot_id|delivery_id|lineage_refs?)\b\s*[:=]",
    re.IGNORECASE,
)
_INTERNAL_STORE_MARKER_RE = re.compile(
    r"(?:\bwriter\.lock\b|\bpolicy\.db\b|\bbrain\.db\b|(?:\.claude|\.codex|\.agents|\.gemini)[\\/]skills\b)",
    re.IGNORECASE,
)


def _token_present(token: str, text: str, lowered: str) -> bool:
    if len(token) >= 8 or any(ch in "-_:/\\" or ch.isdigit() for ch in token):
        return token.casefold() in lowered
    return re.search(rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?![A-Za-z0-9_-])", text, re.IGNORECASE) is not None


def _scan_text_findings(text: str, *, context: str, forbidden_tokens: tuple[str, ...]) -> list[str]:
    findings: list[str] = []
    for regex, tag in (
        (_PRIVATE_TAG_RE, "private_marker"), (_SECRET_VALUE_RE, "secret_pattern"),
        (_BLOCKED_SECRET_FILENAME_RE, "blocked_secret_filename"),
        (_ABS_PATH_RE, "absolute_path"), (_INTERNAL_REF_MARKER_RE, "internal_ref_marker"),
        (_INTERNAL_STORE_MARKER_RE, "internal_store_path"),
    ):
        if regex.search(text):
            findings.append(f"{context}:{tag}")
    if _has_url_userinfo(text):
        findings.append(f"{context}:secret_pattern")
    if "[redacted]" in text.casefold():
        findings.append(f"{context}:private_marker")
    lowered = text.casefold()
    for token in forbidden_tokens:
        if token and _token_present(token, text, lowered):
            findings.append(f"{context}:forbidden_internal_token")
    return findings


def scan_for_internal_leaks(payload: object, *, forbidden_tokens: Iterable[str] = ()) -> tuple[str, ...]:
    """Scan structured JSON, text, or bytes for internal refs, secrets, private blocks, or local paths."""
    tokens = tuple(tok for tok in forbidden_tokens if isinstance(tok, str) and tok.strip())
    findings: list[str] = []

    def visit(node: object, path: str) -> None:
        if isinstance(node, (bytes, str)):
            txt = node.decode("utf-8", errors="replace") if isinstance(node, bytes) else node
            findings.extend(_scan_text_findings(txt, context=path, forbidden_tokens=tokens))
        elif isinstance(node, (list, tuple)):
            for idx, item in enumerate(node):
                visit(item, f"{path}[{idx}]")
        elif isinstance(node, Mapping):
            for idx, (raw_key, child) in enumerate(node.items()):
                key = str(raw_key)
                key_ctx = f"{path}[key#{idx}]"
                if key.strip().casefold() in _FORBIDDEN_JSON_KEYS:
                    findings.append(f"{key_ctx}:forbidden_key")
                findings.extend(_scan_text_findings(key, context=key_ctx, forbidden_tokens=tokens))
                visit(child, key_ctx)

    visit(payload, "root")
    return tuple(sorted(set(findings)))
