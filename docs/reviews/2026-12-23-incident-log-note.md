# Log sự cố `brain.log`, ghi chú tự kiểm

- **Yêu cầu của chủ dự án (2026-12-23):** lỗi chưa từng gặp cũng phải để lại đủ dấu vết để biết sửa ở đâu.
- **Trước thay đổi (đo trên `55cb813e`):** gây một `RuntimeError` trong tool thì client chỉ nhận `integrity_failure`; `logs/` trống; không file nào trong kho có nguyên nhân hay mã đối chiếu; `get_health` báo bình thường.
- **Phạm vi:** `core/incidents.py`, `composition/_incident_log.py`, `composition/_stderr_incidents.py`; các chỗ bắt lỗi trong daemon, job, hook, shim, CLI; `storage/_doctor_probes.py`; đặc tả §13; `docs/runbooks/logs.md`.

## Quy tắc bị vi phạm

Mỗi lỗi bị bắt mà không ném tiếp phải để lại loại lỗi và vị trí trong code ở một nơi bền, không kèm dữ liệu đang xử lý.

## Đối thủ và điều được tin

Không có đối thủ mới: log nằm trong data root chỉ chủ máy đọc được. Rủi ro cần chặn là chính brain vô tình chép dữ liệu riêng vào log. Vì vậy bản ghi chỉ lấy tên loại lỗi, mã, tên module, số dòng, tên hàm và các mã do daemon tạo; không có đường nào đọc câu báo lỗi hay biến cục bộ.

## Chọn thiết kế

- **Ghi tại chỗ dựng phản hồi lỗi** (`make_error_envelope`), không ghi ở từng tool. Tool mới sau này tự có log.
- **Test chặn thay vì nhắc nhở:** `test_failures_leave_a_record.py` quét toàn bộ `src`; bắt mọi lỗi mà không ghi thì test đỏ. Có 5 ngoại lệ, mỗi cái kèm lý do.
- Ghi file trên luồng riêng qua hàng đợi có trần. Đĩa hỏng hay quá tải thì mất dòng, đếm số dòng mất và ghi lại số đó; daemon không chậm hay dừng theo.
- Số vòng: xem [ghi chú sửa vòng 1](2026-12-23-incident-log-review-r1-fix-note.md).

## Đã soát các nơi cùng quy tắc

| Nơi | Kết quả |
|---|---|
| Tool MCP, yêu cầu bị từ chối trước hàng đợi, quá hạn, tắt daemon | Ghi khi dựng phản hồi, và ghi câu trả lời cuối cùng client nhận |
| Job nền, làm mới sổ bàn giao, rà soát phiên, doctor | Sửa ở đây |
| Lỗi thoát khỏi luồng, lỗi trong `__del__` | Sửa ở đây, bằng hook của trình thông dịch |
| Hook | Trước chỉ có `phase` và mã; nay thêm giờ và vị trí |
| Shim, `brain`, `init`, `owner`, `review` | In vị trí ra stderr. CLI chỉ in khi chạy trong terminal, vì script đọc stderr là đúng một mã |
| Daemon bị từ chối lúc khởi động | Chỉ ghi stderr, vì chưa được giữ kho thì không được ghi vào kho |
| `brain doctor`: quét riêng tư trên `logs/` | Báo nhầm tên module và tên lỗi là bí mật. Sửa: dòng đúng hoàn toàn khuôn của log thì chỉ quét phần `message`; mọi dòng khác quét nguyên văn (có test) |
| `brain doctor --fix`: xoay log | Dùng chung khoá với bộ ghi; ngưỡng tự xoay 4 MiB cao hơn ngưỡng của doctor |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | Đạt. Log không quyết định trạng thái nào. Chết giữa chừng thì mất tối đa phần còn trong hàng đợi. Xoay file dùng lại `rotate_logs` sẵn có |
| 2. Restore | Không áp dụng: log không nằm trong kho hay backup, không cấp quyền |
| 3. Binary và dữ liệu cũ | Đạt. Không đổi schema. Dòng log của hook giữ nguyên phần đầu, chỉ thêm ở cuối; không có code nào đọc lại |
| 4. Mọi đường tới cùng quy tắc | Sửa ở đây, xem bảng trên. `except` hẹp đã lường trước thì chưa bao phủ (F32) |
| 5. Đồng thời | Đạt. Luồng phục vụ chỉ đưa vào hàng đợi, không chờ đĩa. Bản console có luồng riêng, nên stderr không ai đọc cũng không giữ daemon. Dừng daemon chờ tối đa 1 giây. Không gọi code người dùng khi giữ khoá |
| 6. Quyền và danh tính | Đạt. Tên tool ngoài danh mục ghi là `unknown`; mã do client chọn chỉ ghi khi là UUID, còn lại ghi digest. Không ghi trước khi giữ writer lease |
| 7. Đóng khi không rõ | Đạt. Quá trần, hoặc file đầy mà không xoay được, thì đếm và báo `log records lost`. Chuỗi nguyên nhân tối đa 8, mỗi lỗi tối đa 24 vị trí, giữ phần sát chỗ lỗi |
| 8. Dữ liệu đi ra | Đạt. Không gửi ra ngoài. Test đưa bí mật vào câu báo lỗi, tham số và mã đối chiếu rồi kiểm tra không có trong file và stderr |
| 9. Thế giới bên ngoài | Đạt. Mở file không theo link, quyền chỉ chủ. Chỉ xoá file thường tên `brain.log.<số>` |
| 10. Evidence và test | Đạt trên Linux, Python 3.13. Số liệu lượt chạy cuối ở ghi chú sửa vòng 1. Windows chờ CI. Trọng số chia phần CI của hai file test mới là tạm tính |
| 11. Tài liệu thống nhất | Sửa ở đây: đặc tả §13, runbook, C1. F30 đến F32 ghi phần chưa làm |

## Giới hạn

- Log cho biết lỗi ở đâu, không cho biết giá trị nào gây lỗi. Đó là cái giá của việc không ghi dữ liệu riêng.
- Kết quả sai mà không phát sinh lỗi thì không có dòng log nào.
- Không chạy được `graphify update .` vì máy cloud không có lệnh này.
