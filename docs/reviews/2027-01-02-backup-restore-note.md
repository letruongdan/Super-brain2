# Sao lưu và khôi phục (F190, F191, F107)

## Thiết kế

- **Sao lưu một brain đang mở** (`storage/live_backup.py`): chụp hai kho thành một cặp cùng thời điểm bằng cách doctor đã dùng (`snapshot_live_db_pair`), chép blob, ghi manifest, rồi kiểm tra bản sao như lúc khôi phục. Không cần khóa ghi và không chặn brain, vì nó chỉ đọc và chỉ ghi vào thư mục mới của mình.
- **`brain backup`** chạy ngay trong tiến trình của lệnh, không qua brain, nên không vướng hạn 15 giây của lời gọi. Lệnh chỉ chạy khi brain trả lời: khi đó brain giữ khóa ghi nên không có `restore` hay `migrate` nào đang thay kho.
- **Mỗi ngày một bản** (`composition/_backup.py`): một luồng riêng trong brain. Không có file trạng thái: tên thư mục cho biết bản gần nhất có từ lúc nào. Việc đổi tên bản cũ cần khóa ghi nên chạy trên luồng chủ; việc xóa hàng nghìn file thì không, để không làm chậm lời gọi.
- **`restore --ssh-key`** (`composition/_restore_signing.py`): dùng lại bản xem trước và đường duyệt có sẵn. Chữ ký gắn với đúng bản sao lưu vừa hiện ra.
- **F107:** chủ dự án chọn cảnh báo trước khi ký, không đổi lược đồ kho. Kho đang dùng không đọc được thì nói rõ là không liệt kê được, không coi là "không có bài nào".

**Đối thủ:** không có đối thủ mới. Ai đọc được `data\backups` thì đã đọc được kho. Khôi phục vẫn cần chữ ký của chủ.

**Cách đã loại:** sao lưu qua đường lệnh của brain (vướng hạn thời gian, thêm một đường gọi và một khóa "đang sao lưu"); ghi trạng thái tạm dừng của bài học vào kho quyền (đổi lược đồ; khu vực này đã qua mốc dừng).

## Bất biến và các chỗ đã soát

1. *Một bản sao lưu hoặc dùng được, hoặc không được coi là bản sao lưu.* Lỗi ở bước nào cũng xóa thư mục; chết giữa chừng thì không có manifest. Đã soát: đếm bản để xóa, bản gần nhất của luồng hằng ngày, `storage.latest_backup` của doctor.
2. *Hai kho trong một lần sao lưu là cùng một thời điểm.* Năm lần không chụp được thì `store_busy`, không ghép đại.
3. *Chủ thấy mọi thứ mình đã bỏ mà sẽ quay lại, trước khi ký.* Bài tạm dừng và bài bị thay thế được liệt kê; bài thu hồi do kho quyền giữ.
4. *Kho quyền chỉ được tin khi còn nguyên.* Hỏng một phần thì coi như không đọc được: người ký lấy từ bản sao lưu, và khôi phục được mà không phải dời file.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: manifest ghi cuối; bản cũ được đổi tên trước khi xóa, lần sau xóa nốt |
| 2. Khôi phục | fixed here: F107. Khôi phục kho quyền vẫn có thể làm sống lại quyền đã thu hồi sau bản sao lưu, như trước; runbook nói rõ |
| 3. Bản cũ | holds: định dạng bản sao lưu không đổi |
| 4. Mọi đường | holds: `--preview`, `--ssh-key`, `--approval-file` dùng chung bản xem trước |
| 5. Đồng thời, tắt máy | holds: hai lần sao lưu cùng lúc ghi vào hai thư mục khác nhau. Luồng hằng ngày không giữ brain lại khi tắt |
| 6. Quyền | holds: chữ ký gắn mã băm của bản sao lưu, kho, loại và `trust_generation` |
| 7. Không rõ thì từ chối | holds: `lessons_in_use_again` là null khi không đọc được, và có lời cảnh báo |
| 8. Dữ liệu rời máy | not applicable: không gửi gì. Bản sao lưu giữ dữ liệu đã hết hạn thêm tối đa khoảng 7 ngày khi chạy hằng ngày; runbook nói rõ |
| 9. Thế giới bên ngoài | holds một phần: cùng ổ đĩa, xem F220 |
| 10. Bằng chứng | holds: test sao lưu một brain thật đang chạy, ký bằng `ssh-keygen` thật, làm hỏng một trang của kho quyền trong test (thử tay từng trang: không lần nào không khôi phục được) |
| 11. Tài liệu | fixed here: runbook, `--help`, danh sách việc hoãn |

`brain backup / design: round 0 (area total: 0)`

## Đo

Kho tạm 5.800 blob trên Linux: 2,4 giây, trong lúc đó mọi lời gọi `get_health` đều trả lời, chậm nhất 0,3 giây. Trên Windows: chưa đo.
