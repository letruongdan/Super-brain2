# SP5 bước 1: thu lệnh thất bại của Claude Code

Trạng thái: chờ duyệt. Bốn lượt duyệt độc lập đều từ chối bản có phần nhận cặp đỏ → xanh. Ngày 2026-12-23 chủ dự án chọn chỉ giữ phần thu lệnh lỗi; phần nhận cặp chuyển sang bước 4 (F21 trong [deferred-work](../deferred-work.md)). Từng phát hiện nằm trong ghi chú [vòng 1](2026-12-23-sp5-step1-codex-review-fix-note.md), [vòng 2](2026-12-23-sp5-step1-codex-review-r2-fix-note.md), [vòng 3](2026-12-23-sp5-step1-codex-review-r3-fix-note.md) và [vòng 4](2026-12-23-sp5-step1-codex-review-r4-fix-note.md); ghi chú cũ mô tả mã không còn trong PR.

## Thay đổi so với `main`

- Bootstrap của Claude Code đăng ký thêm `PostToolUseFailure`. Codex không đổi.
- Adapter ánh xạ sự kiện này thành `command_result`, như `PostToolUse`. Lỗi của lệnh nằm trong `error` và `is_interrupt` của payload.
- Mọi phần khác của hook giống hệt `main`.

## Khác với bảng đã duyệt ở bước 0

Bảng yêu cầu digest mã nguồn trước và sau mỗi lệnh. Chủ dự án chọn dựa vào các lượt Edit và Write đã thu. Đặc tả §8.2 đã sửa theo; phần này làm ở bước 4.

## Giới hạn

- Checkout đã bootstrap từ trước cần một lượt bootstrap mới qua cổng duyệt.
- Tên sự kiện của host không được lưu. Một lượt công cụ thất bại chỉ nhận ra qua `error` hoặc `is_interrupt`.
- Văn bản lỗi của lệnh nay đi vào kho qua bộ lọc riêng tư. Sau khi ghép PR 15 (F16), test đi hết đường này xác nhận `--password hunter` trong văn bản lỗi được lưu thành `--password [redacted]`, còn phần lỗi khác giữ nguyên. Bộ lọc chỉ cố gắng che; các dạng còn sót ở D19.
- Các giới hạn có sẵn của đường thu áp dụng cho cả sự kiện này: F15, F17, F18, F19, F20.
- Chưa chạy với một phiên Claude Code thật; host trong test là giả lập theo dữ liệu khảo sát bước 0.
