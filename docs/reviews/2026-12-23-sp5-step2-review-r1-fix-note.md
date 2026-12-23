# SP5 bước 2, duyệt vòng 1: ghi chú sửa

Người duyệt: một Claude mới, không biết quá trình viết, trên `1fbb5d55`. Kết luận: không có lỗi chặn; 5 mức vừa (M), 5 mức thấp (L). Mọi mức vừa đều đã sửa.

| Mã | Invariant | Cách sửa | Nơi cùng quy tắc đã xem |
|---|---|---|---|
| M1 | Ref của một revision mang restore epoch lúc revision đó được ghi | `narrow` nhận `revision_epoch` hiện tại, không cho lùi | `propose` đã nhận epoch; không thao tác nào khác tạo revision |
| M2 | Xác nhận của chủ chỉ tính cho đúng câu chữ đã ký | Bỏ việc chuyển xác nhận qua gộp; bỏ luôn kiểu `MergedOrigin` | Mọi quyết định khác đã so ref đầy đủ. Proof vẫn chuyển theo định nghĩa "y hệt" đã duyệt |
| M3 | Nội dung đã bị rút chỉ quay lại qua chủ | `review` và `clear_overlap` xét cả bài đã rút có cùng nội dung | Đề xuất y hệt đã được gộp vào bài cũ; `reopen` luôn xét lại. Câu viết khác đi vẫn lọt, đây là giới hạn |
| M4 | Giá trị đã nhận phải nạp lại được và không đổi | Từ chối giá trị đổi khi chuẩn hóa lần hai; tên công cụ theo một mẫu | `topics`, `other` dùng chung hàm; `os_families` là enum |
| M5 | Mỗi phép chặn có một test trượt khi thiếu nó | Thêm test cho cả bốn lỗ hổng và hai biến thể | 18 bản làm hỏng có chủ đích trên phần mới: 17 bị bắt, 1 là điều kiện thừa đã bỏ |
| L1 | Proof đến từ chính công việc đã sinh ra bài học | Task của proof phải là task đã báo cáo bài học | |
| L2 | Mọi thứ quyết định dựa vào phải nằm trong thông điệp được ký | Ghi vào F22 | |
| L3 | Công cụ đọc ra đúng một tên và một phiên bản | Đóng cùng M4 | |
| L4 | Chỉ gắn proof đã có kết luận cuối | Ghi vào F22 | |
| L5 | Tài liệu trả lời giống nhau cho một ca | Sửa sơ đồ mục 8.3 và ghi chú tự kiểm | |

**Đếm vòng**
- Điều kiện áp dụng / lens 7: vòng 2 (tổng khu vực 2). Vòng 1 là `python 3.11` và ký tự vô hình. Lần này thay danh sách cấm bằng một mẫu duy nhất. Lỗi thứ ba ở đây thì dừng và hỏi chủ dự án.
- Phê duyệt và xác nhận / lens 6: vòng 1 (tổng 1). Xét mâu thuẫn / lens 4: vòng 1 (tổng 1). Revision / lens 2: vòng 1 (tổng 1).

**Lens trên phần vừa thêm**

| Lens | Kết quả |
|---|---|
| 1, 3, 5, 9 | Không áp dụng: code thuần, chưa có kho, luồng hay tiến trình |
| 2 | Sửa ở đây (M1) |
| 4 | Sửa ở đây (M3); hai đường tới `active` dùng chung hai hàm tìm bài giữ lại |
| 6 | Sửa ở đây (M2, L1) |
| 7 | Sửa ở đây (M4, L3) |
| 8 | Giữ nguyên: thông báo lỗi vẫn là chuỗi tĩnh |
| 10 | Sửa ở đây (M5) |
| 11 | Sửa ở đây: đặc tả 8.2, 8.3, 8.5, F22, ghi chú tự kiểm |
