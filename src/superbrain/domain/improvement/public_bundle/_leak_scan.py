"""Static outbound leak, secret-pattern, path, and forbidden-key scanner for public bundles."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from superbrain.domain.improvement.public_bundle._guards import require_str_tokens

_FORBIDDEN_JSON_KEYS: frozenset[str] = frozenset({
    "skill_id", "skillid", "revision_epoch", "revisionepoch", "internal_revision", "owner_id", "ownerid", "repo_id",
    "repoid", "checkout_id", "checkoutid", "task_id", "taskid", "episode_id", "episodeid", "evidence", "evidence_id",
    "evidence_ids", "evidence_refs", "handoff_id", "handoff_revision", "session_id", "session_ref", "machine_id",
    "principal_id", "store_id", "lineage", "lineage_refs", "source_snapshot_id", "delivery_id", "served_receipt_id",
    "sp5_inventory_ref", "password", "passwd", "secret", "api_key", "access_token", "private_key",
})
_PRIVATE_TAG_RE = re.compile(r"</?private>", re.IGNORECASE)
_SECRET_FIXED_RE = re.compile(
    r"(?:-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bgh[pousr]_[A-Za-z0-9_]{16,}|\bsk-[A-Za-z0-9_-]{16,}|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}|\bAIza[0-9A-Za-z_-]{35})"
)
_SECRET_AUTH_RE = re.compile(r"\b(?:authorization|proxy-authorization)\s*[:=]\s*[^\r\n,;]+", re.IGNORECASE)
_SECRET_KV_RE = re.compile(
    r"\b(?:password|passwd|pwd|passphrase|secret|api[_-]?key|access[_-]?token|private[_-]?key)\s*[=:]\s*\S+",
    re.IGNORECASE,
)
_FIXED_SECRET_NEEDLES = (
    "-----BEGIN ", "github_pat_", "sk-", "AKIA", "ASIA", "xox", "AIza",
    "ghp_", "gho_", "ghu_", "ghs_", "ghr_",
)
_KV_SECRET_NEEDLES = ("pass", "pwd", "secret", "key", "token")
_FILENAME_NEEDLES = (".env", ".npmrc", ".pypirc", ".netrc", ".pgpass", ".htpasswd", ".json", "secrets.y")
_ABS_UNIX_NEEDLES = ("/Users/", "/home/", "/var/", "/tmp/", "/etc/", "/opt/")
_STORE_NEEDLES = ("writer.lock", "policy.db", "brain.db", ".claude", ".codex", ".agents", ".gemini")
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


def _has_secret_value(text: str, re_lower: str) -> bool:
    if any(n in text for n in _FIXED_SECRET_NEEDLES) and _SECRET_FIXED_RE.search(text) is not None:
        return True
    if ":" in text or "=" in text:
        if "authorization" in re_lower and _SECRET_AUTH_RE.search(text) is not None:
            return True
        if any(n in re_lower for n in _KV_SECRET_NEEDLES) and _SECRET_KV_RE.search(text) is not None:
            return True
    return _has_jwt_token(text) or _has_url_userinfo(text)


def _scan_text_findings(text: str, *, context: str, forbidden_tokens: tuple[str, ...]) -> list[str]:
    findings: list[str] = []
    if text.isascii():
        lowered = re_lower = text.lower()
    else:
        lowered = text.casefold()
        re_lower = (
            lowered.replace("i\u0307", "i").replace("\u0131", "i")
            if ("\u0130" in text or "\u0131" in text)
            else lowered
        )
    if ("<" in text and "private>" in re_lower and _PRIVATE_TAG_RE.search(text) is not None) or "[redacted]" in lowered:
        findings.append(f"{context}:private_marker")
    if _has_secret_value(text, re_lower):
        findings.append(f"{context}:secret_pattern")
    if (("." in text and any(n in re_lower for n in _FILENAME_NEEDLES)) or "id_" in re_lower) and (
        _BLOCKED_SECRET_FILENAME_RE.search(text) is not None
    ):
        findings.append(f"{context}:blocked_secret_filename")
    if (":/" in text or ":\\" in text or "\\\\" in text or any(p in text for p in _ABS_UNIX_NEEDLES)) and (
        _ABS_PATH_RE.search(text) is not None
    ):
        findings.append(f"{context}:absolute_path")
    if (
        (":" in text or "=" in text)
        and "_" in text
        and ("_id" in re_lower or "_ref" in re_lower or "revision_epoch" in re_lower)
        and _INTERNAL_REF_MARKER_RE.search(text) is not None
    ):
        findings.append(f"{context}:internal_ref_marker")
    if "." in text and any(n in re_lower for n in _STORE_NEEDLES) and (
        _INTERNAL_STORE_MARKER_RE.search(text) is not None
    ):
        findings.append(f"{context}:internal_store_path")
    for token in forbidden_tokens:
        if token and _token_present(token, text, lowered):
            findings.append(f"{context}:forbidden_internal_token")
    return findings


def scan_for_internal_leaks(payload: object, *, forbidden_tokens: Iterable[str] = ()) -> tuple[str, ...]:
    """Scan structured JSON, text, or bytes for internal refs, secrets, private blocks, or local paths."""
    tokens = tuple(tok for tok in require_str_tokens(forbidden_tokens) if tok.strip())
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
