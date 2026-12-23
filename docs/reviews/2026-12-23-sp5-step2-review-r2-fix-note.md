# SP5 bước 2, duyệt bằng agy: ghi chú sửa

Người duyệt: `agy` 1.6.3 với model `gemini-4-neon-xhigh`, chế độ chỉ đọc, trên `1fbb5d55` (trước các bản sửa của vòng 1). Kết luận của lượt đó: từ chối, 2 lỗi chặn (F1, F2), 4 vừa, 2 thấp. Các ví dụ được chạy lại riêng, vì `agy` không tự chạy lệnh.

| Mã | Invariant | Kết quả trên mã hiện tại | Nơi cùng quy tắc đã xem |
|---|---|---|---|
| F1 | Kiểu dữ liệu phải nhận mọi giá trị mà kho thật ghi ra | Sửa ở đây: `Lesson` và `LessonRef` nhận `revision_epoch` từ 0, vì kho mới ghi `restore_epoch` 0 | `ObjectRef` đã nhận 0; `sequence` của sự kiện bắt đầu từ 1 theo ràng buộc của bảng; `revision` bắt đầu từ 1 trong `propose` |
| F2 | Ref của một revision mang restore epoch lúc revision đó được ghi | Đã sửa ở vòng 1 (M1) | |
| F3 | Giá trị đã nhận phải nạp lại được và không đổi | Đã sửa ở vòng 1 (M4): `python @ *` bị từ chối | |
| F4 | Công cụ đọc ra đúng một tên và một phiên bản | Đã sửa ở vòng 1 (L3): `python@@3.11` và `python@3.11@1` bị từ chối | |
| F5 | Tài liệu trả lời giống nhau cho một ca | Sơ đồ mục 8.3 đã sửa ở vòng 1. Sửa ở đây: bảng khái niệm (mục Lesson) còn ghi bộ `kind` cũ | Mục 8.2 dùng `claim_type`, bảng nay nêu cách ứng với `kind` |
| F6 | Mỗi phép chặn có một test trượt khi thiếu nó | Vòng 1 (M5) mới đóng một phần. Sửa ở đây: thêm test từ chối khi bài học liên quan trong phê duyệt đã đổi `revision`, `revision_epoch`, `digest` hoặc ID, cho cả `clear_overlap`, `declare_conflict`, `narrow`, `supersede` | 9 bản làm hỏng theo gợi ý của `agy`: trước khi thêm test có 4 bản lọt, sau đó cả 9 bị bắt |
| F7 | Xác nhận của chủ chỉ tính cho đúng câu chữ đã ký | Đã sửa ở vòng 1 (M2) | |
| F8 | | Không sửa: chỉ xảy ra khi code tự dựng một bài học sai trạng thái, nằm ngoài đối thủ đã định | |

**Giới hạn giữ lại, chưa sửa:** `python@3.11` và `python@03.11` là hai cách viết của một phiên bản, và mỗi cách được coi là hẹp hơn cách kia. Hậu quả: chủ có thể duyệt một lần "thu hẹp" không đổi phạm vi. Bài học vẫn bị coi là chồng nhau, nên không lọt qua xét mâu thuẫn. Đây là lỗi thứ ba ở khu vực điều kiện áp dụng, nên theo quy tắc dừng vá, chủ dự án quyết định.

**Đếm vòng**
- Revision / lens 2: vòng 2 (tổng khu vực 2).
- Điều kiện áp dụng / lens 7: vòng 3 (tổng khu vực 3), đã dừng, không vá thêm.
- Phê duyệt / lens 6 và xét mâu thuẫn / lens 4: vẫn vòng 1.

**Lens trên phần vừa thêm**

| Lens | Kết quả |
|---|---|
| 1, 3, 4, 5, 6, 8, 9 | Không áp dụng: chỉ nới cận dưới của một số nguyên, không thêm trạng thái, quyền, luồng, tiến trình hay thông báo |
| 2 | Sửa ở đây (F1) |
| 7 | Giữ nguyên: số âm và `bool` vẫn bị từ chối, có test |
| 10 | Sửa ở đây (F6); test kho chưa từng khôi phục đã trượt trước khi sửa |
| 11 | Sửa ở đây (F5) |
