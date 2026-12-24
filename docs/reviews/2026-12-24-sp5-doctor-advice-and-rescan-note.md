# Doctor: lời khuyên khi nghi lộ bí mật, và báo cáo cũ (F81, F88)

Chủ dự án chọn "Sửa vài lỗi gấp rồi làm bước 6" ngày 2026-12-24.

- **F81.** Khi `privacy.rescan` nghi một mục, doctor khuyên cách ly và xóa ngay. Báo nhầm thì lời khuyên đó làm mất dữ liệu tốt. Nay doctor bảo xem từng mục trước; chỉ khi có bí mật thật mới thay bí mật, rồi cách ly và xóa.
- **F88.** Khi daemon chạy, `brain doctor` dùng lại báo cáo đã lưu trong tối đa 15 phút mà không nói, nên chạy lại sau khi sửa vẫn thấy kết quả cũ. Nay báo cáo có giờ quét, ghi rõ khi dùng lại, và `--rescan` quét mới. Ghi nhận ban đầu "24 giờ" là sai; đó là mốc của `get_health(deep=true)`.
- **F82.** Không phải sửa. Hook đã thay mã phiên bằng `[session]` và giữ sự kiện từ commit `59d224e4` (PR 26), sau sự kiện bị mất khoảng 25 phút. Có test ở `test_native_host_payload_capture.py`.
- **F85.** Chỉ sửa chú thích của `build_doctor_run_bytes`: báo cáo bị giới hạn kích thước, không qua bộ lọc bí mật.

**Bất biến.** (1) Lời khuyên phá hủy dữ liệu phải đứng sau bước xác nhận. (2) Kết quả đọc lại từ kho phải nói mình cũ tới đâu, và người dùng phải có cách lấy kết quả mới.

**Rà cùng loại.** Các `remediation` khác của doctor: tìm "purge", "delete", "remove" trong `src`, không còn câu nào khuyên xóa ngay. `get_health(deep=true)` đã trả tuổi của báo cáo theo đặc tả. Đọc offline và `--fix` luôn kiểm lại. Hai bộ đọc tham số (`cli/main.py`, `doctor_entry.py`) đều nhận cờ mới và từ chối cờ lặp.

**Đối thủ.** Không có đối thủ mới: chỉ credential operator gọi được đường này, và nó vốn tạo được lượt quét khi báo cáo cũ hết hạn. Mỗi lần chỉ có một lượt quét cho mỗi phạm vi.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: dùng lại đúng đường tạo job có sẵn |
| 2. Restore | holds: phép kiểm epoch của báo cáo không đổi |
| 3. Dữ liệu cũ | holds: giờ quét lấy từ `recorded_at` đã có trong mọi báo cáo; không đổi schema |
| 4. Mọi đường | holds: online, offline, `--fix`, `--config`, `--profile` |
| 5. Tranh chấp | giới hạn: `--rescan` chờ lượt đang chạy dở nếu có, và lượt đó có thể bắt đầu trước khi người dùng sửa xong |
| 6. Quyền | holds: `rescan` phải là boolean, vẫn sau phép kiểm operator và chủ |
| 7. Không rõ | fixed here: báo cáo dùng lại phải nói là dùng lại |
| 8. Dữ liệu gửi đi | holds: chỉ thêm giờ quét và một cờ |
| 9. Bên ngoài daemon | not applicable |
| 10. Bằng chứng | fixed here: test đầu cuối đỏ trước khi sửa, kiểm cả chiều dùng lại và chiều quét mới |
| 11. Tài liệu | fixed here: runbook doctor |

Khu vực và số lượt: `doctor report freshness / lens 7`: round 1 (area total: 1); `doctor advice / lens 11`: round 1 (area total: 1).
