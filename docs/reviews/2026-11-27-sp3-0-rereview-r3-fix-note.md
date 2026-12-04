# Fix Note · Re-review SP3-0 Vòng 3 (R3-01..R3-04)

**Tham chiếu báo cáo review:** [2026-11-27-sp3-0-rereview-r3.md](2026-11-27-sp3-0-rereview-r3.md)  
**Baseline đối chiếu SP2-5:** `855bb8bef0260cca4992fe38630bd60643ad17f6` (`_maintenance_adapter.py:441–464`, `restore.py:430–446`).  
**Phạm vi sửa:** `docs/design/sp3-restore-and-crash-matrix.md`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/notes/sp3-0-fixtures/{o11-protocol-fixtures.json,o5-selector-corpus.json}`, `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`. Không chỉnh sửa `src/`, `tests/`, `schemas/`, `scripts/` hay `.verification/task9-seal.json`.

---

## R3-01 · P1 · Chặn phục vụ skill sau disaster recovery khi thiếu `policy.db` sống

1. **Invariant.** Khi mất hoặc hỏng nguồn lịch sử thu hồi có thẩm quyền tại thời điểm khôi phục policy, hệ thống phải khóa toàn bộ đường phục vụ skill ngay từ lần đọc đầu tiên và qua mọi lần restore lặp lại cho tới khi chủ sở hữu đối soát xong.
2. **Sibling sweep.**
   - Đối chiếu trực tiếp `855bb8b:src/superbrain/storage/restore.py:430–446` và `855bb8b:src/superbrain/storage/_maintenance_adapter.py:441–464`: `restore_policy(..., allow_corrupt_live=True)` bỏ qua `live_carry_forward` và các custom hook phụ thuộc policy sống, nhưng `stage_policy_restore_effects` **luôn chạy** (tương tự `accounting_locks` và `mark_restored_layer2_stale`).
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6: bổ sung cơ chế **`skill_revocation_reconcile_lock = 'locked'`** trong `policy.db` v6:
     - `stage_policy_restore_effects` luôn ghi `'locked'` khi `live_path is None` hoặc `allow_corrupt_live=True`; `_carry_forward_from_live` luôn giữ nguyên `'locked'` qua mọi lần `restore_policy` tiếp theo (giống `accounting_locks`).
     - Khi `'locked'`: `prepare_task` thêm `"skill_revocation_history_unknown"` vào `degraded_codes` và trả danh sách skill rỗng; `search_knowledge`, `get_artifact` (Delivery, đọc tường minh, và replay), `skill_patch`, `skill_pin`, `skill_activate` đều từ chối bằng `CAPABILITY_UNAVAILABLE` (0 lần đọc CAS) cho tới khi có hành động `policy_change` rủi ro cao đối soát lại lịch sử thu hồi và mở khóa.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 & §3.2 bước (3): đồng bộ kiểm khóa DR trước mọi thao tác phục vụ skill.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | `skill_revocation_reconcile_lock` được flush vào `staged_policy_db` trước `READY` và swap (cùng mẫu `accounting_locks`). |
| 2. Restore, rollback and migration rewind | `fixed here` | Phủ đủ `live_policy` thiếu, `live_policy` hỏng (`allow_corrupt_live=True`), backup trước và sau thu hồi, và restore lặp khi chưa đối soát. |
| 3. Old binaries, old data, version fences | `holds` | Nằm trong `policy v6` (`min_reader_version=6`). |
| 4. Every path to the same invariant | `fixed here` | Chặn nhất quán trên `prepare_task`, `search_knowledge`, `get_artifact(delivery)`, `get_artifact(explicit)`, replay và các mutation skill. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Chỉ sửa thiết kế SP3-0. |
| 6. Authority, identity and scope | `fixed here` | Chỉ chủ sở hữu qua hành động `policy_change` rủi ro cao mới mở khóa đối soát sau DR. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Mất/hỏng `policy.db` sống fail-closed thành `'locked'`, không mặc định coi skill trong snapshot là hợp lệ. |
| 8. What actually left, and to whom | `holds` | 0 bytes CAS rời kho khi khóa `'locked'`. |
| 9. The world outside the daemon | `not applicable` | Chỉ trong ranh giới store/policy. |
| 10. Evidence and oracles | `fixed here` | R6 nêu đủ ca policy mất/hỏng, backup trước & sau thu hồi, restore lặp, Delivery, đọc tường minh và replay. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ giữa R6, `2026-11-26-sp3-o11.md` §1.3 & §3.2, và seam `restore.py:430–446`. |

---

## R3-02 · P1 · Ghim `recovery_grant` của `skill_activate` với `expected_restore_epoch`

1. **Invariant.** Một `recovery_grant` của `skill_activate` chỉ có hiệu lực thi hành cho đúng cặp `(trust_generation, expected_restore_epoch)` nơi nó được cấp; mọi lần restore kho chính sau khi cấp grant đều vô hiệu hóa quyền tái áp activation chưa commit.
2. **Sibling sweep.**
   - `docs/design/sp3-restore-and-crash-matrix.md` §3 (`skill.activate.after_policy_before_head_commit` và `skill.activate.after_head_commit_before_grant_end`): thêm `expected_restore_epoch` vào `recovery_grant` (`policy.db` v6).
     - Phục hồi trước commit chỉ tiếp tục khi **cả** `grant.expected_restore_epoch == live restore_epoch` **và** `grant.trust_generation == live trust_generation` (cạnh active signer, scope, policy, không DR lock, không quarantine/revocation, đúng `base_ref`). Nếu đã `restore_store` (kể cả khi restore sau crash ở bước sau commit về bản backup cũ chưa có `applied_intents`) thì `live restore_epoch > expected_restore_epoch` → **từ chối tái áp**, đóng grant với `reason='store_epoch_changed'`, giữ nguyên revision `pending_approval`.
     - Phục hồi sau commit chỉ đóng grant (`state='ended'`) khi thấy `intent_id` đã nằm trong `brain.db.applied_intents` ở cùng đời kho chính.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3: đồng bộ cột `expected_restore_epoch` trên `recovery_grant` của `policy v6`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Phân biệt rõ trước commit vs sau commit trên cùng `restore_epoch`. |
| 2. Restore, rollback and migration rewind | `fixed here` | `restore_store` tăng `restore_epoch` nên vô hiệu hóa ngay grant của đời kho cũ ở cả hai điểm crash và cả hai thứ tự restore. |
| 3. Old binaries, old data, version fences | `holds` | Thuộc `policy v6` (`min_reader_version=6`) và `store v9`. |
| 4. Every path to the same invariant | `fixed here` | Áp dụng thống nhất cho restart bình thường, restore riêng kho chính, restore policy và cả hai thứ tự restore. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Thực thi dưới writer lease đơn chủ ghi. |
| 6. Authority, identity and scope | `fixed here` | Grant ràng buộc đầy đủ `(trust_generation, expected_restore_epoch, signer_id, owner_id, target_scope, full SkillRef, base_ref, closure_digest)`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Mọi sai lệch `expected_restore_epoch` hoặc `trust_generation` đóng grant mà không đổi head/pin. |
| 8–9. Exposure, World outside | `holds` | Không tạo file trong thư mục skill của harness. |
| 10. Evidence and oracles | `fixed here` | Ma trận ghi đủ ca restart thường, restore riêng kho chính khi grant `active`, hai điểm crash, restore policy và hai thứ tự restore. |
| 11. The document agrees with itself | `fixed here` | Khớp §5.7, §8.6, §11.2 và §1.3 của `2026-11-26-sp3-o11.md`. |

---

## R3-03 · P2 · Ca đối nghịch ghim bản lịch sử (`epoch=1`) khi head đã tiến (`epoch=2`)

1. **Invariant.** Lọc pin theo đủ `SkillRef` chạy trước lựa chọn head, bảo toàn đúng revision lịch sử đã ghim ngay cả khi một revision khác trùng `skill_id`, `revision` và `digest` đang là head phục vụ.
2. **Sibling sweep.**
   - `docs/notes/sp3-0-fixtures/o5-selector-corpus.json` (`sp3-0-o5-v4`): tách `q12` thành:
     - `q12a-pin-head-epoch2` (ghim `epoch=2`, `is_head=true`)
     - **`q12b-pin-historical-epoch1-while-epoch2-is-head`** (ghim `epoch=1`, `is_head=false`, trong khi `epoch=2` trùng `skill_id`/`revision`/`digest` đang giữ `is_head=true`), kiểm tra cả `expected_pre_scoring_candidate_refs=[epoch=1]` (`expected_pre_scoring_excluded_refs=[epoch=2]`) lẫn `must_include_refs=[epoch=1]` / `must_exclude_refs=[epoch=2]`.
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: bổ sung `delivery_retry_after_pin_switch_to_epoch2` kiểm chứng retry Delivery cũ của `epoch=1` trả `no_longer_eligible` (`reason="pin_changed"`) sau khi pin chuyển sang `epoch=2`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `holds` | Cùng ngữ nghĩa `SkillRef` với R1/R2. |
| 4. Every path to the same invariant | `fixed here` | Kiểm tra cả tập ứng viên trước scoring, kết quả trả ra và đường nạp Delivery sau đổi pin. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Fixture tĩnh SP3-0. |
| 6. Authority, identity and scope | `fixed here` | Đảm bảo mutant lọc head trước pin hoặc chỉ so `skill_id` bị loại ở `q12b`. |
| 7–9. Limits, Exposure, World outside | `holds` | Trong phạm vi `repo-synth-x`. |
| 10. Evidence and oracles | `fixed here` | Thêm cặp đối nghịch `q12a` + `q12b` và `delivery_retry_after_pin_switch_to_epoch2`. |
| 11. The document agrees with itself | `fixed here` | Khớp §8.8 và ca §20 số 84, 99. |

---

## R3-04 · P2 · Khóa schema hai nhánh rời cho `ReadAckInput` và bắt buộc `artifact_digest` cho skill

1. **Invariant.** Mọi `ReadAck` được tính cho skill ở `submit_episode` hoặc `record_outcome` phải mang đủ 4 trường `SkillRef` (gồm `artifact_digest`) và chỉ phát sinh từ receipt có `read_mode == "delivery"` khớp đúng task, principal và bộ `resource_digests`.
2. **Sibling sweep.**
   - `docs/notes/2026-11-26-sp3-o11.md` §3.6 mục 5: bỏ mô tả tùy chọn; tách `ReadAckInput` thành union `oneOf` hai nhánh rời nhau (`HandoffReadAckInput` giữ nguyên SP2 không có `artifact_digest`, và `SkillReadAckInput` mang `artifact_kind="skill"` + `artifact_digest` bắt buộc), áp dụng thống nhất tại `submit_episode.read_acks` và `record_outcome.read_acks`, kèm quy tắc kiểm tra `read_mode == "delivery"` và chống đếm lặp khi replay.
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: thêm `read_ack_contract_examples` gồm `valid_skill_read_ack`, `valid_handoff_read_ack_legacy`, `invalid_skill_read_ack_missing_digest`, `invalid_skill_read_ack_wrong_digest` và `explicit_read_receipt_not_counted_as_delivery_load`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `holds` | `HandoffReadAckInput` bảo toàn 100% tương thích cho SP2 handoff ACK. |
| 4. Every path to the same invariant | `fixed here` | Thống nhất cả `submit_episode` và `record_outcome`, tách biệt `read_mode="delivery"` vs `explicit` và chống double-count khi replay. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Đặc tả contract SP3-0. |
| 6. Authority, identity and scope | `fixed here` | Ràng buộc `served_receipt_id` với đúng `task_id`, `principal_id`, full `SkillRef` và `resource_digests`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Thiếu `artifact_digest` trên skill ACK bị schema wire từ chối bằng `invalid_input`. |
| 8–9. Exposure, World outside | `holds` | Đọc tường minh hoặc file local không được tính là nạp MCP Delivery. |
| 10. Evidence and oracles | `fixed here` | Có đủ ca dương (`valid_skill`, `valid_handoff_legacy`) và ca âm (thiếu digest, sai digest, `explicit`). |
| 11. The document agrees with itself | `fixed here` | Khớp §8.8, §8.11 và kế hoạch SP3-5. |
