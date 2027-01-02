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

## Vòng review 1 (Codex, `565fc464`): tám điểm

| # | Mức | Bất biến | Sửa | Lens |
|---|---|---|---|---|
| 1 | P1 | Giờ do bên ngoài gửi không tự đưa được một sự kiện vào kho | Hook ghi thêm giờ nó chạy (`source_metadata.hook_at`) khi giờ của bản ghi là giờ harness gửi. Brain bỏ sự kiện nếu một trong hai giờ nằm trong lúc tắt | 6, 9 |
| 2 | P1 | Một số thứ tự đã bỏ thì bỏ hẳn | Brain xem kho giữ gì ở từng số trước khi lọc, gắn phiên hay lưu nội dung | 1, 4 |
| 3 | P1 | Kho thiếu bảng ghi nguồn là kho không biết nguồn | Thiếu bảng nguồn của việc, bảng "không rõ", bảng nộp skill hay bảng bằng chứng đều tính là không rõ | 7 |
| 4 | P2 | Mã của một khoảng trống là duy nhất trong cả kho | Mã lấy từ luồng và số thứ tự, cùng cách với khoảng trống của hook | 4 |
| 5 | P2 | Báo cáo dùng lại phải nói đúng tình trạng lúc hỏi | So cả số lần, mã lỗi và giờ lỗi cuối, không chỉ tên lỗi | 5 |
| 6 | P2 | Thứ không phải lỗi không chiếm chỗ của lỗi | Dòng `hook_adapter` chỉ được dùng nửa file; một hook ghi một mình không vượt trần | 4 |
| 7 | P2 | File được kiểm phải là file được đọc | Không sửa: cùng quyền với chủ, hậu quả nhỏ. Ghi ở F225 | 9 |
| 8 | P3 | Test nhận đúng thứ sản phẩm nhận | So từng từ với danh sách lệnh, không dùng phần trợ giúp vốn đoán theo tiền tố | 10 |

**Các chỗ cùng loại đã soát**

- **1:** cả bốn khóa giờ harness gửi được (`recorded_at`, `observed_at`, `timestamp`, `created_at`), dạng số giây và dạng không múi giờ. Plugin OpenCode gửi `time` cũng đi đường này. Gửi lại dùng giờ của lần đầu đã ghi bền. `hook_at` không nằm trong phép so bản gửi lại, nên không tạo xung đột, kể cả với mã so sánh mà bản trước SP5 đã giữ (`earlier_digest`). Bỏ hẳn giờ harness bị loại: thứ tự việc trong phiên sẽ sai khi công cụ gửi trễ, và việc làm lúc tắt mà hook chạy sau khi bật sẽ lọt. Bản ghi gửi thẳng bằng giấy phép của chủ, không qua hook, chỉ có giờ của chính nó: chấp nhận. Sự kiện hook cũ đã xếp hàng trước khi cập nhật không có `hook_at`: xét như trước, và hiện chưa có cách tắt thu (F224).
- **2:** tìm thêm hai ca khi sửa. Một: hook hết giờ để lại khoảng trống của nó, rồi sự kiện cùng số bị bỏ; bản trước báo xung đột và hàng đợi dừng hẳn. Nay khoảng trống "chủ đã tắt" thay khoảng trống của hook. Hai: sự kiện đã lưu lúc đang bật được gửi lại với giờ trong lúc tắt; kho so như mọi bản gửi lại khác, không ghi thêm khoảng trống. Hai bản trong cùng một lô, theo cả hai thứ tự, cho cùng kết quả.
- **3:** đường đưa lên mọi dự án, đường xuất công khai và đường rà soát phiên (`_read_task_lineage`) cùng đổi. Thiếu bảng gộp skill thì bản gộp đã thiếu hồ sơ nộp nên đã là không rõ.
- **5:** hàng đợi vẫn so theo tên lỗi: số sự kiện đang chờ đổi theo từng lần gọi công cụ, so cả số thì không báo cáo nào dùng lại được.
- **6:** lỗi đầy file trong ngày vẫn hiện, vì nửa file còn lại chỉ chứa lỗi và mỗi ngày có file mới.

| Lens | Kết quả trên phần vừa thêm |
|---|---|
| 1. Chết giữa hai bước | holds: thay khoảng trống nằm trong cùng giao dịch với lô |
| 2. Khôi phục | holds: khôi phục kho về trước lúc bỏ thì hàng đợi đã xoá sự kiện, không có gì để nhận lại |
| 3. Bản cũ | holds: không đổi lược đồ; `hook_at` là khóa thêm, bản cũ bỏ qua |
| 4. Mọi đường | fixed here: mục trên |
| 5. Đồng thời | holds: kho chỉ có một luồng ghi; xem kho và ghi lô là một lượt của luồng đó |
| 6. Quyền | holds: chỉ mã suy ra từ luồng và số mới thay được khoảng trống có sẵn; khoảng trống khác vẫn xung đột |
| 7. Không rõ thì từ chối | fixed here: điểm 3. `hook_at` không đọc được thì chỉ xét giờ của bản ghi, không chặn hàng đợi |
| 8. Dữ liệu rời máy | not applicable: không thêm gì được gửi đi; `hook_at` chỉ là giờ |
| 9. Thế giới bên ngoài | fixed here: điểm 1; điểm 7 ghi ở F225 |
| 10. Bằng chứng | holds: gỡ riêng từng phần sửa (12 chỗ) thì test đều hỏng |
| 11. Tài liệu | fixed here: đặc tả §7.1 nói rõ hai giờ, hai ranh giới và số đã bỏ; F225 |

`capture switch / every path: round 1 (area total: 1)` · `hook logs / design: round 1 (area total: 1)` · `skill origin / fail closed: round 1 (area total: 1)` · `runbook test / evidence: round 1 (area total: 1)`. Không thêm file đánh dấu, khóa, cờ hay trạng thái thử lại nào.

## Vòng review 2 (Codex, `bea9555a`): sáu điểm

| # | Mức | Bất biến | Sửa | Lens |
|---|---|---|---|---|
| R2-1 | P1 | Số đo của việc làm lúc tắt không vào kho, kể cả khi nằm trong một sự kiện đến sau | Brain xét giờ của từng yêu cầu model trong danh sách `requests`, lấy ra những cái lúc tắt và ghi `incomplete` | 4 |
| R2-2 | P1 | Rút gọn một thông báo không được làm mất giờ của nó | Cầu nối lấy giờ từ thông báo gốc cho mọi bộ rút gọn và bộ dịch. Giờ sai dạng thì bỏ qua ở đây, như trước | 4 |
| R2-3 | P2 | Khoảng trống "chủ đã tắt" chỉ thay khoảng trống mà hook để lại cho chính sự kiện đó | So mã, lý do, repo và checkout của bản đang có. Còn lại là hai bản cùng một chỗ: xung đột như trước giờ | 4, 6 |
| R2-4 | P2 | Mỗi bản ghi gửi tới được đếm đúng một lần | Số trùng bằng số bản ghi trừ số mới nhận | 10 |
| R2-5 | P2 | Trần của log là mức dừng ghi, không phải giới hạn cứng | Không thêm khóa giữa các tiến trình: nhiều hook lỗi cùng lúc ở đúng trần chỉ thừa vài dòng, và phần bị sót là vài lỗi cũ nhất trong một file đã có hàng nghìn lỗi. Sửa câu chữ ở runbook | 5, 11 |
| R2-6 | P2 | Mọi giờ hợp lệ đều so được | Trừ độ dài khỏi lúc đổi cờ thay vì cộng vào giờ sự kiện | 7 |

**Các chỗ cùng loại đã soát**

- **R2-1:** `Stop` của Claude Code (cả subagent) và của Antigravity là hai nơi duy nhất gửi danh sách; cùng đi qua một chỗ xét trong brain. Lượt kéo dài qua lúc đổi cờ: phần lúc bật được giữ. Yêu cầu không có giờ bị lấy ra khi repo từng bị tắt: có thể mất một số đo hợp lệ, đổi lấy việc không để lọt. Codex và OpenCode gửi mỗi yêu cầu một sự kiện nên đã được xét theo giờ sự kiện. Phép so bản gửi lại không dùng `source_metadata`, nên lấy bớt ra không tạo xung đột.
- **R2-2:** Codex `PostModelRequest`, `Stop` của Claude Code và Antigravity, yêu cầu model của OpenCode, và các bộ dịch sự kiện công cụ. Nếu công cụ không gửi giờ thì chỉ còn giờ hook chạy, trễ vài giây so với việc thật: chấp nhận.
- **R2-3:** bốn thứ tự (một lô, hai lô, mỗi bên đến trước), mã khoảng trống cũ lẫn mới.
- **R2-6:** giờ nhỏ nhất, lớn nhất, có và không có phần lẻ; cùng hàm với `hook_at` và giờ từng yêu cầu.

| Lens | Kết quả trên phần vừa thêm |
|---|---|
| 1. Chết giữa hai bước | holds: mọi thay đổi nằm trong lô và giao dịch đã có |
| 2. Khôi phục | not applicable: không thêm dữ liệu nào phải khôi phục |
| 3. Bản cũ | holds: danh sách do hook bản cũ xếp hàng cũng được xét; báo cáo chi phí đọc mọi chữ ở `incomplete` là "chưa đủ" |
| 4. Mọi đường | fixed here: R2-1, R2-2 |
| 5. Đồng thời | holds trong kho; log: R2-5 |
| 6. Quyền | fixed here: R2-3 |
| 7. Không rõ thì từ chối | fixed here: yêu cầu không có giờ; R2-6 |
| 8. Dữ liệu rời máy | not applicable: không thêm gì được gửi đi |
| 9. Thế giới bên ngoài | fixed here: R2-2 |
| 10. Bằng chứng | holds: gỡ riêng từng phần sửa thì test hỏng |
| 11. Tài liệu | fixed here: đặc tả §7.1, runbook log |

`capture switch / every path: round 2 (area total: 2)` · `hook logs / concurrency: round 2 (area total: 2)` · `skill origin` và `runbook test`: không có phát hiện mới.

## Vòng review 3 (Codex, `723ca6b5`): ba điểm

| # | Mức | Bất biến | Sửa | Lens |
|---|---|---|---|---|
| R3-1 | P2 | Giờ ghi thô hơn lúc đổi cờ thì sự kiện có thể thuộc lúc tắt và phải bị bỏ | Số 0 ở cuối phần lẻ không được tính là độ chính xác, vì bộ đọc transcript và cầu nối đã điền chúng vào. Sửa ở chính phép so, nên cả bản đang xếp hàng cũng đúng | 4, 7 |
| R3-2 | P3 | Khoảng trống chỉ là của hook khi cả mã và lý do đều của hook | So thêm ba lý do hook dùng; một test giữ danh sách này khớp với hook | 6 |
| R3-3 | P3 | Nhận ra một chỗ đã bỏ cần đúng repo và checkout | Không sửa: chỉ với hàng đợi hỏng hoặc tự chế. Ghi ở F226 | 6 |

**Các chỗ cùng loại đã soát:** R3-1: giờ của hook, `hook_at`, từng yêu cầu của Claude Code, subagent và Antigravity, giờ dạng số giây và giờ đổi múi; mọi phép so đều qua `recorded_while_off`. Giờ đủ sáu số lẻ nhưng tình cờ tận cùng bằng 0 thì được xét như giờ thô hơn: hiếm gặp, và chỉ bỏ thừa sự kiện ở ngay trước lúc tắt (dưới một giây). R3-2: cả bốn thứ tự, mã mới và mã cũ.

**Lens:** 4, 6, 7 như bảng trên. 10 holds: gỡ từng phần thì test hỏng. 11 fixed here: F225 nói đúng hơn về việc thay thư mục cha; F226. 1, 2, 3, 5, 8, 9 holds: không thêm dữ liệu, giao dịch, tiến trình hay đường gửi nào; chỉ đổi hai phép so.

`capture switch / every path: round 3 (area total: 3)` · các khu vực khác không có phát hiện mới.

## Vòng review 4 (Codex, `b365eec1`): MERGE OK

R3-1 và R3-2 đã đóng. Một điểm P3 có từ trước PR này, chỉ với hàng đợi hỏng hoặc tự chế, được ghi thêm vào F226.
