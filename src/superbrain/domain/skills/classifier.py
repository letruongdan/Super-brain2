"""Pure SP3 skill risk classification, P1-P5 project-content detection, similarity & naming (SP3-3)."""

from __future__ import annotations

import hashlib
import posixpath
import re
from collections.abc import Sequence
from dataclasses import dataclass

from superbrain.core.canonical import canonical_json
from superbrain.ports.skills import MAX_SIMILAR_SKILL_REFS, SkillRef, SkillResourceInput

SIMILARITY_THRESHOLD = 0.35

_EXECUTABLE_EXTENSIONS: frozenset[str] = frozenset(
    {".sh", ".bash", ".zsh", ".ps1", ".psm1", ".bat", ".cmd", ".py", ".js", ".mjs", ".ts", ".rb", ".pl", ".exe"}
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

_ABS_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[/\\][^\s\"'`]+|/(?:Users|home|var|etc|opt|tmp|srv|Volumes)/[^\s\"'`]+|file:///[^\s\"'`]+)"
)
_INTERNAL_URL_RE = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|[^\s/]+\.(?:local|internal))(?::\d+)?",
    re.IGNORECASE,
)
_REPO_LOCAL_RE = re.compile(r"(?:\.\./|\./scripts/|\$[A-Z_]*ROOT\b|%USERPROFILE%)", re.IGNORECASE)
_WORD_RE = re.compile(r"[a-z0-9]{2,}")


@dataclass(frozen=True)
class SkillRiskAssessment:
    high_risk: bool
    indirect_command: bool
    reasons: tuple[str, ...]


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

    for res in resources:
        if res.executable:
            high_risk = True
            reasons.append(f"executable_resource:{res.name}")
        ext = posixpath.splitext(res.name.casefold())[1]
        if ext in _EXECUTABLE_EXTENSIONS:
            high_risk = True
            reasons.append(f"script_resource_extension:{res.name}")
        raw = res.decoded_bytes()
        if raw.lstrip().startswith(b"#!"):
            high_risk = True
            indirect_command = True
            reasons.append(f"shebang_script:{res.name}")

    for label, pattern in _HIGH_RISK_PATTERNS:
        if pattern.search(skill_md_text):
            high_risk = True
            indirect_command = True
            reasons.append(label)

    if any(r.endswith("script_resource_extension:" + r.split(":", 1)[1]) for r in reasons if ":" in r):
        indirect_command = True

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
    if _ABS_PATH_RE.search(combined):
        warnings.append("P1:absolute_host_path")
    for cp in checkout_paths:
        norm = cp.replace("\\", "/")
        if cp and (cp.casefold() in combined_folded or norm.casefold() in combined_folded):
            warnings.append("P2:checkout_path_reference")
            break
    for ident in workspace_identifiers:
        if len(ident) >= 3 and ident.casefold() in combined_folded:
            warnings.append("P2:workspace_identifier_reference")
            break
    if _INTERNAL_URL_RE.search(combined):
        warnings.append("P3:internal_host_or_loopback_url")
    if _REPO_LOCAL_RE.search(combined):
        warnings.append("P5:repo_relative_or_env_path")
    return tuple(dict.fromkeys(warnings))


def derive_family_id(title: str) -> str:
    """Deterministic slug family id derived from skill title + digest suffix."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:40] or "skill"
    h = hashlib.sha256(title.strip().casefold().encode("utf-8")).hexdigest()[:8]
    return f"fam-{slug}-{h}"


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
    candidates: Sequence[tuple[SkillRef, str]],
    exclude_family_id: str | None = None,
    threshold: float = SIMILARITY_THRESHOLD,
    limit: int = MAX_SIMILAR_SKILL_REFS,
) -> tuple[SkillRef, ...]:
    """Return up to ``limit`` similar existing skill refs sorted by descending Jaccard similarity."""
    scored: list[tuple[float, SkillRef]] = []
    for ref, summary_text in candidates:
        score = compute_token_jaccard(candidate_text, summary_text)
        if score >= threshold:
            scored.append((score, ref))
    scored.sort(key=lambda item: (-item[0], item[1].skill_id, item[1].revision_epoch, -item[1].revision))
    _ = exclude_family_id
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
