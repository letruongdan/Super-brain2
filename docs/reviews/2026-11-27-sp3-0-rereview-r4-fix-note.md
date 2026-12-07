# Fix Note · Re-review SP3-0 Vòng 4 (R4-01..R4-03)

**Tham chiếu báo cáo review:** [2026-11-27-sp3-0-rereview-r4.md](2026-11-27-sp3-0-rereview-r4.md)  
**Baseline đối chiếu SP2-5:** `855bb8bef0260cca4992fe38630bd60643ad17f6` (`_policy_accounting.py:519–555`, `send_attempts.py:134–203`).  
**Phạm vi sửa:** `docs/design/sp3-restore-and-crash-matrix.md`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`, `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`. Không chỉnh sửa `src/`, `tests/`, `schemas/`, `scripts/` hay `.verification/task9-seal.json`.

---

## R4-01 · P1 · Cổng đối soát DR duy nhất `reconcile_skill_blocks` kiểm kê 100% ref snapshot

1. **Invariant.** Sau disaster recovery thiếu hoặc hỏng `policy.db` sống, mọi ref skill trong snapshot đều bị khóa phục vụ cho tới khi một quyết định `POLICY_CHANGE` đã ký gắn với đời khóa hiện hành và bản kiểm kê đầy đủ 100% ref được commit nguyên tử cùng danh sách chặn khôi phục.
2. **Sibling sweep.**
   - Đối chiếu trực tiếp `855bb8b:src/superbrain/storage/_policy_accounting.py:519–555` (`reconcile_accounting_locks`): tái sử dụng đúng cơ chế `policy_change_subject_id(repo_id_or_global, base_policy_revision, base_trust_generation, base_restore_epoch, policy_diff_digest)` và `ResourceDigest("policy_diff", policy_diff_digest)`.
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 mục 2: hợp nhất thành một cổng duy nhất **`skill_block_reconcile_locks` + `reconcile_skill_blocks`** (phủ cả `skill_revocations` lẫn `policy.quarantine` bị mất sau backup ngày DR):
     - `policy_diff_digest` bao phủ `lock_id`, `snapshot_coverage_digest` (toàn bộ `SkillRef` + closure digests hiện có trong `brain.db`), `reapplied_revocations`, `reapplied_quarantines`, và `confirmed_active_refs` (không giao nhau).
     - Trong **một `_authority_tx()` nguyên tử**: kiểm tra khớp `base_policy_revision`, `base_trust_generation`, `base_restore_epoch` (từ chối approval cấp trước lần restore kế tiếp), consume approval, ghi `reapplied_revocations` và `reapplied_quarantines`, bắt buộc phủ **100%** `snapshot_coverage_digest` (thiếu dù 1 ref → `INVALID_INPUT` và giữ `'locked'`), rồi mới cập nhật `state='reconciled'`.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 & §3.2 bước (3), và `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md` (SP3-2): đưa rõ trách nhiệm sở hữu và các ca kiểm tra (`quarantine` + `revocation` sau ngày backup, approval từ trước restore tiếp theo, bằng chứng một phần giữ `'locked'`, crash giữa đối soát, replay và ca mở hợp lệ) vào SP3-2.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Consume approval, ghi `reapplied_revocations` + `reapplied_quarantines`, kiểm 100% coverage và đóng `state='reconciled'` cùng một SQLite `_authority_tx()`. |
| 2. Restore, rollback and migration rewind | `fixed here` | Khóa gắn `base_policy_revision`, `base_trust_generation`, `base_restore_epoch`; approval từ trước lần restore tiếp theo bị từ chối bằng `REVISION_CONFLICT`. |
| 3. Old binaries, old data, version fences | `holds` | Bảng `skill_block_reconcile_locks` nằm trong `policy v6` (`min_reader_version=6`). |
| 4. Every path to the same invariant | `fixed here` | Một khóa duy nhất chặn cả mất thu hồi lẫn mất quarantine trên `prepare_task`, `search_knowledge`, `get_artifact`, replay và mutation. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Thực thi dưới writer lease đơn chủ ghi. |
| 6. Authority, identity and scope | `fixed here` | Dùng `policy_change_subject_id` + `ResourceDigest("policy_diff", ...)` và danh sách quyết định cụ thể cho 100% ref snapshot. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Bằng chứng chỉ phủ một phần (thiếu 1 ref trong `snapshot_coverage_digest`) trả `INVALID_INPUT` và giữ nguyên `'locked'`. |
| 8–9. Exposure, World outside | `holds` | 0 bytes CAS đọc/xuất khi khóa `'locked'`. |
| 10. Evidence and oracles | `fixed here` | Ma trận và plan SP3-2 liệt kê đủ ca âm (quarantine/revocation sau backup, partial coverage, stale restore, replay, crash) và ca dương mở hợp lệ. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ R6, §1.3, §3.2 và kế hoạch SP3-2. |

---

## R4-02 · P2 · Server chọn contract `ReadAck` theo `attempt.artifact_kind` đã lưu

1. **Invariant.** Contract xác nhận và quy tắc gán `SkillUsage` của một `ReadAck` được quyết định từ `attempt.artifact_kind`, `attempt.read_mode` và binding lưu trên `ServedReceipt` ở server, không tin vào hình dạng payload tự khai của client.
2. **Sibling sweep.**
   - Đối chiếu `855bb8b:src/superbrain/application/send_attempts.py:134–203`: giữ nguyên toàn bộ kiểm tra `principal_id`, `task_id`, `task_scope`, `state == SERVED_ONLY` và `ordered_digests == attempt.resource_digests`.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 & §3.6 mục 5: bổ sung `artifact_kind`, `read_mode`, `delivery_id`, `artifact_digest` vào `artifact_send_attempt` (`store v9`). Khi `attempt.artifact_kind == "skill"`, **bắt buộc** `SkillReadAckInput` kèm `artifact_kind == "skill"` và `artifact_digest == attempt.artifact_digest` (từ chối bằng `INVALID_INPUT` nếu client gửi hình dạng legacy thiếu `artifact_kind`/`artifact_digest`); ngược lại khi `attempt.artifact_kind == "handoff"`, từ chối `SkillReadAckInput` và chỉ nhận `HandoffReadAckInput`. Chỉ `attempt.read_mode == "delivery"` mới ghi vào `SkillUsage` cho đúng `attempt.delivery_id` (gồm ca một task có 2 Delivery).
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: thêm `invalid_legacy_shape_ack_for_skill_receipt`, `invalid_skill_shape_ack_for_handoff_receipt` và `two_deliveries_same_task_usage_attribution`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `holds` | Các dòng `artifact_send_attempt` SP2 cũ mặc định `artifact_kind='handoff'` trong migration `store v9`. |
| 4. Every path to the same invariant | `fixed here` | Áp dụng chung `record_projected_read_acks` cho cả `submit_episode` và `record_outcome`, kèm replay không đếm lặp. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Đặc tả contract ở SP3-0. |
| 6. Authority, identity and scope | `fixed here` | Không cho phép client hạ cấp kiểm tra bằng cách gửi payload dạng legacy trỏ vào `served_receipt_id` của skill. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Lệch `artifact_kind` hoặc thiếu `artifact_digest` cho receipt skill đều trả `INVALID_INPUT`. |
| 8–9. Exposure, World outside | `holds` | Receipt `explicit` không bao giờ nâng mức Delivery `read_ack`. |
| 10. Evidence and oracles | `fixed here` | Bổ sung ca legacy-shape trỏ vào receipt skill, skill-shape trỏ vào receipt handoff, và 2 Delivery trong cùng task. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ §1.3, §3.6 và `o11-protocol-fixtures.json`. |

---

## R4-03 · P2 · Bổ sung `"skill_revocation_history_unknown"` vào hợp đồng wire & fixture SP3-1

1. **Invariant.** Mọi mã `degraded_codes` được runtime phát ra đều có mặt trong danh mục hợp đồng wire, fixture phản hồi và ca kiểm tra replay.
2. **Sibling sweep.**
   - `docs/notes/2026-11-26-sp3-o11.md` §3.6 mục 3: bổ sung `"skill_revocation_history_unknown"` vào danh sách `degraded_codes` của `prepare_task(mode="work")`.
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: thêm `prepare_task_dr_lock_examples` gồm `prepare_task_locked_after_dr` (`skills=[]`, có `skill_revocation_history_unknown`, giữ luồng handoff) và đối chứng `prepare_task_unlocked_after_reconcile` (trả lại skill hợp lệ sau mở khóa).
   - `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`: cập nhật `SP3-1` (thêm mã & fixture `skill_revocation_history_unknown`) và `SP3-2` (thêm cổng `reconcile_skill_blocks`).
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `holds` | Gắn trực tiếp với R6 trong ma trận restore. |
| 4. Every path to the same invariant | `fixed here` | Phủ `prepare_task(mode=work)` lần đầu, replay khi khóa, trạng thái mở sau đối soát và giữ continuity SP2 hoạt động bình thường. |
| 5–9. Concurrency..World outside | `holds` | Không lộ ref skill khi đang khóa DR. |
| 10. Evidence and oracles | `fixed here` | Có cặp đối chứng `prepare_task_locked_after_dr` (`skills=[]`) và `prepare_task_unlocked_after_reconcile` (trả `skills`). |
| 11. The document agrees with itself | `fixed here` | R6, §3.2, §3.6, fixture JSON và plan SP3-1 khớp cùng tên mã `"skill_revocation_history_unknown"`. |
