# SP5 bước 4 phần 1: ghi chú sửa sau vòng duyệt 1

- **Người duyệt:** `agy` (`gemini-4-neon-xhigh`) trên `f16a9e51`, kết luận chưa đồng ý ghép: 4 high, 3 medium, 1 low. `agy` chỉ đọc code; 14 ví dụ nó viết đã được chạy trên Linux và đều đúng.
- **Đếm vòng:** quyết định về bài học / lens 6, 7: vòng 1 (tổng vùng: 1). Kho bài học / lens 2, 4: vòng 3 (tổng vùng: 3), chạm mốc dừng. Chủ dự án được hỏi ngày 2026-12-23 và chọn "Giữ narrow, sửa cả 4 lỗi".
- Mỗi lỗi có ca test đã thấy trượt trước khi sửa.

## Vùng quyết định về bài học (sửa bằng cách bỏ bớt)

**Lỗi 1, 2, 3.**
- **Invariant:** chữ ký chỉ gây ra những thay đổi mà chủ đã được xem, và mọi câu trả lời gửi được trên đường truyền.
- **Sửa:** bỏ hẳn việc tự kích hoạt các bài khác sau một quyết định, nên không còn danh sách `also_activated` và không còn thay đổi ngoài bài được nêu tên. Digest được ký gồm cả trạng thái sẽ đạt được và các bài đang chặn. `not-conflicting` và `conflicting` với hơn 200 bài bị từ chối.
- **Quét các chỗ cùng quy tắc:** `confirm`, `reopen`, `narrow` khi vật cản xuất hiện hay biến mất (sửa ở đây); `supersede`, `suspend`, `revoke` (sửa ở đây); `list` có trần 200 và `total` (đạt).
- **Đánh đổi:** thay bài cũ bằng bài mới nay cần hai chữ ký: `supersede`, rồi `not-conflicting` cho bài mới.

**Lỗi 8.** **Invariant:** hai mục của đặc tả không được nói trái nhau. Sửa mục 11.3 theo 8.3. Đã tìm các chỗ khác nói về kênh terminal: không còn chỗ trái.

## Vùng kho bài học

**Lỗi 4.**
- **Invariant:** việc thu hồi không được mất khi còn một kho biết về nó.
- **Sửa:** restore policy store mà không đọc được bản đang có thì lấy các dòng `revoked` từ main store đang có. Cột `claim_key` (vòng 2 đổi tên thành `text_key`) ở store v16 cho biết nội dung đã thu hồi.
- **Quét:** restore bình thường (đạt, có mang theo); restore main store (đạt); policy store mất hẳn hoặc hỏng (sửa ở đây); bản sao lưu policy v12 (đạt, được nâng cấp trước khi lấy lại).

**Lỗi 5.**
- **Invariant:** byte đã cách ly không được ghi lại hay giữ lại qua bất kỳ đường nào.
- **Sửa:** revision mới có câu chữ bị cách ly thì bị từ chối trước khi đặt blob, cả lúc xin thông điệp và lúc ký.
- **Quét:** đường gửi bài (đạt từ bước 3); `narrow` là đường duy nhất khác tạo câu chữ mới.

**Lỗi 6.**
- **Invariant:** hai bài học của một chủ không có cùng `duplicate_key`.
- **Sửa:** `narrow` bị từ chối nếu khóa mới đã thuộc bài khác, kể cả bài đã thu hồi hoặc đã xóa câu chữ.
- **Quét:** thêm bài mới (đạt, tìm và ghi trong một giao dịch); gộp (đạt, không đổi khóa).

**Lỗi 7.**
- **Invariant:** doctor đếm đúng những bài mà lệnh `brain lesson` thấy.
- **Sửa:** chỉ đếm bài còn dòng giữ câu chữ.
- **Quét:** thu hồi, xóa, cách ly chỉ có ở policy store (đạt); hai kho không đọc được (đạt, báo không đếm được).

## 11 lens cho phần sửa

| Lens | Kết quả |
|---|---|
| 1. Crash | Đạt. Không thêm bước ghi nào; lấy lại bản thu hồi nằm trong giao dịch của bản dựng restore |
| 2. Restore | Sửa ở đây (lỗi 4, 7) |
| 3. Binary và dữ liệu cũ | Đạt. Dòng từ v15 có `claim_key` trống, nhưng v15 chưa có bài nào bị thu hồi; cột được ghi ở mọi lần ghi sau đó |
| 4. Mọi đường | Sửa ở đây (lỗi 5, 6) |
| 5. Đồng thời | Đạt. Kiểm và ghi trong cùng giao dịch |
| 6. Quyền | Sửa ở đây (lỗi 1, 2) |
| 7. Giới hạn | Sửa ở đây (lỗi 3) |
| 8. Điều đã ra ngoài | Đạt. Lỗi 5 giữ câu chữ cách ly khỏi đĩa |
| 9. Bên ngoài daemon | Không áp dụng |
| 10. Bằng chứng | Ca test mới trong `test_lesson_approvals.py`, đi qua restore thật và `OperatorService` thật |
| 11. Tài liệu | Đặc tả 8.3 và 11.3 (lỗi 8) |

## Giới hạn còn lại

- Tiến trình chết đúng giữa hai kho lúc thu hồi, rồi policy store hỏng: việc thu hồi mất (F28; vòng 2 cho thấy làm lại lệnh không chữa được dòng cũ). Tương tự khi cả hai kho cùng hỏng, hoặc main store được restore về bản cũ trước rồi policy store mới hỏng: chỉ còn những gì có trong hai bản sao lưu.
