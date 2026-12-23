# SP5 bước 1: thu lệnh thất bại và nhận cặp đỏ → xanh

Trạng thái: ba lượt duyệt độc lập đều từ chối. Ngày 2026-12-23 chủ dự án chọn thiết kế gọn lại; bản này chờ duyệt. Từng phát hiện nằm trong ghi chú [vòng 1](2026-12-23-sp5-step1-codex-review-fix-note.md), [vòng 2](2026-12-23-sp5-step1-codex-review-r2-fix-note.md) và [vòng 3](2026-12-23-sp5-step1-codex-review-r3-fix-note.md).

## Thay đổi so với `main`

- Bootstrap của Claude Code đăng ký thêm `PostToolUseFailure`; adapter ánh xạ nó thành `command_result`. Codex không đổi. Phần còn lại của hook giống hệt `main`.
- `domain/capture/command_proof.py` suy ra cặp đỏ → xanh từ các sự kiện đã lưu (đặc tả §7.1). Chưa có đường production nào gọi hàm này; bước 3 và 4 sẽ dùng.

## Khác với bảng đã duyệt ở bước 0

Bảng yêu cầu digest mã nguồn trước và sau mỗi lệnh. Chủ dự án chọn dựa vào các lượt Edit và Write đã thu. Đặc tả §8.2 đã sửa theo.

## Giới hạn

- **Host chưa bao giờ được xác minh trên đường thật** (F15 trong [deferred-work](../deferred-work.md)), nên mọi cặp hiện có `host_verified` là false và chưa đủ để xác minh bài học.
- **Vị trí lượt sửa thường không biết** (F19). Bộ lọc riêng tư che phần lớn đường dẫn tuyệt đối. Thử với 705 file Python của repo: giữ lại 0 đường dẫn dưới `D:\ensemble-agents\Super-brain2`, 24 dưới `/home/user/Super-brain2`. Cặp khi đó có `edit_in_checkout` là false.
- Bộ lọc cũng che một phần lệnh: với `python -m pytest -q <file test>`, 178 trong 272 file test của repo còn nguyên. Lệnh bị che không cho cặp.
- Sự kiện bị bộ lọc từ chối hoặc vượt 1 MiB không để lại CaptureGap (F17), nên dãy có thể thiếu một sự kiện mà không lộ ra. Một lần chạy hay một lượt sửa có thể bị bỏ sót theo cách này.
- Kho không lưu `cwd`; chỉ nhận ra việc đổi thư mục bằng `cd` và lệnh tương đương trong cùng phiên.
- Kiểm cùng task chưa có; hiện ràng theo cùng phiên. Bước 4 thêm điều kiện này.
- Lượt sửa file bất kỳ đều được tính, kể cả tài liệu hay một lượt sửa rồi hoàn lại. Test chập chờn vẫn có thể lọt.
- Sửa ngoài Edit và Write không được nhận ra, nên không có cặp.
- Đường dẫn còn thấy được so theo chữ, không đọc đĩa: link và junction không được theo.
- Một lần chạy bị từ chối, chạy nền hay chồng nhau làm lệnh đó mất mọi cặp trong dãy sự kiện liền nhau chứa nó. Đọc một khoảng sự kiện khác vì vậy có thể cho kết quả khác.
- Chương trình kiểm tra ngoài danh sách, script riêng, lệnh có dấu `\` hoặc biến môi trường đứng trước không cho cặp.
- Chương trình kiểm tra tự chạy nền hay tự che lỗi bên trong (ví dụ một script npm) thì không nhận ra được.
- Chưa chạy với một phiên Claude Code thật; host trong test là giả lập theo dữ liệu khảo sát bước 0.
