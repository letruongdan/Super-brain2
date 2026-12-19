# SP7 · Công việc có thể làm song song

Mục tiêu là khảo sát và chuẩn bị fixture riêng từng harness trước khi tích hợp adapter SP7. OpenCode và Antigravity có thể bắt đầu độc lập. Cursor mở cùng quy trình khi đã được cài.

**Nguồn và điểm xuất phát.** Dùng contract capture SP2 tại `bd4ef4b` làm mốc đọc ban đầu. Ghim lại SHA và schema digest trước khi tích hợp. Đặc tả mục 7 mô tả capture và provenance, mục 11.3 mô tả lớp 2, mục 17.3 quy định native receipt. O3 đặt phạm vi khảo sát hook/plugin, transcript và cơ chế quyền. [Đặc tả](../specs/2026-10-30-super-brain2-system-design.md) · [Kế hoạch tổng](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md)

## A · OpenCode

- [ ] Ghi bản thực tế có thể kiểm, OS, cấu hình và chế độ chạy. Lập bảng hook/plugin, kiểu dữ liệu transcript, định danh task/session và những trường dùng được để xác minh danh tính người nhận hoặc lời gọi model.
- [ ] Chuẩn bị fixture gốc đã làm sạch và envelope kỳ vọng cho phiên bình thường, phiên đổi người nhận, sự kiện thiếu trường, trùng, đến muộn hoặc ghi dở. Chỉ gán `sent_to_recipient` cho mục có bằng chứng đủ theo contract capture.
- [ ] Chuẩn bị ma trận kiểm lớp 2 trên checkout tổng hợp. Ghi ca có yêu cầu duyệt và ca đối chứng được phép trong phạm vi đã duyệt, cùng cách quan sát hành động thực tế.

**Bàn giao.** Bảng khả năng OpenCode, fixture phiên có đầu vào/kết quả kỳ vọng và danh sách phép thử cần chạy trên host thật. Ca khảo sát native đã được phép ghi phiên bản, cấu hình và biên bản riêng.

## B · Antigravity

- [ ] Ghi phiên bản Antigravity và bề mặt quan sát thực tế được khảo sát, chẳng hạn CLI hoặc host ứng dụng nếu có. Ghi hook/plugin, transcript, ngữ nghĩa session, điểm xác minh lời gọi model và cơ chế quyền theo đúng bề mặt đó.
- [ ] Chuẩn bị fixture riêng cho phiên bình thường, một task đổi phiên, sự kiện đến muộn, trùng, ghi dở hoặc hồ sơ người nhận chưa đủ. Ghi envelope kỳ vọng, trường hợp cần chờ dữ liệu và trạng thái bằng chứng.
- [ ] Chuẩn bị ma trận lớp 2 với ca cho phép và ca yêu cầu duyệt, cùng cách xác định yêu cầu duyệt có xảy ra và hành động có thực thi hay chưa. Mọi khảo sát native dùng profile và checkout đã duyệt.

**Bàn giao.** Bảng khả năng Antigravity, fixture riêng, kết quả khảo sát theo bề mặt và các điểm chưa xác minh. Một bề mặt chỉ được ghi nhận khả năng đã quan sát trên chính bề mặt đó.

## C · Bộ kiểm dùng chung và điều kiện mở Cursor

- [ ] Chuẩn bị định dạng chung cho mỗi fixture gồm ID host, phiên bản đã quan sát, input đã làm sạch, envelope kỳ vọng và trạng thái bằng chứng. Chuẩn bị assertion cho binding, dedup, thứ tự và giới hạn sự kiện dựa trên contract SP2.
- [ ] Lập mẫu biên bản native ghi host/version, OS, build shim, config digest, task, lời gọi đã quan sát, kết quả và kênh quan sát. Chuẩn bị ca dương và ca từ chối; fixture được lưu với nhãn fixture.
- [ ] Kiểm kê Cursor khi đã cài. Dùng cùng mẫu khảo sát nhưng sở hữu bộ mẫu và ma trận quyền riêng cho Cursor.

**Bàn giao.** Mẫu và assertion dùng chung ba harness, có phạm vi cụ thể cho từng kết luận. Các worktree harness chỉ trao đổi fixture đã làm sạch và contract version.

## Bổ sung ngày 2026-12-19 · Dữ liệu sử dụng theo harness

Áp dụng [đặc tả §12.4, §15 và §19](../specs/2026-10-30-super-brain2-system-design.md) và [đối chiếu TokenEconomizer](../../reviews/2026-12-19-tokeneconomizer-sp1-sp7.md). Trong khi SP4 còn mở, chỉ chuẩn bị dữ liệu tổng hợp độc lập cho phần này. Giữ nguyên candidate, seal và gate SP4. Đối chiếu bản ghim SP7 `20026179` với đặc tả bổ sung trước khi ghép. Lưu digest mới riêng, không thay bằng chứng cũ.

Đường dẫn mới dưới đây là vị trí dự kiến trên nhánh tích hợp. Với từng phần, ghi RED theo oracle trước khi triển khai, rồi lưu GREEN, đối chứng, mutation, hồi quy liên quan và review độc lập trên bản tích hợp. Chạy lệnh từ gốc repo. Kết quả fixture không thay native receipt hay full gate.

### C1 · Hợp đồng quan sát dùng chung

- [ ] Đối chiếu `docs/design/sp7/contract-pin-and-shared-harness.md` và ma trận SP6 A1. So SHA/schema hiện hành với pin SP2 cũ. Tạo `tests/fixtures/sp7/usage_matrix.json` có hàng riêng theo host, phiên bản, OS, TUI/headless, nguồn, binding, đơn vị, loại counter, model, cache, reasoning, reset, resume, parent/child, tool declared/loaded/used và bằng chứng từng trường. Không ghi nội dung prompt, lệnh thô hay token xác thực.
- [ ] Viết RED trong `tests/contract/test_sp7_usage_matrix.py` cho log bị cắt, hook lặp, sự kiện đảo thứ tự, tool khai báo nhưng chưa load, đã load nhưng chưa dùng, thiếu thông tin child, sai phiên bản và sai binding. Host không cung cấp trả `unavailable`, chưa xác minh trả `unknown`. Cả hai không được biến thành số 0 hoặc kết luận tool thừa.
- [ ] Bổ sung `validate_usage_matrix(matrix: UsageMatrix) -> None` vào `tests/support/sp7_contract.py`. Từ chối giá trị không có nguồn hoặc mâu thuẫn với pin. Nếu thiếu trường bắt buộc cho cách tính mới, lập đề xuất schema có version, migration, tương thích và restore. Giữ kết quả thiếu cho tới khi được duyệt và xác minh.

### A/B/C · Xác minh theo harness và nối về SP6

- [ ] OpenCode và Antigravity mỗi luồng thêm mẫu riêng dưới `tests/fixtures/sp7/` và ca vào `tests/contract/test_sp7_opencode_fixtures.py`, `tests/contract/test_sp7_antigravity_fixtures.py`. Với Cursor, ghi trạng thái khảo sát và chỉ mở kiểm thử live sau khi cài và đủ quyền. Không suy ra kết quả giữa các host hoặc từ plugin TE.
- [ ] Chuẩn hóa trường đã xác minh tại adapter tương ứng trong `src/superbrain/adapters/harness/`. Thêm `tests/integration/test_sp7_usage_report.py` chạy dữ liệu đã làm sạch qua capture → report SP6. Kiểm reset lũy kế, retry, cache gộp, reasoning gộp, cha/con, nhiều task cùng phiên và capture tắt. Không đọc lại log ngoài quyền hoặc nới contract lớp 2.
- [ ] Chạy `uv run python -m pytest -q tests/contract/test_sp7_usage_matrix.py tests/contract/test_sp7_shared_contract.py tests/contract/test_sp7_opencode_fixtures.py tests/contract/test_sp7_antigravity_fixtures.py tests/integration/test_sp7_usage_report.py`. Yêu cầu các ca đạt. Ghi receipt riêng cho parser, hook, model nhận, hành vi quan sát và lớp 2. Ghi `not_run` cho đường live chưa thử. Đối chiếu độ phủ report SP6 theo từng host.
- [ ] Bàn giao ma trận bằng chứng và giới hạn. Chỉ thống kê sử dụng tool. Không tắt capability, sửa cấu hình, nạp bản đồ repo thứ hai hoặc nhắc agent. Mọi thử nghiệm can thiệp sau SP7 cần quyết định riêng về quyền, báo nhầm, bảo vệ review/restore, cache và rollback.

## Điểm ghép và nghiệm thu

Ghim contract capture trước khi nối parser vào adapter và chạy đường capture/continuity thật qua shim. Mỗi harness giữ test và native receipt riêng. Lớp 2 cần chứng minh đúng hành vi hỏi duyệt và thực thi thực tế. Việc khảo sát sớm tạo đầu vào để tích hợp theo thứ tự SP1 → SP7. [Kế hoạch tổng](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md)
