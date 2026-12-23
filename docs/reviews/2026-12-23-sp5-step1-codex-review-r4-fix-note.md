# Ghi chú sửa lỗi: Codex duyệt SP5 bước 1, vòng 4

Codex CLI 0.174.0 duyệt chỉ đọc commit `0191b60d` và **từ chối**: 1 lỗi chặn, 5 lỗi lớn, 3 lỗi nhỏ.

`capture / command proof`: round 4 (area total: 4). Khu vực này đã quá điểm dừng, nên không vá tiếp. Ngày 2026-12-23 chủ dự án chọn **bỏ phần tìm cặp khỏi PR này**, chỉ giữ phần thu lệnh lỗi, và ghi các lỗi có sẵn trên `main` vào việc hoãn.

## Từng phát hiện

| Phát hiện | Bất biến | Đã rà các chỗ cùng loại | Kết quả |
|---|---|---|---|
| U01 | Đổi cài đặt không được làm mất sự kiện đang giữ slot | Mọi lần đổi file cài đặt, không riêng lượt bootstrap này | Có sẵn trên `main`. Hoãn, F18, chủ dự án chọn. Hậu quả: thông báo gửi lại bị từ chối; sự kiện mới không bị ảnh hưởng |
| U02 | Mã phiên thô không được vào kho dưới dạng nào | `event_id`, `producer_stream`, khoảng trống do quá hạn | Có sẵn trên `main`, xảy ra với cả `PostToolUse`. Hoãn, F20 |
| U03 | Kết quả phải gắn chắc với lần gọi của nó | `tool_use_id` bị che, thiếu, sai kiểu | Phần nhận cặp đã bỏ. Ghi cho bước 4: F19, F21 |
| U04 | Lượt sửa hoặc lệnh bị ngắt không phải lượt thành công | Edit có `is_interrupt`, `tool_response.interrupted`, trường lỗi ở sự kiện đầu | Đã bỏ, F21 |
| U05 | Sự kiện không có phiên không bao giờ làm bằng chứng cùng phiên | Đường dẫn checkout viết khác đi | Đã bỏ, F21 |
| U06 | Phép đọc lệnh phải khớp cách shell thật sự hiểu | Dấu phẩy của PowerShell, `c"d"`, phiên bản trong tên chương trình | Đã bỏ, F21 |
| U07 | Đường dẫn bị che một phần không được xoá điều còn thấy rõ | Ổ đĩa khác, thư mục cha còn thấy | Đã bỏ, F21 |
| U08 | Chi phí đọc tuyến tính cả khi nhiều phiên xen kẽ | Lượt sửa, lệnh đổi thư mục | Đã bỏ, F21 |
| U09 | Ghi chú chỉ nói điều đã chứng minh | Ghi chú bước 1, đặc tả §7.1, ghi chú vòng 3 | Sửa: ghi chú bước 1 viết lại, đoạn về cặp trong §7.1 đã bỏ. Ghi chú vòng 3 mô tả nhầm T09: phát hiện đó là tên sự kiện khác nhau cùng một loại, còn trùng sequence thuộc T08 |

## Bài học cho bước 4

Kho hiện không giữ đủ dữ liệu để chắc chắn về cặp: mã lần gọi, vị trí sửa và thư mục chạy đều bị che hoặc không lưu. Cần quyết cách lưu các dữ kiện này trước khi viết lại phần nhận cặp.

## 11 lens trên phần còn lại

| Lens | Kết quả |
|---|---|
| 1. Sập giữa hai bước | holds: đường ghi giống hệt `main`; U01 là F18 |
| 2. Restore | holds: không thêm trạng thái |
| 3. Bản cũ | Bootstrap cũ được nâng cấp qua cổng duyệt, có test. Slot giữ trước lượt nâng cấp: F18 |
| 4. Mọi đường | holds: sự kiện mới đi qua cùng adapter, bộ lọc và outbox |
| 5. Đồng thời | holds: không đổi |
| 6. Danh tính | F15 vẫn mở |
| 7. Không rõ thì từ chối | holds: không suy ra kết luận nào từ sự kiện. F17 vẫn mở |
| 8. Dữ liệu rời máy | F16 phải ghép trước; F20 vẫn mở |
| 9. Thế giới bên ngoài | holds với giới hạn đã nêu: host giả lập theo dữ liệu khảo sát |
| 10. Bằng chứng | holds: test đi qua hook, bộ lọc, hàng đợi, daemon và kho. Test này chưa đạt trên máy Windows của chủ dự án vì quyền thư mục ở đó, một test có sẵn cũng trượt như vậy |
| 11. Tài liệu khớp nhau | fixed here: đặc tả §7.1 và §8.2, ghi chú bước 1, deferred-work F18 tới F21 |
