"""Read and fingerprint checkout-scoped authority and hook configuration."""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path

from superbrain.adapters.harness._common import (
    _MAX_TEXT_FILE_BYTES,
    _has_unsafe_segment,
    read_safe_text_file,
    strip_forbidden_client_keys,
)
from superbrain.adapters.harness_config.bootstrap_templates import (
    AUTHORITY_ASK_COMMANDS,
    CODEX_LAYER2_RULES_FILENAME,
    codex_layer2_rules_text,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import OsAdapters

_MAX_RULE_DIRECTORY_ENTRIES = 256
# What decides how these tools run and what they record: the settings, and last the file with the capture hook.
_AGENT_FOLDER_FILES = {
    "opencode": (".opencode/opencode.json", ".opencode/plugins/super-brain.js"),
    "antigravity": (".agents/mcp_config.json", ".agents/hooks.json"),
}


def _codex_rule_file_digests(directory: Path, os_: OsAdapters) -> dict[str, str] | None:
    """Fingerprint the whole eligible project rules set or fail closed on an incomplete read."""
    if _has_unsafe_segment(directory):
        return None
    try:
        before = directory.lstat()
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    if not stat.S_ISDIR(before.st_mode):
        return None

    entries: dict[str, str] = {}
    bytes_left = _MAX_TEXT_FILE_BYTES
    try:
        with os.scandir(directory) as scan:
            for index, entry in enumerate(scan):
                if index >= _MAX_RULE_DIRECTORY_ENTRIES:
                    return None
                if Path(entry.name).suffix != ".rules":
                    continue
                text = read_safe_text_file(directory / entry.name, os_, max_bytes=bytes_left)
                if text is None:
                    return None
                payload = text.encode("utf-8")
                bytes_left -= len(payload)
                entries[entry.name] = digest_bytes(payload)
        after = directory.lstat()
    except OSError:
        return None
    if not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns:
        return None
    return entries


def compute_checkout_config_digest(
    *,
    harness_id: str,
    checkout_root: Path,
    os_: OsAdapters,
) -> tuple[str | None, tuple[str, ...], bool, bool]:
    """Read harness checkout files safely and return ``(digest, files, hooks_ok, ask_covered)``."""
    present: list[str] = []
    if harness_id == "claude-code":
        settings_rel = ".claude/settings.local.json"
        settings_text = read_safe_text_file(checkout_root / ".claude" / "settings.local.json", os_)
        if settings_text is None:
            settings_rel = ".claude/settings.json"
            settings_text = read_safe_text_file(checkout_root / ".claude" / "settings.json", os_)
        for rel, sub in ((".mcp.json", (".mcp.json",)), ("CLAUDE.md", ("CLAUDE.md",))):
            if read_safe_text_file(checkout_root.joinpath(*sub), os_) is not None:
                present.append(rel)
        if settings_text is None:
            return None, tuple(present), False, False
        present.append(settings_rel)
        try:
            parsed = _json_loads_mapping(settings_text)
        except ValueError:
            return None, tuple(present), False, False
        cfg_dig = digest_bytes(canonical_json(parsed))
        hooks = parsed.get("hooks")
        hooks_ok = isinstance(hooks, Mapping) and bool(hooks)
        perms = parsed.get("permissions")
        ask_list = perms.get("ask") if isinstance(perms, Mapping) else None
        ask_covered = isinstance(ask_list, list) and all(
            any(isinstance(entry, str) and cmd in entry for entry in ask_list)
            for cmd in AUTHORITY_ASK_COMMANDS
        )
        return cfg_dig, tuple(present), hooks_ok, ask_covered

    if harness_id == "codex":
        config_dir = checkout_root / ".codex"
        hooks_path = config_dir / "hooks.json"
        toml_path = config_dir / "config.toml"
        hooks_text = read_safe_text_file(hooks_path, os_)
        toml_text = read_safe_text_file(toml_path, os_)
        if read_safe_text_file(checkout_root / "AGENTS.md", os_) is not None:
            present.append("AGENTS.md")
        if toml_text is not None:
            present.append(".codex/config.toml")
        if hooks_text is not None:
            present.append(".codex/hooks.json")
        if hooks_text is None and toml_text is None:
            return None, tuple(present), False, False
        for config_path, config_text in ((hooks_path, hooks_text), (toml_path, toml_text)):
            if config_text is None:
                try:
                    config_path.lstat()
                except FileNotFoundError:
                    continue
                except OSError:
                    pass
                return None, tuple(present), False, False
        rules = _codex_rule_file_digests(config_dir / "rules", os_)
        if rules is None:
            return None, tuple(present), False, False
        present.extend(f".codex/rules/{name}" for name in sorted(rules))
        hooks_obj: JsonValue | None = None
        hooks_ok = False
        ask_covered = rules.get(CODEX_LAYER2_RULES_FILENAME) == digest_bytes(codex_layer2_rules_text().encode("utf-8"))
        if hooks_text is not None:
            try:
                parsed_hooks = _json_loads_mapping(hooks_text)
            except ValueError:
                return None, tuple(present), False, False
            hooks_obj = parsed_hooks
            h_sec = parsed_hooks.get("hooks")
            hooks_ok = isinstance(h_sec, Mapping) and bool(h_sec)
        payload_obj: dict[str, JsonValue] = {"rules": dict(rules)}
        if hooks_obj is not None:
            payload_obj["hooks"] = hooks_obj
        if toml_text is not None:
            payload_obj["config_toml"] = toml_text
        return digest_bytes(canonical_json(payload_obj)), tuple(present), hooks_ok, ask_covered

    if harness_id in _AGENT_FOLDER_FILES:
        texts = {
            rel: text for rel in _AGENT_FOLDER_FILES[harness_id]
            if (text := read_safe_text_file(checkout_root.joinpath(*rel.split("/")), os_)) is not None
        }
        hooks_ok = "superbrain.composition.hook_entry" in texts.get(_AGENT_FOLDER_FILES[harness_id][-1], "")
        # no prompt to check: both tools refuse the authority commands instead of asking
        return digest_bytes(canonical_json(dict(texts))) if texts else None, tuple(texts), hooks_ok, False

    return None, (), False, False


def _json_loads_mapping(text: str) -> dict[str, JsonValue]:
    decoded = json.loads(text)
    if not isinstance(decoded, dict):
        raise ValueError("expected JSON object")
    stripped = strip_forbidden_client_keys(decoded)
    assert isinstance(stripped, dict)
    return stripped
