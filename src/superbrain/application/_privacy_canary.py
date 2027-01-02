"""In-memory privacy canary self-check & bounded byte/text rescanning (spec 14.2, D6, I4-1)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from typing import cast

from superbrain.application._privacy_commands import redact_named_secrets
from superbrain.application._privacy_rules import (
    _AUTH_HEADER,
    _AUTH_SCHEME,
    _FIXED_TOKENS,
    _KEY_VALUE_SECRET,
    _PEM_BEGIN,
    MAX_TEXT_BYTES,
)
from superbrain.application._privacy_scan import _PRIVATE_MARK
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError
from superbrain.core.hook_session import is_name_made_by_brain
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy
from superbrain.ports.doctor import PrivacyCanaryProbeResult, PrivacyScannerPort

_CONTROL_CLEANUP_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_NO_ENTROPY_POLICY = FilterPolicy(entropy_min_length=4096)
_STORED_POLICY = FilterPolicy(allow_code_tokens=True)
# What the filter takes at once is read at once, as it was on its way in. Longer text, which no filtered text is, is
# read in pieces. They overlap, and begin and end between two words where they can, so that a name and its value, or
# the parts of a token, are together in one of them unless they are longer than the overlap or stand further apart.
_OVERLAP = 4096
_MCP_SERVER_ID_RE = re.compile(r"(?<![\w-])mcp__[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}__")
# The time a capture hook writes in its log, and nothing joined to it: one in four looks random.
_HOOK_LOG_TIME_RE = re.compile(r"(?<!\S)time=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{3})?Z(?!\S)", re.ASCII)
_FS_PATH_TOKEN_RE = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s\"'<>@:|?*]+[\\/][^\s\"'<>@:|?*]+"
    r"|(?<![A-Za-z0-9+.-]:)/(?!/)[^\s\"'<>@]+/[^\s\"'<>@]+)"
)

_CANARY_CHANNELS: tuple[tuple[str, str, JsonValue], ...] = (
    (
        "hook",
        "ghp_CanaryHookToken9876543210abcdef",
        {"event": "hook", "stdout": "Authorization: token ghp_CanaryHookToken9876543210abcdef"},
    ),
    (
        "direct_tool",
        "sk-CanaryDirectToolSecretKey12345678",
        {"tool": "prepare_task", "text": "use api_key=sk-CanaryDirectToolSecretKey12345678 cleanly"},
    ),
    (
        "nested_object",
        "AKIAIOSFODNN7CANARY9",
        {"outer": {"inner": [{"aws_access_key_id": "AKIAIOSFODNN7CANARY9"}]}},
    ),
    (
        "error_log",
        "CanaryErrorLogBearer99887766",
        {"level": "ERROR", "message": "HTTP call failed header Authorization: Bearer CanaryErrorLogBearer99887766"},
    ),
    (
        "trace",
        "canary_trace_password_554433",
        {"span": "db.connect", "dsn": "postgres://svc:canary_trace_password_554433@localhost/app"},
    ),
    (
        "outbox",
        "xoxb-CanaryOutboxSlackToken-11223344",
        {"outbox_batch": [{"payload": "notify token xoxb-CanaryOutboxSlackToken-11223344"}]},
    ),
    (
        "derived_content",
        "canary_private_derived_body_77",
        {"summary": "Notes <private>canary_private_derived_body_77</private> preserved context"},
    ),
)


def _reject_nonfinite(tok: str) -> object:
    raise ValueError(f"non-finite JSON constant: {tok}")


def _no_name_twice(pairs: list[tuple[str, object]]) -> dict[str, object]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a name is there twice: the parser would drop a value without a word")
    return found


def _stored_json(decoded: str) -> JsonValue | None:
    """The object or list in ``decoded``; None when it has to be read as plain text."""
    try:
        loaded = json.loads(decoded, parse_constant=_reject_nonfinite, object_pairs_hook=_no_name_twice)
    except (ValueError, RecursionError):
        return None
    return cast(JsonValue, loaded) if isinstance(loaded, (dict, list)) else None


def _fitting(text: str) -> int:
    """How many characters of ``text`` the filter takes at once; its limit counts bytes."""
    return len(text.encode()[:MAX_TEXT_BYTES].decode(errors="ignore"))


def _pieces(text: str) -> Iterator[str]:
    at = 0
    while (fits := at + _fitting(text[at : at + MAX_TEXT_BYTES])) < len(text):
        end = _between_words(text, fits - _OVERLAP // 2, fits)
        yield text[at:end]
        at = _between_words(text, end - _OVERLAP * 3 // 2, end - _OVERLAP)
    yield text[at:]


def _between_words(text: str, first: int, last: int) -> int:
    """The last place in ``first`` to ``last`` after a space; ``last`` in an unbroken run."""
    return max((found.end() for found in re.finditer(r"\s", text[first:last])), default=last - first) + first


def _mask_known_text(value: JsonValue, text: bool) -> JsonValue:
    """Mask what looks random and is not, for the entropy rule only: file paths, the id in the name of an MCP tool
    (``mcp__<uuid>__name``), JSON values that are an id brain made itself, and in plain text the time of a hook log.

    ``text``: a piece cut from plain text, where nothing says what was joined to a name that stands alone.
    """
    if isinstance(value, str):
        if not text and is_name_made_by_brain(value):
            return " "
        if text:
            value = _HOOK_LOG_TIME_RE.sub(" ", value)
        return _FS_PATH_TOKEN_RE.sub(" ", _MCP_SERVER_ID_RE.sub(" ", value))
    if isinstance(value, list):
        return [_mask_known_text(elem, text) for elem in value]
    if isinstance(value, dict):
        return {k: _mask_known_text(v, text) for k, v in value.items()}
    return value


class KernelPrivacyScanner(PrivacyScannerPort):
    """Privacy scanner backed by the real kernel ``PrivacyFilter`` with strictly zero disk writes."""

    def __init__(self, filter_: PrivacyFilter | None = None) -> None:
        self._filter = filter_ if filter_ is not None else PrivacyFilter()

    def check_canary_channels(self) -> tuple[PrivacyCanaryProbeResult, ...]:
        policy = _STORED_POLICY  # the most that any way in lets through
        results: list[PrivacyCanaryProbeResult] = []
        for channel, canary_secret, payload in _CANARY_CHANNELS:
            try:
                outcome = self._filter.apply(payload, policy)
                encoded = canonical_json(outcome.value).decode("utf-8", errors="replace")
                leaked = canary_secret in encoded or (outcome.redacted_count < 1 and outcome.stripped_keys_count < 1)
                if leaked:
                    results.append(
                        PrivacyCanaryProbeResult(
                            channel=channel,
                            passed=False,
                            detail="canary passed filter unredacted",
                        )
                    )
                else:
                    results.append(
                        PrivacyCanaryProbeResult(
                            channel=channel,
                            passed=True,
                            detail=(
                                f"blocked/redacted (redacted={outcome.redacted_count}, "
                                f"stripped={outcome.stripped_keys_count})"
                            ),
                        )
                    )
            except BrainError:
                results.append(
                    PrivacyCanaryProbeResult(
                        channel=channel,
                        passed=True,
                        detail="rejected by filter",
                    )
                )
        return tuple(results)

    def _apply_two_stage(
        self, payload: JsonValue, rules: list[str], stored: bool, own_report: bool, text: bool
    ) -> None:
        """Run all deterministic rules unmasked, then entropy scoring with safe OS paths and stream names masked.

        ``stored``: a blob does not say whether it is a skill, so text the skill check keeps is not reported,
        whether or not a path elsewhere in the blob looks random. ``own_report``: only the deterministic rules.
        """
        try:
            deterministic = self._filter.apply(payload, _NO_ENTROPY_POLICY)
            if (deterministic.redacted_count > 0 or deterministic.stripped_keys_count > 0) and (
                "privacy_filter_redacted" not in rules
            ):
                rules.append("privacy_filter_redacted")
            if own_report or stored and self._filter.apply(payload, _STORED_POLICY).redacted_count == 0:
                return
            policy = _STORED_POLICY if stored else FilterPolicy()
            entropy_safe = self._filter.apply(_mask_known_text(payload, text), policy)
            if (entropy_safe.redacted_count > 0 or entropy_safe.stripped_keys_count > 0) and (
                "privacy_filter_redacted" not in rules
            ):
                rules.append("privacy_filter_redacted")
        except BrainError:
            if "privacy_filter_rejected" not in rules:
                rules.append("privacy_filter_rejected")

    def _would_still_change(self, decoded: str, sanitized: str, own_report: bool) -> bool:
        """Whether the filter would take something out of this stored text that is still in it.

        What it already hid (``Authorization: [redacted]``), or looked at and kept, looks like a secret to the plain
        rules but leaves nothing to report. Paths and ids made by brain are left out of the entropy rule alone: taken
        away before the other rules, they would join a word to what stood behind them.
        """
        loaded = _stored_json(decoded)
        text = loaded is None
        if text and redact_named_secrets(sanitized)[0] != sanitized:
            return True
        pieces: Iterable[JsonValue] = _pieces(sanitized) if text else (loaded,)
        try:
            for piece in pieces:
                named = self._filter.apply(piece, _NO_ENTROPY_POLICY).value
                if named != piece:
                    return True
                if own_report or self._filter.apply(piece, _STORED_POLICY).value == piece:
                    continue
                masked = _mask_known_text(piece, text)
                if (self._filter.apply(masked, _STORED_POLICY).value
                        != self._filter.apply(masked, _NO_ENTROPY_POLICY).value):
                    return True
        except BrainError:
            return True
        return False

    def scan_bytes(self, data: bytes) -> tuple[str, ...]:
        return self._scan(data, stored=False)

    def scan_stored_bytes(self, data: bytes, *, own_report: bool = False) -> tuple[str, ...]:
        """Scan a stored blob or log, which may be a skill holding ordinary code."""
        return self._scan(data, stored=True, own_report=own_report)

    def _scan(self, data: bytes, *, stored: bool, own_report: bool = False) -> tuple[str, ...]:
        if not data:
            return ()
        decoded = data.decode("utf-8", errors="replace")
        sanitized = _CONTROL_CLEANUP_RE.sub(" ", decoded)
        if stored and not self._would_still_change(decoded, sanitized, own_report):
            return ()
        rules: list[str] = []

        if _PRIVATE_MARK.search(sanitized) is not None:
            rules.append("private_marker")
        if _PEM_BEGIN.search(sanitized) is not None:
            rules.append("pem_private_key")
        if _AUTH_HEADER.search(sanitized) is not None:
            rules.append("auth_header")
        if _AUTH_SCHEME.search(sanitized) is not None:
            rules.append("auth_scheme")
        if _KEY_VALUE_SECRET.search(sanitized) is not None:
            rules.append("key_value_secret")
        if any(pat.search(sanitized) is not None for pat in _FIXED_TOKENS):
            rules.append("fixed_token_prefix")

        loaded = _stored_json(decoded)
        if loaded is not None:
            self._apply_two_stage(loaded, rules, stored, own_report, text=False)
            return tuple(rules)

        if redact_named_secrets(sanitized)[1]:  # whole text: a name and its value may sit in two pieces
            rules.append("command_secret")
        for chunk in _pieces(sanitized):
            self._apply_two_stage({"content": chunk}, rules, stored, own_report, text=True)

        return tuple(rules)
