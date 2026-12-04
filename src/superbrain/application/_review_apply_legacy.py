"""Identify legacy full reverts without weakening current rollback identity checks."""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.core.errors import BrainError
from superbrain.core.proposals import FileJournalEntry, FileOriginalState, ManagedFormat
from superbrain.ports.proposals import ProposalStorePort

__all__ = ["applied_entries_map", "is_legacy_full_revert"]


def applied_entries_map(
    proposals: ProposalStorePort,
    proposal_id: str,
) -> Mapping[tuple[str, str], FileJournalEntry] | None:
    """Return latest forward-apply entries keyed by ``(target_root, normalized_rel_path)``, or ``None``."""
    try:
        applied_j = proposals.find_latest_apply_journal(proposal_id)
    except BrainError:
        return None
    mapping: dict[tuple[str, str], FileJournalEntry] = {}
    for ae in applied_j.files:
        mapping[(ae.target_root, ae.normalized_rel_path)] = ae
        if not ae.target_root:
            mapping.setdefault(("", ae.normalized_rel_path), ae)
    return mapping


def is_legacy_full_revert(
    entry: FileJournalEntry,
    applied_map: Mapping[tuple[str, str], FileJournalEntry] | None,
) -> bool:
    """Return ``True`` when a legacy ``fa5571d`` entry without ``base_acl`` is unambiguously a full revert or delete."""
    if not entry.replacement_staging_path:
        return True
    if entry.managed_format is ManagedFormat.RAW:
        return True
    if applied_map is None:
        return False
    ae = applied_map.get((entry.target_root, entry.normalized_rel_path)) or applied_map.get(
        ("", entry.normalized_rel_path)
    )
    if ae is None or ae.original is not FileOriginalState.PRESENT:
        return False
    return (
        entry.original_digest is not None
        and entry.original_physical_id is not None
        and entry.original_digest == ae.replacement_digest
        and entry.original_physical_id == ae.replacement_physical_id
        and entry.replacement_digest == ae.original_digest
        and entry.replacement_acl == ae.original_acl
    )
