# Super-brain2 · Báo cáo toàn dự án ngày 02/01/2027

**Kết luận cho chủ dự án** — Có thể tiếp tục dùng hằng ngày trên Windows trong phạm vi đã nghiệm thu. Cả bảy giai đoạn đều có mã trên main. SP6 và SP7 được đóng kèm điều kiện theo dõi. Chưa nên công bố rằng hệ thống đã chứng minh tăng năng suất, ghi đủ mọi phiên, khôi phục được sau mất ổ đĩa hoặc hoạt động tương đương trên mọi nền tảng.

Mốc kiểm tra khoảng 13:56–14:02 UTC+7. Đối tượng là toàn bộ kết quả tích hợp sau các đợt làm việc với Claude Code. Git ghi nhận cả các đóng góp và kiểm tra từ công cụ khác, nên không quy toàn bộ mã cho một tác giả. Đây là đánh giá tiến độ và bằng chứng theo từng giai đoạn, không phải phê duyệt phát hành hay kiểm toán từng dòng.

## 1. Bằng chứng trực tiếp

| Kiểm tra | Kết quả và giới hạn |
|---|---|
| Nguồn | HEAD, origin/main tại máy, HEAD từ git ls-remote và thư mục cài C:\Users\<tên>\super-brain2-app cùng ở [cf98d0f3](https://github.com/letruongdan/Super-brain2/commit/cf98d0f32a15fbced573ad98bdfafb6147d50c9f), PR #61. Không thấy thay đổi src hay tests trong checkout, src bản cài sạch. Có hướng dẫn và cấu hình host cục bộ cùng dấu thời gian Graphify. Không suy ra mọi tiến trình trong bộ nhớ đã nạp đúng mã. |
| Tích hợp | git merge-base --is-ancestor xác nhận tag sp2-windows-m1-r64 và các mốc 4f399307, dff0b8cd, e1bc55a8, 79481b83, 6a6fccad, f3250d7a đều có trong HEAD. GitHub không trả PR hay issue mở, chưa có GitHub Release. Công việc còn lại được quản lý trong repo. |
| [GitHub Actions #353](https://github.com/letruongdan/Super-brain2/actions/runs/53261417549) | push đúng HEAD, lần 1, 13:40:12–13:51:25. API jobs với per_page=100 trả 38/38 thành công, gồm 32 phần chạy và 6 job tổng hợp cho Windows 2022, Ubuntu và macOS × Python 3.11 và 3.14. Đây là số job. Không suy ra mọi test có điều kiện đều đã chạy. |
| Quy mô | Git theo dõi 453 file Python trong src, 311 file test_*.py dưới tests, 224 file trong docs/reviews trước báo cáo này. Có quy trình [cài đặt](../runbooks/install.md), [chẩn đoán](../runbooks/doctor.md), [nhật ký](../runbooks/logs.md) và [phát hành skill](../runbooks/publish-skills.md). Thiếu README ở gốc để dẫn đường cho người mới. |
| Kiểm tra tại máy | 245 passed trong 0,43 giây theo pytest. Lệnh tái hiện bên dưới. Không chạy lại toàn bộ ma trận CI tại máy. |
| MCP thực tế | prepare_task đã trả bài học và skill, ghi bàn giao thành công. get_health(deep=false) trả ready=true, store 18, policy 15, capture_gap_present. Lúc chuẩn bị tác vụ còn có snapshot_unavailable, context_unavailable, finishing_gates_unavailable, open_handoffs_present và continuity_truncated. Các mã sau thuộc lần gọi này. Không kết luận cả hệ thống luôn mất ngữ cảnh. |
| Sao lưu | Thấy hai cặp thư mục store và policy ngày 02/01, cập nhật khoảng 13:46 và 13:48. Chưa kiểm nội dung, nguồn tạo tự động hay thủ công, khả năng khôi phục hoặc bản sao ngoài máy. |

~~~powershell
.venv/Scripts/python.exe -m pytest -q tests/domain/test_lesson_lifecycle.py tests/domain/test_lesson_serving.py tests/domain/test_observed_fixes.py tests/domain/test_handoff_limits_and_budget.py --disable-warnings
~~~

## 2. Đánh giá từng giai đoạn

Đối chiếu [đặc tả, phần 15–17](../superpowers/specs/2026-10-30-super-brain2-system-design.md#L1615) với lịch sử, hồ sơ đóng và test. Các số liệu dưới đây thuộc chính phiên bản ghi trong hồ sơ.

| Giai đoạn | Thành quả có bằng chứng | Giới hạn nghiệm thu |
|---|---|---|
| SP1 · Nền tảng | Đã tích hợp kho dữ liệu, chính sách, daemon, MCP, quy trình duyệt và áp dụng. Dịch vụ hiện phản hồi. [Kernel](../../src/superbrain/core/kernel.py) và [test bootstrap](../../tests/integration/test_i3_rereview_bootstrap_and_handoff.py) còn trong cây hiện tại. | Còn các tình huống hoàn tác, khôi phục thủ công F177/F186. Phụ lục H cần phân loại lại. |
| SP2 · Thu phiên và bàn giao | [Mốc Windows](../notes/2026-11-26-sp3-o11.md) đã tích hợp. Có [test chuyển người làm](../../tests/integration/test_handoff_lifecycle_and_takeover.py) và [test sau khôi phục](../../tests/storage/test_handoff_restore_and_epochs.py). Bàn giao thật giữa nhiều công cụ được ghi nhận thêm ở SP7. | M1 có tag và mốc tích hợp. Chưa đối chiếu đầy đủ bộ biên nhận ngoài repo của bài ngắt tiến trình, ACK và từ chối checkout khác theo [kế hoạch](../superpowers/plans/2026-11-18-sp2-capture-continuity.md#L275). Cảnh báo mất sự kiện vẫn hiện. |
| SP3 · Skill | [O11a/b](../notes/2026-12-05-sp3-o11a-b-results.md) có 2/2 checkout, mỗi nơi 10 assertion, kiểm tra lại độc lập. [O11c](../notes/2026-12-05-sp3-o11c-super-brain2.md) có 5 ứng viên có thể dùng lại trên 8 đơn vị chấm. | O11b chưa chứng minh cấp qua MCP. Ứng viên O11c chưa phải lượt tái sử dụng. Bằng chứng mạnh hơn đến từ M2. |
| SP4 · Rà soát và nâng phạm vi | **Đã ký 22/12** tại dff0b8cd. [Hồ sơ ký](../notes/2026-12-22-sp4-6-final-signoff.md) và [báo cáo đóng](2026-12-22-sp4-final-closure.md) xác nhận O9 đạt 7/7, M2 đạt 5/5 trên công việc thật. Thay thế kết luận còn thiếu bằng chứng ngày 21/12. | Khi ký đã chấp nhận thiếu CI macOS ở chính mốc cũ. CI mới xanh cả ba hệ, O9 trên Linux/macOS vẫn bị từ chối theo E1/E2. A6/A7 là việc quản lý file cần kiểm kê lại. |
| SP5 · Bài học | **Đã đóng 25/12**. [Tám bước 0–7](2026-12-25-sp5-closure.md) gồm thu lệnh, vòng đời, ký, thu hồi, cấp qua MCP, đánh giá offline và nhập skill. 8/8 skill nhập có hash khớp. Sau rà lại đã sửa F109/F123/F128 tại e1bc55a8. | Đọc đủ, tự khai dùng và hành vi thực tế là ba mức khác nhau. F15/F22 vẫn giới hạn việc tự xác minh. F69, F108 từng được nêu là việc cần làm, nay đã đánh dấu xong. |
| SP6 · Báo cáo và học tự động | **Đóng và theo dõi 01/01**, 79481b83. [Bảy bước](2027-01-01-sp6-closure.md) có báo cáo sử dụng, phiên, token, bài học tự động, cảnh báo cấu hình cũ, chia sẻ skill và mở khóa sau khôi phục. Đã thấy dùng lại ở việc sau, truyền bài giữa hai công cụ, tạo skill từ việc nhiều bước. | **M3 chưa đủ bằng chứng**. Còn 2/5 ca thực tế. Ba lượt dùng rõ đều thuộc skill A, lượt skill B có gợi ý ngay trong đề bài. Không đủ cơ sở mạnh để khẳng định đạt ngưỡng hai skill. |
| SP7 · Mở rộng công cụ | **Đóng và theo dõi 01/01**. [Hồ sơ SP7](2027-01-01-sp7-closure.md) ghi PR #58 và #59. Hai cặp Claude Code ↔ OpenCode, Codex ↔ Antigravity bàn giao hai chiều trên kho tạm. Token OpenCode khớp 17/17 bước. Trên kho thật mỗi công cụ mới khớp 4 yêu cầu. | agy -p bị từ chối prepare_task trên kho thật. Chưa xác minh giao diện tương tác, desktop, phiên con Antigravity, patch OpenCode, model trả phí, nhiều ngày làm việc. Cursor ngoài phạm vi. 8.234 test Windows là kết quả cũ ở 95b6e09e. |
| Sau SP7 | [PR #60](2027-01-02-brain-always-open-note.md) bổ sung start/stop/autostart, [PR #61](2027-01-02-backup-restore-note.md) thêm sao lưu hằng ngày và khôi phục qua SSH, cảnh báo bài học có thể hoạt động trở lại. F190/F191/F107 đã đóng. | F200 còn trường hợp cạn bộ nhớ. F219/F220 ghi giới hạn vận hành. Hồ sơ ghi kho thử 5.800 blob trên Windows mất 111 giây lần đầu, 18,7 giây về sau, 26,5 giây khi có tải. Chưa có số đo khôi phục sau mất ổ máy thật. |

## 3. Điểm xuất sắc và điểm làm tốt

**Xuất sắc nhất là cách kiểm chứng việc dùng lại tri thức.** M2 kiểm tra từ lúc tạo trong repo X, giới hạn phạm vi, nâng phạm vi có phê duyệt đến lúc nhận ở Y. Hồ sơ O11 và SP6 ghi rõ đâu là quan sát, đâu là tự khai và đâu là ca yếu. Nhờ vậy có thể kiểm tra độc lập một lời tuyên bố về khả năng nhớ và dùng lại.

**Xuất sắc về kiểm thử tích hợp.** Ma trận CI xanh ngay lần đầu ở commit mới nhất, có thử nghiệm trên host thật, thử hoàn tác giữ hook riêng và kiểm lại từng bước token. Giá trị cao nhất là phát hiện lỗi qua sử dụng thực tế, chẳng hạn lỗi chờ phản hồi khi daemon tắt ở [PR #55](2027-01-01-daemon-stop-queue-note.md).

**Làm tốt về vận hành.** Dự án đã đi từ triển khai nền tảng đến cài và dùng được trên Windows, có quy trình bàn giao, tự mở, lưu bản sao và ghi nhận số liệu thiếu. Giới hạn lớn là độ đầy đủ của dữ liệu. Theo SP7, hook thêm khoảng 0,7–0,85 giây mỗi lần gọi lúc máy rảnh, có thể đến 2 giây lúc bận. Bước cuối OpenCode có thể chờ phiên kế tiếp, Antigravity có thể thiếu số cuối sau khi bị từ chối.

## 4. Phát hiện trực tiếp cần xử lý

1. **Hướng dẫn xem báo cáo không chạy được theo ví dụ.** [install.md dòng 192–211](../runbooks/install.md#L192) có sáu ví dụ dùng `--config`. Thử report và report cost trả `invalid_input`. Trợ giúp bản cài và [bộ phân tích tham số](../../src/superbrain/composition/report_entry.py#L32) yêu cầu `--profile` và dùng operator client. Profile Codex của phiên trả `identity_mismatch`. Cần đồng bộ cả ba lệnh, nêu đúng vai trò và kiểm ví dụ trong môi trường thử. Không đổi danh tính để lấy số liệu. Chưa xác định được tổng task, tỉ lệ dùng lại, số token hay mức tiết kiệm hiện tại.
2. **Độ phủ ghi phiên đang thiếu.** [Hướng dẫn doctor](../runbooks/doctor.md#L120) nêu sự kiện bị mất không khôi phục được. Kiểm tra nông không cho biết thời điểm, số lượng, công cụ hay còn phát sinh mới. Chưa có cơ sở gán cảnh báo cho F185. Cần phân biệt khoảng trống cũ, hàng đợi chưa giao và sự kiện mới mất.
3. **Sổ tổng hợp đã cũ.** Bảng ngày 26/12 ghi 181 việc mở. Đếm trực tiếp ngày kiểm tra là 208, chênh 27. Không suy ra có 27 lỗi mới vì có cả ghi mới và đóng việc cũ. A6 nói có bảy file chưa theo dõi, trạng thái Git hiện không cho thấy bảy file SP4 đó. G6 cũng xác nhận checkbox kế hoạch cũ không đáng dùng để tính tiến độ.

## 5. Toàn bộ việc còn lại

[Chỉ mục 352 mã và liên kết từng dòng](2027-01-02-project-status-index.md) · [Sổ nguồn](../deferred-work.md). Đếm theo mã duy nhất, không theo số ví dụ trong một dòng. Một mục có thể gộp nhiều hiện tượng hoặc là quyết định hoãn. Không coi số mục là tỉ lệ sản phẩm hoàn thành.

| Nhóm | Mở | Chấp nhận rủi ro | Đã xong |
|---|---:|---:|---:|
| A · Sau SP4 | 2 | 0 | 5 |
| B · Hiệu năng và thời gian | 6 | 0 | 1 |
| C · CI chưa rõ nguyên nhân | 11 | 0 | 2 |
| D · Giới hạn đã chấp nhận | 0 | 21 | 0 |
| E · Nền tảng và host | 8 | 0 | 1 |
| F · Sản phẩm | 175 | 3 | 42 |
| G · Việc nhỏ | 6 | 0 | 0 |
| **A–G** | **208** | **24** | **51** |
| H · Ghi chú SP1 chưa đối chiếu | 69 | 0 | 0 |

Trong 208 mục có **2 cao, 67 vừa và 139 thấp**. Hai mục cao cùng liên quan tự xác minh bài học sửa lỗi. F15 thiếu dữ liệu phiên bản từ hook theo sổ, F22 còn phần xác minh bằng chứng cuối, lệnh đơn và khoảng trống. [capture_ingest.py](../../src/superbrain/application/capture_ingest.py#L180) yêu cầu khớp phiên bản và dấu vết cấu hình với Layer 2. Không có phép đo mọi hook thật trong lần này. Chủ dự án đã chọn chỉ hiển thị cặp lệnh và giữ bước ký đối với xác minh này. Cơ chế dùng bài do agent tự viết ở SP6 vẫn có thể chạy. Chỉ mở lại hai mục khi muốn tự xác minh.

## 6. Thứ tự ưu tiên đề xuất

| Ưu tiên | Việc và căn cứ | Điều kiện đủ để kết luận |
|---|---|---|
| 1 · Độ tin cậy dữ liệu | Đo theo từng host, đối chiếu F30, F73–74, F129, F145, F185, F198, F200. Tách lệnh lỗi, thiếu call_ref, phiên chưa đóng và daemon bị gián đoạn. | Với một cửa sổ đo có mốc đầu cuối, khớp số gửi, nhận, chờ, từ chối và mất. Không còn phần chênh không giải thích được. |
| 1 · Quyền riêng tư | F96/F117 giới hạn 128 mục và bỏ sót log. F169 tắt thu nhưng hàng đợi có thể được nhập lại. F189 cần xem xét nguồn gốc không rõ khi nâng phạm vi. | Ghi rõ phần chưa quét, kiểm hành vi tắt rồi bật, phân biệt nguồn không xác định. Vùng đã chạm mốc dừng cần quyết định thiết kế của chủ dự án. |
| 1 · Khả năng phục hồi | F220 sao lưu cùng ổ, chưa mã hóa, giữ 7 bản mỗi loại nên có thể không đủ 7 ngày. F177/F186 liên quan hoàn tác và recovery_required. | Diễn tập trên bản sao cô lập có sự cho phép, đo mất dữ liệu và thời gian phục hồi, kiểm tra thu hồi còn hiệu lực. Có phương án ngoài ổ chính trước khi phụ thuộc hoàn toàn. Backup đã qua vòng 4, vòng kế tiếp phải dừng để quyết định. |
| 2 · M3 và SP7 | F213 cần một thất bại thật để lại kết quả và bài học, một bài sai bị báo rồi ngưng, một lượt dùng rõ skill B. F215–218 cần quan sát qua nhiều ngày. | Ghi từng ca với biên nhận đọc, kết quả độc lập, không gợi sẵn quy trình. Kiểm tra agy tương tác và bàn giao ở công việc thật. |
| 2 · Trải nghiệm vận hành | Sửa tài liệu report, đối chiếu F105, F170, F201, F205–207 và F219. | Ví dụ chạy được theo vai trò, phân biệt tự khai và quan sát, số liệu thiếu hiện rõ, trạng thái việc dở đáng tin. |
| 3 · Mở rộng | E1–E6, E8–E9, các lỗi thời gian B/C, danh sách H. Giữ riêng O9, O12 ngoài SSH, Linux/macOS thật, Cursor và kiểm giấy phép skill. | Biên nhận theo từng nền tảng, đối chiếu mã cũ trước khi mở việc mới. Không đánh đồng CI xanh với host thật. |

**Chưa cần coi là lỗi chặn sử dụng nội bộ** — Jev vẫn not_run theo hồ sơ, phép đo đối chứng tạm ẩn bài học bị hoãn, tự rà sau phiên chưa bật, chưa có dữ liệu để sinh thêm quy tắc từ sửa lặp lại. SP6 ghi chưa phát hành gói skill công khai. Nếu mục tiêu là chứng minh tiết kiệm, cần đo cùng loại công việc, tính cả thời gian hook, số lần làm lại, chất lượng kết quả và token thiếu trước khi kết luận.

**Giới hạn kiểm tra** — Chưa chạy lại M1/M2, doctor sâu, quy trình ký, thay đổi cấu hình hoặc khôi phục. Không mở khóa, phê duyệt, sửa mã hay chỉnh sổ nguồn. Chỉ mục phản ánh nhãn đã ghi, chưa tái hiện từng mục. Kết luận phù hợp nhất hiện tại là tiếp tục dùng Windows có theo dõi, ưu tiên độ tin cậy và bằng chứng thực tế trước khi mở rộng.
