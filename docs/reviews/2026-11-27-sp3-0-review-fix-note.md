# Fix Note · Review độc lập SP3-0 (F1–F6)

**Tham chiếu báo cáo review:** [2026-11-27-sp3-0-independent-review.md](2026-11-27-sp3-0-independent-review.md)  
**Phạm vi sửa:** Toàn bộ tài liệu thiết kế & fixture SP3-0 (`docs/design/sp3-restore-and-crash-matrix.md`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/notes/sp3-0-fixtures/{o11-protocol-fixtures.json,o5-selector-corpus.json}`, `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`). Không chỉnh sửa `src/`, `tests/`, `schemas/`, `scripts/` hay `.verification/task9-seal.json`.

---

## F1 · P1 · Hiệu lực quarantine sau restore policy (§5.7)

1. **Invariant.** Trạng thái policy hiện hành được đánh giá đồng nhất ngay từ lần đọc đầu tiên và mọi lần replay sau restore mà không cần job đối soát, đồng thời phân tách quarantine có thể gỡ theo danh sách preview đã duyệt khỏi tombstone đã giải phóng holder.
2. **Sibling sweep.**
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6: đã tách rõ (1) `policy.quarantine` (đánh giá động trực tiếp từ `policy.is_quarantined(digest)` trên `policy.db` sống, áp dụng cho restore riêng `store/`, restore riêng `policy.db` với `removed_quarantines` trong preview đã duyệt, và restore cả 2 kho theo cả 2 thứ tự `store→policy` / `policy→store`, kiểm trên cả đọc tường minh, Delivery và replay) và (2) `policy.tombstone` + `cas.release` (holder đã release trong `brain.db` không phục sinh; holder hết hạn được stage + drain trước khi mở lại). Đã ghi rõ `trust_generation` chỉ vô hiệu hóa approval/nonce cũ, không quyết định quarantine.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 & §3.2 (hàng `quarantined` và `revoked`): đã bổ sung quy tắc cấm lưu cờ `quarantined` bất biến trong `brain.db`, bắt buộc đánh giá động qua `policy.is_quarantined(digest)` ở mọi đường đọc/chọn/replay.
   - Đã kiểm tra lại `src/superbrain/storage/_policy_restore.py` (`preview_policy_restore` trả `removed_quarantines`), `src/superbrain/storage/cas.py` (`read_held_blob_or_none` kiểm `policy.is_quarantined`) và `src/superbrain/storage/handoffs.py` (`_check_blob_status`): cơ chế kernel SP1/SP2 hiện hành đã khớp bất biến này.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Không thay đổi thứ tự `pending_restore_tombstones.json` / swap trong SP3-0. |
| 2. Restore, rollback and migration rewind | `fixed here` | R6 tách bạch quarantine (theo `policy.db` hiện hành và preview `removed_quarantines`) khỏi tombstone (`cas.release` + `reconcile_policy`), phủ cả 2 thứ tự restore hai kho. |
| 3. Old binaries, old data, version fences | `holds` | Bảng version fence `store v9` giữ nguyên trong R7 & §2 của ma trận restore. |
| 4. Every path to the same invariant | `fixed here` | Kiểm chéo trên đọc tường minh, nạp Delivery, `prepare_task`, `search_knowledge` và replay ngay sau restore. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Chỉ sửa đặc tả/ma trận tĩnh ở SP3-0. |
| 6. Authority, identity and scope | `fixed here` | Tách vai trò của `trust_generation` (chỉ vô hiệu hóa approval/nonce) khỏi tập `quarantine` có hiệu lực trong `policy.db`. |
| 7. Fail closed at limits and on the unknown | `holds` | Quarantine vẫn fail-closed cho mọi bản ghi còn nằm trong `policy.db` sau restore. |
| 8. What actually left, and to whom | `holds` | Phản hồi `redacted` không trả bytes CAS. |
| 9. The world outside the daemon | `not applicable` | Không thay đổi boundary file ngoài daemon. |
| 10. Evidence and oracles | `fixed here` | R6 nêu rõ các ca kiểm định cần thiết ở SP3-2/SP3-4 (đọc tường minh, Delivery, replay sau cả 2 thứ tự restore). |
| 11. The document agrees with itself | `fixed here` | Đồng bộ §5.7 của spec rev 22 với R6 và bảng trạng thái §3.2 trong `2026-11-26-sp3-o11.md`. |

---

## F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống (§8.8)

1. **Invariant.** Khi restore thiếu kho sống để đối chiếu, toàn bộ trạng thái ghim và dấu mất pin cũ phải được xóa sạch về trạng thái chưa ghim bất kể snapshot có chứa pin hợp lệ hay không.
2. **Sibling sweep.**
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R5: sửa dứt khoát thành xóa/vô hiệu hóa mọi `skill_pins` và dấu mất pin cũ trong snapshot khi `live_db_path is None`, không bật `skill_pin_lost`, và yêu cầu kiểm `prepare_task` + Delivery `get_artifact` lẫn ca restore lặp.
   - `docs/notes/2026-11-26-sp3-o11.md` §3.5: đồng bộ câu chữ tương ứng với R5 và §8.8 dòng 825.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 (`_restore_epoch.py` seam): giữ ghi chú truyền `live_db_path: Path | None = None` vào `RestoreStageHook.on_stage_store` để SP3-2 xử lý cả nhánh `None`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Thay đổi trạng thái pin thực hiện trên `staged_db` trước `READY` và swap. |
| 2. Restore, rollback and migration rewind | `fixed here` | R5 và §3.5 xóa cả pin hợp lệ lẫn dấu mất pin cũ trong snapshot khi thiếu kho sống, gồm cả restore lặp. |
| 3. Old binaries, old data, version fences | `holds` | Không thay đổi contract migration `store v9`. |
| 4. Every path to the same invariant | `fixed here` | Đồng bộ hành vi sau công bố trên cả `prepare_task` (chọn `project→owner`, không báo `skill_pin_lost`) và `get_artifact(delivery_id=...)`. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Chỉ sửa thiết kế SP3-0. |
| 6. Authority, identity and scope | `holds` | Fallback vẫn giữ cô lập `project` theo `repo_id` và mặc định `owner`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Khi thiếu kho sống (trạng thái pin cũ không thể xác minh), không tin cậy pin trong snapshot cũ mà đưa về chưa ghim. |
| 8. What actually left, and to whom | `not applicable` | Không xuất dữ liệu ra ngoài. |
| 9. The world outside the daemon | `not applicable` | Chỉ trong `store/`. |
| 10. Evidence and oracles | `fixed here` | Bổ sung ca snapshot có pin hợp lệ + dấu mất pin cũ + restore lặp ở R5. |
| 11. The document agrees with itself | `fixed here` | R5 và §3.5 khớp hoàn toàn §8.8 dòng 825. |

---

## F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11

1. **Invariant.** Phép đo tiền triển khai chỉ dựa trên cơ chế và tín hiệu có sẵn ở baseline đã ghim, đồng thời tách biệt hoàn toàn với tín hiệu giao thức của các bước triển khai kế tiếp.
2. **Sibling sweep.**
   - `docs/notes/2026-11-26-sp3-o11.md` §2.1 & §2.2: sửa giao thức O11a (tách `write_attempted` vs `write_succeeded` qua vùng xuất thử cô lập `.o11_trial/skills/<slug>/SKILL.md` trên `repo-x` tiền SP3-1, giữ cả lượt `no_opportunity` và lượt `missed`) và O11b (dùng chính skill văn bản sạch do harness 1 tạo ở O11a để thử với harness 2 ở `repo-x` và `repo-y`; tách `content_received_evidence`, `declared_applied`, `observed_behavior`; ghi `mcp_read_ack="not_available_pre_sp3_mcp"` thay vì giả định `ReadAck` MCP trước SP3-4/5; giữ `o11b-sample-skill/SKILL.md` làm fixture mẫu định dạng/dự phòng).
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: nâng lên `sp3-0-o11-v2`, sửa instruction text, `o11a_protocol`, `o11b_protocol`, `o11c_window_template` đồng bộ với tài liệu.
   - `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`: giữ SP3-0 O11 ở `not_run` chờ quyền §17.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `not applicable` | Giao thức thực nghiệm O11 tiền SP3-1 không sửa DB/runtime. |
| 4. Every path to the same invariant | `fixed here` | Cả tài liệu `2026-11-26-sp3-o11.md` và `o11-protocol-fixtures.json` đều bỏ phụ thuộc vào `submit_episode`/`ReadAck` SP3. |
| 5–6. Concurrency, Authority | `not applicable` | Chạy thử cô lập trên repo nháp tổng hợp sau khi được cấp quyền §17. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Không gắn `ReadAck` khi chưa có giao thức xác nhận (`mcp_read_ack="not_available_pre_sp3_mcp"`). |
| 8. What actually left, and to whom | `fixed here` | Tách rõ dữ liệu harness 1 tạo và đưa sang harness 2 trong thử nghiệm nội dung được phép, giữ riêng ca bảo mật SP3-4. |
| 9. The world outside the daemon | `holds` | Vùng xuất `.o11_trial/` nằm cô lập trong repo nháp thử nghiệm, không chạm thư mục skill thật của harness hay brain store. |
| 10. Evidence and oracles | `fixed here` | Phân biệt `write_attempted` vs `write_succeeded`, giữ lượt không có cơ hội và lượt bỏ lỡ, và tách rõ 3 tín hiệu ở O11b. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ giữa §2 của `2026-11-26-sp3-o11.md` và `o11-protocol-fixtures.json`. |

---

## F4 · P2 · Hình dạng wire khi tắt `manual_submission` (§8.11)

1. **Invariant.** Nhánh bị chặn bởi `manual_submission=false` phát ra đúng một hình dạng wire tối thiểu gồm duy nhất `skill_status="not_stored_policy"` và bảo toàn nguyên vẹn kết quả đó qua replay idempotent bất kể trạng thái cờ về sau.
2. **Sibling sweep.**
   - `docs/notes/2026-11-26-sp3-o11.md` §3.6 nhánh 5 (`SubmitEpisodeSkillNotStoredPolicyResult`): bỏ `episode_id`, `evidence_ids`, `candidate_lesson_id`; khóa `required: ["skill_status"]`, `additionalProperties: false` với duy nhất `skill_status: "not_stored_policy"` cho cả `skill_draft`, `skill_patch` và `skill_pin`, kèm quy tắc replay sau khi bật lại cờ và từ chối payload thừa.
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: sửa `not_stored_policy` thành `{"skill_status": "not_stored_policy"}` và bổ sung `invalid_not_stored_policy_extra_fields` gồm các ca chứa `episode_id`/`evidence_ids`, `skill_ref`, và `pin_before`/`pin_after`.
   - Kiểm lại nhánh 3 & 4 trong §3.6 (`stored`/`pending_approval` và `pin_changed`): giữ nguyên hình dạng rời theo §8.11 dòng 930–931.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `not applicable` | Đặc tả hình dạng wire SP3-1 ở SP3-0. |
| 4. Every path to the same invariant | `fixed here` | Áp dụng đồng nhất cho `skill_draft`, `skill_patch`, `skill_pin` và replay cùng `idempotency_key` (kể cả sau đổi cờ). |
| 5–6. Concurrency, Authority | `holds` | Không ghi Episode/revision/pin khi `manual_submission=false`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | `additionalProperties: false` từ chối mọi trường thừa (`invalid_not_stored_policy_extra_fields`). |
| 8–9. Exposure, World outside | `not applicable` | Chỉ định nghĩa wire JSON. |
| 10. Evidence and oracles | `fixed here` | Fixture có cả ca dương tối thiểu và 3 ca phủ định chứa trường thừa. |
| 11. The document agrees with itself | `fixed here` | Khớp §8.11 dòng 932 và plan SP3-3. |

---

## F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc

1. **Invariant.** Với mỗi cặp `(trạng thái revision, trạng thái binding/scope/pin)` xác định, lần đọc đầu tiên và mọi lần replay phải đi qua cùng thứ tự kiểm tra trước khi chạm CAS và trả về đúng một kết quả duy nhất.
2. **Sibling sweep.**
   - `docs/notes/2026-11-26-sp3-o11.md` §3.2: bổ sung thứ tự ưu tiên 5 bước trước khi đọc CAS (1. binding/scope/epoch/membership → `not_found`; 2. `pending_approval`/`rejected` → `not_found`; 3. `quarantined`/`revoked` trên binding hợp lệ → `GetArtifactRedactedResult(status="redacted", reason=..., resources=[])` cho **cả** Delivery và Explicit; 4. Delivery sau đổi pin hoặc `dormant` → `GetArtifactNoLongerEligibleResult(status="no_longer_eligible", reason="pin_changed"|"not_eligible")`; 5. Explicit cho `dormant` khi ACL hợp lệ và chưa revoke/quarantine → chốt dứt khoát `GetArtifactOkResult(read_mode="explicit")`, bỏ hết câu chữ lửng).
   - `docs/notes/sp3-0-fixtures/o11-protocol-fixtures.json`: thêm `revoked_on_valid_delivery_result` và `dormant_on_valid_delivery_result`.
   - Kiểm lại §3.5 (`SkillPin`): khớp hoàn toàn với bước (4) & (5).
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `holds` | Phối hợp với R1/R2 (`revision_epoch` sai → `not_found`) và R6 (`quarantined` đọc trực tiếp `policy.db`). |
| 4. Every path to the same invariant | `fixed here` | Lập thứ tự 5 bước dùng chung cho `prepare_task`, `search_knowledge`, `get_artifact(delivery)`, `get_artifact(explicit)` và replay. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Bảng trạng thái thiết kế SP3-0. |
| 6. Authority, identity and scope | `fixed here` | Binding/ACL kiểm ở bước 1 trước bước 3, nên repo sai quyền không đọc được cả `redacted` của repo khác. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Mọi nhánh từ chối/redacted/no_longer_eligible đều chốt trước bước đọc CAS. |
| 8. What actually left, and to whom | `holds` | `redacted` trả `resources=[]` và không đọc CAS. |
| 9. The world outside the daemon | `not applicable` | Nằm trong ranh giới MCP daemon. |
| 10. Evidence and oracles | `fixed here` | Bổ sung fixture mẫu cho `revoked` trên Delivery và `dormant` trên Delivery; SP3-4 đặt spy CAS xác nhận không đọc blob ở các nhánh từ chối. |
| 11. The document agrees with itself | `fixed here` | Loại bỏ mọi ô bảng có 2 phương án ("hoặc" / câu hỏi mở); khớp §8.6, §8.8, §8.11 và ca 86, 99, 100. |

---

## F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn

1. **Invariant.** Mọi ca kiểm thử ngưỡng của bộ chọn phải bắt buộc cả phần được giữ lại lẫn phần bị loại do vượt ngưỡng, đồng thời phản ánh đúng ngân sách dùng chung giữa các loại đối tượng đủ điều kiện.
2. **Sibling sweep.**
   - `docs/notes/sp3-0-fixtures/o5-selector-corpus.json` (`sp3-0-o5-v2`):
     - Bổ sung `48` synthetic `lessons` (`42` đủ điều kiện trên harness cơ bản + `6` decoys) dùng chung ngân sách token với `60` `skills` (`41` đủ điều kiện + `19` decoys).
     - Siết `q09-o5-top10-cap`: yêu cầu `min_returned_skills=10`, `max_returned_skills=10`, `min_returned_lessons=10`, `max_returned_lessons=10` kèm `must_include` và `must_include_lessons` khác rỗng + `must_exclude` / `must_exclude_lessons`.
     - Thay `q10-tight-budget` bằng cặp biên chính xác `q10a-budget-exact-fit` (`context_budget_tokens = exact_fit_tokens = ceil((B_skill + B_lesson)/4)`, phải trả về cả `sk-utf8-budget-vi` lẫn `ls-utf8-budget-vi`, `expected_truncated=false`) và `q10b-budget-one-unit-short` (`context_budget_tokens = exact_fit_tokens - 1`, bắt buộc giữ nguyên `sk-utf8-budget-vi` và loại nguyên `ls-utf8-budget-vi`, `expected_truncated=true`).
     - Thêm `q11-pre-scoring-candidate-cap` kiểm trần ứng viên trước khi chấm điểm (`40` skill / `40` lesson khi có `41` skill & `42` lesson đủ điều kiện) cùng `min_returned_skills=10`, `min_returned_lessons=10` và `must_include*` khác rỗng.
   - Kiểm lại `docs/notes/2026-11-26-sp3-o11.md` §3.8: đã mô tả đúng ngân sách `4,000` token dùng chung `utf8-byte-v1`, trần ứng viên `40/40` và trần trả về `10/10`.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–6. Crash..Authority | `holds` | Corpus vẫn có các decoy sai repo, `pending_approval`, `dormant`, `quarantined`, `revoked` và lệch capability. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Cặp `q10a` / `q10b` đo đúng ngưỡng `B` và `B - 1` trên tổng UTF-8 byte dùng chung skill + lesson; `q11` kiểm trần ứng viên `40/40` trước khi chấm điểm. |
| 8–9. Exposure, World outside | `holds` | 100% dữ liệu tổng hợp sạch, không đường dẫn thật hay secret. |
| 10. Evidence and oracles | `fixed here` | Không còn ca giới hạn nào có `must_include` rỗng; mọi ca đều yêu cầu tối thiểu phần tử hợp lệ được trả về (kèm positive twin cho từng ca từ chối). |
| 11. The document agrees with itself | `fixed here` | Corpus O5 nay có cả `skills` và `lessons` khớp với bảng tham số O5 (`40/40`, `10/10`, `4,000` token). |

---

## Kiểm tra phần mới sửa & trạng thái đồng bộ SP2-5

- Cập nhật tham chiếu đầu nhánh `sp2-5-adapters-m1` từ `6cba78a95c3a22cbdec5997e479f4cdbf659fb08` lên `ab2c488307d5397e752a01c14e6da9abedfbc94c` trong `2026-11-26-sp3-o11.md` và `2026-11-26-sp3-skill-loop.md`, vẫn giữ nguyên ghi chú rằng baseline tích hợp cuối SP2, reseal và M1 cần receipt xác nhận trên đúng SHA trước khi khóa plan SP3.
- Đề nghị reviewer ở vòng re-review nêu rõ cho mỗi finding mới (nếu có): **invariant**, **lens** và **biến thể lân cận** sẽ kiểm tiếp.
