# SP5 bước 1: thu lệnh thất bại và nhận cặp đỏ → xanh

Trạng thái: đã viết lại sau lượt duyệt độc lập thứ nhất (từ chối), chờ duyệt lại. Từng phát hiện và cách sửa nằm trong [ghi chú sửa lỗi](2026-12-23-sp5-step1-codex-review-fix-note.md).

## Thay đổi so với `main`

- Bootstrap của Claude Code đăng ký thêm `PostToolUseFailure`; adapter ánh xạ nó thành `command_result`. Codex không đổi.
- Hook ghi `command_observation` và `source_edit` vào `source_metadata` (đặc tả §7.1). Cả hai chỉ tính từ chính thông báo.
- `domain/capture/command_proof.py` tìm cặp đỏ → xanh từ các sự kiện đã lưu. Chưa có đường production nào gọi hàm này; bước 3 và 4 sẽ dùng.

## Khác với bảng đã duyệt ở bước 0

Bảng yêu cầu digest mã nguồn trước và sau mỗi lệnh. Ngày 2026-12-23 chủ dự án chọn dựa vào các lượt Edit và Write đã thu. Đặc tả §8.2 đã sửa theo.

## Giới hạn

- **Host chưa bao giờ được xác minh trên đường thật** (F15 trong [deferred-work](../deferred-work.md)), nên mọi cặp hiện có `host_verified` là false và chưa đủ để xác minh bài học.
- Kiểm cùng task chưa có; hiện ràng theo cùng phiên. Bước 4 thêm điều kiện này.
- Lượt sửa file bất kỳ trong checkout đều được tính, kể cả tài liệu, file bị ignore, hay một lượt sửa rồi hoàn lại. Test chập chờn vẫn có thể lọt.
- Sửa ngoài Edit và Write không được nhận ra, nên không có cặp.
- Đường dẫn được so theo chữ. File sửa qua một tên khác của checkout (symlink, tên ngắn 8.3) không được tính là lượt sửa.
- Trọng số của hai file test mới trong `scripts/gate.py` là ước lượng, cần đo lại trên Windows.
- Chưa chạy với một phiên Claude Code thật; host trong test là giả lập theo dữ liệu khảo sát bước 0.
