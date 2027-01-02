"""``harness.layer2`` warns when something got worse, not from the day of the install on (F83)."""

from __future__ import annotations

from pathlib import Path

from superbrain.application.doctor import inspect_doctor_snapshot
from superbrain.composition._daemon_deep_health import _live_layer2_degraded
from superbrain.composition._doctor_sp2_merge import merge_sp2_report
from superbrain.composition.doctor_probes_sp2_store import run_sp2_doctor_probes
from superbrain.core._kernel_approval import Layer2State
from superbrain.storage._doctor_reader import StorageDoctorReader
from tests.integration.test_lesson_store import Rig, _rig

DIGEST = "sha256:" + "1" * 64


def _check(rig: Rig) -> tuple[str, str]:
    snapshot = StorageDoctorReader(rig.os).read_snapshot(rig.data)
    [check] = [item for item in inspect_doctor_snapshot(snapshot).checks if item.name == "harness.layer2"]
    return check.status, check.reason


def _drift(rig: Rig) -> bool:
    found = run_sp2_doctor_probes(
        rig.data, observed_host_versions={rig.cred.principal.harness_id: "2.0", "codex": "1.0"}, os_=rig.os
    )
    base = inspect_doctor_snapshot(StorageDoctorReader(rig.os).read_snapshot(rig.data))
    return "sp2.layer2_drift" in {item.name for item in merge_sp2_report(base, found).checks}


def test_a_tool_that_was_never_verified_is_no_warning_and_one_that_lost_it_is(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        harness = rig.cred.principal.harness_id

        def state(value: Layer2State) -> None:
            rig.rt.policy.set_layer2_state(
                harness_id=harness, host_version="1.0", config_digest=DIGEST, state=value
            )

        def live() -> bool:
            return _live_layer2_degraded(rig.rt, lambda _harness: "1.0")

        assert not rig.rt.policy.terminal_channel_eligible(machine_id=rig.cred.principal.machine_id)
        assert _check(rig) == ("PASS", "never_verified") and not live()
        state(Layer2State.UNKNOWN)
        assert _check(rig) == ("PASS", "never_verified") and not live()
        state(Layer2State.VERIFIED)
        assert _check(rig) == ("PASS", "ok")
        other, _token = rig.rt.policy.provision_credential(
            owner_id=rig.cred.principal.owner_id, harness_id="codex", machine_id=rig.cred.principal.machine_id
        )
        assert other.harness_id != harness
        assert _check(rig) == ("PASS", "never_verified") and not live(), "the new tool lost nothing"
        state(Layer2State.UNKNOWN)
        assert _check(rig) == ("WARN", "layer2_unverified") and live()
        state(Layer2State.VERIFIED)
        assert _drift(rig), "another version is installed now"
        with rig.rt.policy._immediate() as db:
            db.execute("PRAGMA defer_foreign_keys = ON")
            db.execute("UPDATE credential SET revoked_intent_id = (SELECT id FROM intents LIMIT 1) WHERE id = ?",
                       (rig.cred.credential_id,))
        assert _check(rig) == ("PASS", "never_verified") and not live(), "a tool that is gone asks for nothing"
        assert not _drift(rig), "nor does the other copy of this warning"
