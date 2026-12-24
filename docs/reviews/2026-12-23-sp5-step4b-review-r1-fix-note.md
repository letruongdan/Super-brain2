# Ghi chú sửa lỗi: duyệt SP5 bước 4 phần 2, vòng 1

Một Claude mới duyệt chỉ đọc commit `c7d188c5` và **từ chối**: 2 lỗi lớn, 3 lỗi nhỏ, đều chạy lại được. Cả 5 đã xử lý.

- `lesson evidence shown to the owner / lens 7`: round 1 (area total: 1).
- `refused notification gap / lens 5, 8, 4`: round 1 (area total: 1).
- `replay after upgrade / lens 3`: round 1 (area total: 1).

| Phát hiện | Bất biến | Đã rà các chỗ cùng loại | Sửa |
|---|---|---|---|
| 1. Hai hook song song làm mất khoảng trống | Số thứ tự chỉ thuộc về một thông báo khi nó đã được giữ bền, hoặc do bên gửi chọn | Quá hạn và đầy đĩa có khóa chống trùng: nay cũng hỏi binding thay vì dùng số đang thử. Không có khóa chống trùng: giữ như cũ, vì khi đó số đang thử là cách duy nhất biết sự kiện đã được ghi hay chưa. Hook đầu tiên khi hàng đợi chưa có: ổn | Khoảng trống lấy số trống kế tiếp dưới khóa của hàng đợi |
| 2. Ghép cặp qua hai lần gửi khác nhau | Chỉ được nói "kế tiếp" trong một đoạn đã đọc trọn | Hai đoạn chồng nhau: cặp chỉ hiện một lần. Đồng hồ bị lùi: thông báo có trong kho mà không đọc thì tính là khoảng trống. Giới hạn 400 dòng: mỗi đoạn cắt riêng, chỉ mất phần cũ nhất. Sự kiện của hook bản cũ không có mã lần gọi nằm giữa đoạn: không nhận ra được, chỉ có thể xảy ra trong phiên đang mở lúc nâng cấp | Tìm cặp riêng cho từng đoạn |
| 3. Bản cũ đã xếp hàng, gửi lại bị từ chối | Nhánh tương thích phải nhận đúng điều bản trước đã ghi | Sự kiện không có dữ kiện mới: vốn đã nhận. Đường ghi `Event` trực tiếp: so cả khung, không đổi | So với digest của bản ghi khi bỏ các dữ kiện mới |
| 4. `event_id` của thông báo bị từ chối vào hàng đợi | Không giữ gì từ một thông báo bị từ chối nếu chưa được băm | `producer_stream` do cấu hình đặt; Claude Code không gửi. Khoảng trống do quá hạn giữ `event_id` đã qua kiểm hình dạng, trừ khi có mã phiên | Bỏ `event_id` ở mọi lần từ chối |
| 5. Tài liệu nói đường phong bì cũng để lại khoảng trống | Tài liệu chỉ nói điều code làm | Đặc tả 7.1, ghi chú bước này | Bỏ khoảng trống ở đường đó: bên gửi tự đánh số nên số bị bỏ đã là chỗ hổng. Cách này cũng tránh hai lý do khác nhau cho cùng một khoảng trống |

## 11 lens trên phần sửa

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: vẫn đường giữ slot rồi công bố |
| 2. Restore | holds: không thêm trạng thái |
| 3. Bản cũ | fixed here: phát hiện 3, có test dựng lại digest của bản trước |
| 4. Mọi đường | fixed here: phát hiện 5 |
| 5. Đồng thời | fixed here: phát hiện 1, có test chen một hook vào giữa |
| 6. Danh tính | holds: không đổi |
| 7. Không rõ thì từ chối | fixed here: phát hiện 2 |
| 8. Dữ liệu rời máy | fixed here: phát hiện 4 |
| 9. Thế giới bên ngoài | holds: đồng hồ bị lùi được báo là có thể thiếu |
| 10. Bằng chứng | holds: năm test mới trượt trước khi sửa; test hai đoạn chồng nhau canh phần sửa mới |
| 11. Tài liệu | fixed here: đặc tả 7.1, 8.2, ghi chú bước, F18 |
