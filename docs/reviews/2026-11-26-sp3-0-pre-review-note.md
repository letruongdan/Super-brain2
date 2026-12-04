# SP3-0 Pre-Review Note (11-Lens Check)

**Phạm vi:** Giai đoạn chuẩn bị **SP3-0** (O11 protocol, đề xuất quyết định §19, ma trận restore/version-fence/crash, fixture sạch & corpus O5, và ghim tham chiếu SP2) trên worktree `sp3_skill_loop` tại `5f73a0a1922eca8eefa4b2b8544dd554a0327984`.  
**Bất biến seal:** Không có file nào thuộc `.verification/task9-seal.json`, `schemas/`, `src/`, `tests/`, `scripts/`, hoặc `docs/design/sp1-crash-table.md` bị chỉnh sửa trong SP3-0.

---

## 1. Bảng kiểm 11 Lens (`skills/review-lens/SKILL.md`)

| Lens | Trạng thái | Phân tích đối chiếu trên thiết kế & đầu ra SP3-0 |
|---|---|---|
| **1. Crash between two durable steps** | `holds` (design documented) | `docs/design/sp3-restore-and-crash-matrix.md` §3 định nghĩa rõ 4 điểm cắt SP3-2/3 (`skill.after_cas_stage_before_commit`, `skill.after_commit_before_ack`, `skill.activate.after_policy_before_head_commit`, `restoring.store.after_pin_loss_stage`), phân biệt intent/staging với commit và replay idempotency. Chưa đăng ký vào `KNOWN_CRASHPOINTS` hay `sp1-crash-table.md` ở SP3-0 để giữ nguyên seal. |
| **2. Restore, rollback and migration rewind state** | `holds` (design documented; seam flagged) | `SkillRef` gắn chặt `revision_epoch` lấy từ `restore_epoch`; `docs/design/sp3-restore-and-crash-matrix.md` §1 phủ đủ `store` riêng, `policy` riêng, cả 2 theo 2 thứ tự, restore lặp trước khi xử lý dấu mất pin, restore sau khi đã xác nhận, thiếu kho sống, và migrate sau restore. Đã chỉ rõ seam cần mở rộng ở SP3-2: truyền `live_db_path: Path | None = None` vào `RestoreStageHook.on_stage_store` trong `src/superbrain/storage/_restore_epoch.py`. |
| **3. Old binaries, old data, version fences** | `holds` (design documented) | SP3-2 thêm `STORE_V9_MIGRATION(to_version=9, min_reader_version=9)` nối tiếp sau `STORE_V8_MIGRATION` của SP2-4 (`c294ee1`), và giữ quy tắc bump `POLICY_V6_MIGRATION(6, 6)` nếu thêm `EntryKind` policy mới. Đã lập ma trận từ chối cả startup thường lẫn lệnh bảo trì ở `sp3-restore-and-crash-matrix.md` §2. |
| **4. Every path to the same invariant** | `holds` | Bảng trạng thái 6 mức trong `2026-11-26-sp3-o11.md` §3.2 định rõ hành vi nhất quán qua đủ 8 đường (`prepare_task`, `search_knowledge`, `get_artifact(delivery)`, `get_artifact(explicit)`, `skill_patch`, `adopt`/`skill_pin`, `skill_activate`, replay). Đã chỉ rõ cả rule `blocked_by_policy` không có `material_refs` ở `skill_review`. |
| **5. Concurrency, shutdown and cutoffs** | `not applicable` | SP3-0 chỉ xuất tài liệu và fixture tĩnh, chưa triển khai lock/worker runtime; ràng buộc latency `< 50 ms` cho bộ chọn local đã được ghim rõ trong `o5-selector-corpus.json` và §3.8 cho SP3-4. |
| **6. Authority, identity and scope** | `holds` | Server đóng cứng `source="agent_reported"`, bỏ qua `client_risk_hint` của client, lọc phạm vi trước mọi thao tác `base_ref`/`variant_of`/`similar_skill_refs`/selector/CAS, và đã chỉ rõ seam mở rộng `ApprovalMessage` ở SP3-3 để ghim đủ `SkillRef` (`skill_id, revision_epoch, revision, digest`) + `target_scope` + closure qua manifest digest trong `resource_digests`. |
| **7. Fail closed at limits and on the unknown** | `holds` | Mọi giới hạn UTF-8/count ở §3.1 đều ghi rõ đơn vị, mã lỗi (`invalid_input`/`unsafe_path`), ca đạt và ca quá 1 đơn vị; phân loại rủi ro script/lệnh gián tiếp ở §3.3 và luật nội dung riêng `P1`–`P5` ở §3.7 fail-closed; các lượt đo host thật chưa chạy được ghi `not_run` (không giả lập dữ liệu). |
| **8. What actually left, and to whom** | `holds` | Mọi fixture trong `docs/notes/sp3-0-fixtures/` là dữ liệu tổng hợp sạch (0 path thật, 0 secret, 0 transcript người dùng); luật `P1`–`P5` chỉ xuất mã quy tắc tĩnh; bảng usage tách rạch ròi 5 mức (`nominated`, `served_only`, `read_ack`, `declared_applied`, `observed_behavior`). |
| **9. The world outside the daemon** | `holds` | Khẳng định không ghi/sửa/xóa file trong thư mục skill của harness (tái sử dụng `assert_not_skill_or_internal_target` ở `core/proposals.py`), và tách rạch ròi thử nghiệm nội dung O11b trên fixture dùng chung khỏi ca cô lập bảo mật repo X/Y ở SP3-4. |
| **10. Evidence and oracles** | `holds` | Mọi SHA, schema digest và trạng thái bằng chứng SP2-4/SP2-5/M1 được ghi đúng theo dữ liệu đo được; O11a/b/c giữ trạng thái `not_run`; mỗi giới hạn và từng truy vấn O5 có cả ca dương tính (`must_include`) và ca âm tính (`must_exclude`). |
| **11. The document agrees with itself** | `fixed here` | Đã đối chiếu chéo `2026-11-26-sp3-skill-loop.md`, `2026-11-26-sp3-o11.md`, `sp3-restore-and-crash-matrix.md` và các JSON fixture: đồng bộ 5 nhánh rời của `SubmitEpisodeResult` theo §8.11, nhánh `skill_review` cấm `material_refs` khi `blocked_by_policy`, cùng trạng thái `dự thảo` trước khi mở SP3-1. |

---

## 2. Điều kiện chưa thể xác minh / Chặn trước khi chuyển sang SP3-1

Theo yêu cầu cuối bản kế hoạch `2026-11-26-sp3-skill-loop.md`:

1. **Thực nghiệm host thật O11a / O11b / O11c (`not_run`):** Cần phạm vi và quyền chạy host thật + mẫu công việc 7 ngày được chủ dự án phê duyệt theo §17 trước khi chốt các thông số gắn dấu `provisional_pending_o11` (ngưỡng gộp trùng `0.35`, tham số BM25 `k1/b`, xác nhận ngưỡng `10/10` và `4,000` token).
2. **Baseline tích hợp cuối của SP2:** Nhánh `sp2-5-adapters-m1` (`6cba78a`) đang chờ re-review độc lập, reseal, diễn tập M1 cuối và ghép với `main` (`ea38307`). Phải rebase/merge `sp3_skill_loop` lên baseline SP2 cuối đã đóng trước khi bắt đầu SP3-1.
3. **Duyệt §19 & kế hoạch triển khai:** Cần reviewer độc lập và chủ dự án duyệt bảng quyết định §19 trong `docs/notes/2026-11-26-sp3-o11.md` và nâng trạng thái plan từ `dự thảo` lên bản khóa triển khai.

---

## 3. Yêu cầu dành cho Reviewer độc lập

Khi review hồ sơ SP3-0 này, đề nghị reviewer ghi rõ cho **mỗi finding**:
1. **Invariant** bị vi phạm (một câu tổng quát, không chỉ nêu ví dụ cụ thể);
2. **Lens** tương ứng trong 11 lens;
3. **Các biến thể lân cận** sẽ kiểm tra ở vòng kế tiếp (adjacent variants).
