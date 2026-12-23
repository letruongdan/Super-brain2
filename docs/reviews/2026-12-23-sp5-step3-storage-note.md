# SP5 bước 3: lưu bài học vào kho, ghi chú tự kiểm

- **Phạm vi:** store v15 (bảng `lessons`, loại sổ cái `lesson.step`), policy v12 (chỉ là hàng rào phiên bản), `storage/lessons.py`, `application/lessons.py`, hai nhánh của `submit_episode`, đặc tả mục 8.5, F22 và F23.
- **Hành vi mới:** `candidate_lesson` trước đây được nhận rồi bỏ, nay được lưu và kết quả có `candidate_lesson_id`. Chưa có đường nào phục vụ bài học.

## Đối thủ và điều được tin

Chống tai nạn: tiến trình chết giữa chừng, gửi lại, restore bản cũ, mở bằng binary cũ. Không chống người đã ghi được vào chính file database.

## Chọn thiết kế

- Một dòng cho mỗi bài học. Câu chữ và điều kiện là một blob được giữ bởi `(lesson, lesson_id)`, nên cách ly, xóa, backup và dọn rác dùng lại cơ chế sẵn có. Không có marker hay trạng thái thử lại nào mới.
- Mọi phép ghi nằm trong giao dịch của `submit_episode`: có đủ episode và bài học, hoặc không có gì.
- Tìm bài y hệt trong cùng giao dịch ghi. Chỉ mục không đặt UNIQUE vì thu hẹp điều kiện ở bước 4 có thể làm hai bài đang có trùng khóa.
- Kho chỉ nhận `candidate` có lời báo của agent. Trạng thái khác cần cổng duyệt và bản ghi thu hồi không bị restore kéo lùi, đều thuộc bước 4, nên bị từ chối.
- Store và policy phải tăng phiên bản cùng nhau (store = policy + 3), nên store v15 kéo theo policy v12 rỗng, như các bản v6 đến v8.

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | Đạt. Blob được đặt trước, bản ghi và sổ cái trong một giao dịch; blob không ai giữ thì bộ dọn rác xử lý |
| 2. Restore | Đạt cho `candidate`: bài gửi sau backup mất cùng episode và gửi lại tạo ID mới với epoch mới; lệnh xóa ở policy store vẫn còn hiệu lực. Thu hồi là việc của bước 4 |
| 3. Binary và dữ liệu cũ | Đạt. Binary cũ bị từ chối ở cả hai kho và không đổi byte nào; kho cũ nâng cấp được; restore chéo phiên bản có hàng rào |
| 4. Mọi đường tới cùng quy tắc | Đạt. Nhánh thường, nhánh handoff và nhánh skill dùng chung một hàm; gửi lại trả đúng ID cũ |
| 5. Đồng thời | Không có khóa hay luồng mới. Gộp dựa trên bản đọc cũ bị từ chối bằng `revision_conflict` |
| 6. Quyền và danh tính | Đạt. Chủ, task và phiên do server gán; đọc và tìm trùng đều lọc theo chủ |
| 7. Giới hạn và điều chưa biết | Đạt. Loại không khai được lưu là `world`, không tự xác minh được. Dòng không khớp câu chữ là `integrity_failure`. Danh sách báo cáo của một bài không có trần: mỗi cặp task và phiên thêm một mục nhỏ |
| 8. Điều gì đã ra ngoài | Đạt. Câu chữ qua bộ lọc riêng tư trước khi lưu; kết quả chỉ có ID; sổ cái không chứa câu chữ |
| 9. Bên ngoài daemon | Không áp dụng: không đọc hay ghi file của người dùng |
| 10. Bằng chứng | 43 ca trong `tests/integration/test_lesson_store.py`, đi qua đúng đường dispatch của daemon; đã thấy trượt trước khi có code |
| 11. Tài liệu | Đặc tả 8.5, F22 và F23 đã cập nhật |

## Giới hạn

- Bài học không dùng được (điều kiện dài hơn 256 ký tự, tiêu đề dài ra sau khi lọc, câu chữ đang bị cách ly) bị bỏ, phần còn lại vẫn lưu. Agent chỉ thấy thiếu mã bài học, không thấy lý do. Kho hỏng thì cả lần gửi báo lỗi.
- Bài đã bị xóa hay cách ly mà được gửi lại thì bị bỏ như bài không dùng được; câu chữ không được ghi lại xuống đĩa.
- Hai lần gửi cùng bài chen nhau có thể để lại một blob không ai giữ; bộ dọn rác xóa sau thời gian chờ.
