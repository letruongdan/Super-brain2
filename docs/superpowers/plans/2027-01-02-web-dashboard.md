# Web Dashboard chỉ đọc · Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans task-by-task. Claude Code thực hiện theo từng ô, đọc AGENTS.md và CLAUDE.md trước. Tài liệu này là đề xuất giao việc, không cấp quyền ký, thay đổi máy thật hay tự nghiệm thu.

**Tech Stack** — Python >=3.11, uv.lock, pytest, SQLite, MCP. Đối chiếu Python 3.11 và 3.14 như CI.

**Spec** — [Đặc tả hệ thống](../specs/2026-10-30-super-brain2-system-design.md), [sổ gốc](../../deferred-work.md), mốc cf98d0f32a15fbced573ad98bdfafb6147d50c9f ngày 02/01/2027. Khi nguồn thay đổi, ghi chênh lệch, giữ nguyên quyết định của chủ dự án.

**Goal** — Chủ dự án mở một trang cục bộ để biết dữ liệu mới đến đâu, phần nào thiếu, skill nào được dùng, các phiên gặp lỗi gì và token theo từng công cụ. Đây là đề xuất sau SP7, chưa có phê duyệt triển khai.

**Architecture** — [Kế hoạch tổng dòng 136–140](2026-11-10-super-brain2-parallel-development.md#L136) và [O11 §3.9](../../notes/2026-11-26-sp3-o11.md#L229) đã yêu cầu dữ liệu có cấu trúc và tách khỏi review_web. Tại cf98d0f3 có [UsageReport.report](../../../src/superbrain/application/usage_report.py#L34), [collect_session_report](../../../src/superbrain/application/session_report.py#L67) và [collect_cost_report](../../../src/superbrain/application/cost_report.py#L47). Chưa thấy kế hoạch riêng, lệnh dashboard, giao diện hay test dashboard trong main trước tài liệu này. [review_web](../../../src/superbrain/review_web/server.py) là trang duyệt tạm thời.

**Global Constraints** — Áp dụng đầy đủ [quy trình chung](2027-01-02-post-sp7.md). Đề xuất bản đầu là trang HTML tĩnh mở cục bộ từ bản tổng hợp do chủ xuất chủ động. Không máy chủ mới, không tự làm mới, không thêm tài khoản hoặc phụ thuộc. Chỉ dữ liệu tổng hợp cho phép đi vào file. Nếu cần xem trực tiếp, trình thiết kế endpoint chỉ đọc tách quyền như kế hoạch gốc. Không cho JavaScript gọi /v2/operator/report, mở DB, giữ profile hay khóa. Không dùng review_web hoặc quyền ký để cấp quyền Dashboard.

> **Cập nhật 2027-01-02 22:00 (+07):** chủ dự án chọn trang xem trực tiếp. Phần snapshot tĩnh bên dưới được thay bằng [thiết kế trang xem trực tiếp](../specs/2027-01-02-dashboard-design.md). Chủ dự án đã duyệt thiết kế đó, cách A.

## WEB-0 · Chốt phạm vi và nguồn trước UI

- [ ] Viết docs/superpowers/specs/post-sp7-dashboard-data.md. Chốt với chủ dự án lựa chọn snapshot so với endpoint quan sát trực tiếp. Chưa có quyết định chỉ làm prototype dữ liệu giả.
- [ ] Lập bảng nguồn → đơn vị → mẫu số → chưa có dữ liệu → quyền cho từng thẻ bên dưới. Phân biệt tổng toàn kho với repo. Dữ liệu toàn kho không được gắn nhãn một repo. Chưa có API phù hợp thì ghi unavailable, không truy vấn SQLite từ UI.
- [ ] Mô tả nguy cơ file được chia sẻ nhầm, dữ liệu nhập không tin cậy, hồ sơ quá hạn. Kiểm tra quy tắc dừng trước đề xuất bảo vệ mới. Chỉ xuất cục bộ vào vị trí riêng do chủ chọn, ngoài Git.
- [ ] **Đạt** khi có ma trận từng trường, phương thức tạo dữ liệu và quyết định về giới hạn độ mới. Lưu biên bản WEB-0. Không tự mở cổng mạng.

| Màn hình | Nội dung tối thiểu | Hành vi cần thử |
|---|---|---|
| Tổng quan | Thời gian quan sát, phiên bản, khoảng đo, độ phủ, gap và cảnh báo | ready=true kèm gap vẫn có cảnh báo. Không hiện chữ trực tuyến cho snapshot. |
| Bàn giao và phiên | Số việc, số phiên theo host, tiếp tục, kết quả, lỗi lặp sau sửa | Có task chưa đóng và outcome thành công. Không suy ra một cái từ cái kia. Không hiển thị câu lệnh thô. |
| Skill và bài học | Gợi ý, đã cấp, ACK, tự khai, quan sát, trạng thái xác minh và thu hồi theo tổng | Không gọi tự khai là đã xác minh. Không vẽ phễu nếu mẫu số khác. |
| Token và chi phí | Mỗi host và model có input, cache, output, reasoning, số thiếu, nguồn | Không cộng cache và reasoning trùng. Chưa biết giá không hiển thị 0 đồng. |
| Vận hành | Thời điểm doctor, bản sao gần nhất đã kiểm, tình trạng thu, số chờ rà soát nếu được phép | Tách bản sao tồn tại với đã khôi phục thử. Không nút ký, sửa, gỡ, khôi phục hay mở duyệt. |

## WEB-1 · Hợp đồng dữ liệu đã lọc

- [ ] Tạo tests/domain/test_dashboard_snapshot.py. Ca test_snapshot_missing_is_not_zero phải phân biệt 0, unknown, unavailable, partial. Ca test_snapshot_drops_unlisted_fields gắn chuỗi canary vào đường dẫn, token bí mật giả, text lệnh, prompt, nội dung skill, ID người dùng và trường lồng.
- [ ] Chạy `uv run --locked pytest -q tests/domain/test_dashboard_snapshot.py`. Ghi RED do thiếu projection, triển khai tối thiểu, chạy lại GREEN.
- [ ] Đề xuất src/superbrain/application/dashboard_snapshot.py với `build_snapshot(reports: Mapping[str, JsonValue], generated_at: str) -> dict[str, JsonValue]`. Chỉ chọn trường nằm trong hợp đồng. Chỉ dùng chỉ số từ application, không tính lại trong trình duyệt. Nếu cần tổng hợp mới, viết trong domain và dùng chung với CLI. Kiểm ranh giới import trước khi tạo file.
- [ ] Dùng cấu trúc đề xuất dưới đây. Chỉ chấp nhận phiên bản đã biết, thời gian có múi giờ và số đếm không âm. Không dùng null không có lý do. Không xuất chi tiết hàng thô.

~~~json
{"schema_version":1,"generated_at":"2027-01-02T06:00:00Z","scope":"owner","since":null,"sections":{"capture":{"state":"partial","metrics":{"gaps":2},"reason":"missing_events"},"cost":{"state":"unavailable","metrics":{},"reason":"no_source"}}}
~~~

- [ ] **Đạt** khi cùng fixture khớp từng số với báo cáo nguồn, không có canary trong JSON, không đột biến dữ liệu đầu vào. Commit riêng hợp đồng cùng test.

## WEB-2 · Hiển thị và khả năng sử dụng

- [ ] Tạo tests/cli_api/test_dashboard_render.py với các ca test_render_partial, test_render_old_snapshot, test_render_safe_text, test_render_empty. Thử chuỗi chứa dấu ngoặc HTML và Unicode tiếng Việt. Chạy `uv run --locked pytest -q tests/cli_api/test_dashboard_render.py` trước và sau.
- [ ] Triển khai hàm `render_snapshot(snapshot: Mapping[str, JsonValue]) -> str` ở src/superbrain/composition/dashboard_render.py. Dùng HTML ngữ nghĩa, CSS nội tuyến, điều hướng bằng anchor, bảng có tiêu đề, không script, CDN hay font từ xa. Dùng escape cho mọi giá trị động. Thứ tự từ tổng quan xuống nguyên nhân thiếu rồi tới các bảng.
- [ ] Thử trình duyệt ở 390, 768 và 1440 px, phóng 200%, dùng Tab và Enter. Không cuộn ngang toàn trang, giữ tiêu đề và thông tin đơn vị. Có mô tả chữ ngoài màu. Chụp 3 trạng thái đủ, thiếu và không dữ liệu với fixture.
- [ ] **Đạt** khi mọi thẻ ở WEB-0 xuất hiện hoặc nêu lý do thiếu, nhãn thời gian tạo rõ ràng, không có truy cập mạng. Lưu ảnh đã kiểm bằng mắt và kết quả test.

## WEB-3 · Xuất file độc lập

- [ ] Tạo tests/integration/test_dashboard_export.py. Trên fixture sạch kiểm test_export_read_only, test_export_denied_profile, test_existing_file_preserved, test_snapshot_without_daemon. Ghi dấu trước sau của số bản ghi nghiệp vụ, bao gồm outcome, ledger, đề xuất, delivery và quyết định. Tách nhật ký truy cập vốn có.
- [ ] Sau quyết định WEB-0, đề xuất `brain dashboard export --profile <operator_profile> --output <absolute.html> [--since <ISO8601>]` do chủ thực hiện. Đây là lệnh dự kiến. Phần xuất ở src/superbrain/composition/dashboard_entry.py theo mẫu report_entry.py, chỉ tiến trình xuất dùng client sẵn có nếu được duyệt. Trang HTML không có quyền operator. Không phát minh đường truyền thông tin đăng nhập cho browser.
- [ ] Chạy `uv run --locked pytest -q tests/integration/test_dashboard_export.py tests/cli_api/test_review_web.py tests/integration/test_usage_report.py`. Kiểm tệp đầu ra không có đường dẫn profile, khóa, script, ID, canary hay biểu mẫu. Thử sai role, không đủ quyền, lỗi lấy từng phần, file có sẵn. Khi bị từ chối không tạo file. Mở lại file đã xuất khi không kết nối daemon.
- [ ] **Đạt** khi chênh lệch dữ liệu nghiệp vụ bằng 0, không ghi đè file có sẵn, từ chối đúng vai trò, review_web giữ nguyên test. Chưa có nguồn an toàn thì chỉ phát hành mẫu bằng dữ liệu giả.

## WEB-4 · Nghiệm thu và bàn giao

- [ ] Chạy lại toàn bộ ca WEB-1–WEB-3, kiểm số liệu cùng khoảng thời gian cố định với CLI, ghi cả giới hạn trang và khoảng thời gian từng báo cáo nếu các lần đọc không nguyên tử.
- [ ] Tạo docs/runbooks/dashboard.md và docs/reviews/post-sp7/WEB-4.md. Phân biệt kiểm tra fixture, dùng thật được chủ cho phép, máy thử và chức năng hoãn. Nêu cách tạo lại, tuổi dữ liệu và cách giữ file riêng tư.
- [ ] **Review Focus** — Kiểm độc lập năm trường hợp gap dù ready, sai mẫu số, dữ liệu nhạy cảm lồng sâu, báo cáo bị cắt và mở snapshot cũ. Chỉ công bố Dashboard dữ liệu thật khi WEB-0–WEB-4 đủ chứng cứ. Streaming, chỉnh cấu hình, duyệt và phát hành từ web nằm ngoài gói này.
