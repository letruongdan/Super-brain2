"""Crash cases and helpers for SP3 skill restore, submission, and activation crashpoints."""

from __future__ import annotations

from dataclasses import dataclass

SP3_2_CRASHPOINTS: frozenset[str] = frozenset({"restoring.store.after_pin_loss_stage"})
SP3_3_CRASHPOINTS: frozenset[str] = frozenset(
    {
        "skill.after_cas_stage_before_commit",
        "skill.after_commit_before_ack",
        "skill.activate.after_policy_before_head_commit",
        "skill.activate.after_head_commit_before_grant_end",
        "skill.reject.after_policy_before_reject_commit",
        "skill.reject.after_reject_commit_before_grant_end",
    }
)


@dataclass(frozen=True)
class SP3CrashCase:
    operation: str
    crashpoint: str

    @property
    def node_id(self) -> str:
        return f"{self.operation}@{self.crashpoint}"


SP3_2_CRASH_CASES: tuple[SP3CrashCase, ...] = (
    SP3CrashCase("restore-store-pins", "restoring.store.after_pin_loss_stage"),
)
SP3_3_CRASH_CASES: tuple[SP3CrashCase, ...] = (
    SP3CrashCase("skill-submit", "skill.after_cas_stage_before_commit"),
    SP3CrashCase("skill-submit", "skill.after_commit_before_ack"),
    SP3CrashCase("skill-activate", "skill.activate.after_policy_before_head_commit"),
    SP3CrashCase("skill-activate", "skill.activate.after_head_commit_before_grant_end"),
    SP3CrashCase("skill-reject", "skill.reject.after_policy_before_reject_commit"),
    SP3CrashCase("skill-reject", "skill.reject.after_reject_commit_before_grant_end"),
)
