# Log sự cố: sửa sau review độc lập vòng 1

- **Người review:** một Claude mới, không viết phần code này, trên `0eecbdcb`. Kết quả: 0 cao, 4 vừa (M1 đến M4), 5 thấp (L1 đến L5). Không tìm được đường nào đưa dữ liệu riêng vào `brain.log`.
- **Số vòng:** `log sự cố`: vòng 1 (tổng khu vực: 1). `doctor quét log` / lens 7: vòng 2, vì trước review tôi đã tự sửa một lần báo nhầm ở đây. Lần này thay cách làm, không vá thêm mẫu.

## Từng phát hiện

| Mã | Quy tắc bị vi phạm | Sửa | Nơi cùng quy tắc đã soát |
|---|---|---|---|
| M1 | Dùng bình thường không được để lại cảnh báo sức khỏe không xoá được | Doctor đọc hết file log (tới 8 MiB). Dòng đúng khuôn log chỉ còn phần `message` để quét, nên không chạm trần 64 KiB. Trần đó vẫn giữ cho chữ lạ | Trần số file; `brain.log.N` không quét như trước, nhưng đã được quét khi còn là file đang ghi nếu doctor chạy kịp |
| M2 | Ghi nhận một lỗi không được chờ người đọc bên ngoài | Console có hàng đợi và luồng riêng, tách khỏi luồng ghi file | Shim dùng chung cơ chế này |
| M3 | Dung lượng log có trần cả khi không xoay được | Quá 8 MiB thì ngừng ghi, đếm số dòng mất, tự ghi tiếp khi xoay được | File xoay dở, link lạ: cùng một đường lỗi |
| M4 | Mỗi lớp bảo vệ phải có test đỏ khi bỏ nó | Thêm test; thử 17 bản cố ý làm hỏng, đều bị bắt. Hai bộ quét mã xét từng nhánh, từ chối `note=False`, `suppress` đổi tên, `return` trong `finally`, và tham số log có thể chứa chữ của lỗi | Không có code hiện tại nào vi phạm |
| L1 | Bản console không in câu báo lỗi | Không gọi tiếp hook mặc định của Python; hook do người khác cài thì vẫn gọi | Lỗi làm chết luồng chính vẫn do Python in; ghi trong runbook |
| L2 | Chỉ tiến trình giữ quyền ghi kho mới xoay hoặc xoá file | Hỏi `loop.is_stopping` ngay trước mỗi nhóm ghi của việc xoay và trước khi xoá | Dòng `daemon stopped` vẫn được nối thêm sau khi trả quyền: chỉ nối, không đổi tên hay xoá |
| L3 | Ghi log không được tự khoá khi bị gọi lồng trong cùng luồng | `SimpleQueue` và khoá vào lại được | Cả hai hàng đợi |
| L4 | Cắt bớt dữ liệu trước khi quét không được làm mất phần đã đọc | Bỏ hẳn việc cắt dòng cuối | Đường quét CAS không đổi |
| L5 | Yêu cầu bị từ chối phải để lại dấu vết | Ghi một dòng khi quá số kết nối | Không giới hạn tần suất; dung lượng đã có trần chung |

Thêm từ phần "đã xem" của người review: file ít ghi có thể giữ dòng quá 30 ngày. Nay xoay theo tuổi 5 ngày, giữ bản cũ 25 ngày.

## 11 lens cho phần mới

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | Đạt: vẫn dùng nhật ký xoay sẵn có |
| 2. Restore | Không áp dụng: log không nằm trong kho hay backup |
| 3. Binary và dữ liệu cũ | Đạt: dòng log khuôn khác được quét nguyên văn |
| 4. Mọi đường tới cùng quy tắc | Sửa ở đây (L5) |
| 5. Đồng thời | Sửa ở đây (M2, L2, L3). Khoảng hở còn lại: daemon bắt đầu dừng đúng lúc một nhóm ghi đang chạy thì nhóm đó chạy nốt; nhật ký xoay giúp lần sau làm tiếp |
| 6. Quyền và danh tính | Sửa ở đây (L2) |
| 7. Đóng khi không rõ | Sửa ở đây (M1, M3, L4). Dòng lặp khoá, thừa khoá hay sai khuôn đều bị quét nguyên văn |
| 8. Dữ liệu đi ra | Sửa ở đây (L1) |
| 9. Thế giới bên ngoài | Sửa ở đây (M2, M3) |
| 10. Evidence và test | Sửa ở đây (M4). RESULT |
| 11. Tài liệu thống nhất | Runbook, F30 và ghi chú tự kiểm đã cập nhật |
