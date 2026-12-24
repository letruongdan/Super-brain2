# SP5 bước 5: doctor không nghi báo cáo của chính nó

Sau khi cập nhật bản cài lên PR 28, `brain doctor` báo FAIL `privacy_leak_detected` dù không có bí mật nào trong kho.

**Nguyên nhân, đã dựng lại:** doctor lưu mỗi báo cáo vào kho, và lần sau quét cả kho tìm bí mật. Phép tìm chuỗi ngẫu nhiên nghi hai thứ do chính doctor viết: mốc thời gian `oldest_pending_at=<số>` (PR 28 thêm vào), và dòng mô tả một phát hiện trước đó, vì dòng ấy chứa mã băm. Vế sau có từ trước, và làm cảnh báo tự kéo dài: báo cáo có cảnh báo lại bị lượt sau nghi tiếp.

**Cách sửa** (chủ dự án chọn "Sửa ngay bằng một PR nhỏ", 2026-12-24): với báo cáo của doctor, bỏ phép tìm chuỗi ngẫu nhiên. Các luật nhận dạng khác (`password=`, `api_key=`, khóa có tiền tố quen, khóa riêng, header, mật khẩu trong địa chỉ `postgres://`) vẫn chạy trên báo cáo. Doctor nhận ra báo cáo của mình qua mục `doctor.run` trong sổ cái, thứ chỉ daemon ghi được. Báo cáo đã lưu từ trước cũng hết bị nghi, không phải xóa hay cách ly gì.

- **Bất biến:** một phép kiểm không được coi kết quả do chính nó ghi ra là bằng chứng mới.
- **Rà cùng loại:** log `brain.log` (đã có cách nhận dòng do brain viết từ PR 18); mô tả job và `result_descriptor` của doctor (chỉ có mã định danh và mã băm ở dạng JSON, lần chạy thật và test đầu cuối đều không bị nghi); báo cáo doctor chạy `--offline` (không lưu vào kho); kho khôi phục từ bản sao lưu (sổ cái đi cùng kho nên vẫn nhận ra).
- **Đối thủ:** không có đối thủ mới. Agent không ghi được mục `doctor.run`, nên không thể nhờ cách này giấu bí mật khỏi phép quét.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | giới hạn, ghi lại: brain chết sau khi lưu file báo cáo mà chưa ghi sổ cái thì file mồ côi đó bị quét chặt và có thể bị nghi, cho tới khi được dọn. Báo nhầm, không bỏ sót |
| 2. Restore | holds: sổ cái và báo cáo nằm trong cùng bản sao lưu |
| 3. Dữ liệu cũ | fixed here: báo cáo đã lưu trước bản sửa cũng được nhận ra; không đổi schema |
| 4. Mọi đường | holds: `brain doctor` online, `--offline`, `--fix` và job nền dùng chung một bộ đọc |
| 5. Tranh chấp | holds: một báo cáo vừa được ghi mà chưa có trong ảnh sổ cái thì bị quét theo luật chặt như trước |
| 6. Quyền | holds: nhận dạng bằng mã băm trong sổ cái, không bằng nội dung tự khai |
| 7. Không rõ | fixed here (agy): sổ cái hỏng hoặc mất bảng đều ghi lỗi vào báo cáo và quét chặt như trước; bản đầu bỏ qua im lặng khi mất bảng |
| 8. Dữ liệu gửi đi | giới hạn, ghi lại: trong báo cáo doctor, chuỗi ngẫu nhiên không tên và các dạng `token=…`, `key=…`, `dbPassword=…`, `password is …`, `mật khẩu: …` không còn bị phát hiện, vì trước đây chỉ phép tìm chuỗi ngẫu nhiên bắt chúng. Báo cáo gồm tên check, số đếm, mã băm, đường dẫn và mô tả lỗi. Phần lớn lỗi chỉ ghi loại (`describe_exception`), nhưng sáu chỗ có từ trước ghi cả lời của ngoại lệ: `doctor_probes_sp2_store.py` dòng 184, 237, 313, 452, 498 và `_doctor_probes.py` dòng 426 (F72). Ca đã thử chỉ lộ đường dẫn file |
| 9. Bên ngoài daemon | not applicable |
| 10. Bằng chứng | fixed here: test đầu cuối (hàng đợi chờ lâu, chạy doctor nhiều lần) đỏ trước khi sửa; test nhỏ giữ cả hai chiều: báo cáo sạch không bị nghi, báo cáo có bí mật vẫn bị. Sau lượt agy, thêm ca dữ liệu nằm cạnh báo cáo vẫn bị nghi, ca `postgres://`, ca sổ cái hỏng; ba bản mã cố ý làm sai (miễn cho mọi file, bỏ hết luật, im lặng khi hỏng) đều bị test bắt |
| 11. Tài liệu | fixed here: runbook doctor |

Khu vực và số lượt: `doctor privacy rescan / lens 7`: round 2; `lens 10`: round 1 (area total: 2), sau lượt agy tại `be62d6d9`. Lượt agy thứ hai chạm ngưỡng dừng: không sửa mã hay test thêm, chỉ sửa câu sai và ghi giới hạn (F71, F72, F79, F80). Chủ dự án chấp nhận các giới hạn ngày 2026-12-24.

## Lượt duyệt của agy tại `be62d6d9` (REJECT: 2 Medium, 3 Low)

agy không tìm thấy cách nào để agent, hook hay người dùng đưa dữ liệu của mình vào diện được miễn.

| Phát hiện | Bất biến | Xử lý |
|---|---|---|
| 1. Medium: miễn cho cả kho mà test vẫn đạt | mỗi ca "được miễn" cần một ca "không được miễn" đi cùng đường | thêm test qua bộ đọc đầy đủ |
| 2. Medium: bỏ tầng luật nhận dạng mà test vẫn đạt | test phải đỏ khi bỏ thứ nó bảo vệ | thêm ca `postgres://`, dạng chỉ tầng đó bắt |
| 3. Low: ghi chú nói hẹp hơn thực tế | giới hạn phải ghi đúng phạm vi | sửa lens 8 |
| 4. Low: chết giữa lưu file và ghi sổ | như lens 1 | ghi thành giới hạn |
| 5. Low: mất bảng sổ cái thì im lặng | không đọc được thì phải nói | bỏ phép kiểm bảng, lỗi được ghi |

**Rà cùng loại:** `--offline`, `--fix`, online và job nền cùng gọi `read_doctor_snapshot`, nên test qua hàm này phủ cả bốn. Câu trong runbook nói mọi chuỗi của báo cáo đều qua bộ lọc là sai và đã được sửa.

## Lượt duyệt thứ hai của agy tại `07812e10` (REJECT: 1 Medium, 4 Low)

agy không thấy lỗi mới trong phần mã được sửa. Trên Windows, 292 test của bốn file liên quan đạt; hai bản làm sai từng lọt nay bị bắt.

| Phát hiện | Xử lý |
|---|---|
| A. Medium: hai câu sai về mã (lời ngoại lệ không được ghi; Layer 2 qua bộ lọc) | sửa câu trong ghi chú và runbook |
| B. Low: hai cách làm hỏng chỗ nối ở `_doctor_reader.py` vẫn lọt test nhanh | F71 |
| C. Low: test xóa bảng sổ cái trên kho mà đoạn sau còn dùng | F71 |
| D. Low: mở kho hỏng nhất thời, hoặc mục sổ thiếu mã băm, không có dòng lỗi riêng; vẫn quét chặt | F72 |
| E. Low: đếm sai lượt của lens 7 | sửa số đếm |

