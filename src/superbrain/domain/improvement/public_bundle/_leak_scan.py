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
    r"|(?i:\b(?:authorization|proxy-authorization)\s*[:=]\s*[^\r\n,;]+)"
    r"|(?i:\b(?:password|passwd|pwd|passphrase|secret|api[_-]?key|access[_-]?token|private[_-]?key)\s*[=:]\s*\S+))"
)
_JWT_RUN_RE = re.compile(r"[A-Za-z0-9_.-]+")
_WORD_CHAR_RE = re.compile(r"\w")


def _has_jwt_token(text: str) -> bool:
    """Linear-time exact match for ``\\beyJ[A-Za-z0-9_-]{4,}\\.[A-Za-z0-9_-]{4,}\\.[A-Za-z0-9_-]{4,}``."""
    if "eyJ" not in text or text.count(".") < 2:
        return False
    for run in _JWT_RUN_RE.finditer(text):
        s, e = run.start(), run.end()
        if text.count(".", s, e) < 2 or "eyJ" not in text[s:e]:
            continue
        parts = text[s:e].split(".")
        base = s
        for j in range(len(parts) - 2):
            p0, p1, p2 = parts[j], parts[j + 1], parts[j + 2]
            if len(p1) >= 4 and len(p2) >= 4 and "eyJ" in p0:
                p0_len = len(p0)
                idx = 0
                while (hit := p0.find("eyJ", idx)) != -1:
                    pos = base + hit
                    if p0_len - hit >= 7 and (pos == 0 or _WORD_CHAR_RE.match(text[pos - 1]) is None):
                        return True
                    idx = hit + 1
            base += len(p0) + 1
    return False
_BLOCKED_SECRET_FILENAME_RE = re.compile(
    r"(?:(?<![A-Za-z0-9._-])(?:\.env(?:\.[A-Za-z0-9._-]+)?|\.npmrc|\.pypirc|\.netrc|\.pgpass|\.htpasswd)"
    r"(?![A-Za-z0-9._-])"
    r"|\b(?:id_rsa|id_dsa|id_ecdsa|id_ed25519|credentials\.json|secrets\.(?:json|ya?ml)"
    r"|service[-_]?account\.json)\b)",
    re.IGNORECASE,
)


_URL_SEGMENT_RE = re.compile(r"\S*")


def _has_url_userinfo(text: str) -> bool:
    """Linear-time scan matching SP1 userinfo rules (``user:pass@host`` or ``token@host``)."""
    if "://" not in text or "@" not in text:
        return False
    seg_end = seg_last_at = -1
    find = text.find
    rfind = text.rfind
    index = find("://")
    while index != -1:
        start = index + 3
        if start > seg_end:
            seg = _URL_SEGMENT_RE.match(text, start)
            seg_end = seg.end() if seg is not None else start
            seg_last_at = rfind("@", start, seg_end)
        if seg_last_at <= start:
            index = find("://", seg_end if seg_end > start else start)
            continue
        colon = find(":", start, seg_end)
        cred = (
            colon != -1
            and find("/", start, colon) == -1
            and find("?", start, colon) == -1
            and find("#", start, colon) == -1
        )
        if cred:
            at = seg_last_at
        else:
            stop = seg_end
            for sep in ("/", "?", "#"):
                pos = find(sep, start, stop)
                if pos != -1:
                    stop = pos
            at = rfind("@", start, stop)
        if at > start:
            return True
        index = find("://", start)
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
    if _has_jwt_token(text) and f"{context}:secret_pattern" not in findings:
        findings.append(f"{context}:secret_pattern")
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
