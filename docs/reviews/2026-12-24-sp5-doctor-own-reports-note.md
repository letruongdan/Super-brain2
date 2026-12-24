# SP5 bước 5: doctor không nghi báo cáo của chính nó

Sau khi cập nhật bản cài lên PR 28, `brain doctor` báo FAIL `privacy_leak_detected` dù không có bí mật nào trong kho.

**Nguyên nhân, đã dựng lại:** doctor lưu mỗi báo cáo vào kho, và lần sau quét cả kho tìm bí mật. Phép tìm chuỗi ngẫu nhiên nghi hai thứ do chính doctor viết: mốc thời gian `oldest_pending_at=<số>` (PR 28 thêm vào), và dòng mô tả một phát hiện trước đó, vì dòng ấy chứa mã băm. Vế sau có từ trước, và làm cảnh báo tự kéo dài: báo cáo có cảnh báo lại bị lượt sau nghi tiếp.

**Cách sửa** (chủ dự án chọn "Sửa ngay bằng một PR nhỏ", 2026-12-24): với báo cáo của doctor, bỏ phép tìm chuỗi ngẫu nhiên. Các luật nhận dạng khác (tên mật khẩu, khóa có tiền tố, khóa riêng, header) vẫn chạy trên báo cáo, nên bí mật lọt vào báo cáo vẫn bị tìm thấy. Doctor nhận ra báo cáo của mình qua mục `doctor.run` trong sổ cái, thứ chỉ daemon ghi được. Báo cáo đã lưu từ trước cũng hết bị nghi, không phải xóa hay cách ly gì.

- **Bất biến:** một phép kiểm không được coi kết quả do chính nó ghi ra là bằng chứng mới.
- **Rà cùng loại:** log `brain.log` (đã có cách nhận dòng do brain viết từ PR 18); mô tả job và `result_descriptor` của doctor (chỉ có mã định danh và mã băm ở dạng JSON, lần chạy thật và test đầu cuối đều không bị nghi); báo cáo doctor chạy `--offline` (không lưu vào kho); kho khôi phục từ bản sao lưu (sổ cái đi cùng kho nên vẫn nhận ra).
- **Đối thủ:** không có đối thủ mới. Agent không ghi được mục `doctor.run`, nên không thể nhờ cách này giấu bí mật khỏi phép quét.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: chỉ đọc |
| 2. Restore | holds: sổ cái và báo cáo nằm trong cùng bản sao lưu |
| 3. Dữ liệu cũ | fixed here: báo cáo đã lưu trước bản sửa cũng được nhận ra; không đổi schema |
| 4. Mọi đường | holds: `brain doctor` online, `--offline`, `--fix` và job nền dùng chung một bộ đọc |
| 5. Tranh chấp | holds: một báo cáo vừa được ghi mà chưa có trong ảnh sổ cái thì bị quét theo luật chặt như trước |
| 6. Quyền | holds: nhận dạng bằng mã băm trong sổ cái, không bằng nội dung tự khai |
| 7. Không rõ | holds: không đọc được sổ cái thì ghi lỗi vào báo cáo và quét chặt như trước |
| 8. Dữ liệu gửi đi | holds: một khóa ngẫu nhiên không có tên và không có tiền tố quen, nếu lọt vào báo cáo doctor, sẽ không bị phát hiện nữa. Báo cáo chỉ gồm tên check, số đếm, mã băm, đường dẫn và câu lỗi do hệ thống viết |
| 9. Bên ngoài daemon | not applicable |
| 10. Bằng chứng | fixed here: test đầu cuối (hàng đợi chờ lâu, chạy doctor nhiều lần) đỏ trước khi sửa; test nhỏ giữ cả hai chiều: báo cáo sạch không bị nghi, báo cáo có bí mật vẫn bị |
| 11. Tài liệu | fixed here: runbook doctor |

Khu vực và số lượt: `doctor privacy rescan / lens 7`: round 1 (area total: 1).
