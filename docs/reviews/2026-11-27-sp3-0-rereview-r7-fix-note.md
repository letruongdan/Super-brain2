# Fix Note · Re-review SP3-0 Vòng 7 (R7-01..R7-02)

**Tham chiếu báo cáo review:** [2026-11-27-sp3-0-rereview-r7.md](2026-11-27-sp3-0-rereview-r7.md)  
**Baseline đối chiếu SP2-5:** `855bb8bef0260cca4992fe38630bd60643ad17f6` (`_maintenance_adapter.py:441–469`, `handoff_service.py:598–611`, `handoffs.py:399–451`) và `schemas/mcp-tools-v2.json`.  
**Phạm vi sửa:** `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`, `docs/design/sp3-restore-and-crash-matrix.md`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`. Không chỉnh sửa `src/`, `tests/`, `schemas/`, `scripts/` hay `.verification/task9-seal.json`.

---

## R7-01 · P2 · Tách bạch `revision_epoch` bất biến, `store/restore_epoch.json` và `policy.trust_generation` trong fixture DR

1. **Invariant.** Mọi fixture và kịch bản kiểm thử restore phải phân biệt rõ ba bộ đếm độc lập: `revision_epoch` bất biến gắn tại thời điểm commit revision, `live_restore_epoch` trong `store/restore_epoch.json` chỉ tiến khi `restore_store`, và `trust_generation` trong `policy.db` tiến khi `restore_policy`; không gán bước restore riêng `policy.db` làm đổi `restore_epoch` và không giả định bước nhảy cố định `+1`.
2. **Sibling sweep.**
   - Đối chiếu `855bb8b:src/superbrain/storage/_maintenance_adapter.py:441–469`: sau `restore_policy(..., allow_corrupt_live=True)`, `re_epoch` đọc lại nguyên `read_restore_epoch(root, ...)` từ kho chính đang sống; chỉ `trust_generation` tiến (`TG1 > TG0`).
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json` (`prepare_task_dr_lock_examples`):
     - Đồng bộ trạng thái khởi đầu thực tế `E0 = 0`, `TG0 = 1`: cả `ho-synth-dr-01` lẫn `sk-migration-check-01` commit ở `revision_epoch = 0` khớp với `handoff_live.fence.restore_epoch = 0` (`pre_dr_initial_case`).
     - Sau bước DR `restore_policy(..., allow_corrupt_live=True)` (`post_dr_locked_replay_same_key` và `post_dr_locked_without_task_or_snapshot_sp2_behavior`): `policy.trust_generation` tiến (`TG1 > TG0`), `skill_block_reconcile_locks` mở ở `state='locked'`, còn `handoff_live.fence.restore_epoch` giữ nguyên **`E0 = 0`**.
     - Sau `reconcile_skill_blocks` (`post_reconcile_unlocked_new_request`): `approved_restore_epoch = E0 = 0` khớp `live_restore_epoch = E0 = 0`.
     - Chỉ tại bước `restore_store` sang snapshot `B` (`post_reconcile_store_restore_to_snapshot_b_relocks`): `handoff_live.fence.restore_epoch` mới tiến sang `E1 > E0` (minh họa `1`), trong khi `ho-synth-dr-01` giữ nguyên `revision_epoch = E0 = 0` lúc commit. Ghi rõ trong `seeded_preconditions.epoch_lifecycle_note` và `oracle_assertions.epoch_relation` rằng test tích hợp lấy giá trị `E0`/`E1` thực tế từ kết quả setup và `restore_store`, không giả định bước nhảy cố định `+1`.
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 mục 2: bổ sung câu nhắc rõ theo §5.7/§7.4 rằng `restore_policy` riêng tăng `trust_generation` và không đổi `store/restore_epoch.json`; chỉ `restore_store` tăng `live_restore_epoch`.
   - Kiểm tra các fixture anh em trong `o11-protocol-fixtures.json` (`submit_episode_disjoint_results`, `get_artifact_skill_examples`, `read_ack_contract_examples`) và `o5-selector-corpus.json` (`q12a`/`q12b`): tất cả khớp nhất quán (mặc định `revision_epoch=0`, trừ các ca mô phỏng rõ đã có `restore_store` giữa epoch 1 và 2).
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Không thay đổi trình tự staging/commit của `restore_policy` và `restore_store`. |
| 2. Restore, rollback and migration rewind | `fixed here` | Tách đúng `restore_policy` (tăng `trust_generation`, giữ `E0`) khỏi `restore_store` (tăng `E1 > E0`) và giữ `revision_epoch = E0` bất biến trên ref đã commit. |
| 3. Old binaries, old data, version fences | `holds` | Toàn bộ 5 request và 3 response SP2 của `prepare_task_dr_lock_examples` vẫn qua `Draft202012Validator` của `schemas/mcp-tools-v2.json`. |
| 4. Every path to the same invariant | `fixed here` | Kiểm đồng bộ qua cả 5 bước: pre-DR (`E0`), post-DR replay (`E0`, `TG1 > TG0`), post-DR không task/snapshot (`E0`), post-reconcile unlock (`approved=E0`), và post-`restore_store` relock (`E1 > E0`). |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Fixture và đặc tả tĩnh SP3-0. |
| 6. Authority, identity and scope | `holds` | Khóa DR vẫn ràng buộc cả `trust_generation` (khi duyệt `POLICY_CHANGE`) lẫn `approved_restore_epoch == live_restore_epoch` (khi phục vụ skill). |
| 7. Fail closed at limits and on the unknown | `holds` | Bất kỳ sai khác `approved_restore_epoch != live_restore_epoch` nào (bất kể bước nhảy) đều kích hoạt lại khóa DR. |
| 8. What actually left, and to whom | `holds` | Không phát sinh trường thừa hay rò rỉ dữ liệu ngoài wire. |
| 9. The world outside the daemon | `not applicable` | Chỉ sửa phạm vi lưu trữ/fixture nội bộ daemon. |
| 10. Evidence and oracles | `fixed here` | Fixture nay khớp 100% đường tạo giá trị sản phẩm (`_maintenance_adapter.py:441–469`) và oracle kiểm `E1 > E0` theo giá trị trả về thực tế thay vì giả định `+1`. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ giữa `o11-protocol-fixtures.json`, `sp3-restore-and-crash-matrix.md` R6, và §5.7/§7.4/§8.8 của spec rev 22. |

---

## R7-02 · P2 · Tách bạch đếm lượt đọc CAS ở nhánh/holder skill khỏi đường dựng handoff L0 của SP2

1. **Invariant.** Khi khóa DR chặn phục vụ skill nhưng vẫn giữ phần `continuity`/handoff hợp lệ trong `prepare_task`, oracle phải khẳng định `0` lần đọc CAS từ nhánh/holder skill (cho phép SP2 dựng handoff L0 từ blob handoff đủ quyền, kể cả khi blob trùng digest giữa hai holder), trong khi vẫn khẳng định `0` lần đọc CAS tổng cho các lệnh đọc/mutation skill bị chặn chạy riêng.
2. **Sibling sweep.**
   - Đối chiếu `855bb8b:src/superbrain/application/handoff_service.py:598–611` và `src/superbrain/storage/handoffs.py:399–451` (`_render_l0_row`): SP2 đọc CAS cho `goal_ref` (`goal_hid`) và `agent_ref` (`agent_hid`) sau kiểm policy để render summary handoff L0 trong `prepare_task`.
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json` (`prepare_task_dr_lock_examples`):
     - `post_dr_locked_replay_same_key` và `post_reconcile_store_restore_to_snapshot_b_relocks` (đều trả `continuity=[ho-synth-dr-01]`): thay `expected_cas_reads: 0` bằng `expected_skill_cas_reads: 0`, `handoff_cas_reads_allowed: true`, ghi rõ `cas_read_accounting_scope` đo theo đường phục vụ skill / `holder_id` của skill (tránh báo sai khi holder handoff và holder skill chia sẻ blob digest), đồng thời giữ riêng `standalone_skill_get_artifact_expected_error_code: "capability_unavailable"` và `standalone_skill_get_artifact_expected_total_cas_reads: 0`.
     - `post_dr_locked_without_task_or_snapshot_sp2_behavior` (`continuity=[]`, không có handoff cần dựng): giữ rõ cả `expected_skill_cas_reads: 0` lẫn `expected_total_cas_reads: 0`.
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 mục 2 và `docs/notes/2026-11-26-sp3-o11.md` §3.2 bước (3): làm rõ cùng ranh giới giữa `prepare_task` (`0` lần đọc CAS ở nhánh/holder skill, cho phép SP2 đọc blob handoff hợp lệ) và các gọi skill riêng lẻ (`get_artifact`, `search_knowledge`, `skill_patch`, `skill_pin`, `skill_activate` — `0` lần đọc CAS tổng).
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Không ảnh hưởng trình tự bền hóa hay recovery. |
| 2. Restore, rollback and migration rewind | `holds` | Quy tắc áp dụng đồng nhất cả ngay sau DR `restore_policy` lẫn sau `restore_store` đổi sang snapshot B. |
| 3. Old binaries, old data, version fences | `holds` | Không sửa schema hay wire contract SP2. |
| 4. Every path to the same invariant | `fixed here` | Phân định rạch ròi đường kết hợp (`prepare_task` có handoff), đường không có handoff (`prepare_task` mới không task/snapshot) và đường skill riêng lẻ (`get_artifact`, `search_knowledge`, mutation/activation). |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Đặc tả oracle kiểm thử tĩnh ở SP3-0. |
| 6. Authority, identity and scope | `holds` | Đường dựng handoff SP2 vẫn kiểm đầy đủ policy/ACL hiện hành trên từng blob handoff (`_check_blob_status`). |
| 7. Fail closed at limits and on the unknown | `holds` | Nhánh skill vẫn fail closed trước mọi lần đọc CAS skill khi khóa DR đang bật. |
| 8. What actually left, and to whom | `fixed here` | Đảm bảo không có byte CAS skill nào được đọc hay lộ qua `prepare_task` hoặc `get_artifact`, đồng thời không chặn nhầm handoff hợp lệ của cùng principal/task. |
| 9. The world outside the daemon | `not applicable` | Nội bộ ranh giới đọc CAS của daemon. |
| 10. Evidence and oracles | `fixed here` | Loại bỏ xung đột giả giữa `expected_cas_reads=0` và handoff L0 có `goal=...`; đo theo nhánh/holder skill để xử lý cả ca chia sẻ digest giữa holder handoff và holder skill, và giữ `0` lần đọc CAS tổng cho `get_artifact` skill chạy riêng. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ câu chữ về đếm đọc CAS giữa `o11-protocol-fixtures.json`, `sp3-restore-and-crash-matrix.md` R6 và `2026-11-26-sp3-o11.md` §3.2. |
