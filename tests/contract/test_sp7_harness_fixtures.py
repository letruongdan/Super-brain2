"""Auto-discovery cross-harness validation for all SP7 capture, Layer-2, and survey artifacts."""

from __future__ import annotations

import json
from pathlib import Path

from tests.support.sp7_contract import (
    SP7_HOST_IDS,
    load_sp7_schema,
    validate_capture_fixture_pack,
    validate_layer2_matrix_pack,
    validate_native_survey_receipt,
    verify_live_schema_pin,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SP7_FIXTURES_ROOT = REPO_ROOT / "tests" / "fixtures" / "sp7"


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def test_sp7_schemas_and_live_pin_are_valid() -> None:
    verify_live_schema_pin(REPO_ROOT)
    load_sp7_schema("sp7-fixture-v1.schema.json")
    load_sp7_schema("sp7-native-receipt-v1.schema.json")


def test_cursor_readiness_pack_is_present_and_gated() -> None:
    cursor_dir = SP7_FIXTURES_ROOT / "cursor"
    cap_path = cursor_dir / "cursor_capture_fixtures.json"
    mat_path = cursor_dir / "cursor_layer2_matrix.json"
    assert cap_path.is_file()
    assert mat_path.is_file()

    cap_data = _load_json(cap_path)
    mat_data = _load_json(mat_path)
    validate_capture_fixture_pack(cap_data, expected_host_id="cursor")
    validate_layer2_matrix_pack(mat_data, expected_host_id="cursor")

    assert isinstance(cap_data, dict) and isinstance(mat_data, dict)
    assert cap_data["observed_version"] == "not_installed"
    assert mat_data["observed_version"] == "not_installed"


def test_autodiscover_and_validate_all_present_harness_packs() -> None:
    discovered_packs = 0
    for host_id in sorted(SP7_HOST_IDS):
        host_dir = SP7_FIXTURES_ROOT / host_id
        if not host_dir.is_dir():
            continue

        for cap_file in sorted(host_dir.glob("*_capture_fixtures.json")):
            validate_capture_fixture_pack(_load_json(cap_file), expected_host_id=host_id)
            discovered_packs += 1

        for mat_file in sorted(host_dir.glob("*_layer2_matrix.json")):
            validate_layer2_matrix_pack(_load_json(mat_file), expected_host_id=host_id)
            discovered_packs += 1

        for rcpt_file in sorted(host_dir.glob("*_native_survey_receipt.json")):
            rcpt_data = _load_json(rcpt_file)
            verdict = validate_native_survey_receipt(rcpt_data, expected_host_id=host_id)
            assert isinstance(rcpt_data, dict)
            if rcpt_data.get("receipt_kind") == "fixture" or rcpt_data.get("outcome") == "partial_survey_only":
                assert verdict.accepted is False
            discovered_packs += 1

    # Always validates at least Cursor's capture pack + Layer-2 matrix pre- and post-merge.
    assert discovered_packs >= 2
