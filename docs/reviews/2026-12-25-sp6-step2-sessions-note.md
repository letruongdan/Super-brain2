# SP6 bước 2: `brain report sessions`, ghi chú tự kiểm

- **Phạm vi:** lệnh mới chỉ đọc. Tỷ lệ lệnh lỗi, thời gian tới lúc đạt, xếp phiên `stuck`, `productive`, `unknown`, lỗi quay lại ở phiên khác, và trước, sau khi có skill hoặc bài học. Đặc tả 12.1, 12.3, 12.4.
- **Khu vực:** `session signals`, mới, chưa có vòng nào. Mã của `brain report` (đã ở mốc dừng) chỉ đổi ba câu trong `not_measured`, và phần đọc `--since` được tách ra thành hàm dùng chung.
- **Không gồm:** token và tiền (bước 3), tự sinh đề xuất (bước 5), Codex (F145).

## Đối thủ và điều được tin

- Chống: kết luận sai do thiếu dữ liệu, ghép nhầm phiên hay phép kiểm, và câu chữ khiến người đọc tưởng là đã chứng minh.
- Không chống agent cố ý tạo lệnh giả: nó chạy được mọi lệnh trên máy của chủ, và kết quả này không cấp quyền gì.

## Thiết kế

- Không thêm bảng, cờ, job hay trạng thái lưu. Mọi thứ được tính lại mỗi lần hỏi từ thông báo đã thu.
- Báo nhầm `stuck` tệ hơn bỏ sót, nên mọi chỗ không chắc đều thành `unknown`.
- 30 phiên mẫu được gán nhãn và commit (831cdf51) trước khi viết phần xếp loại. Nhãn là điều người xem cả phiên sẽ nói, kể cả khi thông báo không cho thấy. Kết quả: 26 phiên đúng nhãn; 7 phiên bị xếp `stuck`, 6 đúng và 1 nhầm; 1 phiên `stuck` thật bị bỏ sót; 2 phiên `productive` thành `unknown`. Đây là ca tự dựng, không phải tỷ lệ trên phiên thật (F144).
- Lệnh riêng thay vì thêm vào `brain report`: nó phải đọc nội dung từng thông báo. Đo trên Linux: 3.000 thông báo mất 0,5 giây trên luồng chủ. Chưa đo trên Windows.

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không ghi gì |
| 2. Restore | holds: không thêm trạng thái. Skill và bài học bị thu hồi hoặc cách ly theo kho chính sách, kể cả khi kho chính được khôi phục về bản cũ (có test) |
| 3. Binary và dữ liệu cũ | holds: không đổi schema. Thông báo trước SP5 không có `call_ref` nên không được dùng. Bản cũ của daemon trả `not_found` cho đường dẫn mới |
| 4. Mọi đường | holds: JSON và bản chữ dùng cùng dữ liệu. Sau khôi phục trực tuyến, dịch vụ được dựng lại qua cùng một hàm như lúc khởi động |
| 5. Tranh chấp | holds: một giao dịch đọc, có trần số thông báo và số byte. Lời gọi khác phải chờ trong lúc đọc |
| 6. Quyền và danh tính | holds: cùng cửa của lệnh chủ dự án. Chỉ repo của chủ, chỉ repo đang bật thu tự động. Phiên lấy từ hook, không lấy từ lời agent |
| 7. Giới hạn và điều chưa biết | fixed here: khoảng trống ngay sau thông báo cuối của phiên từng bị bỏ qua; test tìm ra trước khi gửi duyệt. Nội dung đã hết hạn, thông báo chưa đọc, và khoảng trống đều chặn `stuck`. Mẫu số 0 cho `null` |
| 8. Điều gì đã ra ngoài | holds: dòng lỗi hiện ra đã qua bộ lọc riêng tư lúc thu, chỉ ra kênh của chủ, tối đa 200 ký tự mỗi dòng. Không in lệnh, đường dẫn phiên hay mã phiên |
| 9. Bên ngoài daemon | holds: nếu Claude Code đổi hình dạng kết quả lệnh thì lệnh thành "không rõ kết quả", không thành đạt hay lỗi |
| 10. Bằng chứng | holds: test đi từ hook thật tới câu trả lời. Cố ý làm hỏng 32 chỗ: 12 chỗ lọt lần đầu, đã thêm test; còn 1 chỗ lọt chỉ khác khi hai mốc giờ trùng nhau tới micro giây |
| 11. Tài liệu | holds: đặc tả 12.3, hướng dẫn cài đặt, F144, F145 |

## Giới hạn

- Hai phiên chạy cùng lúc trong một checkout dùng chung một luồng, nên một khoảng trống có thể làm cả hai thành `unknown`.
- Lượt sửa file bằng lệnh shell không được thấy, nên vòng lặp kiểu đó thành `unknown`.
- Dòng lỗi chung chung (như `KeyError: 'id'`) có thể nối hai lỗi khác nhau ở hai phiên.
