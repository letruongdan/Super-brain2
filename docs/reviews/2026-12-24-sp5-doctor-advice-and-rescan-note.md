# Doctor: lời khuyên khi nghi lộ bí mật, và báo cáo cũ (F81, F88)

Chủ dự án chọn "Sửa vài lỗi gấp rồi làm bước 6" ngày 2026-12-24.

- **F81.** Khi `privacy.rescan` nghi một mục, doctor khuyên cách ly và xóa ngay. Báo nhầm thì lời khuyên đó làm mất dữ liệu tốt. Nay doctor bảo xem từng mục trước; chỉ khi có bí mật thật mới thay bí mật, rồi cách ly và xóa.
- **F88.** Khi daemon chạy, `brain doctor` dùng lại báo cáo đã lưu trong tối đa 15 phút mà không nói, nên chạy lại sau khi sửa vẫn thấy kết quả cũ. Nay báo cáo có giờ quét xong, ghi rõ khi dùng lại, và `--rescan` quét mới. Ghi nhận ban đầu "24 giờ" là sai; đó là mốc của `get_health(deep=true)`.
- **F82.** Không phải sửa. Hook đã thay mã phiên bằng `[session]` và giữ sự kiện từ commit `59d224e4` (PR 26), sau sự kiện bị mất khoảng 25 phút. Có test ở `test_native_host_payload_capture.py`.
- **F85.** Chỉ sửa chú thích của `build_doctor_run_bytes`: báo cáo bị giới hạn kích thước, không qua bộ lọc bí mật.

**Bất biến.** (1) Lời khuyên phá hủy dữ liệu phải đứng sau bước xác nhận. (2) Kết quả đọc lại từ kho phải nói mình cũ tới đâu, và người dùng phải có cách lấy kết quả mới.

**Rà cùng loại.** Các `remediation` khác của doctor: tìm "purge", "delete", "remove" trong `src`, không còn câu nào khuyên xóa ngay. `get_health(deep=true)` đã trả tuổi của báo cáo theo đặc tả. Đọc offline và `--fix` luôn kiểm lại. Hai bộ đọc tham số (`cli/main.py`, `doctor_entry.py`) đều nhận cờ mới và từ chối cờ lặp.

**Đối thủ.** Không có đối thủ mới: chỉ credential operator gọi được đường này, và nó vốn tạo được lượt quét khi báo cáo cũ hết hạn. Mỗi lần chỉ có một lượt quét cho mỗi phạm vi.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: dùng lại đúng đường tạo job có sẵn |
| 2. Restore | holds: phép kiểm epoch của báo cáo không đổi |
| 3. Dữ liệu cũ | holds: giờ quét xong lấy từ `recorded_at` đã có trong mọi báo cáo; không đổi schema |
| 4. Mọi đường | fixed here (lượt 2): mọi lời gọi chờ lượt quét đang chạy trước khi xét báo cáo cũ. Đọc offline và `--fix` luôn kiểm lại nên không có giờ quét xong và `reused`; runbook ghi rõ |
| 5. Tranh chấp | giới hạn: mọi lời gọi chờ lượt đang chạy dở nếu có, và lượt đó có thể bắt đầu trước khi người dùng sửa xong |
| 6. Quyền | holds: `rescan` phải là boolean, vẫn sau phép kiểm operator và chủ |
| 7. Không rõ | fixed here: báo cáo dùng lại phải nói là dùng lại, kể cả khi thiếu giờ; báo cáo lưu có giờ sai bị từ chối |
| 8. Dữ liệu gửi đi | holds: chỉ thêm giờ quét và một cờ |
| 9. Bên ngoài daemon | not applicable |
| 10. Bằng chứng | fixed here: test đầu cuối đỏ trước khi sửa, kiểm cả chiều dùng lại và chiều quét mới |
| 11. Tài liệu | fixed here: runbook doctor |

## Lượt duyệt 1 (agy, `45f3413a`): REJECT, 2 Medium và 4 Low, đã sửa cả 6

1. **Medium.** Hết giờ chờ của `--rescan` rồi gọi doctor thường thì nhận lại báo cáo cũ, dù lượt quét mới đang chạy. Tái hiện được. Nay tìm lượt đang chạy trước, rồi mới xét báo cáo đã lưu.
2. **Medium.** Test không đi qua lệnh `brain` thật và thiếu chiều ngược. Nay test gọi `brain doctor --rescan` đã cài, `--offline --rescan`, cờ lặp ở cả hai bộ đọc tham số, `--fix --rescan` qua `doctor_entry`, và lượt quét mới không được ghi `stored report`.
3. **Low.** `reused` nay luôn có trong báo cáo online. Runbook nói rõ cách đọc nào không có hai trường mới.
4. **Low.** Runbook nói quá về điều kiện dùng lại. Nay liệt kê đúng những gì được kiểm lại.
5. **Low.** Giờ lưu thiếu hoặc sai nay bị từ chối khi đọc và không được dùng lại.
6. **Low.** Giờ hiện ra là lúc quét xong, không phải lúc bắt đầu. Đổi tên thành `Scan finished at` và `scan_finished_at`.

**Bất biến của lượt này.** Khi một lượt quét của cùng phạm vi đang chạy, không lời gọi nào nhận báo cáo cũ hơn lượt đó.

**Rà cùng loại.** `get_health(deep=true)` cố ý trả báo cáo đã lưu kèm tuổi và mã của lượt đang chạy, theo đặc tả, nên không đổi. Lượt quét kết thúc lỗi thì không còn là lượt đang chạy, lời gọi sau quay về đường thường. Đã có 100 job đang chờ thì báo `store_busy`, không lùi về báo cáo cũ.

Khu vực và số lượt: `doctor report freshness`: round 2 (area total: 2); `doctor advice / lens 11`: round 1 (area total: 1).
