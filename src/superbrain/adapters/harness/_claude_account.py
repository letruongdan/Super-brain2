"""Which account a pinned Claude Code review runs on: the owner's own (default) or an OpenRouter key."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from superbrain.core.canonical import digest_bytes

FIRST_PARTY_BASE_URL = "https://api.anthropic.com"
FIRST_PARTY_PROVIDER_DIGEST = digest_bytes(FIRST_PARTY_BASE_URL.encode())
OAUTH_TOKEN_KEY = "CLAUDE_CODE_OAUTH_TOKEN"
CLAUDE_TOKEN_KEYS = (OAUTH_TOKEN_KEY, "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")


def claude_account_digest(token_key: str, token: str) -> str:
    kind = "claude-account" if token_key == OAUTH_TOKEN_KEY else "openrouter-account"
    return digest_bytes(f"{kind}:{token.strip()}".encode())


def claude_settings_path(provider_endpoint_digest: str) -> Path:
    """The owner's own account has a separate file, so the interactive Claude Code settings stay untouched."""
    first_party = provider_endpoint_digest == FIRST_PARTY_PROVIDER_DIGEST
    return Path.home() / ".claude" / ("superbrain-review.json" if first_party else "settings.json")


def claude_tokens_match(env: Mapping[str, str], *, account_digest: str) -> bool | None:
    """None without a token; otherwise whether every token is the recipient's and goes only where it may."""
    upper = {k.upper(): v for k, v in env.items()}
    tokens = {k: upper[k] for k in CLAUDE_TOKEN_KEYS if k in upper}
    if not tokens:
        return None
    if OAUTH_TOKEN_KEY in tokens and upper.get("ANTHROPIC_BASE_URL") != FIRST_PARTY_BASE_URL:
        return False
    return all(v.strip() and claude_account_digest(k, v) == account_digest for k, v in tokens.items())
