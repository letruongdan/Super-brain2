# Bộ lọc riêng tư: che bí mật mà lệnh gọi tên (F16)

Ngày 2026-12-23. Nguồn: phát hiện mức Cao ở vòng duyệt thứ hai của PR 14 (SP5 bước 1). Chủ dự án chọn sửa ở PR riêng, ghép trước PR 14.

`privacy / command secrets: round 1 (area total: 1)`. Bộ lọc chuỗi trong nội dung skill (`allow_code_tokens`) là khu vực khác, đã quá vòng 3. PR này không sửa luật entropy hay danh sách tên của khu vực đó. Luật mới áp dụng cho mọi nội dung đi qua bộ lọc, gồm cả skill.

## Đối thủ và cách làm

Không phòng kẻ cố ý giấu bí mật. Phòng việc bí mật thật nằm trong lệnh hoặc đầu ra bình thường rồi đi vào kho. Cách làm là một luật thuần trên văn bản (`_privacy_commands.py`): không thêm trạng thái, cờ hay bảng lưu.

## Bất biến

Giá trị mà chính văn bản lệnh gọi tên là thông tin đăng nhập không bao giờ được lưu, dù ngắn, có dấu nháy hay viết cách nào.

## Quét anh em

| Nơi | Kết quả |
|---|---|
| Tham số dài, dấu cách, tab, `=`, `:`, nối dòng bằng `\`, backtick, `^` | Sửa ở đây |
| Kiểu PowerShell `-Password`, `-ApiKey`, `$env:X = ...` | Sửa ở đây |
| Từ có nháy, nháy ghép, nháy thiếu, ký tự thoát, dài hơn 512 ký tự | Sửa ở đây: che cả từ |
| Biến môi trường `DB_PASSWORD=`, `PGPASSWORD=` (luật cũ bỏ sót vì tên có tiền tố) | Sửa ở đây |
| Danh sách tham số JSON `["--password", "abc"]` và mã Python cùng dạng | Sửa ở đây |
| Tham số ngắn: `curl -u`, `sshpass -p`, `docker login -p`, `mysql -p...`, `redis-cli -a`, `mongo -p` | Sửa ở đây, theo danh sách đóng |
| Đường quét nhanh và đường quét chung (văn bản có ký tự như `ſ`) | Cùng gọi một hàm, có test so hai đường |
| Quét kho và chẩn đoán (`scan_stored_bytes`) | Không cần sửa: chạy qua cùng bộ lọc. Có test |
| `admissible_field_path`, khoá của object | Không cần sửa: dùng cùng `redact` |

## Bảng 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước ghi | Không áp dụng: hàm thuần, không ghi gì |
| 2. Restore và rollback | Không áp dụng: không có trạng thái |
| 3. Bản cũ, dữ liệu cũ | Giữ định dạng. Dữ liệu đã lưu trước đây **không** được che lại; quét kho nay báo các chỗ đó |
| 4. Mọi đường tới bất biến | Sửa ở đây, xem bảng trên |
| 5. Đồng thời, hạn giờ | Đúng: có thêm một lần kiểm hạn sau bước mới; 14 đầu vào ác ý kiểm thời gian tuyến tính |
| 6. Quyền và danh tính | Không áp dụng |
| 7. Đóng khi quá giới hạn | Đúng: nháy không đóng thì che hết dòng; phần tử bị che vẫn tính vào trần kích thước |
| 8. Thứ thật sự rời máy | Đúng: nơi gửi ra dùng cùng bộ lọc |
| 9. Thế giới ngoài daemon | Không áp dụng |
| 10. Bằng chứng | 357 ca, có cặp dương và âm; 43 đột biến đều bị bắt. Chưa chạy trên Windows, trọng số gate là ước lượng |
| 11. Tài liệu | Sửa ở đây: đặc tả mục 14.2 |

## Đo

- Chạy trên toàn bộ văn bản và mã của repo (21,9 triệu ký tự): 14 dòng bị che, 13 dòng là chuỗi mẫu bí mật trong test, dòng còn lại là mô tả dạng `TÊN_TOKEN=...` trong tài liệu.
- Chi phí trên máy Linux: 308 nghìn ký tự mã từ 8,2 ms lên 10,7 ms; văn bản toàn dòng `curl` là trường hợp nặng nhất, 394 nghìn ký tự từ 3,4 ms lên 19,2 ms, vẫn dưới ngân sách 100 ms mỗi 1 MiB.

## Giới hạn đã biết

- Giá trị trông giống tham số khác (`--password -abc`) được coi là tham số.
- Tham số ngắn của chương trình ngoài danh sách không được che. Danh sách JSON chỉ hiểu tham số dài, không hiểu `["curl", "-u", "a:b"]`.
- Tên biến chữ thường có tiền tố (`db_password=abc`) vẫn chỉ dựa vào luật entropy.
- `/pass:abc` và `/token:abc` kiểu Windows không được che (`/password:abc` thì có).
