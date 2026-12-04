# Fix Note · Re-review SP3-0 Vòng 2 (R2-01..R2-05)

**Tham chiếu báo cáo review:** [2026-11-27-sp3-0-rereview-r2.md](2026-11-27-sp3-0-rereview-r2.md)  
**Phạm vi sửa:** `docs/design/sp3-restore-and-crash-matrix.md`, `docs/notes/2026-11-26-sp3-o11.md`, `docs/notes/sp3-0-fixtures/o5-selector-corpus.json`, `docs/superpowers/plans/2026-11-26-sp3-skill-loop.md`. Không chỉnh sửa `src/`, `tests/`, `schemas/`, `scripts/` hay `.verification/task9-seal.json`.

---

## R2-01 · P1 · Thu hồi chủ động skill không hết hạn qua mọi thứ tự restore

1. **Invariant.** Mỗi loại chặn (`skill_revocations`, `policy.quarantine`, `IntentKind.TOMBSTONE`) có đúng một nguồn bền có thẩm quyền quy định trước cách phục vụ và thứ tự restore, bảo đảm lần đọc đầu tiên (Delivery & tường minh) và replay cho cùng kết quả xác định.
2. **Sibling sweep.**
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R6 & §2: tách rõ ba cơ chế:
     1. **Thu hồi chủ động skill (`skill_revocations` ở `policy.db` v6):** lưu và được `SkillPolicyRestoreHook(PolicyRestoreStageHook)` **carry-forward** từ `policy.db` sống sang `staged_policy_db` khi `restore_policy` (tương tự `session_ref_bindings`), nên giữ hiệu lực **`redacted` (`reason="revoked"`)** qua cả 4 tổ hợp (`store` riêng, `policy` riêng, `store→policy`, `policy→store`), kể cả khi hai backup cùng chụp trước thu hồi và holder không hết hạn còn nguyên trong backup.
     2. **Quarantine theo digest (`policy.quarantine`):** không carry-forward; `restore_policy` đã duyệt gỡ đúng mục nằm trong `removed_quarantines` của preview, và mọi đường đọc/Delivery/replay kiểm trực tiếp `policy.is_quarantined(digest)` trên `policy.db` cuối cùng ngay ở lần đọc đầu tiên.
     3. **Tombstone & hết hạn (`IntentKind.TOMBSTONE`):** holder hết hạn dùng `stage_store_restore_effects` + `pending_restore_tombstones.json`; tombstone thủ công không gắn hết hạn trên holder ngoài skill dùng `removed_tombstones` của `preview_policy_restore` (nếu quay lui cả 2 kho về trước tombstone thì `restore_policy` thực hiện trước `restore_store` trong cùng cửa sổ bảo trì, còn thu hồi skill luôn đi qua `skill_revocations` bất biến hai thứ tự).
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 & §3.2 (bước 3 và hàng `revoked`/`quarantined`): đồng bộ nâng `policy v6` (`min_reader_version=6`) cho `skill_revocations` và quy tắc đánh giá động quarantine.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Carry-forward diễn ra trên `staged_policy_db` trước `READY` và swap; intent kết hợp đồng bộ theo contract restore hiện có. |
| 2. Restore, rollback and migration rewind | `fixed here` | R6 tách bạch `skill_revocations` (carry-forward bất biến 4 tổ hợp), `quarantine` (gỡ theo preview), và `tombstone`/hết hạn; không dựa vào cơ chế hết hạn cho thu hồi chủ động. |
| 3. Old binaries, old data, version fences | `fixed here` | Thêm `POLICY_V6_MIGRATION(6, 6)` vào ma trận version fence §2 (chặn binary `policy <= 5` ở startup & maintenance). |
| 4. Every path to the same invariant | `fixed here` | Phủ lần đọc đầu tiên (Delivery & tường minh), `prepare_task`, `search_knowledge` và replay. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Chỉ sửa thiết kế SP3-0. |
| 6. Authority, identity and scope | `fixed here` | `skill_revocations` và `quarantine` có nguồn thẩm quyền duy nhất trong `policy.db`, tách biệt rõ phần được quay lui trong `preview_policy_restore`. |
| 7. Fail closed at limits and on the unknown | `holds` | Thu hồi skill fail-closed qua mọi restore; quarantine chỉ gỡ khi nằm đúng trong `removed_quarantines` của bản `restore_policy` đã duyệt. |
| 8. What actually left, and to whom | `holds` | Trả `redacted` (`resources=[]`) không đọc CAS. |
| 9. The world outside the daemon | `not applicable` | Chỉ trong ranh giới store/policy. |
| 10. Evidence and oracles | `fixed here` | R6 liệt kê đủ ca ref có trong backup, holder không hết hạn, 4 tổ hợp restore, Delivery, đọc tường minh, replay và ca đối chứng gỡ quarantine có chủ đích. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ giữa R6, bảng fence §2 và `2026-11-26-sp3-o11.md` §1.3 & §3.2. |

---

## R2-02 · P2 · Đọc lại revision còn tồn tại trong snapshot theo `revision_epoch` lúc commit

1. **Invariant.** Ref bất biến `(skill_id, revision_epoch, revision, digest)` được phân giải theo bản ghi còn tồn tại trong kho và quyền hiện hành; `restore_epoch` hiện hành chỉ làm fence cho bản ghi mới, `HandoffFence` và approval.
2. **Sibling sweep.**
   - `docs/notes/2026-11-26-sp3-o11.md` §3.2 bước (1): tách rõ **ref không còn trong snapshot** (ví dụ `X@(old_epoch, r=5, d)` mất sau restore, dù có `Y@(new_epoch, r=5, d)` mới) trả `not_found`, còn **revision cũ vẫn tồn tại trong snapshot** (mang `revision_epoch` lúc commit < `restore_epoch` hiện hành) vẫn đọc tường minh, nạp theo Delivery hợp lệ, replay và làm `base_ref` nếu đang là head của snapshot.
   - `docs/design/sp3-restore-and-crash-matrix.md` §1 R1, R2 và R7: sửa câu chữ ở R1, R2 và R7 để khẳng định revision cũ còn trong snapshot vẫn đọc/replay bình thường sau restore và sau `migrate`, chỉ từ chối ref đã mất khỏi snapshot và approval cũ mang epoch/ref cũ.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `holds` | Không thay đổi bước swap/migrate. |
| 2. Restore, rollback and migration rewind | `fixed here` | Phân biệt rõ ref còn trong snapshot (epoch cũ vẫn đọc được) với ref đã mất khỏi snapshot (trả `not_found` kể cả khi có revision trùng số & digest ở epoch mới). |
| 3. Old binaries, old data, version fences | `fixed here` | R7 khẳng định sau restore rồi migrate, revision cũ còn trong snapshot vẫn đọc được và `restore_epoch` vẫn giữ nguyên làm fence. |
| 4. Every path to the same invariant | `fixed here` | Đồng nhất trên đọc tường minh, Delivery hợp lệ, replay, `skill_patch` `base_ref`, và migrate. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Thiết kế SP3-0. |
| 6. Authority, identity and scope | `holds` | Approval ký theo full `SkillRef` vẫn chặn `(id, new_epoch, 5, d)` khi ký cho `(id, old_epoch, 5, d)`. |
| 7–9. Limits, Exposure, World outside | `holds` | Thiếu `revision_epoch` vẫn trả `invalid_input`. |
| 10. Evidence and oracles | `fixed here` | R1, R2, R7 có cả ca dương đọc `S@(e_old, r<=4, d_old)` còn trong snapshot và ca âm cho `X@(e, r=5, d)` bị mất. |
| 11. The document agrees with itself | `fixed here` | Khớp §8.8 dòng 819/822 và ca §20 số 96 ("Đọc một revision cũ còn trong snapshot vẫn thành công"). |

---

## R2-03 · P2 · Oracle O5 chỉ dùng lesson `active` và tính ngân sách theo payload L0 thực tế

1. **Invariant.** Mọi ca kiểm thử ngưỡng của bộ chọn chỉ dùng ứng viên `active` hợp lệ theo đặc tả và tính ngân sách `utf8-byte-v1` trên đúng byte UTF-8 của từng mục L0 canonical JSON trả ra thực tế.
2. **Sibling sweep.**
   - `docs/notes/sp3-0-fixtures/o5-selector-corpus.json` (`sp3-0-o5-v3`): chuyển toàn bộ `42` lesson đủ điều kiện (gồm `ls-utf8-budget-vi`) sang `status="active"`; thêm 2 decoy `status="verified"` (`ls-decoy-verified-01`, `ls-decoy-verified-02`, `eligible_on_repo_x_basic_harness=false`) vào `must_exclude_lessons` của `q09`, `q10a`, `q10b`, `q11`.
   - Tính sẵn `l0_wire_item` và `l0_wire_utf8_bytes` theo canonical JSON §6.2 (`rendering.py:153`) cho mọi skill và lesson; cập nhật `q10a-budget-exact-fit` và `q10b-budget-one-unit-short` theo đúng `ceil(combined_l0_wire_utf8_bytes / 4)` và `exact_fit - 1`.
   - `docs/notes/2026-11-26-sp3-o11.md` §3.8: ghi rõ ngân sách `4,000` tokens tính trên tập `active` dùng chung skill + lesson theo byte UTF-8 của L0 canonical JSON trả ra thực tế.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–6. Crash..Authority | `holds` | Giữ nguyên cô lập scope và capability. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Chỉ `active` qua vòng lọc cứng; `verified` bị loại trước scoring; biên `T` và `T - 1` đo trên `l0_wire_utf8_bytes` thực tế. |
| 8–9. Exposure, World outside | `holds` | 100% fixture tổng hợp sạch. |
| 10. Evidence and oracles | `fixed here` | `q11` nay có đúng `41` skill `active` và `42` lesson `active` (đều `> 40`), cộng đối chứng âm `verified` và biên chính xác `q10a`/`q10b`. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ §8.3, §9, §6.2 với corpus O5 và §3.8. |

---

## R2-04 · P1 · Phục hồi `skill_activate` kiểm quyền hiện hành và phân biệt đã commit

1. **Invariant.** Phục hồi sau crash của `skill_activate` phân biệt dứt khoát activation đã commit từ `applied_intents` của `brain.db` với activation chưa commit, và chỉ tiếp tục khi `recovery_grant` cùng toàn bộ quyền hiện hành trong `policy.db` vẫn hợp lệ.
2. **Sibling sweep.**
   - `docs/design/sp3-restore-and-crash-matrix.md` §3: sửa rõ `skill.activate.after_policy_before_head_commit` và bổ sung `skill.activate.after_head_commit_before_grant_end` với đầy đủ nguồn quyền (`recovery_grant` trong `policy.db` v6 gắn `trust_generation`, `signer_id`, `owner_id`, `target_scope`, full `SkillRef`, `base_ref`, `closure_digest`, `intent_id`, `state='active'`), thứ tự commit nguyên tử `(pending_approval→active, head, applied_intents, skill.activated)` trong `brain.db`, và các nhánh từ chối khi grant hết hiệu lực, `trust_generation` đổi sau `restore_policy`, signer/scope bị thu hồi, base đổi hoặc closure bị quarantine/revoke.
   - `docs/notes/2026-11-26-sp3-o11.md` §1.3 & §3.2: đồng bộ nâng `policy v6` để lưu đầy đủ trạng thái grant/intent cho `skill_activate` (cạnh `skill_revocations`).
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | Tách rõ 2 điểm cắt trước và sau commit `brain.db` nhờ `applied_intents(intent_id)` commit cùng transaction với head. |
| 2. Restore, rollback and migration rewind | `fixed here` | Kiểm `grant.trust_generation == live policy.trust_generation()`, chặn grant cũ sau `restore_policy`; journal/snapshot `brain.db` không tự cấp quyền. |
| 3. Old binaries, old data, version fences | `fixed here` | Nằm trong `policy v6` (`min_reader_version=6`) và `store v9` (`min_reader_version=9`). |
| 4. Every path to the same invariant | `fixed here` | Cả đường chạy bình thường lẫn phục hồi startup kiểm cùng bộ điều kiện quyền hiện hành trước commit head. |
| 5. Concurrency, shutdown and cutoffs | `holds` | Thực thi dưới writer lease đơn chủ ghi. |
| 6. Authority, identity and scope | `fixed here` | Kiểm lại `recovery_grant` `active`, `trust_generation`, `signer_id` còn hoạt động, `owner_id`/scope còn hiệu lực, `base_ref`, và không có quarantine/revocation trên closure. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Thiếu/mất/hết hiệu lực grant → đóng grant ở `ended`, giữ nguyên head và pin. |
| 8–9. Exposure, World outside | `holds` | Không ghi file ra thư mục skill của harness. |
| 10. Evidence and oracles | `fixed here` | Nêu đủ ca dương restart thông thường, ca sau commit trước đóng grant, và các ca từ chối (mất grant, thu hồi scope, đổi `trust_generation`). |
| 11. The document agrees with itself | `fixed here` | Khớp §8.6, §11.2 (`recovery_grant`) và plan SP3-3. |

---

## R2-05 · P2 · Pin trong fixture dùng `SkillRef` đầy đủ kèm ca khác epoch

1. **Invariant.** Mọi bản ghi ghim (`SkillPin`) và oracle kiểm tra pin đều định danh và đối chiếu theo đủ 4 trường `(skill_id, revision_epoch, revision, digest)`.
2. **Sibling sweep.**
   - `docs/notes/sp3-0-fixtures/o5-selector-corpus.json` (`sp3-0-o5-v3`): đổi toàn bộ `pins` ở `q01`, `q04`, `q08` từ chuỗi `skill_id` sang object `SkillRef` 4 trường; thêm cặp `sk-epoch-alias-01` cùng `skill_id`, cùng `revision=5`, cùng `digest`, khác `revision_epoch` (`1` vs `2`) và thêm `q12-pin-full-ref-epoch-disambiguation` ghim bản `epoch=2` (bắt buộc `must_include_refs=[epoch=2]` và `must_exclude_refs=[epoch=1]`).
   - Kiểm lại `docs/notes/2026-11-26-sp3-o11.md` §3.5 & §3.6: đã dùng `pinned_ref: SkillRef` 4 trường ở mọi nơi.
3. **Lens table.**

| Lens | Trạng thái | Lý do / Phạm vi kiểm tra |
|---|---|---|
| 1–3. Crash, Restore, Old binaries | `holds` | Phối hợp trực tiếp với R1/R2 về `revision_epoch`. |
| 4. Every path to the same invariant | `fixed here` | `pins` map ở mọi query trong corpus O5 đều dùng `SkillRef` 4 trường. |
| 5. Concurrency, shutdown and cutoffs | `not applicable` | Fixture tĩnh SP3-0. |
| 6. Authority, identity and scope | `fixed here` | Không còn đường nào so sánh pin chỉ bằng `skill_id`. |
| 7–9. Limits, Exposure, World outside | `holds` | Giữ nguyên scope `repo-synth-x`. |
| 10. Evidence and oracles | `fixed here` | `q12` có hai revision trùng `skill_id`/`revision`/`digest` chỉ khác `revision_epoch`, bắt buộc diệt mọi mutant thu gọn pin về ID. |
| 11. The document agrees with itself | `fixed here` | Đồng bộ §8.8, §19, §3.5 và corpus O5. |

---

## Cập nhật tham chiếu SP2-5

- Cập nhật tham chiếu đầu nhánh `sp2-5-adapters-m1` theo mốc review R2 (`05febc547ae5bcea482fbe92c0a67417752419f1`) và đầu nhánh mới nhất hiện quan sát được (**`855bb8bef0260cca4992fe38630bd60643ad17f6`**) trong `2026-11-26-sp3-o11.md` và `2026-11-26-sp3-skill-loop.md`, giữ nguyên ghi chú rằng nhánh SP2-5 vẫn đang tiến triển và baseline tích hợp cuối SP2, reseal và M1 cần receipt xác nhận trên đúng SHA trước khi khóa plan SP3.
- Đề nghị reviewer cho mỗi finding mới (nếu có): **invariant**, **lens** và **biến thể lân cận** sẽ kiểm ở vòng kế tiếp.
