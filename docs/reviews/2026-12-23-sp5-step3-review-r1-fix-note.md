# SP5 bước 3, duyệt vòng 1: ghi chú sửa

Người duyệt: một Claude mới, không biết quá trình viết, trên `c3c79b0f`. Kết luận: đồng ý, không có lỗi chặn; 2 mức vừa (M), 2 mức thấp (L). Phần duyệt của `agy` ghi thêm khi có.

| Mã | Invariant | Cách xử lý | Nơi cùng quy tắc đã xem |
|---|---|---|---|
| M1 | "Đã xóa" hoặc "đã cách ly" chỉ được kết luận khi có bản ghi xóa hoặc cách ly | Kho bài học hỏi policy store; không đọc được vì lý do khác là `integrity_failure` | `read` và `tx_find_identical` dùng chung một hàm. Blob mất, blob bị đổi và mất quyền giữ đều có test. `_check_blob_status` của bàn giao trả "expired" cho blob mất: code cũ, ngoài phạm vi |
| M2 | Đầu vào đúng hợp đồng không bị từ chối vì giới hạn mà bên gửi không thấy | Chủ dự án chọn: bỏ riêng bài học, vẫn lưu bàn giao. Một quy tắc cho mọi giới hạn, không thêm phép kiểm nào | Tiêu đề, nội dung và điều kiện của bài học đều chịu cùng quy tắc |
| L1 | Mỗi phép chặn có một test trượt khi thiếu nó | Thêm test cho epoch trong ref đã lưu, khóa trùng sai, và gộp làm đổi bài | 23 bản làm hỏng của người duyệt: 17 bị bắt, 3 đã có test mới, 3 tương đương hoặc chỉ ảnh hưởng tốc độ |
| L2 | Tài liệu và báo cáo nói đúng hiện trạng | Doctor và sổ tay ghi hoãn tới SP5; việc đếm trạng thái ghi vào F22 | `index.status`, `skill.status` giữ nguyên |

**Đếm vòng**
- Kho bài học / lens 7: vòng 1 (tổng khu vực 1). Kho bài học / lens 10: vòng 1 (tổng 2).
- Điều kiện áp dụng / lens 7: đã ở vòng 3 từ bước 2, M2 là lần nữa nên đã dừng và hỏi; chủ dự án chọn ngày 2026-12-23.

**Lens trên phần vừa thêm**

| Lens | Kết quả |
|---|---|
| 1, 5, 9 | Không áp dụng: chỉ thêm một phép đọc policy store |
| 2 | Giữ: bản ghi xóa và cách ly nằm ở policy store, không bị restore của main store kéo lùi |
| 3 | Giữ: không đổi định dạng lưu |
| 4 | Sửa ở đây (M1), một hàm cho mọi đường đọc |
| 6, 8 | Giữ: không đổi quyền; thông báo lỗi chỉ có mã bài học |
| 7 | Sửa ở đây (M1, M2) |
| 10 | Sửa ở đây (L1); ca hỏng dữ liệu đã thấy trượt trước khi sửa |
| 11 | Sửa ở đây (L2) |
