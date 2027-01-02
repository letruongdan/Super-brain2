# Trang xem trực tiếp

```powershell
brain dashboard --profile <operator_profile>
```

Lệnh mở trình duyệt và hiện trang. Nhấn Ctrl+C hoặc đóng cửa sổ lệnh thì trang tắt. Nếu không muốn lệnh tự mở trình duyệt, thêm `--print-url-only` rồi tự mở liên kết được in ra:

```powershell
brain dashboard --profile <operator_profile> --print-url-only
```

Liên kết đó chỉ dùng được một lần. Lỡ đóng tab thì chạy lại lệnh.

## Đọc trang

- Trang chỉ để xem. Nó không duyệt, không sửa gì, không lưu gì, và không tự chạy doctor hay sao lưu.
- Trang tự làm mới mỗi 30 giây. Chọn 7 ngày, 30 ngày hoặc tất cả ở đầu trang. Bấm "Tạm dừng" để giữ nguyên.
- Mỗi mục, và mỗi ô ở phần Tổng quan, ghi giờ của riêng nó. Tình trạng và skill được đọc lại mỗi 30 giây, token mỗi 5 phút, phiên mỗi 10 phút vì brain cần khoảng 10 giây để tính.
- "⚠ số cũ" nghĩa là lần đọc mới nhất bị lỗi, và số đang hiện là của giờ được ghi.
- "Chưa biết", "chưa có" và "không đo" không phải là 0. Dấu "≥" nghĩa là số thật có thể cao hơn, vì có phần chưa đọc hoặc chưa biết; dòng chữ nhỏ bên dưới nói phần nào.
- Với Codex, brain chưa biết phiên nào đã kết thúc và lệnh chạy ra sao, nên số phiên của Codex nằm ở bảng riêng.
- Brain đang tắt thì trang nói vậy, và tự đọc lại khi brain chạy. Số sự kiện đang chờ và số lỗi của hook vẫn có, vì được đọc từ file trên máy.
- Trang không hiện câu lệnh, nội dung lỗi, đường dẫn, mã phiên, nội dung skill hay bài học. Muốn xem chi tiết thì dùng `brain report`. Tên skill thì có hiện, nên hãy nhớ điều đó khi chụp màn hình cho người khác.

## Ai xem được

Chỉ trình duyệt vừa được mở trên máy này. Trang web khác và tài khoản khác trên cùng máy không đọc được. Khi không có ai xem trong 2 phút thì lệnh cũng thôi hỏi brain.
