"""Crash cases and helpers for SP3 skill restore, submission, and activation crashpoints."""

from __future__ import annotations

from dataclasses import dataclass

SP3_2_CRASHPOINTS: frozenset[str] = frozenset({"restoring.store.after_pin_loss_stage"})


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
