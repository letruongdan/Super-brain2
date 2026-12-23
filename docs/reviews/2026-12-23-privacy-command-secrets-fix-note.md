# Bộ lọc riêng tư: che bí mật mà lệnh gọi tên (F16)

Ngày 2026-12-23. Nguồn: phát hiện mức Cao ở vòng duyệt thứ hai của PR 14 (SP5 bước 1). Chủ dự án chọn sửa ở PR riêng, ghép trước PR 14.

`privacy / command secrets: round 1 (area total: 1)`. Codex duyệt `0eea44fe`: từ chối, F01 đến F15. Bản này viết lại luật thay vì vá từng ca. Vòng duyệt sau, nếu còn phát hiện, là vòng 2.

## Thiết kế gọn lại

- **Bỏ** danh sách chương trình có tham số ngắn (`curl -u`, `sshpass -p`...). Muốn đúng thì phải hiểu ranh giới lệnh của shell; phần này gây F08, F09, F14, F15 và một phần F11.
- **Phạm vi cam kết** ghi rõ ở đặc tả mục 14.2: tham số dài, biến môi trường viết hoa, danh sách tham số.
- Luật chạy **sau** luật nhận đăng nhập trong URL và **trước** luật `key=value`, nên không xoá dấu hiệu mà luật cũ cần.
- Một giá trị chỉ được giữ khi **toàn bộ** giá trị an toàn, thay vì chỉ phần đầu.

## Bất biến

1. Giá trị mà văn bản lệnh gọi tên là thông tin đăng nhập, trong phạm vi cam kết, bị che trọn.
2. Luật mới không làm yếu bất kỳ luật cũ nào: thứ từng bị che hoặc bị từ chối thì vẫn vậy.

## Trả lời từng phát hiện

| Mã | Kết quả |
|---|---|
| F01 dấu cách quanh `=` | Sửa: dấu phân cách gồm cả dấu cách hai bên |
| F02 đăng nhập trong URL | Sửa bằng thứ tự chạy |
| F03 tham chiếu kèm phần chữ thật | Sửa: chỉ giữ khi khớp trọn |
| F04 nháy bao cả tham số | Sửa: giá trị chạy tới nháy đóng. Còn lại: nháy thừa sau chữ (`abc" hunter`), không phân biệt được với nháy đóng của lệnh bao ngoài |
| F05 ký tự thoát, nối dòng | Sửa, gồm CRLF. Còn lại: backtick trước dấu cách, vì trùng với đoạn mã Markdown |
| F06 danh sách tham số | Sửa: mỗi phần tử là một giá trị trọn |
| F07 giá trị trông như tham số | Sửa cho dạng có `=` và `:`. `NAME==x` vẫn được coi là so sánh |
| F08, F09, F15 tham số ngắn | Bỏ phần này, ghi rõ là không cam kết |
| F10 che nhầm | Sửa cho `--max-token`, `--min-token`, `--cancellationToken`. Còn lại: câu văn `--token is not set` mất chữ `is`, vì chữ đó không khác một mật khẩu ngắn |
| F11 đếm và chạy lại | Sửa cho luật mới. `--password=[redacted]` bị đếm lại ở lần lọc thứ hai là hành vi có sẵn của luật `key=value` |
| F12 quét kho theo khúc 32 KiB | Sửa: quét luật mới trên cả văn bản, và cắt khúc tại dấu cách |
| F13 thẻ `<private>` hỏng | Sửa: phần tử đi qua bộ lọc thường trước, nên vẫn bị từ chối |
| F14 tốc độ | Sửa phần `curl`, xem mục Đo |

## Quét anh em

| Nơi | Kết quả |
|---|---|
| Đường quét nhanh và đường quét chung | Cùng gọi một hàm, có test so hai đường |
| Quét kho và chẩn đoán | Sửa ở đây (F12) |
| `admissible_field_path`, khoá của object | Không cần sửa: dùng cùng `redact` |
| Lọc nội dung skill | Cùng luật, có test. Không đổi luật entropy hay danh sách tên của khu vực đó |

## Bảng 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước ghi | Không áp dụng: hàm thuần |
| 2. Restore và rollback | Không áp dụng: không có trạng thái |
| 3. Bản cũ, dữ liệu cũ | Giữ định dạng. Dữ liệu đã lưu **không** được che lại; quét kho nay báo các chỗ đó |
| 4. Mọi đường tới bất biến | Sửa ở đây |
| 5. Đồng thời, hạn giờ | Đúng: có thêm một lần kiểm hạn; các đầu vào ác ý kiểm thời gian tuyến tính |
| 6. Quyền và danh tính | Không áp dụng |
| 7. Đóng khi quá giới hạn | Sửa ở đây: F03, F12, F13 |
| 8. Thứ thật sự rời máy | Đúng: nơi gửi ra dùng cùng bộ lọc |
| 9. Thế giới ngoài daemon | Thu hẹp: không diễn giải ranh giới lệnh của shell |
| 10. Bằng chứng | 454 ca; 47 đột biến đều bị bắt. Bản này chưa chạy trên Windows, trọng số gate là ước lượng |
| 11. Tài liệu | Sửa ở đây: đặc tả mục 14.2 |

## Đo (máy Linux)

- So với bản nền trên 60.000 văn bản ghép ngẫu nhiên từ mảnh lệnh, tên, dấu nháy: che thêm 393 ca. 12 ca bản nền che nhờ luật entropy còn bản mới để lại một phần chữ, vì che một đoạn làm chuỗi dài bị cắt ngắn. Luật `key=value` có sẵn cũng cắt chuỗi như vậy.
- Văn bản và mã của repo (21,9 triệu ký tự): 15 dòng bị che, gồm 13 chuỗi mẫu trong test và 2 dòng tài liệu mô tả chính các dạng này.
- Mã thường, 308 nghìn ký tự: từ 8 ms lên khoảng 13 đến 15 ms. Danh sách 1 MiB toàn chữ `curl`: 23 ms lên 27 ms. Trường hợp xấu nhất đã thử, 1 MiB chỉ gồm khoảng 43.000 lần `--token <giá trị>`: khoảng 400 ms, **vượt** ngân sách 100 ms; đây không phải nội dung thường gặp và hạn giờ vẫn cắt đúng.
