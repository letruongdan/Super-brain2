# Ghi chú sửa lỗi: duyệt SP5 bước 4 phần 2, vòng 2

Một Claude mới duyệt chỉ đọc commit `a48e5afb`. Năm lỗi của vòng 1 đã đóng, kể cả khi chạy nhiều tiến trình hook song song. Còn 1 điểm chặn dễ sửa và 4 điểm nhỏ.

- `lesson evidence shown to the owner / lens 7`: round 2 (area total: 2).
- `refused notification gap / lens 10`: round 2 (area total: 2).
- Thêm một lỗi nữa ở một trong hai khu vực thì dừng và hỏi chủ dự án.

| Phát hiện | Bất biến | Đã rà các chỗ cùng loại | Sửa |
|---|---|---|---|
| 1. `ports/capture.py` 602 dòng | Bản đưa duyệt phải qua các cổng cấu trúc của repo | `_outbox_io.py` và các file src khác đều từ 600 dòng trở xuống. Lần này chạy cả thư mục `tests/architecture` | Hằng số chuyển sang `ports/capture_slots.py` |
| 2. Một cặp hiện hai lần với hai dấu khác nhau | Một cặp có một danh tính, dù đọc qua đoạn nào | `edited_files` cũng phụ thuộc đoạn: lấy từ đoạn đọc đủ | Danh tính là lệnh, shell và hai thời điểm; ưu tiên đoạn đọc đủ |
| 3. Hai chỗ canh chưa có test | Mỗi chỗ canh có một test trượt khi bỏ nó | Quá hạn và đầy đĩa; chọn 3 báo cáo mới nhất | Thêm test, đã thử bỏ từng chỗ canh |
| 4. Tài liệu nói quá | Tài liệu chỉ nói điều code làm | Đặc tả 7.1, 8.2, ghi chú bước | Viết lại ba câu |
| 5. Vài thông báo mất chỉ có log tĩnh (có từ trước) | Thông báo bị mất phải để lại chỗ hổng thấy được | Không ảnh hưởng quyết định của chủ | Ghi F34 |

## 11 lens trên phần sửa

| Lens | Kết quả |
|---|---|
| 1, 2, 3, 5, 6, 8, 9 | not applicable: không đổi đường ghi, trạng thái, quyền hay dữ liệu gửi ra; chỉ chuyển chỗ một hằng số và gộp cặp lúc đọc |
| 4. Mọi đường | holds: `brain lesson show` và lúc xin ký dùng chung một hàm |
| 7. Không rõ thì từ chối | fixed here: phát hiện 2. Khoảng trống thật thì đoạn nào cũng thấy, nên không bị giấu |
| 10. Bằng chứng | fixed here: phát hiện 1 và 3 |
| 11. Tài liệu | fixed here: phát hiện 4 |
