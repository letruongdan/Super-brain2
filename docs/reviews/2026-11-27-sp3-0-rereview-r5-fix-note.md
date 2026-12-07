# Fix Note · Re-review SP3-0 Vòng 5 (R5-01..R5-03)

**Tham chiếu báo cáo review:** [2026-11-27-sp3-0-rereview-r5.md](2026-11-27-sp3-0-rereview-r5.md)  
**Baseline đối chiếu SP2-5:** `855bb8bef0260cca4992fe38630bd60643ad17f6` (`_restore_epoch.py`, `_policy_restore.py`, `_policy_accounting.py`).  
**Phạm vi sửa:** `docs/design/sp3-restore-and-crash-matrix.md`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`, `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`. Không chỉnh sửa `src/`, `tests/`, `schemas/`, `scripts/` hay `.verification/task9-seal.json`.

---

## R5-01 · P1 · Khóa đối soát DR phải giới hạn hiệu lực mở theo đúng `restore_epoch` đã duyệt và tự khóa lại khi `restore_store` đổi snapshot

1. **Invariant.** Một lần mở khóa đối soát DR chỉ giải phóng phục vụ skill cho đúng đời `restore_epoch` của snapshot đã được kiểm kê 100%, nên mọi lần `restore_store` chuyển sang snapshot khác (tăng `live_restore_epoch`) sau khi đã có sự kiện DR thiếu/hỏng `policy.db` phải tự động đưa hệ thống trở lại trạng thái khóa cho tới khi snapshot mới được đối soát lại.
2. **Sibling sweep.**
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 (mục 2): bổ sung cột `approved_restore_epoch` vào `skill_block_reconcile_locks` và quy định:
     - `stage_policy_restore_effects` ghi `'locked'` (`approved_restore_epoch=NULL`) khi `live_path is None` hoặc `allow_corrupt_live=True`, đồng thời `_carry_forward_from_live` mang theo **cả hàng `'locked'` lẫn hàng `'reconciled'`** qua mọi lần `restore_policy` tiếp theo (nên cả hai thứ tự `policy→store` và `store→policy`, cũng như restore lặp, đều giữ nguyên lịch sử khóa/đời đã duyệt).
     - `is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)` trả `True` hễ có **bất kỳ** hàng nào trong `skill_block_reconcile_locks` có `state == 'locked'` **hoặc** `state == 'reconciled' and approved_restore_epoch != live_restore_epoch`. Nhờ đó ngay cả khi snapshot `A` được mở khóa với `0` skill (`snapshot_coverage_digest` của tập rỗng), lần `restore_store` kế tiếp sang snapshot `B` chứa skill `X` (tăng `live_restore_epoch`) sẽ kích hoạt lại khóa ngay từ lần đọc đầu tiên (Delivery, đọc tường minh, `prepare_task`, `search_knowledge`, replay — `0` lần đọc CAS).
     - `reconcile_skill_blocks` khi kiểm 100% `snapshot_coverage_digest` và consume approval `POLICY_CHANGE` thành công trong một `_authority_tx()` sẽ cập nhật các hàng mở sang `state='reconciled', approved_restore_epoch = base_restore_epoch`.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 (`policy v6`), §3.2 bước (3), và §3.6 mục 3: đồng bộ cấu trúc `skill_block_reconcile_locks(state, approved_restore_epoch)`, `_carry_forward_from_live` bảo toàn cả `'locked'` và `'reconciled'`, và điều kiện `is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)`.
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: bổ sung mẫu `post_reconcile_store_restore_to_snapshot_b_relocks` (`approved_restore_epoch=1 != live_restore_epoch=2`) trong `prepare_task_dr_lock_examples`.
   - `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md` (SP3-2): bổ sung yêu cầu triển khai & kiểm thử `approved_restore_epoch != live_restore_epoch` gồm ca snapshot `A` có `0` skill mở khóa rồi `restore_store` sang `B`, restore lặp và `_carry_forward_from_live` giữ cả hai trạng thái.
   - Đã kiểm tra anh em `R1–R5` (`skill_pin_lost` trong `brain.db`): hoạt động theo `store/` nên không bị ảnh hưởng bởi vòng đời `policy.db` DR; `accounting_locks` của SP2 là module riêng thuộc `SP2-5` (`_policy_accounting.py`).
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | `reconcile_skill_blocks` ghi `state='reconciled'` và `approved_restore_epoch=base_restore_epoch` cùng lúc trong một `_authority_tx()`. |
| 2. Restore, rollback and migration rewind | `fixed here` | Mọi `restore_store` đổi `live_restore_epoch` sau DR tự động khóa lại vì `approved_restore_epoch != live_restore_epoch`, kể cả khi đã mở khóa trước đó trên snapshot `A` có `0` skill và qua cả hai thứ tự restore. |
| 3. Old binaries, old data, version fences | `holds` | Cột `approved_restore_epoch` nằm trong schema `policy v6` (`min_reader_version=6`). |
| 4. Every path to the same invariant | `fixed here` | Tất cả đường phục vụ (`prepare_task` mới + replay, `search_knowledge`, `get_artifact` Delivery/explicit/replay, `skill_patch`, `skill_pin`, `skill_activate` thường/recovery/replay) đều kiểm `is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)`. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Cập nhật `skill_block_reconcile_locks` và `restore_store` đều chạy tuần tự dưới writer lease đơn chủ ghi. |
| 6. Authority, identity and scope | `fixed here` | Approval `POLICY_CHANGE` chỉ mở khóa cho đúng `base_restore_epoch` đã ký trong `policy_change_subject_id`, không cấp phép cho snapshot khác đời. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Khi bất kỳ hàng nào mang `'locked'` hoặc `approved_restore_epoch != live_restore_epoch`, mọi đường đọc/mutation/activation fail closed trước khi đọc CAS. |
| 8. What actually left, and to whom | `holds` | `0` bytes CAS của skill bị đọc hay trả ra ngoài khi predicate khóa trả `True`. |
| 9. The world outside the daemon | `not applicable` | Đặc tả cổng khóa nội bộ daemon giữa `policy.db` và `store/restore_epoch.json` ở SP3-0. |
| 10. Evidence and oracles | `fixed here` | Có fixture `post_reconcile_store_restore_to_snapshot_b_relocks` (`approved_restore_epoch=1 != live_restore_epoch=2`) và hạng mục test trong SP3-2. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ hoàn toàn R6, §1.3, §3.2 bước (3), §3.6 mục 3, `o11-protocol-fixtures.json` và kế hoạch SP3-2. |

---

## R5-02 · P2 · Đồng bộ tên cổng `skill_block_reconcile_locks` trên crashpoint `skill_activate` trước commit

1. **Invariant.** Nhánh chạy bình thường, nhánh phục hồi trước commit và nhánh replay của `skill_activate` phải đọc cùng một predicate cổng DR (`is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)` trên `skill_block_reconcile_locks`), không tham chiếu tên cơ chế đã thay thế.
2. **Sibling sweep.**
   - `docs/design/sp3-restore-and-crash-matrix.md` §3 (`skill.activate.after_policy_before_head_commit`): thay `skill_revocation_reconcile_lock` bằng `not is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)` trên `skill_block_reconcile_locks`, nêu rõ dùng chung một điều kiện quyền & khóa DR cho activation thường, recovery trước commit và replay, và đóng grant với `reason='dr_lock_active'|...` nếu bị khóa (không cập nhật head).
   - `docs/design/sp3-restore-and-crash-matrix.md` §3 (`skill.activate.after_head_commit_before_grant_end`): giữ ranh giới tách biệt với nhánh trên — chỉ đóng `recovery_grant` khi `intent_id` đã có trong `applied_intents` ở cùng `restore_epoch`.
   - Quét toàn bộ `docs/design/sp3-restore-and-crash-matrix.md`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/notes/sp3-0-fixtures/*.json` và `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`: không còn bất kỳ tham chiếu nào tới tên cũ `skill_revocation_reconcile_lock`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Crash tại `after_policy_before_head_commit` phục hồi bằng chính `not is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)` trước khi cập nhật head. |
| 2. Restore, rollback and migration rewind | `holds` | Khi DR xảy ra giữa `after_policy_before_head_commit` và recovery (hoặc đổi snapshot làm lệch `approved_restore_epoch`), phục hồi đóng grant `reason='dr_lock_active'` hoặc `'store_epoch_changed'`, không cập nhật head. |
| 3. Old binaries, old data, version fences | `holds` | Tham chiếu thống nhất tới bảng `skill_block_reconcile_locks` trong `policy v6`. |
| 4. Every path to the same invariant | `fixed here` | Thống nhất đúng một predicate `is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)` cho activation thường, recovery trước commit và replay. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Recovery chạy đơn luồng khi mở kho dưới writer lease trước khi nhận yêu cầu mới. |
| 6. Authority, identity and scope | `holds` | Vẫn giữ song song các kiểm `grant.trust_generation`, `grant.expected_restore_epoch`, `signer_id`, `owner_id`/scope và quarantine. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Không còn tham chiếu mồ côi tới khóa tên cũ; đọc đúng bảng khóa DR duy nhất. |
| 8. What actually left, and to whom | `not applicable` | `skill_activate` chỉ chuyển trạng thái metadata/head nội bộ, không trả CAS blob cho tác tử. |
| 9. The world outside the daemon | `not applicable` | Không thay đổi ranh giới ngoài daemon. |
| 10. Evidence and oracles | `holds` | Danh mục crashpoint và kế hoạch SP3-2 đã liệt kê ca crash giữa kích hoạt và DR lock. |
| 11. The document agrees with itself | `fixed here` | Quét toàn bộ tài liệu SP3-0 active: zero occurrence của `skill_revocation_reconcile_lock`. |

---

## R5-03 · P2 · Fixture `prepare_task_dr_lock_examples` có handoff thật và cặp pre-DR → replay cùng khóa khi khóa DR bật

1. **Invariant.** Khi khóa DR đang hoạt động, `prepare_task` (bao gồm cả idempotent replay của yêu cầu từng đề cử skill trước DR) phải lọc sạch `skills=[]` và gắn `"skill_revocation_history_unknown"` trong khi vẫn giữ nguyên `task_id`/`delivery_id` và toàn bộ luồng `continuity`/handoff hợp lệ của SP2.
2. **Sibling sweep.**
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json` (`prepare_task_dr_lock_examples`): cấu trúc lại thành chuỗi 4 bước liên kết quanh cùng `shared_handoff_item` (`ho-synth-dr-01`) và cùng `idempotency_key` (`idem_prepare_dr_shared_01`):
     1. `pre_dr_request` + `pre_dr_initial_response`: trả `[sk-migration-check-01]` ở `skills` và `[ho-synth-dr-01]` ở `continuity` (`task-synth-dr-01`, `del-synth-dr-01`).
     2. `post_dr_locked_replay_same_key`: replay cùng `idem_prepare_dr_shared_01` sau DR → giữ nguyên `task-synth-dr-01` và `del-synth-dr-01`, **giữ nguyên `continuity: [ho-synth-dr-01]`**, **xóa `skills: []`** và thêm `"skill_revocation_history_unknown"` vào `degraded_codes`.
     3. `post_reconcile_unlocked_new_request`: yêu cầu mới sau mở khóa trả lại `[sk-migration-check-01]` và `[ho-synth-dr-01]`.
     4. `post_reconcile_store_restore_to_snapshot_b_relocks`: kiểm chứng khóa bật lại khi đổi sang snapshot B (`approved_restore_epoch=1 != live_restore_epoch=2`, `skills=[]`, `continuity=[ho-synth-dr-01]` giữ `revision_epoch=1` gốc của `ho-synth-dr-01`, `get_artifact` -> `capability_unavailable`, `0` lần đọc CAS).
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 (mục 2) & `docs/notes/2026-11-26-sp3-o11.md` §3.2 bước (3), §3.6 mục 3: đồng bộ mô tả replay `prepare_task` giữ `task_id`/`delivery_id` + `continuity` nhưng rút `skills=[]` và gắn `"skill_revocation_history_unknown"`.
   - Kiểm tra anh em khác trong `o11-protocol-fixtures.json` (`o11_degraded_examples`, `read_ack_contract_examples`): giữ nguyên cấu trúc độc lập và vẫn tách rõ `SkillReadAckInput` / `HandoffReadAckInput`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Yêu cầu trước DR đã bền ở `task_id`/`delivery_id`/`idem_prepare_dr_shared_01`; replay không ghi đè mất handoff hay tạo delivery trùng. |
| 2. Restore, rollback and migration rewind | `fixed here` | Chuỗi 4 bước bao phủ pre-DR → post-DR replay → post-reconcile unlock → post-reconcile `restore_store` khóa lại. |
| 3. Old binaries, old data, version fences | `holds` | Handoff `ho-synth-dr-01` giữ nguyên cấu trúc SP2 (`revision_epoch=1`, `kind="handoff"`). |
| 4. Every path to the same invariant | `fixed here` | Bao phủ cả replay cùng `idempotency_key` lẫn request mới và `get_artifact` sau khi khóa bật lại. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Fixture JSON hợp đồng giao thức tĩnh SP3-0. |
| 6. Authority, identity and scope | `holds` | Khóa DR không xóa nhầm quyền nhận `continuity`/handoff SP2 hợp lệ trong cùng workspace. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Không có đường nào làm lộ skill đã từng đề cử trước DR qua idempotent replay khi `is_skill_serving_blocked_by_dr_lock` là `True`. |
| 8. What actually left, and to whom | `fixed here` | `post_dr_locked_replay_same_key` và `post_reconcile_store_restore_to_snapshot_b_relocks` khẳng định `skills=[]` và `expected_cas_reads=0`. |
| 9. The world outside the daemon | `not applicable` | Fixture mức hợp đồng IPC daemon. |
| 10. Evidence and oracles | `fixed here` | Fixture nay trực tiếp phân biệt lỗi "xóa cả handoff khi khóa" và lỗi "quên lọc skill trên replay cùng khóa" bằng cặp mẫu liên kết cụ thể. |
| 11. The document agrees with itself | `fixed here` | Sửa đồng bộ `revision_epoch=1` cho `ho-synth-dr-01` xuyên suốt cả 4 bước và khớp với R6, §3.2, §3.6. |
