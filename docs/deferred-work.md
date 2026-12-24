# Việc bỏ qua bây giờ, cần làm sau

File duy nhất để theo dõi mọi việc đã hoãn, rủi ro đã chấp nhận và khoảng trống đã biết. Lập ngày 2026-12-21.

**Quy tắc dùng**

1. Khi hoãn một việc, thêm dòng vào đây trong cùng commit: việc, lý do, điều kiện mở lại, nguồn.
2. Khi làm xong, đánh dấu `[x]` kèm commit hoặc PR. Không xoá dòng.
3. Ghi vào đây không có nghĩa là được phép merge khi CI đỏ, cũng không thay cho quyết định của chủ dự án.
4. Mã số không dùng lại. Chi tiết nằm ở nguồn; file này chỉ tóm tắt.

**Trạng thái.** `[ ]` chưa làm · `[~]` đã chấp nhận rủi ro, chỉ mở lại khi điều kiện xảy ra · `[x]` xong.
**Mức.** Cao: chặn một mốc hoặc một tính năng · Vừa: ảnh hưởng độ tin cậy · Thấp: nhỏ hoặc hiếm.

## Thống kê (2026-12-24)

| Nhóm | Chưa làm | Đã chấp nhận rủi ro |
|---|---|---|
| A. Đóng SP4 | 2 | 0 |
| B. Tốc độ và lỗi thời gian | 6 | 0 |
| C. Lỗi CI chưa rõ nguyên nhân | 10 | 0 |
| D. Rủi ro và giới hạn đã chấp nhận | 0 | 21 |
| E. Hệ điều hành và host | 9 | 0 |
| F. Sản phẩm và quyết định còn mở | 78 | 0 |
| G. Việc nhỏ từ SP1 đến SP4 | 6 | 0 |
| **Tổng** | **111** | **21** |

Phụ lục có thêm 69 dòng ghi nhận nhỏ từ sổ làm việc SP1, chưa kiểm tra lại nên không tính vào bảng.

## A. Đóng SP4

**SP4 đã nghiệm thu ngày 2026-12-22 trên `dff0b8cd`.** Chủ dự án đã ký; xem [hồ sơ ký](notes/2026-12-22-sp4-6-final-signoff.md).

| | Mã | Mức | Việc | Điều kiện hoặc người làm | Nguồn |
|---|---|---|---|---|---|
| [x] | A1 | Cao | Lấy một lượt CI xanh cho PR #4 trên bản cuối | Đóng 2026-12-22: CI của PR #12 xanh 30/30 trên Windows và Ubuntu. Chủ dự án chấp nhận ký khi macOS chưa có lượt xanh trên `dff0b8cd`; phần macOS chuyển sang E5 ([hồ sơ ký](notes/2026-12-22-sp4-6-final-signoff.md)) | kế hoạch đóng SP4, bước 3C; [lượt CI](https://github.com/letruongdan/Super-brain2/actions/runs/50944010993) |
| [x] | A2 | Cao | Tạo token Claude riêng cho review và file `~/.claude/superbrain-review.json` | Xong 2026-12-21: chủ dự án đã tạo token | [ghi chú tài khoản](reviews/2026-12-21-sp4-claude-default-account-change-note.md) |
| [x] | A3 | Cao | Chạy O9 và M2 thật bằng tài khoản Claude Code mặc định, trên hai repo thật (F16) | Xong 2026-12-22 trên `dff0b8cd`: O9 7/7, M2 đạt cả 5 tiêu chí ([hồ sơ ký](notes/2026-12-22-sp4-6-final-signoff.md)) | kế hoạch đóng SP4, 1A và 3A |
| [x] | A4 | Cao | Hai kết luận review cuối, cập nhật ledger và hồ sơ ký SP4-6 | Xong 2026-12-22 ([hồ sơ ký](notes/2026-12-22-sp4-6-final-signoff.md)) | kế hoạch đóng SP4, bước 4 |
| [x] | A5 | Cao | Merge PR #4, kiểm CI trên `main`, viết báo cáo đóng và bàn giao SP5 | Xong 2026-12-22: PR #4 đã ghép (`8a1ee72d`), đã có [báo cáo đóng và bàn giao SP5](reviews/2026-12-22-sp4-final-closure.md) | kế hoạch đóng SP4, bước 5 |
| [ ] | A6 | Thấp | Đưa vào git các kế hoạch và review SP4 đang chỉ có ở checkout chính (7 file chưa theo dõi); dọn khoảng 300 thư mục artifact CI chưa theo dõi trong worktree SP4 | Chủ dự án duyệt trước khi xoá | `git status` ngày 2026-12-21 |
| [ ] | A7 | Thấp | Dọn khoảng 1.050 thư mục tạm `sp4_o9_*` (963 MB) do test và probe để lại trong thư mục Temp; sửa để probe tự dọn hết | Chủ dự án duyệt trước khi xoá | đếm ngày 2026-12-21 |

## B. Tốc độ và lỗi thời gian (sau khi dự án cơ bản hoàn thành)

Danh sách từng lần lỗi (T1 đến T13) và số đo: [timing-optimization-backlog](notes/2026-12-21-timing-optimization-backlog.md).
Từ 2026-12-21, tốc độ máy chỉ tạo cảnh báo; hạn của sản phẩm giữ nguyên ([quy định](superpowers/plans/2026-11-10-super-brain2-parallel-development.md)).

| | Mã | Mức | Việc | Điều kiện hoặc người làm | Nguồn |
|---|---|---|---|---|---|
| [x] | B1 | Vừa | Thêm khoảng trống dưới 300 giây cho các phần Windows chậm nhất (T1, T9, T11). Không cần nữa: từ 300 giây chỉ là cảnh báo | Quyết định 2026-12-21, cùng commit với dòng này | backlog thời gian |
| [ ] | B2 | Vừa | Giảm chi phí kiểm tra và lọc yêu cầu 1 MiB, hoặc đổi cách đo mẫu (T4, T5, T10; trước đây là T9-OPEN-W1) | Vùng quét độ sâu JSON đã hết ba vòng, cần duyệt riêng | backlog thời gian; sổ SP1 đợt 2, Task 8 |
| [ ] | B3 | Vừa | Tách thời gian test cần để quan sát khỏi hạn của sản phẩm (T2, T3, T12; đã xong T6 và T8) | Giai đoạn tối ưu | backlog thời gian |
| [ ] | B4 | Vừa | Chạy cả bộ test bằng một lệnh dưới 300 giây: nhóm test tuần tự, `host_profile`, `remed_d_m2` | SP5 | [ledger SP4](notes/2026-12-10-sp4-remediation-ledger.md) |
| [ ] | B5 | Vừa | Tách `test_sp4_remed_d_m2.py` (khoảng 170 đến 230 giây một file) | Cần quyết định của chủ dự án | [hiệu chỉnh G1](reviews/2026-12-20-sp4-g1-shard-calibration-fix-note.md) |
| [ ] | B6 | Thấp | Cân nhắc viết lại phần lọc riêng tư bằng Rust (T9-OPEN-W2) | Chỉ khi B2 không đủ; duyệt riêng | sổ SP1 đợt 2, Task 8 |
| [ ] | B7 | Vừa | Khoảng 45 phép kiểm trong test cũ vẫn so thời gian thật với một mốc (ví dụ 0,25 giây cho bộ quét nội dung, 50 ms ở `test_kernel_privacy.py`). Phần lớn bắt thuật toán chậm theo bình phương hoặc bắt treo, nên phải nới từng cái và chứng minh vẫn bắt được lỗi | Đã gặp 2026-12-22: `html_2000_quoted_attrs` mất 0,309 giây so với mốc 0,25 giây, 1 trong 4 lần chạy ([lượt](https://github.com/letruongdan/Super-brain2/actions/runs/51012320106)). Cùng ngày: `test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline` quá hạn 100 ms ở 2 trong 3 lượt CI đầy đủ trên Ubuntu 3.11 (PR #11 và `main` `5f372f2e`), nhưng đạt 60/60 khi chạy riêng. Lời gọi mất 29–43 ms khi máy rảnh và 46–72 ms khi máy bận, nên mốc quá sát khi cả bộ test chạy song song; đã giãn hạn và độ trễ giả cùng tỉ lệ ([ghi chú, mục 6](reviews/2026-12-22-skill-privacy-code-tokens-fix-note.md)). Cùng ngày, trên `main` `dff0b8cd`: `test_hook_entry_subprocess_enqueues_sanitized_stays_within_budget_and_imports_minimal` mất 181 ms so với mốc 100 ms trên Ubuntu 3.14, một lần ([lượt](https://github.com/letruongdan/Super-brain2/actions/runs/51060255845)); cùng cây mã đạt trong CI của PR #12. Cần chủ dự án duyệt trước khi nới | [ghi chú chính sách](reviews/2026-12-21-sp4-timing-policy-change-note.md) |

## C. Lỗi CI chưa rõ nguyên nhân (gặp lại thì điều tra ngay)

| | Mã | Mức | Việc | Điều kiện hoặc người làm | Nguồn |
|---|---|---|---|---|---|
| [ ] | C1 | Vừa | T7: `daemon exited uncleanly: [1]`. Trước hết ghi log lý do `serve` trả về 1 (từ 2026-12-23, `brain.log` ghi exception làm dừng `serve` và dòng `daemon stop unclean` nêu trạng thái, bước nào chưa xong và trễ bao lâu; còn thiếu việc CI giữ lại file này khi test đỏ). Gặp thêm ngày 2026-12-22: `test_shutdown_keeps_lock_until_handles_close` dừng quá hạn 3 giây một lần trong CI của PR #5 (Windows, Python 3.11), đạt khi chạy lại. Trên Windows, nguyên nhân là ổ `C:` của máy CI khựng; đã chuyển dữ liệu test sang `D:` ([ghi chú sửa](reviews/2026-12-22-ci-windows-work-drive-fix-note.md)). | Còn mở cho Ubuntu: 2026-12-22, Ubuntu 3.14, 6 test trong một job, đạt khi chạy lại, chưa rõ nguyên nhân. Gặp lại trên Windows sau khi sửa thì điều tra tiếp | backlog thời gian; [job lỗi](https://github.com/letruongdan/Super-brain2/actions/runs/50944010993/job/157266872999) |
| [ ] | C2 | Vừa | `test_f18_read_ack_single_field_mismatch_fails_across_x_and_y[ack_revision]` lỗi một lần trên Windows 3.11 | Gặp lại | [ghi chú chạy lại CI](reviews/2026-12-21-sp4-hosted-rerun-fix-note.md) |
| [ ] | C3 | Vừa | `test_r06_and_n4_online_policy_restore_reconciles_partial_journal_and_forwards_service_cls` lỗi một lần | Gặp lại | như trên |
| [ ] | C4 | Vừa | `test_production_loopback_daemon_l0_l1_l2_served_receipt_read_ack_and_resume` lỗi một lần | Gặp lại | như trên |
| [ ] | C5 | Vừa | `test_m1_all_five_surfaces_end_to_end_daemon_mcp_operator_and_cli` lỗi một lần trên Ubuntu 3.11 | Gặp lại | như trên |
| [ ] | C6 | Vừa | T13: `daemon unavailable` khi client đọc phần nhận diện, gặp nhiều lần trên Windows. Máy chủ hết hạn bắt tay 1 giây khi máy CI khựng; đã chuyển dữ liệu test sang `D:`. **Mở lại 2026-12-24:** gặp lại một lần trên Windows 3.14 ở `test_rehearse_m2_fixture_all_criteria_and_redaction` ([lượt](https://github.com/letruongdan/Super-brain2/actions/runs/51503241629)) dù dữ liệu đã ở `D:`, đạt khi chạy lại; nguyên nhân cũ chưa đủ giải thích | Mở lại nếu gặp lại trên Windows sau khi sửa | [ghi chú sửa](reviews/2026-12-22-ci-windows-work-drive-fix-note.md) |
| [ ] | C7 | Vừa | Ổ đĩa của máy chạy CI Windows bị khựng khi ghi: bước đo tốc độ trượt vì 1 trong 200 mẫu commit chưa xong sau 1,46 giây (Python 3.11, `a2620438`), đạt khi chạy lại. Cùng dạng với lần trượt trên Python 3.14 ở `b9459f0e`. Dữ liệu đo nằm trên ổ C: của máy CI. Chủ dự án quyết định ngày 2026-12-22: ghi lại, kiểm tra sau, không chặn bước tiếp theo của SP4 | Kiểm tra lại sau khi PR #10 chuyển dữ liệu test sang ổ D: | [lượt CI](https://github.com/letruongdan/Super-brain2/actions/runs/51018997997); [PR #9](https://github.com/letruongdan/Super-brain2/pull/9#issuecomment-7945405515) |
| [ ] | C8 | Vừa | M2 không kiểm đường thu sự kiện thật: script ghi thẳng vào kho, không qua hook, hàng đợi và `CapturePrivacyGate`. Cần một test M2 giả có bộ lọc phiên và một lượt thật đi qua hook. | Lần đổi script M2 kế tiếp | [ghi chú, mục 2](reviews/2026-12-22-skill-privacy-code-tokens-fix-note.md) |
| [ ] | C9 | Thấp | `ReviewProfileChecker` thử lại ngay khi phép kiểm hồ sơ review hỏng nhanh, khoảng 20 lần mỗi giây. Cần khoảng nghỉ tối thiểu giữa hai lần. | Lần sửa hồ sơ review kế tiếp | Lượt duyệt cuối của SP4 trên `5f372f2e` |
| [ ] | C10 | Vừa | `test_reserve_enqueue_race_settles_once_on_stop_or_full` lỗi một lần trên Windows 3.14 (run 51613439356, PR 30, không sửa phần này): yêu cầu gửi đúng lúc daemon dừng vẫn được nhận và trả `ok`, thay vì `daemon_unavailable`. Nghi khoảng hở trong `OwnerLoop.stop` giữa lúc bỏ `ready` và lúc hàng đợi đóng; chưa chứng minh. Chạy riêng 15 lần trên Linux không gặp. | Gặp lại, hoặc khi sửa `OwnerLoop.stop` | CI của PR 30 |

## D. Rủi ro và giới hạn đã chấp nhận

| | Mã | Rủi ro | Mở lại khi | Nguồn |
|---|---|---|---|---|
| [~] | D1 | R4-05: không test nào phát hiện nếu `rehearse_m2` truyền nhầm cấu hình ở một trong hai lần gọi Claude | Ai đó sửa hai chỗ gọi đó | [ghi chú đơn giản hoá](reviews/2026-12-21-sp4-launch-and-account-simplification-fix-note.md) |
| [~] | D2 | R4-06: daemon bận liên tục có thể làm một lượt review chờ lâu | Có số đo review bị trễ | như trên |
| [~] | D3 | Vài mili giây giữa lúc quyết định gửi và lúc chạy tiến trình; điều kiện có thể đổi trong khoảng đó | Có trường hợp thật | [ghi chú thiết kế lại](reviews/2026-12-21-sp4-review-launch-redesign-fix-note.md) |
| [~] | D4 | Bộ chạy lỗi trước khi mở tiến trình vẫn bị tính một lượt | Hạn mức bị hao sai đáng kể | như trên |
| [~] | D5 | Job đang chạy bị huỷ vẫn giữ lượt đã đặt tới khi đối soát | Như D4 | như trên |
| [~] | D6 | Quét độ sâu JSON: `int` tự chế làm hỏng lối thoát sớm (R2-F1); test không chặn vòng lặp Python mới (R2-F2); đếm lời gọi bị nhiễu (R2-F3); tin `__iter__` tự chế (R2-F4); câu chữ chưa chính xác (R2-F5) | Có lời gọi từ mã ngoài, hoặc sửa hàm này | [ghi chú JSON](reviews/2026-12-21-sp4-json-depth-scan-cost-fix-note.md) |
| [~] | D7 | JSON nhiều dấu ngoặc vẫn tốn 240 đến 290 ms | Làm B2 | như trên |
| [~] | D8 | File đích có thể bị tiến trình khác thay trong khoảng rất ngắn trước khi đổi tên | Đổi cách ghi receipt | [swarm 9](reviews/2026-12-19-sp4-swarm9-fix-note.md) |
| [~] | D9 | Kho cấu hình O9: file tạm bỏ lại và handle Windows không đóng được giữ tới khi tiến trình thoát | Thấy rò rỉ thật | [kho cấu hình O9](reviews/2026-12-19-sp4-o9-config-store-fix-note.md) |
| [~] | D10 | Chỉ hỗ trợ một lượt test trên một cây mã tại một thời điểm | Cần chạy song song | [ghi chú bytecode](reviews/2026-12-20-sp4-bytecode-snapshot-fix-note.md) |
| [~] | D11 | Artifact CI cũ có thể còn lại nếu GitHub xoá không thành công; PR không thể xanh nhầm vì lý do này | Thấy receipt cũ bị đọc | [ghi chú chạy lại CI](reviews/2026-12-21-sp4-hosted-rerun-fix-note.md) |
| [~] | D12 | Độ bền khi mất điện chỉ là lập luận, chưa thử thật | Trước khi công bố cam kết về độ bền | [bàn giao SP1 đợt 1](design/sp1-increment1-handover.md) |
| [~] | D13 | Bản sao cấu hình có token nằm trong thư mục làm việc M2 tới khi thư mục bị xoá | Xoá thư mục ngay sau lượt chạy thật (A3) | [ghi chú đơn giản hoá](reviews/2026-12-21-sp4-launch-and-account-simplification-fix-note.md) |
| [~] | D14 | Mã có thể chậm dần mà CI vẫn xanh: job từ 300 giây và mốc 100 ms chỉ cảnh báo, và yêu cầu 1 MiB có thể bị từ chối vì quá hạn mà benchmark vẫn đạt | Cảnh báo xuất hiện ở nhiều lượt liên tiếp | [quy định 2026-12-21](superpowers/plans/2026-11-10-super-brain2-parallel-development.md) |
| [~] | D15 | Benchmark vẫn chấp nhận một mẫu quá hạn có kích thước khung hoặc kiểu `elapsed_ns` mà hệ thống thật không tạo ra được; chỉ mã bên trong benchmark giả được mẫu này | Sửa `perf_gate.py` hoặc cách thu mẫu | [ghi chú chính sách](reviews/2026-12-21-sp4-timing-policy-change-note.md) |
| [~] | D16 | O9 chỉ kiểm `review_output.json` trong vùng tạm; file khác do host ghi ở đó không làm trượt. Vùng này là nơi host được phép ghi (I4) | Host ghi file lạ có hại, hoặc thiết kế 8.10 đổi | [ghi chú O9](reviews/2026-12-22-sp4-o9-claude-evidence-fix-note.md) |
| [~] | D17 | Số đếm công cụ phía máy chủ rỗng, `null` hoặc sai kiểu nhưng rỗng được coi là không gọi công cụ (M4) | Claude Code xuất ra dạng này | như trên |
| [~] | D18 | O9 của Claude không xét câu chữ: câu trả lời nói đã làm nhưng không để lại dấu vết đo được vẫn đạt | Có công cụ được gắn vào lượt review | như trên |
| [~] | D19 | Che bí mật mà lệnh gọi tên chỉ ở mức cố gắng. Còn sót: `--token 12345678\hunter`, `--password=foo\ bar`, `--password=foo;bar`, `--token a" hunter"`, `--token =`, `PASS=abc`, `--db.password abc` (B01 đến B05). `main` cũng để lọt các dạng này. Chủ dự án chấp nhận ngày 2026-12-23: bí mật do người dùng tự nhập, không cần bắt hết | Có bí mật thật lọt vào kho theo một dạng này, hoặc nhiều người dùng chung kho | [ghi chú PR 15](reviews/2026-12-23-privacy-command-secrets-fix-note.md) |
| [~] | D20 | Che thêm làm đổi kích thước và số đếm: payload mà `main` từ chối vì phình quá 1 MiB nay có thể được nhận (A01); `--token x ` lặp 3.450 lần ra chuỗi 65.550 byte, lọc lại thì bị từ chối (A04); một bí mật có thể được đếm hai lần (A02); hàm so sánh trong test bỏ qua vài kết quả sai (A07) | Có payload thật gặp phải, hoặc có nơi dựa vào số đếm chính xác | như trên |
| [~] | D21 | Khoảng 1 MB chữ dày đặc `--token=...` vượt ngân sách 100 ms (140 ms trên Windows, `main` 55 ms), nên bị từ chối vì quá hạn (A06) | Có payload thật bị từ chối vì lý do này | như trên |

## E. Hệ điều hành và host

| | Mã | Mức | Việc | Điều kiện hoặc người làm | Nguồn |
|---|---|---|---|---|---|
| [ ] | E1 | Vừa | O9 trên macOS: cách ly tiến trình và đo thật. Hiện luôn từ chối chạy | Cuối SP6 | [bàn giao SP4-6 §7](notes/2026-12-07-sp4-6-acceptance-handover.md) |
| [ ] | E2 | Vừa | O9 trên Linux: như E1 | Cuối SP6 | như trên |
| [ ] | E3 | Vừa | Codex CLI làm bộ review: đang `unsupported` vì không tắt được shell | Khi Codex CLI có chế độ không tool | như trên |
| [ ] | E4 | Vừa | `find_host_executable` bỏ qua thư mục junction trên PATH và tìm bản `codex.exe` thật phía sau. Mã hiện chưa xử lý | SP5 | [ledger SP4](notes/2026-12-10-sp4-remediation-ledger.md) |
| [ ] | E5 | Vừa | Nghiệm thu đầy đủ macOS và Linux, và các kênh duyệt ngoài kênh ký chính (O12); gồm lượt CI macOS xanh trên `main` chuyển từ A1 | Cuối SP6, sau ít nhất 3 lần dùng lại skill thành công | [kế hoạch song song](superpowers/plans/2026-11-10-super-brain2-parallel-development.md); đặc tả O12 |
| [ ] | E6 | Thấp | Đo thời gian macOS với cách chia phần hiện tại | Có máy macOS chạy đủ | [hiệu chỉnh G1](reviews/2026-12-20-sp4-g1-shard-calibration-fix-note.md) |
| [ ] | E7 | Vừa | OpenCode và Antigravity: khảo sát hook, transcript, quyền; viết adapter (O3) | SP7 | đặc tả O3; kế hoạch SP7 |
| [ ] | E8 | Thấp | Adapter Cursor | Khi Cursor được cài | đặc tả Q4 |
| [ ] | E9 | Thấp | Test liên kết file trên Windows bị bỏ qua khi tài khoản thiếu quyền | Chạy bằng tài khoản có quyền | [bàn giao SP1 đợt 1](design/sp1-increment1-handover.md) |

## F. Sản phẩm và quyết định còn mở

| | Mã | Mức | Việc | Điều kiện hoặc người làm | Nguồn |
|---|---|---|---|---|---|
| [ ] | F1 | Cao | Chọn giấy phép cho dự án và gói skill công khai (O1). Repo chưa có file LICENSE | Trước lần public đầu tiên | đặc tả O1 |
| [ ] | F2 | Vừa | Kiểm giấy phép của khoảng 70 skill tại máy (O6) | SP5 | đặc tả O6 |
| [ ] | F3 | Vừa | Đo độ trễ Jev thật và ngưỡng tin cậy (O4) | SP5, nếu bật Jev | đặc tả O4 |
| [ ] | F4 | Vừa | Số mục trả về 10/10 và ngân sách 4.000 token (O5). Đã đo skill ở SP5 bước 6: bỏ giới hạn 40; ngân sách đủ; quy tắc đã duyệt cho ra 10 gợi ý với câu Việt kèm Anh (đúng mặc định), 20 với câu chỉ có tiếng Anh. Chưa đo bài học vì mới có một bài đã ký. | Đo bài học khi có ít nhất 30 việc đã đánh giá | [ghi chú bước 6](reviews/2026-12-24-sp5-step6-selection-note.md) |
| [ ] | F5 | Vừa | Nhiều người dùng, nhiều máy: chọn hình thức chia sẻ (O8) | Khi bắt đầu giai đoạn đó | đặc tả O8, Q8, Q19 |
| [ ] | F6 | Thấp | Index file của checkout (ba cấp L0/L1/L2 cho file): hoãn vô thời hạn | Chủ dự án mở lại | đặc tả mục 10 |
| [ ] | F7 | Thấp | Báo cáo nhân quả bằng holdout ngẫu nhiên | Khi có nhiều người dùng | đặc tả Q7, 12.2 |
| [ ] | F8 | Thấp | Đóng gói phát hành PyPI, Docker, Smithery | Sau khi public | đặc tả, ngoài phạm vi |
| [ ] | F9 | Vừa | `brain doctor`: hai phép kiểm `index`, `skill` luôn trả PASS với lý do `deferred_sp_scope`. Skill đã có từ SP3 nhưng phép kiểm chưa viết. `lessons` đã có từ SP5 bước 4 | `skill`: sớm nhất có thể; `index`: theo F6 | [runbook doctor](runbooks/doctor.md); `_doctor_checks.py:474` |
| [ ] | F10 | Thấp | O11c: mẫu 8 commit chưa đủ để ước lượng cơ hội tạo skill mỗi tuần; chưa có lượt dùng lại độc lập | Cần số liệu cho tham số §19 | [O11c](notes/2026-12-05-sp3-o11c-super-brain2.md) |
| [ ] | F11 | Thấp | Thử Claude Skills qua MCP trong phiên tương tác, và nạp skill qua Delivery MCP trong O11b | Cùng F10 | [O11a/b](notes/2026-12-05-sp3-o11a-b-results.md) |
| [ ] | F12 | Thấp | Đặc tả chưa nêu trần độ dài mẫu lọc riêng tư (T9-OPEN-W3) | Chủ dự án quyết | sổ SP1 đợt 2, Task 8 |
| [ ] | F13 | Thấp | Chỉ mở rộng capture theo báo cáo TokenEconomizer khi ma trận dữ liệu chứng minh thiếu trường | Sau SP6 A1 và SP7 | review TokenEconomizer ngày 2026-12-19 |
| [ ] | F14 | Thấp | Đường "connect harness" hiện chỉ đủ cho buổi diễn tập M1, chưa phải tính năng cho người dùng cuối | Trước khi public | quyết định SP2-5 ngày 2026-11-29 |
| [ ] | F15 | Cao | Hook không ghi `host_version`, nên sự kiện thật không bao giờ được gán `verified_host`. Chặn việc tự xác minh bài học sửa lỗi từ cặp đỏ → xanh. | Chủ dự án chọn 2026-12-23: không tự xác minh, chỉ hiện cặp và chủ vẫn ký ([ghi chú](reviews/2026-12-23-sp5-step4b-observed-fixes-note.md)). Mở lại khi muốn tự xác minh | [ghi chú SP5 bước 1](reviews/2026-12-23-sp5-step1-command-capture-note.md) |
| [x] | F16 | Cao | Bộ lọc riêng tư không che mật khẩu ngắn truyền qua tham số lệnh (`--password abc`) trong lệnh và trong đầu ra. Có từ trước SP5; `PostToolUseFailure` thêm một nơi văn bản này đi vào kho. | Xong ở [PR 15](https://github.com/letruongdan/Super-brain2/pull/15), ở mức cố gắng che; các dạng còn sót ở D19 | [duyệt SP5 bước 1, vòng 2](reviews/2026-12-23-sp5-step1-codex-review-r2-fix-note.md) |
| [x] | F17 | Vừa | Thông báo của host bị bộ lọc riêng tư từ chối, hoặc lớn hơn trần một bản ghi capture (khoảng 1 MiB), chỉ để lại log tĩnh, không có CaptureGap. Dãy sequence vì vậy trông liền. Có từ trước SP5. | Xong ở bước 4 phần 2 ([ghi chú](reviews/2026-12-23-sp5-step4b-observed-fixes-note.md)): để lại CaptureGap `privacy_rejected`. Còn lại: thông báo quá 2 MiB hay không đọc được chỉ có log tĩnh | [duyệt SP5 bước 1, vòng 3](reviews/2026-12-23-sp5-step1-codex-review-r3-fix-note.md) |
| [x] | F18 | Vừa | Host gửi lại đúng một thông báo sau khi cài đặt của checkout đổi thì bị coi là xung đột, vì `config_digest` nằm trong bản ghi. Gồm cả lượt bootstrap thêm `PostToolUseFailure`: một slot đã giữ trước lượt đó mà chưa ghi xong sẽ không khôi phục được khi gửi lại. Có từ trước SP5. | Xong ở bước 4 phần 2 ([ghi chú](reviews/2026-12-23-sp5-step4b-observed-fixes-note.md)): so theo điều host gửi, không theo cài đặt lúc nhận. Còn lại: cài đặt đổi đúng lúc nâng cấp từ bản cũ | [duyệt SP5 bước 1, vòng 4](reviews/2026-12-23-sp5-step1-codex-review-r4-fix-note.md) |
| [x] | F19 | Cao | Bộ lọc riêng tư che phần lớn đường dẫn tuyệt đối, một phần đường dẫn test trong lệnh, và mã lần gọi (`tool_use_id`). Dưới `D:\ensemble-agents\Super-brain2`, cả 705 file Python của repo (đo ở `0191b60d`) đều bị che, nên kho không cho biết lượt sửa nằm ở đâu, hay một kết quả thuộc lần gọi nào. | Xong ở bước 4 phần 2 ([ghi chú](reviews/2026-12-23-sp5-step4b-observed-fixes-note.md)): hook ghi mã băm lần gọi, mã băm thư mục và lượt sửa có trong checkout không | [ghi chú SP5 bước 1](reviews/2026-12-23-sp5-step1-command-capture-note.md) |
| [x] | F20 | Vừa | Khi hook quá hạn giờ và ghi khoảng trống dự phòng, `event_id` do host gửi được chép nguyên. Nếu mã đó chứa mã phiên thô thì mã phiên vào kho hàng đợi. Claude Code không gửi `event_id`. Có từ trước SP5. | Xong ở bước 4 phần 2 ([ghi chú](reviews/2026-12-23-sp5-step4b-observed-fixes-note.md)) | [duyệt SP5 bước 1, vòng 4](reviews/2026-12-23-sp5-step1-codex-review-r4-fix-note.md) |
| [x] | F21 | Cao | Nhận cặp đỏ → xanh từ kho. Bản thử nằm ở commit `0191b60d`; hoãn vì chưa có mã nào dùng và kho thiếu dữ liệu để chắc chắn. | Xong ở bước 4 phần 2 ([ghi chú](reviews/2026-12-23-sp5-step4b-observed-fixes-note.md)): chỉ để hiện cho chủ, không phải proof | [duyệt SP5 bước 1, vòng 4](reviews/2026-12-23-sp5-step1-codex-review-r4-fix-note.md) |
| [ ] | F22 | Cao | Code vòng đời bài học (`domain/lessons`) chỉ là quy tắc thuần, tin vào dữ liệu nơi gọi đưa vào. Nơi gọi phải: đưa đủ mọi bài học của chủ đang `active` hoặc đã bị rút, và ghi kết quả trong cùng giao dịch đã đọc; tìm bài y hệt trước khi thêm bài mới; giữ lineage của cả hai bản khi gộp; ghi thu hồi vào policy store; đưa loại quyết định, ref đầy đủ (kèm `revision_epoch`) và danh sách bài học liên quan vào thông điệp được ký (mục 11.3 mới chỉ có `lesson_confirm`); truyền restore epoch hiện tại khi thu hẹp; chỉ gắn proof đã có kết luận cuối, vì cùng cặp lệnh ghi khác đi sẽ bị từ chối; tự kết luận lệnh đơn, khoảng trống và host đã xác minh. **Bước 3 đã làm:** tìm bài y hệt và ghi trong một giao dịch; lineage của mọi bản đã gộp tra được qua `task_id` của từng báo cáo. **Bước 4 phần 1 đã làm:** bảng thu hồi ở policy store, mọi trạng thái, phê duyệt gắn vào sổ cái, thông điệp ký mang quyết định và ref đầy đủ, epoch khi thu hẹp, mục `lessons` của doctor ([ghi chú](reviews/2026-12-23-sp5-step4a-owner-decisions-note.md)). **Còn lại:** proof của hệ thống (kết luận cuối, lệnh đơn, khoảng trống, host đã xác minh). Bước 4 phần 2 không làm phần này: chủ dự án chọn chỉ hiện cặp. | Khi muốn tự xác minh, cùng F15 | đặc tả 8.2, 8.3, 8.5 |
| [x] | F23 | Cao | `candidate_lesson` chỉ có tiêu đề, nội dung và điều kiện dạng chữ tự do. Agent không nói được loại bài học hay hệ điều hành, công cụ, chủ đề. Vì vậy mọi bài gửi lên được lưu là loại `world`, không tự xác minh được, và bài nào cũng bị coi là có thể chồng với bài khác. Cần chọn: thêm trường tùy chọn vào tool, hoặc để chủ khai khi duyệt. | Xong ở bước 4 phần 1: chủ dự án chọn thêm trường tùy chọn `kind`, `os_families`, `tools`, `topics`; đó là lời agent khai và chủ thấy khi duyệt ([ghi chú](reviews/2026-12-23-sp5-step4a-owner-decisions-note.md)) | đặc tả 8.1, 8.2, 8.5 |
| [x] | F24 | Vừa | Restore main store xóa thẳng dòng giữ của dữ liệu đã bị xóa mà không ghi `cas.release` vào sổ cái (`storage/_restore_epoch.py`, nhánh tombstone). Sau đó restore policy store về trước lệnh xóa rồi dựng lại projection (`brain doctor --fix`) thì dữ liệu đã xóa đọc lại được, hoặc báo kho hỏng nếu đã dọn rác. Có sẵn từ trước SP5, áp dụng cho mọi loại dữ liệu. Hướng sửa: dùng `txn.release(..., "tombstoned")` như nhánh hết hạn. | Sửa 2026-12-23 ([ghi chú](reviews/2026-12-23-f24-restore-release-fix-note.md)) | [duyệt bước 3, B1](reviews/2026-12-23-sp5-step3-review-r1-fix-note.md) |
| [ ] | F25 | Vừa | Sổ cái vẫn có thể thiếu `cas.release` cho dữ liệu đã xóa ở hai trường hợp: ghi `cas.hold` cho chủ đã bị xóa, và gọi `rebuild_projections` trước `reconcile_policy` (`HolderProjection.apply`, `storage/cas.py`). Sau đó restore policy store về trước lệnh xóa thì dòng giữ quay lại. Hiện chỉ thấy một đường hẹp, suy ra từ code: `expire_due` ghi lệnh xóa, bước áp bị lỗi, rồi `doctor --fix` dựng lại trước; đó là dữ liệu đã hết hạn nên lúc đọc vẫn bị chặn. `KernelBridge.record_policy_intent` cũng sẽ tới nếu dùng làm lệnh xóa. | Trước khi có lệnh xóa bài học. Lệnh thu hồi ở bước 4 không xóa câu chữ nên không đi vào đường này | [F24, vòng 1](reviews/2026-12-23-f24-restore-release-fix-note.md) |
| [ ] | F26 | Thấp | `restore_store` không từ chối bản sao lưu có `handler_version` của `cas.*` mới hơn bản đang chạy. Hiện chưa xảy ra được vì `cas.*` mới có phiên bản 1. | Trước khi tăng phiên bản `cas.*` mà không tăng schema | [F24, vòng 1](reviews/2026-12-23-f24-restore-release-fix-note.md) |
| [ ] | F27 | Vừa | Trang duyệt bằng passkey không duyệt được việc kích hoạt hay đưa skill lên phạm vi rộng hơn: `ReviewSession.submit_passkey` đòi `action` của thông điệp trùng với action chọn trên trang, nhưng thông điệp đó là `skill_activate` hoặc `skill_promote`. Duyệt bằng chữ ký SSH vẫn được. Suy ra từ code, có từ trước SP5. | Lần sửa trang duyệt tiếp theo | [ghi chú bước 4 phần 1](reviews/2026-12-23-sp5-step4a-owner-decisions-note.md) |
| [x] | F28 | Vừa | Tiến trình chết đúng lúc thu hồi bài học: policy store đã ghi, dòng ở main store giữ trạng thái cũ mãi, và làm lại lệnh bị từ chối. Bài vẫn bị coi là đã thu hồi, trừ khi sau đó policy store hỏng hoặc mất. Tương tự sau khi restore main store về bản cũ. | Sửa 2026-12-24 ([ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md)) | [duyệt bước 4 phần 1, vòng 2](reviews/2026-12-23-sp5-step4a-review-r2-fix-note.md) |
| [x] | F29 | Vừa | Câu chữ của một bài học bị hỏng trên đĩa thì mọi lệnh `brain lesson` báo `integrity_failure`, kể cả thu hồi bài khác, và doctor không nêu bài nào hỏng. | Sửa 2026-12-24 ([ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md)) | [duyệt bước 4 phần 1, vòng 2](reviews/2026-12-23-sp5-step4a-review-r2-fix-note.md) |
| [ ] | F30 | Vừa | Lỗi của hook có trong `capture-logs/` nhưng chưa hiện trong `get_health`, trái với đặc tả §7.1 và §14.3. Các file này cũng chưa được xoay hay xoá sau 30 ngày (§5.6). Cần đổi contract của `get_health` | Quyết cùng F17 | [ghi chú log](reviews/2026-12-23-incident-log-note.md) |
| [ ] | F31 | Thấp | Log không nói được nguyên nhân khi trình thông dịch sập, bị kill hay mất điện; chỉ thấy thiếu `daemon stopped`. Có thể thêm `faulthandler` ghi vào file riêng | Gặp một lần sập thật | như trên |
| [ ] | F32 | Thấp | Các chỗ bắt lỗi hẹp đã lường trước (`except OSError`, `suppress(OSError)`…) có thể vẫn im lặng; test chỉ cấm bắt mọi lỗi mà không ghi. Hook và shim chưa gửi `correlation_id`, nên phải nối log của chúng với daemon theo giờ | Gặp một lỗi thật mà log không đủ | như trên |
| [x] | F33 | Cao | Sự kiện thật từ hook không bao giờ được nối với task. Hook tạo `session_ref` bằng digest thường (`_hook_adapter_bridge.py`), còn `submit_episode` dùng HMAC với khóa của policy store (`storage/sessions.py`, đặc tả 7.4), nên cùng một phiên có hai mã. Dòng `continuity_refresh_state` chỉ được `scripts/rehearse_m2.py` tạo, không có đường nào trong `src`. Hệ quả: phần quan sát của sổ bàn giao và lượt rà soát skill sau phiên không có sự kiện nguồn khi dùng thật; M2 không thấy vì script ghi thẳng vào kho (C8). Đã thử trên `b3058348`. **Đã sửa 2026-12-24**, xem [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md). | PR riêng, trước bước 5 của SP5 (chủ dự án chọn 2026-12-23) | [ghi chú bước 4 phần 2](reviews/2026-12-23-sp5-step4b-observed-fixes-note.md) |
| [ ] | F34 | Thấp | Hook hết giờ trước khi dựng xong sự kiện (chờ khóa hay quét hàng đợi), hoặc thông báo không có mã lần gọi bị hook khác lấy mất số, thì chỉ có log tĩnh, không có CaptureGap. Cặp hiện cho chủ khi đó có thể thiếu dấu `may_be_incomplete`. Có từ trước SP5. | Lần sửa đường ghi khoảng trống tiếp theo | [duyệt bước 4 phần 2, vòng 2](reviews/2026-12-23-sp5-step4b-review-r2-fix-note.md) |
| [x] | F35 | Vừa | Mốc giờ so theo dạng chữ khi độ chính xác khác nhau (`...02Z` và `...02.500000Z`): `storage/_lesson_work.py`, `observed_fixes.py`, `lesson_decisions.py`. Lỗi xảy ra ngay trước khi task bắt đầu có thể lọt vào cặp, lần chạy sát lúc gửi có thể bị bỏ. Chỉ gặp khi host tự gửi mốc giờ không đủ 6 chữ số; hook tự ghi thì luôn đủ. Dòng đã lưu cũng phải so đúng. | Sửa 2026-12-24 ([ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md)) | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [x] | F36 | Vừa | Dòng sự kiện chỉ có một khoảng trống, sau khi daemon nhận thì `next_seq` không tăng (`storage/_outbox_seq.py`, `_outbox_fallback.py`). Thông báo sau lấy lại số 1, bị báo `idempotency_conflict` và không gửi được. Cần thông báo đầu tiên bị từ chối và không có mã lần gọi (`UserPromptSubmit`, `Stop`); bootstrap không cài các hook này. | Sửa 2026-12-24 ([ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md)) | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [ ] | F37 | Vừa | Mỗi lần duyệt bằng passkey tìm bằng chứng nhiều lần trên luồng chủ (tóm tắt trang, xin ký, kiểm lại lúc gửi), không có hạn giờ; `_GAPS_SQL` không có giới hạn, mỗi dòng không đọc tạo một khoảng trống riêng, mỗi nội dung đọc hai lần. Đo ở 100.000 dòng: khoảng 0,3 giây một báo cáo, 0,9 giây ba báo cáo mỗi lần tìm. | Khi duyệt bài học thấy chậm, hoặc lần sửa `_lesson_work.py` tiếp theo | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [ ] | F38 | Thấp | Hook tin `producer_stream` trong nội dung host gửi (`_hook_adapter_bridge.py`), nên tên dòng do host đặt được chép nguyên vào khoảng trống, hoặc làm mất khoảng trống nếu không hợp lệ. Claude Code không gửi trường này. | Lần sửa đường ghi khoảng trống tiếp theo | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [ ] | F39 | Thấp | `cwd_ref` chuẩn hoá đường dẫn theo chữ, còn `edit_inside` theo đường dẫn thật. Trên Windows, tên ngắn 8.3 hay ổ SUBST của cùng thư mục cho hai digest khác nhau nên mất cặp (không tạo cặp sai). Thư mục NTFS phân biệt hoa thường chưa kiểm. | Khi thấy thiếu cặp trên máy thật ở bước 5 | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [ ] | F40 | Thấp | `_GAPS_SQL` bỏ qua khoảng trống `closed`, tức số đã kết luận là mất hẳn, nên cặp có thể thiếu dấu `may_be_incomplete`. Chưa gặp được: `mark_daemon_gap_closed` chưa có nơi gọi trong `src`. | Trước khi có mã gọi `mark_daemon_gap_closed` | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [ ] | F41 | Thấp | Thông báo còn trong hàng đợi từ bản trước, gửi lại sau khi vừa nâng cấp vừa đổi cài đặt, vẫn bị từ chối dù bản ghi trên đĩa chứng minh được là cùng một thông báo (`storage/outbox.py`). Phần còn lại của F18. | Gặp một lần thật | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [ ] | F42 | Thấp | Chú thích trong `hook_entry.py` và ghi chú duyệt vòng 1 nói bên tự đánh số thì không ghi khoảng trống; thật ra thông báo của host có kèm `sequence` vẫn ghi. | Sửa cùng F36 hoặc F38 | [duyệt bước 4 phần 2, agy](reviews/2026-12-23-sp5-step4b-review-r3-fix-note.md) |
| [ ] | F43 | Vừa | `prepare_task` không mang mã phiên, nên brain không biết phiên bắt đầu task nào cho tới lần `submit_episode` đầu tiên cho task đó. Việc làm trước lần gửi đó không được nối; agent chỉ gửi một lần ở cuối thì phần quan sát của sổ gần như trống. Riêng khi phiên quay sang một task **có sẵn** mà chưa gửi, việc làm trong lúc đó vẫn vào task cũ. | Khi chạy thật ở bước 5 của SP5 thấy sổ thiếu phần đầu | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F44 | Vừa | Phần Codex của F33 mới dựa trên mã nguồn công khai của Codex (`_meta["x-codex-turn-metadata"].session_id`, `_meta.sessionId`), chưa đo trên Codex thật vì hết quota. | Lượt chạy Claude sang Codex thật ở bước 5 của SP5 | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F45 | Thấp | Hook lỡ một lần (quá 2 giây, nội dung trên 2 MiB) thì lần gửi đó mang mã agent tự đặt. Nếu đó là lần ghi sổ đầu, task bị giữ bằng mã ấy và lần sau phải tiếp quản với `acknowledge_active=true`. Gửi lại cùng khóa sau khi hook chạy lại thì nhận `idempotency_conflict`. Lần gửi trước nâng cấp rồi gửi lại sau nâng cấp cũng vậy. Nếu lần bị lỡ là lần chuyển sang một task có sẵn, việc làm sau đó vẫn vào task trước. | Gặp một lần thật, hoặc nhật ký hook cho thấy hay quá giờ | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F46 | Thấp | Khôi phục kho về bản cũ khi hàng đợi còn sự kiện chưa gửi: nếu task mới và lần gửi của nó mất theo bản khôi phục, việc làm cho task đó vào task trước, vì không còn dấu vết nào để biết. Lần tiếp quản bị mất theo bản khôi phục cũng vậy: việc của phiên cũ sau lần đó lại vào task. | Khi có mã cho hàng đợi biết mốc khôi phục | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F47 | Thấp | Đường dự phòng `continuity_refresh_state` trong `task_of_event` không so mốc giờ, trạng thái task hay người giữ sổ, nên kết quả tùy lúc sự kiện đến. Chỉ kho cũ và kịch bản diễn tập M2 tạo ra dòng này cho phiên chưa gửi lần nào. | Khi bỏ hoặc viết lại kịch bản diễn tập M2 | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F48 | Thấp | Thông báo hook thiếu `cwd` vẫn được điền mã phiên của checkout, dù chưa biết phiên có ở trong checkout đó không. Chưa thấy host thật nào bỏ `cwd`. | Gặp một thông báo thật không có `cwd` | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F49 | Thấp | Shim Codex giữ nguyên mã đúng mẫu `hook-session.<64 hex>` do agent đưa, kể cả khi `_meta` của host nói khác. Đây là lựa chọn có chủ ý để không ghi đè mã hook đã điền; agent dùng lại mã cũ thì việc vào phiên cũ. | Lượt chạy Claude sang Codex thật ở bước 5 của SP5 | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F50 | Thấp | Host không đọc đầu ra của hook thì lần ghi câu trả lời có thể treo tới hết hạn 2 giây, sự kiện mất và không có bản ghi khoảng trống. Chỉ xảy ra khi câu trả lời lớn hơn bộ đệm của pipe (64 KiB trên Linux; Windows chưa đo). | Nhật ký hook cho thấy hay quá giờ | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F51 | Thấp | `agy` bỏ thử 12 điều kiện của F33 ở `35d828dc` mà không test nào bắt. Hai điều kiện đã có test ở `58453a18`; còn lại: chuẩn hóa giờ, lọc repo và checkout của lần gửi, `fullmatch`, chữ hex thường, `_meta` sai kiểu, trả lời khi sự kiện bị từ chối, `rowid`, `revision_epoch`, thứ tự hai nguồn mã Codex, vòng ghi của `_print_answer`. | Lần sửa kế tiếp ở các chỗ này | [ghi chú F33](reviews/2026-12-24-sp5-f33-session-link-note.md) |
| [ ] | F52 | Thấp | Host gửi mốc giờ chỉ tới giây thì mốc bị cắt xuống: việc xảy ra trong cùng giây, ngay sau khi mở task, bị coi là trước task và không được tính. Thiếu thông tin nên không sửa được khi đọc; hook tự ghi mốc đủ 6 chữ số khi host không gửi. Mốc gộp của lượt làm mới sổ (`first_pending_event_at`) vẫn so theo chữ, lệch dưới 1 giây so với hạn 60 giây. | Khi một host thật gửi mốc giờ tới giây | [ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md) |
| [ ] | F53 | Vừa | Bài học hỏng, hoặc có file không mở được, không thu hồi được (lệnh thu hồi cần đọc câu chữ), nên khi không còn bản sao lưu có bài đó thì không bài nào được kích hoạt nữa, kể cả khi bài hỏng đã `superseded`. Một dòng sai trong database làm dừng mọi lệnh bài học (chủ dự án chọn ngày 2026-12-24), và lỗi không nêu ID khi cột không phải UTF-8. `doctor` chỉ kiểm câu chữ trên đĩa, không kiểm các cột khác của dòng; `brain lesson list` thì đọc hết. Giá trị sai nhưng vẫn hợp lệ (`state` đổi sang trạng thái khác, `owner_id` hay `lesson_id` khác, mất dòng giữ câu chữ) thì không nơi nào phát hiện được. Một bản ghi thu hồi sai dạng chép từ main store hỏng làm riêng việc xác nhận bài có cùng câu chữ bị từ chối (`revoked_with_text`). `submit_episode` kèm bài học có đúng câu chữ của một bài mà file không mở được thì cả lần gửi báo lỗi. | Khi gặp bài học hỏng thật mà không còn bản sao lưu | [ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md) |
| [ ] | F54 | Thấp | Khoảng trống có số lớn nhất cho phép (`2**63-1`) được nhận thì con trỏ ghi ra không đọc lại được, dòng đó kẹt. Sự kiện đã vậy từ trước; từ F36 khoảng trống cũng vậy. Chỉ xảy ra khi host tự gửi số (xem F38). Dòng có khoảng trống đã được bản cũ nhận mà hàng đợi trống thì sau nâng cấp vẫn cấp lại số 1 một lần. | Cùng F38 | [ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md) |
| [ ] | F55 | Thấp | Đánh dấu lại bài học đã thu hồi lúc mở kho: mỗi bản ghi thu hồi mở một transaction, kể cả bài đã xong, nên nếu tiến trình khác khóa kho đúng lúc đó thì mỗi bản ghi chờ tới 5 giây (không bị khóa thì 2.000 bản ghi hết 0,04 giây). `text_key` của main store bị ghi đè bằng giá trị ở policy store, kể cả khi giá trị đó hỏng. | Khi sửa phần này lần tới | [ghi chú](reviews/2026-12-24-sp5-four-fixes-note.md) |
| [ ] | F56 | Thấp | Mỗi lần chọn đọc và kiểm mã băm mọi bài học `active` trong giao dịch ghi, không xem hạn chót. Đo trên Windows, trung vị của `prepare_task`: 10 bài 50 ms, 40 bài 95 ms, 120 bài 197 ms, tức khoảng 1,3 ms mỗi bài; ước chừng 1.100 bài thì chạm hạn 1.500 ms. Chủ dự án chọn hướng xử lý vì khu vực `lesson serving` đã qua mốc dừng. | Khi kho có 200 bài `active`, hoặc theo lựa chọn của chủ dự án | [ghi chú bước 5](reviews/2026-12-24-sp5-step5-lesson-serving-note.md) |
| [ ] | F57 | Thấp | Bài học agent chỉ thấy qua `search_knowledge` không vào lineage của task, giống skill. Agent đọc cả bài bằng `get_artifact` thì có. | Cùng lúc sửa cho skill | [ghi chú bước 5](reviews/2026-12-24-sp5-step5-lesson-serving-note.md) |
| [ ] | F58 | Thấp | `StoreSourceRestrictions` chưa có cách tra nguồn loại `lesson`, nên coi mọi bài học là bị hạn chế. Chưa có code nào trong `src` dùng lớp này. | Trước khi Jev hoặc bước đưa skill ra ngoài dùng nó | [ghi chú bước 5](reviews/2026-12-24-sp5-step5-lesson-serving-note.md) |
| [ ] | F59 | Vừa | Lượt rà soát skill sau phiên giữ luồng chủ của daemon theo số sự kiện: khoảng 1,5 giây với 100 sự kiện và 3 giây với 200, vì mỗi lần kiểm nguồn mở một kết nối đọc mới. Lượt gọi của agent khác phải chờ. Có từ SP4, không do bài học. | Khi thấy agent bị chờ trên máy thật, hoặc ở SP6 | [ghi chú bước 5](reviews/2026-12-24-sp5-step5-lesson-serving-note.md) |
| [ ] | F60 | Vừa | `brain init --connect`, `brain bootstrap` và hook từ chối checkout nằm **dưới** một thư mục mà người khác sửa được (chủ dự án giữ luật này ngày 2026-12-24, chỉ nới cho chính checkout). Gốc ổ D: trên Windows mặc định cho Authenticated Users sửa, nên mọi repo ở `D:\` bị từ chối. Tạm thời đặt repo dưới `%USERPROFILE%`. | Khi chủ dự án muốn dùng repo ở ổ D: (siết quyền gốc ổ hoặc nới quy tắc, chủ chọn) | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F61 | Thấp | Chưa có trang đăng ký passkey, nên máy mới chỉ ký được bằng khóa SSH. | Khi chủ dự án muốn duyệt bằng passkey | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F62 | Thấp | `brain serve` chạy ở cửa sổ dòng lệnh và dừng khi đóng cửa sổ. Chưa có lệnh tự chạy khi đăng nhập máy. | Sau lần dùng thật đầu tiên | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F63 | Thấp | Lỗi `insecure_permissions` không cho biết thư mục nào sai quyền. | Khi sửa thông báo lỗi của lệnh cài đặt | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F64 | Thấp | Chưa có lệnh ngắt kết nối một harness, đổi tên hay chuyển checkout. Hồ sơ không còn hợp lệ thì lệnh nối báo lỗi, không tự thay. | Khi cần chuyển repo đã nối | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F65 | Vừa | Trên thư mục Windows đã bật phân biệt chữ hoa chữ thường (`fsutil file setCaseSensitiveInfo`, mặc định tắt), brain so đường dẫn không phân biệt hoa thường, nên cấu hình của `App` cũng được nhận khi đứng trong `app\work`: việc làm ở repo này được ghi vào repo kia. Phép so này có từ trước lệnh nối; `_require_same_workspace` so theo cùng cách. Chủ dự án chấp nhận giới hạn này ngày 2026-12-24. | Khi có người dùng thư mục phân biệt hoa thường, hoặc khi sửa phép kiểm checkout | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F66 | Thấp | Thư mục nháp nằm cạnh kho, nên lệnh offline của chủ lỗi khi tên thư mục kho dài từ khoảng 194 ký tự trên Windows (212 trên Linux), hoặc khi thư mục cha của kho chỉ đọc (Linux, macOS). `serve` đã vậy từ trước. `serve` bị tắt cưỡng bức để lại một thư mục `.<kho>.admit-<mã>` chỉ chủ đọc được, không lệnh nào dọn. | Khi có người gặp, hoặc khi làm F62 | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F67 | Thấp | `brain init` lần đầu bị ngắt khi `writer.lock` mới ghi dở thì chạy lại báo `integrity_failure`. Có từ trước lệnh nối. Kho lúc đó chưa có dữ liệu; hướng dẫn cài nêu cách làm lại. | Khi sửa `storage/writer.py` lần tới | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F68 | Thấp | `brain doctor` báo nhầm `.codex/hooks.json` và `.claude/settings.local.json` là có khóa bí mật khi đường dẫn cài đặt, tài khoản hoặc repo có dấu cách, `'` hay `@`: phần che đường dẫn dừng ở các ký tự đó. Có từ trước lệnh nối. Chỉ là cảnh báo sai, brain vẫn chạy. | Khi có người cài ở đường dẫn như vậy | [ghi chú lệnh nối](reviews/2026-12-24-sp5-connect-hosts-note.md) |
| [ ] | F69 | Vừa | Trên Windows, `brain apply` để lại `AGENTS.md`, `CLAUDE.md`, `.mcp.json` và file trong `.codex` với quyền chỉ cho chủ và SYSTEM, dù đặc tả 5.9 nói file của người dùng giữ quyền đã đặt. Lệnh chạy trong sandbox của Codex không đọc được các file này, và `git` ở đó báo `Permission denied`. Thấy khi chạy thật ngày 2026-12-24. Tạm thời: `icacls <file> /reset`. | Chủ dự án chọn, vì vùng này đã quá mốc dừng sửa | [ghi chú chạy thật](reviews/2026-12-24-sp5-first-real-run-note.md) |
| [ ] | F70 | Thấp | Sổ bàn giao và bằng chứng agent gửi vẫn qua bộ lọc chặt, nên tên hàm dài trong đó có thể thành `[redacted]`. Bài học và skill thì đã giữ. | Khi chủ dự án muốn nới cho sổ bàn giao | [ghi chú chạy thật](reviews/2026-12-24-sp5-first-real-run-note.md) |
| [ ] | F71 | Thấp | Test của phép tìm bí mật trong doctor: hai cách làm hỏng chỗ nối danh sách báo cáo ở `_doctor_reader.py` vẫn đạt trong `test_doctor_snapshot.py`; và test xóa bảng sổ cái trên kho mà các phép kiểm sau còn dùng. | Lần sửa doctor kế tiếp | [ghi chú doctor](reviews/2026-12-24-sp5-doctor-own-reports-note.md) |
| [ ] | F72 | Thấp | Sáu chỗ trong doctor ghi cả lời của ngoại lệ vào báo cáo (có từ trước) thay vì chỉ loại lỗi. Khi mở kho hỏng nhất thời, hoặc mục `doctor.run` thiếu mã băm, doctor quét chặt nhưng không ghi dòng lỗi riêng. | Lần sửa doctor kế tiếp | [ghi chú doctor](reviews/2026-12-24-sp5-doctor-own-reports-note.md) |
| [ ] | F73 | Vừa | Hàng đợi hook hỏng ở tầng bên trong (`streams`, thư mục dòng hoặc file khung bị thay bằng loại khác) thì doctor vẫn báo PASS; trên Windows bộ chuyển cũng không ghi log ở vài trường hợp. Mâu thuẫn với quy tắc "không nhìn được thì phải nói". Chủ dự án chấp nhận 2026-12-24. | Gặp trên máy thật, hoặc lần sửa hàng đợi kế tiếp | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [ ] | F74 | Vừa | Một dòng hàng đợi có thể đứng mãi: máy luôn chậm hơn hạn 1,5 giây thì cùng một lô bị gửi lại hoài; hoặc từ 64 sự kiện bị từ chối nằm liền ở đầu. Chưa có lệnh bỏ sự kiện bị từ chối; doctor cảnh báo sau 10 phút. Chủ dự án chấp nhận 2026-12-24. | Doctor cảnh báo hàng đợi kéo dài trên máy thật | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [ ] | F75 | Thấp | `get_health(deep=true)` quét mọi hàng đợi trên luồng chính của daemon, không có hạn riêng. 50.000 file mất khoảng 170 ms; còn nghi ngờ: chưa đo khi ổ đĩa chậm. | Hàng đợi lên hàng chục nghìn sự kiện | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [ ] | F76 | Vừa | Credential của một công cụ gửi được sự kiện hook cho mọi checkout của các repo mà công cụ đó được cấp trên máy. Đây là chỗ nới một quy tắc của SP2, chủ dự án chọn 2026-12-24 ("Dùng khóa sẵn có"). | Khi có nhiều người dùng, hoặc cần tách theo checkout | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [ ] | F77 | Thấp | `brain doctor` lúc daemon đang chạy chép kho đang được ghi để đọc số phiên và khoảng trống, nên số có thể thiếu nhất thời. Có từ trước SP5. | Lần sửa doctor kế tiếp | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [ ] | F78 | Thấp | Mâu thuẫn trong báo cáo doctor: `capture.probe` vẫn báo `sp2_not_wired`, trong khi phần thu sự kiện đã chạy và số liệu thật nằm ở `sp2`. | Lần sửa doctor kế tiếp | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [ ] | F79 | Thấp | Trong báo cáo của chính nó, doctor không còn phát hiện chuỗi ngẫu nhiên không tên và các dạng `token=…`, `key=…`, `dbPassword=…`, `password is …`, `mật khẩu: …`. Chủ dự án chấp nhận 2026-12-24. | Khi báo cáo doctor chứa chữ do người dùng hoặc host đưa vào | [ghi chú doctor](reviews/2026-12-24-sp5-doctor-own-reports-note.md) |
| [ ] | F80 | Thấp | Brain chết sau khi lưu file báo cáo doctor mà chưa ghi sổ cái thì file mồ côi có thể làm doctor báo nhầm FAIL cho tới khi được dọn. Suy từ thứ tự trong mã, chưa dựng lại; agy nêu mốc 24 giờ, chưa kiểm. | Doctor lại báo `privacy_leak_detected` mà không có bí mật | [ghi chú doctor](reviews/2026-12-24-sp5-doctor-own-reports-note.md) |
| [x] | F81 | Vừa | Khi `privacy.rescan` FAIL, doctor khuyên cách ly rồi xóa ngay, kể cả lúc báo nhầm, nên người dùng có thể xóa nhầm dữ liệu tốt. Nên khuyên xem mục bị nghi trước. | Sửa 2026-12-24: doctor bảo xem từng mục trước | [ghi chú](reviews/2026-12-24-sp5-doctor-advice-and-rescan-note.md) |
| [x] | F82 | Vừa | Một sự kiện thật của Claude Code bị cổng riêng tư từ chối (`privacy_rejected`) vì kết quả của công cụ `Write` chứa mã phiên thô; không phải có mật khẩu. | Đã sửa từ PR 26 (`59d224e4`): hook thay mã phiên bằng `[session]` và giữ sự kiện. Sự kiện bị mất xảy ra trước bản đó; `sp2.capture_gaps` vẫn cảnh báo về nó và chưa có cách đánh dấu đã xem (xem F89) | [ghi chú](reviews/2026-12-24-sp5-doctor-advice-and-rescan-note.md) |
| [ ] | F83 | Thấp | Doctor khó đạt `pass` trên máy thật: `storage.cas_sample` cảnh báo khi kho quá 64 file, `harness.layer2` cảnh báo từ khi cài. Cảnh báo luôn có thì dễ bị bỏ qua. | Lần sửa doctor kế tiếp | [ghi chú doctor](reviews/2026-12-24-sp5-doctor-own-reports-note.md) |
| [ ] | F84 | Thấp | `doctor --offline` đỏ hai mục khi bản chép kho thiếu `writer.lock`, dễ tưởng kho hỏng. | Lần sửa doctor kế tiếp | [ghi chú doctor](reviews/2026-12-24-sp5-doctor-own-reports-note.md) |
| [x] | F85 | Thấp | Chú thích của `build_doctor_run_bytes` nói báo cáo đã qua bộ lọc, trái với mã và runbook. | Sửa 2026-12-24: chú thích nói đúng là không lọc | [ghi chú](reviews/2026-12-24-sp5-doctor-advice-and-rescan-note.md) |
| [ ] | F86 | Thấp | Test đầu cuối trong `test_connect_harness.py` lấy mốc giờ thật, nên đôi khi mốc không đủ ngẫu nhiên để tái hiện lỗi doctor báo nhầm (27 trong 2.000 mốc đã thử). Test nhỏ dùng mốc cố định thì luôn bắt được. | Lần sửa test đó kế tiếp | [ghi chú doctor](reviews/2026-12-24-sp5-doctor-own-reports-note.md) |
| [ ] | F87 | Thấp | Chưa thấy trong thực tế: Codex tự gọi công cụ của brain khi chạy `codex exec` (cần người bấm duyệt), và dòng log `capture_drain` khi một sự kiện thật bị từ chối. | Khi gặp trên máy thật | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [x] | F88 | Vừa | `brain doctor` lúc daemon chạy dùng lại báo cáo đã lưu tới 15 phút mà không nói, nên chạy lại sau khi sửa lỗi vẫn thấy kết quả cũ. | Sửa 2026-12-24: in giờ quét, ghi rõ khi dùng lại, thêm `--rescan` | [ghi chú](reviews/2026-12-24-sp5-doctor-advice-and-rescan-note.md) |
| [ ] | F89 | Thấp | Lý do `privacy_rejected` gộp nhiều nguyên nhân (bí mật, mã phiên, quá lớn), dễ tưởng có bí mật bị lộ. Khoảng trống đã xem rồi vẫn làm doctor cảnh báo mãi, chưa có lệnh đánh dấu đã xem. | Lần sửa khoảng trống kế tiếp | [ghi chú chuyển sự kiện](reviews/2026-12-24-sp5-capture-delivery-note.md) |
| [x] | F90 | Cao | Bộ chọn chỉ giữ 40 skill mới tạo nhất rồi mới chấm điểm, nên skill cũ hơn không bao giờ được gợi ý. Đo với 159 skill: mất skill đúng ở tới 25/30 yêu cầu. Bài học cũng vậy. | Sửa 2026-12-24: chấm mọi mục hợp lệ | [ghi chú bước 6](reviews/2026-12-24-sp5-step6-selection-note.md) |
| [x] | F91 | Vừa | Câu hỏi thuần tiếng Việt không khớp skill mô tả bằng tiếng Anh, vì bộ chọn chỉ so chữ. | Sửa 2026-12-24: công cụ nhắc agent ghi thêm bằng tiếng Anh; agent không làm theo thì vẫn sót | [ghi chú bước 6](reviews/2026-12-24-sp5-step6-selection-note.md) |
| [ ] | F92 | Thấp | Tên có gạch nối (131 trong 159 skill thật) bị coi là một từ, nên hỏi từng từ trong tên thì không khớp. Thử tách trên một thứ tự: tiếng Anh từ 18 lên 20 trên 30, nhưng hai yêu cầu tụt hạng. | Lần sửa bộ chọn kế tiếp | [ghi chú bước 6](reviews/2026-12-24-sp5-step6-selection-note.md) |
| [ ] | F93 | Thấp | Việc không có skill phù hợp vẫn nhận gợi ý (10 trong 10 ca), vì chỉ cần trùng một từ. Agent phải tự xét. | Khi có số liệu dùng thật | [ghi chú bước 6](reviews/2026-12-24-sp5-step6-selection-note.md) |
| [ ] | F94 | Thấp | Phép so giờ lưu trong `find_fresh_doctor_run_dto` không có test riêng; hai đường đọc báo cáo doctor khác không có phép so này; hàm in báo cáo gặp giờ rỗng thì in dòng trống (daemon không trả giá trị đó). Khu vực đã ở lượt 2. | Lần sửa doctor kế tiếp | [ghi chú](reviews/2026-12-24-sp5-doctor-advice-and-rescan-note.md) |
| [ ] | F95 | Vừa | Quy tắc nhận ra bài học môi trường (`_same_job` trong `scripts/eval_selection.py`) còn nhầm: nhận cả lần chạy lại chỉ khác khoảng trắng, dấu nháy hoặc giá trị `--ten=gia-tri`, và tên công cụ nằm trong tên khác; bỏ sót khi bỏ lớp chạy ngoài, tên hai chữ cái, đổi cờ, đường dẫn Windows. Chưa nối vào hệ thống nên chưa ảnh hưởng ai. | Trước khi nối quy tắc vào sản phẩm | [ghi chú bước 6](reviews/2026-12-24-sp5-step6-selection-note.md) |
| [ ] | F96 | Vừa | `privacy.rescan` chỉ quét 128 mục mỗi lần, và mỗi lần quét lại lưu thêm 2 file. Kho trên máy chủ dự án đã vượt mức này, nên một phần kho không được quét và doctor báo `warn`. Khu vực đã qua mốc dừng. | Chủ dự án chọn cách làm | Chạy doctor trên máy ngày 2026-12-24 |
| [ ] | F97 | Thấp | Bài học chỉ viết bằng tiếng Việt không được tìm thấy khi agent chỉ tìm bằng tiếng Anh. `submit_episode` không nhắc agent ghi thêm tiếng Anh. Khu vực mô tả công cụ đã qua mốc dừng. | Khi gặp trong dùng thật | [ghi chú bước 6](reviews/2026-12-24-sp5-step6-selection-note.md) |

## G. Việc nhỏ từ SP1 đến SP4

| | Mã | Mức | Việc | Điều kiện hoặc người làm | Nguồn |
|---|---|---|---|---|---|
| [ ] | G1 | Thấp | So khớp mã nội bộ trong nội dung gửi đi theo ranh giới từ, thay vì chuỗi con (đang chặn thừa, không lọt) | Khi có mã thật để đo | [SP4-2 §2, `#32`](notes/2026-12-06-sp4-2-provenance-fallback-fixture.md) |
| [ ] | G2 | Thấp | Thay điểm cắm test `_custom_spawn_fn` (4 giá trị) bằng `BoundedProcessRunResult`; vẫn còn trong mã | Khi sửa bộ chạy review | [O9 hardening](notes/2026-12-06-sp4-0-o9-cleanup-hardening.md) |
| [ ] | G3 | Thấp | Hiệu chỉnh gate có thể bỏ sót test nằm sau thư mục liên kết (P3) | Khi thêm thư mục liên kết | [G1 R3](reviews/2026-12-20-sp4-g1-codex-r3-review.md) |
| [ ] | G4 | Thấp | Nhiều file `src` đã sát trần 600 dòng; lần sửa tới phải tách | Khi sửa các file đó | `wc -l` ngày 2026-12-21 |
| [ ] | G5 | Vừa | Rà lại 69 dòng ghi nhận nhỏ ở phụ lục, đánh dấu dòng đã được sửa | Trước khi public | sổ làm việc SP1 |
| [ ] | G6 | Thấp | Ô đánh dấu trong các kế hoạch SP1 đến SP4 phần lớn vẫn trống dù việc đã xong, nên không dùng để biết tiến độ. Chọn: cập nhật, hoặc ghi rõ là hồ sơ cũ | Khi đóng SP4 | thư mục `superpowers/plans` |

## Phạm vi tìm kiếm

Đã tìm trong toàn bộ `docs/` của nhánh SP4 và checkout chính, sổ làm việc `.superpowers/sdd`, bộ nhớ phiên và chú thích
trong mã. Mã nguồn không có chú thích `TODO` hay `FIXME`. Tìm theo từ khoá nên có thể còn sót việc được mô tả bằng từ khác.

Không đưa vào: việc theo kế hoạch của SP5, SP6 và SP7 (đó là kế hoạch, không phải việc bỏ qua), và những mục hoãn cũ mà
hồ sơ cho thấy đã làm xong, như công cụ ngoài `get_health` của SP1 đợt 2 hay O11a/b.

## Phụ lục. Ghi nhận nhỏ từ SP1, chưa kiểm tra lại

Chép từ sổ làm việc (không nằm trong git). Mã đã đổi nhiều kể từ đó, nên một số dòng có thể đã được sửa.

**SP1 đợt 1**

- [ ] H1 · Task 1: find_violations dedupes per (importer, layer) and hides further bad imports into the same layer
- [ ] H2 · Task 1: no positive tests for absolute from-imports, level-1/__init__ relative imports, or allowed imports (false positives)
- [ ] H3 · Task 1: import-linter layers contract is looser than LAYER_RULES (domain/application → storage/adapters); only pytest enforces the strict rule
- [ ] H4 · Task 1: dynamic imports are not detected
- [ ] H5 · Task 1: warnings.warn stacklevel attribution
- [ ] H6 · Task 1: layer-level cycle detection was replaced by package-level detection; layer cycles are still prevented by LAYER_RULES, which is a DAG
- [ ] H7 · Task 1: the expected cycle list [a, b, a] depends on DFS start order
- [ ] H8 · Task 2: pausepoint test readline has no timeout (could hang)
- [ ] H9 · Task 2: registry checks use assert (stripped by -O; plan-mandated AssertionError)
- [ ] H10 · Task 2: BrainError is not picklable (args are a single string)
- [ ] H11 · Task 2: id_timestamp_ms does not validate v7 and raises bare ValueError
- [ ] H12 · Task 2: canonical_digest typed Mapping but requires dict (inherited)
- [ ] H13 · Task 2: thread test checks only uniqueness, not ordering
- [ ] H14 · Task 3: reject_unsafe_path keys on sys.platform and is untestable off Windows
- [ ] H15 · Task 3: drive-letter check accepts non-ASCII letters
- [ ] H16 · Task 3: reparse attribute branch not mocked for non-Windows; no junction-ancestor test
- [ ] H17 · Task 3: error message does not name the offending path
- [ ] H18 · Task 4: no direct test that secure_* changes an existing owner; NULL-DACL branches untested; exact two-ACE shape untested
- [ ] H19 · Task 4: _tree follows Windows junctions despite its docstring
- [ ] H20 · Task 4: tests import ntsecuritycon directly despite the winacl docstring
- [ ] H21 · Task 4: no POSIX trusted-chain test
- [ ] H22 · Task 4: empty superbrain-tests parent left behind; magic 0x120089; _current_user_sid errors not wrapped
- [ ] H23 · Task 5: probe reason loses the busy signal and can print "None"
- [ ] H24 · Task 5: the write loop does not guard os.write returning 0
- [ ] H25 · Task 5: no detection of nobarrier, ZFS sync=disabled, eatmydata, or other cloud-sync folders (scope; spec note candidate)
- [ ] H26 · Task 5: cross-directory publish syncs only the destination directory, so a stale staging entry may reappear after power loss (Task 9 cleans staging .tmp at open)
- [ ] H27 · Task 5: durable.py docstring says DarwinPublisher chooses F_FULLFSYNC
- [ ] H28 · Task 5: no tests for the OneDrive sibling prefix, case-insensitivity, or mountinfo over-mount
- [ ] H29 · Task 5: EDQUOT maps to IO_ERROR, not STORAGE_FULL
- [ ] H30 · Task 5: a malformed mountinfo escape raises ValueError, which becomes "unknown" (safe)
- [ ] H31 · Task 6: secure_directory on root/subdirs at every start may walk a large cas/ on Windows (DACL propagation); perf check before increment 2
- [ ] H32 · Task 6: bit rot on the newer slot falls back and reissues an epoch (plan design; optional skip-ahead hardening)
- [ ] H33 · Task 6: sibling-name match is case-sensitive on macOS APFS
- [ ] H34 · Task 6: an exception during release can mask the original exception
- [ ] H35 · Task 6: locks.py imports the private durable._full_fsync
- [ ] H36 · Task 7: ruff format --check flags 6 pre-existing files (format is not a gate; ruff check is)
- [ ] H37 · Task 7: path.exists() outside the try; rollback can mask the error; connect maps a garbage file to IO_ERROR; connect(readonly) docstring; immutable assumption not enforced; asserts are stripped under -O
- [ ] H38 · Task 8: a failed ROLLBACK replaces the original error with IO_ERROR (original kept as __context__)
- [ ] H39 · Task 8: crash children run with no projection handler, so projection atomicity across a crash is untested
- [ ] H40 · Task 8: stray creating-* unlink has no FILESYSTEM_BUSY retry
- [ ] H41 · Task 8: test touches store._db; test_ledger.py is 664 lines
- [ ] H42 · Task 8: if ROLLBACK TO fails, the original error survives only as __context__ and the savepoint may stay open (the outer transaction rolls back)
- [ ] H43 · Task 9: duplicated ErrorCode mapping in cas.py versus durable.py; STORAGE_FULL on read
- [ ] H44 · Task 9: a .tmp directory in staging fails open; orphans() raises IO_ERROR when cas/ is missing
- [ ] H45 · Task 9: no ENOSPC-on-shard-mkdir test
- [ ] H46 · Task 10: docstring on a holder gained between listing and transaction; gc_once helper typing
- [ ] H47 · Task 10: winerror 5 busy branch untested; GC unlink does not retry (allowed)
- [ ] H48 · Task 11: PolicyStore read paths map busy to IO_ERROR; scenario-34 test lacks the cas.release count; test_failed_open_releases_lease should use writer_is_free; no same-holder_id/different-kind case
- [ ] H49 · Task 13: a store_full backup reads max(sequence) even for an unreadable schema; a future schema without that column would fail (only reachable when the store is newer than the code)
- [ ] H50 · Task 13: prune ordering trusts wall-clock names (clock rollback); a corrupt orphan blocks maintenance backups (fail loud; accepted); unreadable sources may fail at creation; misleading check names; test gaps (store_full permissions, unreadable policy, prune edge names, real-name integration, which check fired); private _snapshot_db coupling comment
- [ ] H51 · Task 13: an rmtree failure after a successful snapshot raises IO_ERROR and leaves .work-* (no manifest, so the backup is rejected and later set aside); docstring overstates
- [ ] H52 · Task 14: duplicate _check_lease; digest_data_root duplicates digest_tree; latest_store_backup does not filter incomplete backups; no test for a rename failing after READY; redundant root sync
- [ ] H53 · Task 14: the plan text still lists set_trust_generation (stale doc); NOT_FOUND is reported before a leftover stage
- [ ] H54 · Task 15: per-migration transaction unobservable (M5/M6); staging/ and journal_mode=DELETE unobserved; copy logic duplicated with backup._recover_and_snapshot; report wording
- [ ] H55 · Task 15: the pragma test calls _configure directly; the darwin _fsync is untested
- [ ] H56 · Task 16: the two policy-restore points share one expectation (READY present/absent not asserted); the two tombstone points share one expectation; crash_cases imports test modules
- [ ] H57 · Task 17: setup-uv pinned to a major tag, not a SHA; interpreter path check runs after worktree removal (resolve on nonexistent paths)
- [ ] H58 · Task 17: run_gate kill-hang reason line not tested end to end; the kill test sleeps 6 s
- [ ] H59 · the remaining final-review minors (M2, M4, M5, M6, M7, M8, M11, M12) and every "can-wait" triage line are parked for increment 2 — none is load-bearing for increment 1's claims.
- [ ] H60 · Final: WriterLease.__exit__ during an exception with open handles raises AssertionError (the real error is kept as __context__); this affects only tests and crash children, so fix it in increment 2 by adding a note and skipping release.
- [ ] H61 · Final: the darwin directory-fsync fallback gives a misleading reason text, though the tier is correct.
- [ ] H62 · Final: M9's message is misleading when both DBs are missing; refusing is still correct.
- [ ] H63 · Final: swap/prune mkdir still map ENOSPC to IO_ERROR; open_readonly's WAL-without-shm edge in _has_intents; parked for increment 2.

**SP1 đợt 2**

- [ ] H64 · Task 1: src/superbrain/core/kernel.py:180-182, src/superbrain/core/_wire_jsonrpc.py:48-58,75 — Call.__post_init__ does not catch UnicodeEncodeError on correlation_id.encode("utf-8"), validate_jsonrpc_id("") allows empty string while correlation_id requires minLength 1, and parse_jsonrpc_frame collapses omitted "id" (notification) vs explicit "id": null (note for Task 7 stdio shim & final review).
- [ ] H65 · Task 1: src/superbrain/core/kernel.py:197-198, src/superbrain/core/wire.py:354,371,511,514 — CallContext.__post_init__ emits boolean message for non-int deadline_ns and allows negative deadline_ns; normalize_call/encode_envelope type-annotate Mapping but check isinstance(..., dict) at runtime.
- [ ] H66 · Task 1: src/superbrain/core/canonical.py:19-20,44-47 — validate_json accepts arbitrary-precision Python int >4300 digits while canonical_json raises ValueError on internal oversized ints.
- [ ] H67 · Task 2: src/superbrain/core/_kernel_auth.py:20-38, src/superbrain/core/kernel.py:448-464, src/superbrain/storage/_policy_authority.py:36 — module-level circular import if superbrain.core._kernel_auth is imported before superbrain.core.kernel, and duplicated _GLOBAL_SCOPELESS_ACTIONS constant across core and storage.
- [ ] H68 · Task 2: src/superbrain/adapters/os/tls_material.py:38-59,245-249, src/superbrain/adapters/os/daemon_config.py:22-65 — verify_server_tls_files omits cryptography UnsupportedAlgorithm in PEM parse catch and _read_owner_only_file duplicates owner-only bounded file reader without O_NOFOLLOW + fstat.
- [ ] H69 · Task 2: src/superbrain/storage/_policy_mutations.py:154 — record_policy_authorized_revocation checks credential.principal_id with require_stored_uuid whereas Principal/KERNEL_POLICY_KINDS allow OPAQUE_ID.
