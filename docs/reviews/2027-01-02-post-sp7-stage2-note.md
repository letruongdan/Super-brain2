# Đợt 2 sau SP7: F169, F189, F30, F118, F71, F72, F221, C14, C15

Chủ dự án chọn thứ tự làm việc và cách xử lý F169 ngày 2027-01-02. Kế hoạch: [mục 0](../superpowers/plans/2027-01-02-post-sp7.md).

**Đối thủ:** không có đối thủ mới. Ai ghi được hàng đợi hay log của hook thì đã chạy bằng tài khoản của chủ.

## Từng mã

| Mã | Bất biến | Cách sửa |
|---|---|---|
| F169 | Việc làm trong lúc chủ tắt thu không bao giờ vào kho, dù nó tới lúc nào | `domain/capture/off_periods.py` dựng các khoảng tắt từ lịch sử đổi cờ có sẵn trong kho quyền. Sự kiện thuộc một khoảng tắt thành bản ghi trống lý do `policy_disabled`: giữ số thứ tự để hàng đợi xoá được sự kiện, không giữ nội dung |
| F189 | Skill chỉ rời dự án khi chứng minh được nguồn gốc | Đưa lên mọi dự án và xuất công khai dùng chung `storage/_skill_origin.py`. Không rõ nguồn thì từ chối |
| F30 | Chế độ dự phòng và lỗi của hook hiện cho chủ thấy; log không nằm lại quá 30 ngày | `composition/_hook_logs.py`: đọc lỗi 24 giờ qua, mã `sp2.capture_hook_errors` ở doctor và `get_health(deep=true)`. Hook ghi mỗi ngày một file; daemon xoá cả file cũ |
| F118 | Lần kiểm lại sau khi sửa nói đủ những gì báo cáo thường nói | `run_online_doctor_fix` gộp cùng phép đo SP2 |
| F72 | Báo cáo không mang lời của ngoại lệ, và không im lặng khi danh sách báo cáo không đọc đủ | `describe_exception` ở sáu chỗ; thêm hai dòng lỗi riêng |
| F71 | Test hỏng khi chỗ nối danh sách báo cáo bị bỏ | Test chạy cả `read_doctor_snapshot` trên kho bị làm hỏng, rồi trả kho về như cũ |
| F221 | Mọi lệnh runbook đưa ra là lệnh `brain` nhận | Test chạy từng lệnh qua cả hai lớp đọc tham số, với file không tồn tại. Nó tìm thêm một lệnh sai: `brain doctor --checkout <repo>` thiếu `--profile` |
| C14 | Test chỉ so với brain mới khi dòng của brain mới đã có | Chờ tới khi thấy mã khác mã đầu |
| C15 | Cổng test chờ tiến trình đang thoát tới hạn, không bỏ cuộc trước | Chỉ tăng bộ đệm khi thiếu chỗ. Test giả lập Windows, hai ca hỏng trên bản cũ |

**Cách đã loại.** F169: cho hook đọc cờ (thêm một file trạng thái và một cuộc đua lúc đổi cờ; hook phải chạy được khi daemon đóng). F30: xoay file khi hook đang ghi (cần khóa chung giữa các tiến trình); file theo ngày thì không file cũ nào còn được ghi.

## Các chỗ cùng loại đã soát

- **F169:** mọi sự kiện đi qua `capture_ingest`, kể cả gửi lại và lô tách lẻ. Thông báo khoảng trống của hook không mang nội dung nên giữ nguyên. Đếm mất sự kiện ở `read_capture_health` và doctor bỏ qua lý do này. `submit_episode` theo cờ `manual_submission`, không đổi. Giờ của sự kiện do máy của chủ ghi; giờ máy bị chỉnh lùi thì phép so sai theo, chấp nhận.
- **F189:** `promotion_queue` (danh sách) và `load_verified_promotion_resources` (lúc duyệt và lúc áp dụng) dùng cùng hàm. Xuất gói công khai đã dùng từ trước. Trả và khôi phục skill đã dùng ở mọi dự án giữ phép kiểm cũ, vì chúng không đưa gì mới ra ngoài. Ghim skill trong chính dự án gốc không đi ra ngoài nên không cần.
- **F30:** dòng `hook_adapter` là thông báo brain không thu, không phải lỗi. Báo cáo đã lưu không được dùng lại khi tình trạng log đã khác. Mã được đọc trực tiếp nên bị bỏ khỏi phần lịch sử của DoctorRun. Chỉ file có đúng tên do brain đặt mới được đọc và xoá.
- **F72:** các dòng `str(exc)` còn lại trong hai file doctor: không còn.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: F169 ghi bản trống trong cùng giao dịch với lô; gửi lại thì mã `off-…` như cũ nên không tạo bản thứ hai. Xoá log dở thì lần sau xoá nốt |
| 2. Khôi phục | holds một phần: khôi phục kho quyền về bản cũ thì mất lịch sử đổi cờ sau bản đó, và chính cờ cũng quay về; ghi ở F224. F189 tính lại từ kho mỗi lần hỏi |
| 3. Bản cũ | holds: không đổi lược đồ. Lý do `policy_disabled` đã có trong tập lý do cũ. File log không có ngày của hook cũ vẫn được đọc và xoá |
| 4. Mọi đường | fixed here: xem phần trên |
| 5. Đồng thời, tắt máy | holds: hook và daemon không bao giờ cùng chạm một file log khi xoá. C15 chờ trong cùng hạn 1 giây |
| 6. Quyền | holds: khoảng tắt lấy từ kho quyền, không từ sự kiện; sự kiện gắn `repo_id` do daemon kiểm |
| 7. Không rõ thì từ chối | fixed here: F189; F169 coi sự kiện ở đúng ranh giới là trong lúc tắt; log không đọc được thì báo |
| 8. Dữ liệu rời máy | fixed here: F72. Doctor chỉ nêu mã lỗi và số lần, không nêu đường dẫn |
| 9. Thế giới bên ngoài | holds: thư mục log hay file là liên kết thì không đọc, không xoá, và báo |
| 10. Bằng chứng | holds: test đi qua hook, daemon và doctor đã cài thật (`test_connect_harness.py`). Chưa đo trên máy thật của chủ |
| 11. Tài liệu | fixed here: đặc tả §7.1, §8.7, §14.2; runbook doctor, log, cài đặt; danh sách việc hoãn |

`capture switch / every path: round 0 (area total: 0)` · `hook logs / design: round 0 (area total: 0)` · `skill origin / every path: round 0 (area total: 0)`. Không thêm file đánh dấu, khóa, cờ hay trạng thái thử lại nào.

## Còn lại

F224: chưa có lệnh để chủ tắt hay bật thu, nên F169 mới là phần chặn sẵn trong kho.
