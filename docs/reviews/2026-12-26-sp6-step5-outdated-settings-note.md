# SP6 bước 5: brain báo cấu hình đã cũ và soạn đề xuất

Thiết kế: `docs/superpowers/specs/2026-12-26-sp6-step5-auto-proposals-design.md`. Chủ dự án chọn phạm vi ngày 2026-12-26.

## Vòng review

- `auto proposals / design: round 1 (area total: 1)`: Codex REJECT, 8 điểm. Trả lời ở mục 8 của thiết kế. Phần dò được thiết kế lại
  để chỉ đọc kho, không thêm lớp bảo vệ nào.
- Vòng 2 của Codex dừng giữa chừng vì hết credit, không có kết luận. Mã **chưa** có review độc lập.

## Đã đổi

- `application/bootstrap_status.py`: tính cấu hình đã cũ từ proposal đã áp dụng.
- `plan_fresh` của planner: cùng hàm lập kế hoạch, không đọc đĩa.
- Đường gọi `/v2/operator/bootstrap/status`, chỉ đọc, chỉ cho khóa của chủ.
- `brain bootstrap --outdated`, mục `harness.settings_version` của `brain doctor`, một dòng cảnh báo khi `brain serve` mở.
- Không đổi schema, tool MCP, phần áp dụng hay hoàn tác.

## Kiểm

- 14 test mới, trong đó một test chạy `serve` và dòng lệnh thật: báo, soạn, một cặp bị sửa tay vẫn không chặn cặp kia, áp dụng xong
  thì doctor hết báo cặp đó dù báo cáo cũ còn dùng được.
- Thử phá mã ở 10 chỗ. Chín chỗ bị test bắt ngay; chỗ còn lại (trạng thái chung của doctor) đã có thêm test.
- Windows: chưa chạy.

## Lens của phần mã

| Lens | Kết quả |
|---|---|
| 1 Dừng giữa hai bước | Giữ: chỉ đọc; việc soạn là đường `bootstrap` cũ |
| 2 Khôi phục, hoàn tác | Giữ: tính lại từ trạng thái proposal mỗi lần |
| 3 Bản cũ | Giữ: không đổi định dạng; tên phần cũ và lệnh `mcp --profile` có test |
| 4 Mọi đường | Giữ: `serve`, doctor và lệnh dùng chung một hàm. Doctor `--offline` và `--fix` không có mục này, có ghi trong thiết kế |
| 5 Luồng chủ | Giữ: test thay hàm đọc đĩa bằng lỗi mà kết quả không đổi |
| 6 Quyền | Giữ: khóa của công cụ bị từ chối; profile được kiểm lại khi soạn |
| 7 Không rõ | Giữ: `unknown` không bao giờ là `current`; một proposal hỏng làm cả phép dò trả lỗi |
| 8 Dữ liệu rời máy | Dòng log chỉ có số lượng. Lý do của proposal có đường dẫn Python, chỉ ở trong kho |
| 9 Bên ngoài đổi | Giữ: việc soạn đọc file lúc đó và ghim như cũ |
| 10 Bằng chứng | Mỗi ca âm có ca dương đi kèm |
| 11 Tài liệu | Đã sửa đặc tả 11.1, runbook và thiết kế |
