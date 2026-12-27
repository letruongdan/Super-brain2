"""Pure SP3 skill risk classification, P1-P5 project-content detection, similarity & naming (SP3-3)."""

from __future__ import annotations

import hashlib
import posixpath
import re
from collections.abc import Sequence
from dataclasses import dataclass

from superbrain.core.canonical import canonical_json
from superbrain.core.ids import new_id
from superbrain.ports.skills import MAX_SIMILAR_SKILL_REFS, SkillRef, SkillResourceInput

SIMILARITY_THRESHOLD = 0.35

_PLAIN_TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv"}
)
_BINARY_MAGICS: tuple[bytes, ...] = (
    b"\x7fELF",
    b"MZ",
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
    b"PK\x03\x04",
    b"\x00asm",
)

_HIGH_RISK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("indirect_command_shell_pipe", re.compile(r"\|\s*(?:sh|bash|zsh|pwsh|powershell)\b", re.IGNORECASE)),
    ("indirect_command_network_fetch", re.compile(r"\b(?:curl|wget)\s+(?:-|\S*https?://)", re.IGNORECASE)),
    ("indirect_command_destructive_rm", re.compile(r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\b", re.IGNORECASE)),
    ("indirect_command_pkg_install", re.compile(r"\b(?:pip3?|uv\s+pip|npm|pnpm|yarn)\s+install\b", re.IGNORECASE)),
    ("indirect_command_shell_exec", re.compile(r"\b(?:bash|sh|zsh|powershell|pwsh|cmd)\s+(?:-c|/c)\b", re.IGNORECASE)),
    ("indirect_command_privilege", re.compile(r"\b(?:chmod\s+\+x|sudo|Invoke-Expression|iex)\b", re.IGNORECASE)),
    ("indirect_command_eval", re.compile(r"\b(?:eval|exec)\s*\(", re.IGNORECASE)),
    ("indirect_command_hook_modify", re.compile(r"\.(?:claude|git|gemini|codex)/hooks\b", re.IGNORECASE)),
)
_RUNNER_PREFIX_RE = (
    r"(?:\b(?:python3?|uv\s+run|bash|sh|zsh|fish|pwsh|powershell|cmd(?:\.exe)?|node|deno|bun|ruby|perl|php|"
    r"exec|source|subprocess\.[a-z_]+|os\.system)\b[^\n]{0,40}|\./|(?<!\S)\.\s+|\"(?:command|script|exec)\"\s*:\s*[^\n]*)"
)

_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:[/\\][^\s\"'`]+|/(?:Users|home|var|etc|opt|tmp|srv|Volumes)/[^\s\"'`]+|"
    r"file://[^\s\"'`]+|\\\\[A-Za-z0-9._-]+\\[^\s\"'`]+)"
)
_WEB_ADDRESS_RE = re.compile(r"\bhttps?://[^\s\"'`<>()\[\]{},;\\]+", re.IGNORECASE)
_HOST_OR_IDENTITY_RE = re.compile(
    r"(?:[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"@[A-Za-z0-9._-]+\b|"
    r"https?://(?:localhost|127\.0\.0\.1|[^\s/]+\.(?:local|internal))(?::\d+)?|"
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|"
    r"172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})\b|"
    r"%USERPROFILE%)",
    re.IGNORECASE,
)
_INTERNAL_REF_RE = re.compile(
    r"(?:\bPR\s*#\d+|\b(?:INC|JIRA|ISSUE)-\d+\b|https?://[^\s/]+/[^\s]+/(?:issues|pull|pulls|merge_requests)/\d+)",
    re.IGNORECASE,
)
_HARNESS_PRIVATE_RE = re.compile(
    r"(?:~/\.(?:claude|codex)|/\.(?:claude|codex)\b|\.(?:claude|codex)/(?:settings|config\.toml)|"
    r"\.\./|\./scripts/|\$[A-Z_]*ROOT\b)",
    re.IGNORECASE,
)
_GIT_REMOTE_RE = re.compile(r"\bgit@[A-Za-z0-9._-]+:[^\s]+", re.IGNORECASE)
_WORD_RE = re.compile(r"[a-z0-9]{2,}")


@dataclass(frozen=True)
class SkillRiskAssessment:
    high_risk: bool
    indirect_command: bool
    reasons: tuple[str, ...]


def _has_shebang_or_binary(raw: bytes) -> str | None:
    if b"\x00" in raw:
        return "binary_nul_byte"
    for magic in _BINARY_MAGICS:
        if raw.startswith(magic):
            return "binary_magic_header"
    stripped = raw.removeprefix(b"\xef\xbb\xbf").lstrip()
    if stripped.startswith(b"#!"):
        return "shebang_script"
    try:
        stripped.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return "non_utf8_binary"
    return None


def classify_skill_risk(
    *,
    skill_md_text: str,
    resources: Sequence[SkillResourceInput],
    client_risk_hint: str | None = None,
) -> SkillRiskAssessment:
    """Server-authoritative high-risk and indirect-command classifier (ignores ``client_risk_hint``)."""
    _ = client_risk_hint
    reasons: list[str] = []
    high_risk = False
    indirect_command = False
    text_chunks: list[str] = [skill_md_text]

    if "\x00" in skill_md_text or skill_md_text.lstrip().startswith("#!"):
        high_risk = True
        indirect_command = True
        reasons.append("skill_md_script_or_binary")

    res_names: list[str] = []
    for res in resources:
        res_names.append(res.name)
        if res.executable:
            high_risk = True
            indirect_command = True
            reasons.append(f"executable_resource:{res.name}")
        if res.encoding == "base64":
            high_risk = True
            reasons.append(f"base64_resource:{res.name}")
        ext = posixpath.splitext(res.name.casefold())[1]
        if ext not in _PLAIN_TEXT_EXTENSIONS:
            high_risk = True
            indirect_command = True
            reasons.append(f"non_plaintext_extension:{res.name}")
        raw = res.decoded_bytes()
        bin_reason = _has_shebang_or_binary(raw)
        if bin_reason is not None:
            high_risk = True
            indirect_command = True
            reasons.append(f"{bin_reason}:{res.name}")
        else:
            text_chunks.append(raw.decode("utf-8", errors="ignore"))

    full_text = "\n".join(text_chunks)
    for label, pattern in _HIGH_RISK_PATTERNS:
        if pattern.search(full_text):
            high_risk = True
            indirect_command = True
            reasons.append(label)

    for name in res_names:
        variants = tuple({name, posixpath.basename(name)})
        for variant in variants:
            if not variant:
                continue
            ref_re = re.compile(rf"{_RUNNER_PREFIX_RE}{re.escape(variant)}(?=$|[\s\"'`,;)])", re.IGNORECASE)
            if ref_re.search(full_text):
                high_risk = True
                indirect_command = True
                reasons.append(f"indirect_resource_exec:{name}")
                break

    return SkillRiskAssessment(
        high_risk=high_risk,
        indirect_command=indirect_command,
        reasons=tuple(dict.fromkeys(reasons)),
    )


def detect_project_content_p1_p5(
    *,
    title: str,
    when_to_use: str,
    procedure: str,
    pitfalls: str,
    verification: str,
    harness_notes: str | None,
    resources: Sequence[SkillResourceInput],
    workspace_identifiers: Sequence[str] = (),
    checkout_paths: Sequence[str] = (),
    internal_identifiers: Sequence[str] = (),
) -> tuple[str, ...]:
    """Detect P1-P5 project-specific markers that forbid cross-project sharing without sanitization."""
    chunks: list[str] = [title, when_to_use, procedure, pitfalls, verification]
    if harness_notes:
        chunks.append(harness_notes)
    for res in resources:
        chunks.append(res.name)
        chunks.append(res.decoded_bytes().decode("utf-8", errors="ignore"))
    combined = "\n".join(chunks)
    combined_folded = combined.casefold()

    warnings: list[str] = []
    if _ABS_PATH_RE.search(_WEB_ADDRESS_RE.sub(" ", combined)):  # the path of a web address is no path of a machine
        warnings.append("P1_ABSOLUTE_PATH")
    if _HOST_OR_IDENTITY_RE.search(combined):
        warnings.append("P2_HOST_OR_USER_IDENTITY")
    for cp in checkout_paths:
        norm = cp.replace("\\", "/")
        base = posixpath.basename(norm.rstrip("/"))
        if cp and (cp.casefold() in combined_folded or norm.casefold() in combined_folded):
            warnings.append("P3_REPO_OR_CHECKOUT_ID")
            break
        if len(base) >= 4 and base.casefold() in combined_folded:
            warnings.append("P3_REPO_OR_CHECKOUT_ID")
            break
    if "P3_REPO_OR_CHECKOUT_ID" not in warnings:
        if _GIT_REMOTE_RE.search(combined) or any(
            len(ident) >= 3 and ident.casefold() in combined_folded for ident in workspace_identifiers
        ):
            warnings.append("P3_REPO_OR_CHECKOUT_ID")
    if _INTERNAL_REF_RE.search(combined) or any(
        len(ref_id) >= 6 and ref_id.casefold() in combined_folded for ref_id in internal_identifiers
    ):
        warnings.append("P4_INTERNAL_REF_OR_INCIDENT")
    if _HARNESS_PRIVATE_RE.search(combined):
        warnings.append("P5_HARNESS_PRIVATE_PATH")
    return tuple(dict.fromkeys(warnings))


def derive_family_id(title: str) -> str:
    """Unique deterministic-prefix family id generated per new ``skill_draft``."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:32] or "skill"
    uid = new_id().replace("-", "")[:12]
    return f"fam-{slug}-{uid}"


def derive_variant_id(base_ref: SkillRef) -> str:
    """Deterministic variant id distinct from ``default`` for ``variant_of`` drafts."""
    digest = hashlib.sha256(canonical_json(base_ref.to_dict())).hexdigest()[:10]
    return f"var-{digest}"


def compute_token_jaccard(text_a: str, text_b: str) -> float:
    toks_a = set(_WORD_RE.findall(text_a.casefold()))
    toks_b = set(_WORD_RE.findall(text_b.casefold()))
    if not toks_a or not toks_b:
        return 0.0
    return len(toks_a & toks_b) / len(toks_a | toks_b)


def find_similar_heads(
    *,
    candidate_text: str,
    candidates: Sequence[tuple[SkillRef, str, str]],
    exclude_family_id: str | None = None,
    threshold: float = SIMILARITY_THRESHOLD,
    limit: int = MAX_SIMILAR_SKILL_REFS,
) -> tuple[SkillRef, ...]:
    """Return up to ``limit`` similar existing skill refs sorted by descending Jaccard similarity."""
    scored: list[tuple[float, SkillRef]] = []
    for ref, cand_family_id, summary_text in candidates:
        if exclude_family_id is not None and cand_family_id == exclude_family_id:
            continue
        score = compute_token_jaccard(candidate_text, summary_text)
        if score >= threshold:
            scored.append((score, ref))
    scored.sort(key=lambda item: (-item[0], item[1].skill_id, item[1].revision_epoch, -item[1].revision))
    return tuple(ref for _, ref in scored[:limit])


__all__ = [
    "SIMILARITY_THRESHOLD",
    "SkillRiskAssessment",
    "classify_skill_risk",
    "compute_token_jaccard",
    "derive_family_id",
    "derive_variant_id",
    "detect_project_content_p1_p5",
    "find_similar_heads",
]
