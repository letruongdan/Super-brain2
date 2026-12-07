# Fix Note · Re-review SP3-0 Vòng 6 (R6-01)

**Tham chiếu báo cáo review:** [2026-11-27-sp3-0-rereview-r6.md](2026-11-27-sp3-0-rereview-r6.md)  
**Baseline đối chiếu SP2-5:** `855bb8bef0260cca4992fe38630bd60643ad17f6` (`src/superbrain/application/handoff_service.py:254–306`, `:581–651`) và `schemas/mcp-tools-v2.json`.  
**Phạm vi sửa:** `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`. Không chỉnh sửa `src/`, `tests/`, `schemas/`, `scripts/` hay `.verification/task9-seal.json`.

---

## R6-01 · P2 · Fixture tích hợp phải tách request, response hợp wire và metadata oracle cùng tiền điều kiện tạo được kết quả dương

1. **Invariant.** Mọi ca kiểm thử tích hợp dựa trên hợp đồng wire phải tách rời object `request`/`payload`, object `expected_response` hợp chuẩn schema tương ứng (không trộn trường của request hay metadata ca kiểm vào payload kết quả) và `preconditions`/`oracle_assertions`, đồng thời request của ca dương phải mang đủ ràng buộc nghiệp vụ cần để sinh đúng trạng thái được kỳ vọng.
2. **Sibling sweep.**
   - Đối chiếu `855bb8b:src/superbrain/application/handoff_service.py:254–306` & `:581–651` và `schemas/mcp-tools-v2.json` (`PrepareTaskWorkClientArgs`, `PrepareTaskWorkResult`, `GetArtifactRedactedResult`, `ReadAckInput`):
     - Khi `task_id` vắng mặt, `handoff_service.py:280–284` tạo `task_id` mới (`create_task=True`); khi `source_snapshot_id` vắng mặt, `:304–306` đặt `snapshot_status="unavailable"` kèm `"snapshot_unavailable"`.
     - Trong `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`, phần `prepare_task_dr_lock_examples` được chuẩn hóa hoàn toàn theo cấu trúc `{preconditions, request, expected_response, oracle_assertions}`:
       1. `seeded_preconditions`: khai báo seed sẵn `task-synth-dr-01`, `shared_handoff_item` (`ho-synth-dr-01`, `revision_epoch=1`, `revision=2`), `snap-001` / `snap-002` / `snap-b-001`, và skill hoạt động `sk-migration-check-01`.
       2. `pre_dr_initial_case`: `request` mang đủ `"task_id": "task-synth-dr-01"` và `"source_snapshot_id": "snap-001"` (hợp `PrepareTaskWorkClientArgs`), `expected_response` bỏ `idempotency_key` và có `handoff_live`.
       3. `post_dr_locked_replay_same_key`: `request` lặp lại nguyên xi request trước DR (`idem_prepare_dr_shared_01`), tách `idempotency_key` ra khỏi `expected_response`; `expected_response` (`handoff_live`, `skills=[]`, `continuity=[ho-synth-dr-01]`, `degraded_codes` có `"skill_revocation_history_unknown"`) vượt qua `Draft202012Validator` của `PrepareTaskWorkResult` nguyên bản `0` lỗi.
       4. `post_dr_locked_without_task_or_snapshot_sp2_behavior`: ca bổ sung kiểm request **không** truyền `task_id` và `source_snapshot_id` dưới DR lock → `expected_response` tạo `task_id` mới, `source_snapshot_id=null`, `snapshot_status="unavailable"`, `continuity=[]`, `skills=[]`, `degraded_codes` có cả `"snapshot_unavailable"` và `"skill_revocation_history_unknown"`; cả `request` lẫn `expected_response` đều qua `Draft202012Validator` nguyên bản.
       5. `post_reconcile_unlocked_new_request`: `request` truyền đủ `task_id` + `source_snapshot_id: "snap-002"`, tách `idempotency_key` khỏi `expected_response` và thêm `handoff_live`.
       6. `post_reconcile_store_restore_to_snapshot_b_relocks`: `request` truyền đủ `task_id` + `source_snapshot_id: "snap-b-001"`, `expected_response` mang đủ envelope `PrepareTaskWorkResult` (`task_id`, `delivery_id`, `source_snapshot_id`, `snapshot_status`, `assignment_id`, `handoff_live`, `lessons`, `context`, `finishing_gates`, `skills=[]`, `continuity=[ho-synth-dr-01]`) qua `Draft202012Validator` nguyên bản `0` lỗi, và tách metadata (`approved_restore_epoch`, `live_restore_epoch`, `expected_get_artifact_error_code`, `expected_cas_reads`) sang `oracle_assertions`.
   - Quét toàn bộ các ca anh em khác trong `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`:
     - `get_artifact_skill_examples.delivery_retry_after_pin_switch_to_epoch2`: trước đây trộn phần request (`delivery_id`, `skill_ref`, thiếu `schema_version`/`workspace_id`/`task_id`/`level`/`idempotency_key`) với `expected_result_*` → đã tách thành `{preconditions, request, expected_response}` với `request` đầy đủ các trường.
     - `read_ack_contract_examples.explicit_read_receipt_not_counted_as_delivery_load` và `two_deliveries_same_task_usage_attribution`: trước đây trộn field định danh với `expected_*` → đã tách thành `{preconditions, payload, oracle_assertions}` (payload đầy đủ `SkillReadAckInput`).
     - `get_artifact_skill_examples.{delivery_read_request, explicit_read_request, no_longer_eligible_result, revoked_on_valid_delivery_result, dormant_on_valid_delivery_result}`, `read_ack_contract_examples.{valid_skill_read_ack, valid_handoff_read_ack_legacy, invalid_*}`, `submit_episode_disjoint_results` và `sp4_skill_review_handoff_shapes`: đã là payload/wrapper tách bạch; `valid_handoff_read_ack_legacy`, `invalid_legacy_shape_ack_for_skill_receipt.payload` và `revoked_on_valid_delivery_result` qua `Draft202012Validator` SP2 nguyên bản.
   - `docs/notes/2026-11-26-sp3-o11.md` §3.6 mục 3: ghi rõ tiền điều kiện truyền `task_id` + `source_snapshot_id` cho ca continuation/replay giữ handoff và snapshot `available`, phân biệt với nhánh fallback SP2 khi vắng hai trường này.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Không thay đổi cơ chế durability hay trình tự ghi intent/idempotency của `prepare_task`. |
| 2. Restore, rollback and migration rewind | `holds` | Chuỗi pre-DR (`fence.restore_epoch=0`) → post-DR replay (`1`) → unlocked (`1`) → relocked snapshot B (`2`) giữ nguyên toàn bộ ngữ nghĩa restore của R5/R6. |
| 3. Old binaries, old data, version fences | `fixed here` | Mọi `request` DR đều hợp `PrepareTaskWorkClientArgs` và 3 response khóa/SP2 đều hợp `PrepareTaskWorkResult` của `schemas/mcp-tools-v2.json` hiện hành. |
| 4. Every path to the same invariant | `fixed here` | Phủ cả ca đủ `task_id`/`source_snapshot_id` (continuation + replay + unlock + relock) lẫn ca thiếu `task_id`/`source_snapshot_id` theo hành vi SP2, plus quét các ca anh em ở `get_artifact` và `read_ack`. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Fixture JSON hợp đồng tĩnh ở SP3-0. |
| 6. Authority, identity and scope | `holds` | Mọi request trong chuỗi DR giữ đúng cặp `workspace_id` / `checkout_id` và tiền điều kiện ACL theo binding SP2. |
| 7. Fail closed at limits and on the unknown | `holds` | Các ca locked và relocked vẫn khẳng định `skills=[]`, `"skill_revocation_history_unknown"`, `capability_unavailable` và `0` CAS reads. |
| 8. What actually left, and to whom | `holds` | Không đưa dữ liệu nội bộ hay bytes skill vào `expected_response` khi khóa DR bật; giữ `continuity` hợp lệ của SP2. |
| 9. The world outside the daemon | `not applicable` | Đặc tả & fixture mức IPC JSON MCP ở SP3-0. |
| 10. Evidence and oracles | `fixed here` | Đối chứng dương `pre_dr_initial_case` nay có đủ tiền điều kiện tạo `task-synth-dr-01`, `ho-synth-dr-01` và `snapshot_status="available"`; ca replay và SP2 fallback đều kiểm bằng `Draft202012Validator`. |
| 11. The document agrees with itself | `fixed here` | Toàn bộ `prepare_task_dr_lock_examples`, `delivery_retry_after_pin_switch_to_epoch2`, `read_ack_contract_examples` và §3.6 của `2026-11-26-sp3-o11.md` dùng chung một quy ước tách `preconditions` / `request` (`payload`) / `expected_response` / `oracle_assertions`. |
