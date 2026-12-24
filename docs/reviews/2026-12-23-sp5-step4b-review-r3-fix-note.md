# Ghi chú sửa lỗi: duyệt SP5 bước 4 phần 2, vòng 3

agy (`gemini-4-neon-xhigh`) duyệt chỉ đọc commit `a48e5afb` và từ chối với 9 phát hiện. Tám phát hiện tái hiện được trên Linux, cả ở `f071d4ab`; phát hiện 7 mới kiểm được một phần trên Windows.

- `lesson evidence shown to the owner`: round 3 (area total: 3).
- `refused notification gap`: round 3 (area total: 3).
- **Đã chạm mốc dừng nên không vá tiếp cho tới khi chủ dự án chọn.** Chủ chọn 2026-12-23: chỉ sửa trang duyệt trong PR này, ghi lại tám phát hiện kia, và chấp nhận rủi ro của chúng tới mốc mở lại trong danh sách.

| Phát hiện | Mức agy / đánh giá lại | Xử lý |
|---|---|---|
| 5. Trang duyệt bằng passkey không hiện bằng chứng | medium / phải sửa | Sửa ở đây |
| 1. So mốc giờ theo dạng chữ | high / vừa | F35, trước bước 5 |
| 3. Số thứ tự 1 bị dùng lại | high / vừa | F36, trước bước 5 |
| 6. Chi phí trên luồng chủ | medium / vừa | F37 |
| 4. Tin `producer_stream` từ host | high / thấp | F38 |
| 7. Đường dẫn Windows trong `cwd_ref` | medium / thấp | F39 |
| 2. Bỏ qua khoảng trống `closed` | high / thấp | F40 |
| 8. Gửi lại sau nâng cấp kèm đổi cài đặt | low / thấp | F41 |
| 9. Chú thích lệch code, F22 cũ | low / thấp | F42; dòng F22 đã sửa |

## Phát hiện 5

- **Bất biến:** mọi nơi chủ xem trước khi ký đều hiện cùng một bằng chứng tham khảo, và bằng chứng đó không nằm trong phần được ký.
- **Đã rà các chỗ cùng loại:** `brain lesson show`, xem yêu cầu và xin ký qua API đều đi qua `_proposal` nên đã có. Dòng lệnh in cả câu trả lời. Phần tóm tắt dựng sẵn của trang chỉ có vài trường chung, và trang vẽ lại bằng `subject_summary`. Chỗ duy nhất chọn trường theo tên là `ReviewSession.render_state`; nay chuyển thêm `observed_fixes`. Yêu cầu thu hồi hay thu hẹp vẫn không có mục này.
- **Test:** trang hiện đúng như `brain lesson show`; đọc không được thì trang nói `unavailable`; lệnh không nằm trong thông điệp ký; yêu cầu thu hồi không có mục này. Cả hai test đã trượt trước khi sửa.

| Lens | Kết quả |
|---|---|
| 1, 2, 3, 5, 9 | not applicable: chỉ chuyển thêm một trường đã có sang trang, không đổi đường ghi, trạng thái, định dạng lưu, số lần đọc hay hệ thống bên ngoài |
| 4. Mọi đường | fixed here: xem phần rà ở trên |
| 6. Quyền, danh tính, phạm vi | holds: bằng chứng nằm ngoài phần ký, không đổi quyết định; vẫn chỉ đọc báo cáo của chính chủ |
| 7. Không rõ thì từ chối | holds: `unavailable` được chuyển nguyên; số cặp hiện vẫn có trần |
| 8. Dữ liệu gửi đi | holds: chỉ tới trang trên máy của chủ, cùng nội dung với `brain lesson show`; trang vẽ bằng `textContent` và làm hiện ký tự ẩn |
| 10. Bằng chứng | fixed here: test đi qua phiên của trang thật thay vì chỉ qua API |
| 11. Tài liệu | fixed here: ghi chú bước nêu rõ trang duyệt; dòng F22 |
