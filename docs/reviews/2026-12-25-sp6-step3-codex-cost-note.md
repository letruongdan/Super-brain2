# SP6 bước 3, PR 1: token của Codex và `brain report cost`, ghi chú tự kiểm

- **Phạm vi:** hook `PostModelRequest` của Codex tới `capture_events`, và lệnh chỉ đọc `brain report cost`. Thiết kế: `docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md`.
- **Khu vực:** `cost capture`: vòng 2 (tổng khu vực: 2), xem phần cuối.
- **Commit:** thiết kế và đặc tả `5eef9362`, phần thu `63c7eeff`, phần báo cáo `1e2d77e7`.

## Đối thủ và điều được tin

- Chống: thông báo của Codex mang theo nội dung hoặc mã mà ta không được giữ, kể cả ở trường mới của bản Codex sau; con số bị hiểu sai (thiếu mà trông như đủ, 0 thay cho không biết, đếm hai lần); agent phải chờ lâu; câu trả lời quá lớn bị đường truyền từ chối; đổi số của các báo cáo cũ.
- Không chống chương trình cùng người dùng ghi số giả: nó đã ghi được vào hàng chờ của hook. Số này không cấp quyền và không chạm hạn mức.
- Không làm: dấu vết cho hai bản cùng `usage_ref` khác số. Đó là một câu giới hạn trong thiết kế.

## Cách làm

Trước khi mã nào khác đọc thông báo, `reduce_model_request` thay nó bằng một thông báo nhỏ dựng từ danh sách cho phép, nên không cần lớp che cho từng trường. Báo cáo quét từng đoạn `rowid` dài cố định; dòng lệnh giữ vị trí, gộp và cộng. Không thêm bảng, cờ, chỉ mục, trạng thái lưu hay lần thử lại.

## Bất biến và những nơi đã kiểm

| Bất biến | Nơi đã kiểm |
|---|---|
| Chỉ trường trong danh sách mới tới được bản ghi, khóa hay phép kiểm phiên | Hook: đã rút gọn. Đường đọc transcript: không biết sự kiện này nên không nhận. Claude Code: không đổi |
| Mỗi yêu cầu tính một lần | Gửi lại; hai yêu cầu một lượt; hai lần thử; hai bản ghi cùng mã trong kho; dòng không có mã được giữ và đếm riêng |
| Không biết thì không là 0 | Sáu số, số lần thử, model, loại, trạng thái ở hook; năm loại số ở tổng, nhóm, luồng và phiên trong báo cáo; phép trừ khi thiếu hoặc khi cache lớn hơn input |
| Số đo không phải là việc của phiên | Bỏ qua: gắn với việc (`_sessions_worker.py`), gắn phiên mới (`sessions.py`), danh sách phiên và mốc giờ cạnh khoảng trống (`session_report.py`), số đếm thu thập (`usage_report.py`) |
| Mỗi câu trả lời có trần, phần bị bỏ được nói ra | Số yêu cầu, số bản ghi quét, thời gian, độ dài tên repo và từng trường; dòng và phiên bị cắt, bản ghi lặp, yêu cầu không có phiên, bản ghi cũ chưa quét, repo tắt thu, kho từng khôi phục |
| Báo cáo cũ không đổi số | So hai báo cáo có và không có `model_request`, trong test và trên bản sao kho thật |

Chỗ khác đọc `capture_events`, không phải sửa: `_lesson_work.py` và `_PART` của `session_report.py` chỉ lấy dòng có `call_ref`; `_skill_review_fence.py` chỉ đếm loại mở và đóng phiên; `_handoff_reads.py`, `_sessions_sources.py`, `_skill_review_provenance.py` đi qua bảng gắn việc, nơi loại này không có mặt; `capture_events.py` cần mọi dòng để biết số thứ tự liền nhau, và tổng số trong kiểm tra sức khoẻ có tăng. `record_session_event` không có nơi nào trong `src` gọi.

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: hàng chờ và giao dịch sẵn có, một dòng cho một yêu cầu. Báo cáo không ghi gì (bài kiểm so file kho trước và sau) |
| 2. Restore | holds: số quay lui cùng kho, báo cáo nói ra; không giữ quyền hay hạn mức. Kho bị thay giữa hai phần thì vị trí được kéo về trong kho mới |
| 3. Binary và dữ liệu cũ | holds: không đổi schema. Bản cũ đọc kho mới chỉ đếm thừa. Daemon cũ từ chối đường mới bằng một mã lỗi. Checkout đã nối cần một lượt bootstrap mới |
| 4. Mọi đường | fixed here: bốn chỗ bỏ qua loại mới; đường mới phải có trong `OPERATOR_PATHS`, chỉ bài chạy daemon thật bắt được chỗ này |
| 5. Đồng thời | holds: không thêm khóa hay luồng; mỗi phần là một giao dịch đọc ngắn. Thêm một tiến trình hook cho mỗi yêu cầu, xem phần đo |
| 6. Quyền và danh tính | fixed here: phiên chỉ lấy từ `session_id`; phiên đã gắn vẫn bị từ chối nếu là của người khác; sự kiện khác vẫn từ chối `thread_id` lệch. Báo cáo chỉ cho chủ, chỉ repo đang bật thu |
| 7. Giới hạn và điều chưa biết | fixed here: null, thiếu, sai kiểu, bool, số âm, số trên 2^53 - 1 đều là null; mỗi phần có trần cố định |
| 8. Gì đã ra ngoài | fixed here: bài kiểm dò mọi byte của hàng chờ và kho. Báo cáo chỉ trả số, tên model, tên repo và mã băm của phiên |
| 9. Bên ngoài daemon | holds: trường mới của Codex bị bỏ. Codex bỏ qua hook đã đổi tới khi chủ dự án tin cậy lại |
| 10. Bằng chứng | holds: mỗi bài "không được có" đi cùng số phải có. Dạng dữ liệu là dạng đã thấy ở 15 yêu cầu thật; hook sản phẩm chưa chạy với Codex thật |
| 11. Tài liệu tự khớp | fixed here: thiết kế, đặc tả 7.1, 12.3, 12.4, 14.1, 14.2 và hướng dẫn cài đặt |

## Đã chạy thật trên Windows, 2026-12-25

- **Daemon, hook, hàng chờ, shim và dòng lệnh thật trên bản sao kho**, với dạng của 15 yêu cầu đã ghi, thêm một bản lặp, một bản không có số và một bản không có mã. Báo cáo ra 17 yêu cầu; tổng, ba loại luồng và bốn phiên bằng số cộng riêng. `brain report` và `brain report sessions` giống nhau giữa mã cũ và mã mới, và trước và sau khi có các dòng đó.
- **Test liên quan:** 571 bài đạt trên Python 3.14, 73 bài của hai file mới đạt trên Python 3.11. ruff, mypy và lint-imports sạch. Trên máy có quyền của Codex trong AppData, phải đặt `LOCALAPPDATA` và `TEMP` ra ngoài AppData; không đặt thì test có sẵn trên main cũng đỏ với cùng lỗi `insecure_permissions`.
- **Thời gian hook** (12 luồng xử lý; tính cả khởi động Python):

| | Mã cũ, lời gọi công cụ | Mã mới, lời gọi công cụ | Mã mới, yêu cầu model |
|---|---|---|---|
| Lần lượt, trung vị | 480 ms | 473 ms | 471 ms |
| 4 hook cùng lúc, trung vị và lâu nhất | 733 và 949 ms | 889 và 940 ms | 859 và 1.024 ms |
| 12 hook cùng lúc, trung vị | 1.952 ms | 1.973 ms | 2.005 ms |
| 12 hook cùng lúc, số lưu được trên 37 | 4 | 1 | 1 |

Lần lọc thêm không làm chậm đi thấy được. Mục tiêu 100 ms của đặc tả 7.1 không đạt ở cả mã cũ lẫn mã mới.

## Giới hạn cần biết

- **Mất thông báo khi máy quá tải (F152), có từ trước:** 12 hook cùng lúc thì gần hết bị dừng ở trần 2 giây. Hàng chờ không có bản ghi khoảng trống nào cho phần mất, chỉ có dòng log, vì chính việc ghi khoảng trống cũng hết giờ. Báo cáo vì thế chỉ nói được "ít nhất". PR này thêm một hook cho mỗi yêu cầu model nên làm tải tăng.
- Cùng `usage_ref` mà số khác: hàng chờ giữ bản đầu và không để lại dấu vết.
- Một `model_request` mất mà có ghi khoảng trống thì phiên cạnh đó bị ghi là thiếu dữ liệu.
- Yêu cầu mà Codex không gửi `session_id` được hook gom vào một phiên chung của checkout, nên có thể hiện như một phiên thật; báo cáo nói điều này ngay trên danh sách phiên. Chưa thấy ca nào.
- Một bản ghi hỏng (JSON hay giờ sai) làm cả lệnh dừng với `integrity_failure`, như hai báo cáo kia (F140).
- `--since` vẫn quét hết các bản ghi cũ hơn, từng phần nhỏ.

## Vòng 1 (Codex, ở `58970796`): REJECT, đã sửa

`cost capture`: vòng 1 (tổng khu vực: 1). Cả năm phát hiện đều dựng lại được. Không thêm cờ, trạng thái hay phép chặn nào.

| Phát hiện | Lens | Bất biến | Cách xử lý và nơi đã rà |
|---|---|---|---|
| F01. Thông báo có thêm `event_name` khác thì được lưu nguyên | 8, 4 | Thông báo mang tên sự kiện này ở bất kỳ trường tên nào thì phải được rút gọn trước khi mã khác đọc nó | Xét cả sáu trường tên mà hook biết. Test chạy năm trường phụ với bốn giá trị, và chiều ngược lại. Claude Code không biết sự kiện này nên từ chối; sự kiện khác của Codex không đổi |
| F02. Tổng có thể tới 20.999 yêu cầu | 11 | Tài liệu nói đúng trần thật | Giữ mã, vì phần đã đếm và phần bị bỏ đều đúng. Đặc tả và thiết kế ghi "nhiều hơn tới 999" |
| F03. Reasoning lớn hơn output không được đánh dấu | 7 | Các số mâu thuẫn nhau thì yêu cầu phải bị đánh dấu | Thêm một phép so. Đã rà các cặp còn lại: cache đọc và input, tổng và input cộng output, cache ghi |
| F04. Phần reasoning không nói bao nhiêu yêu cầu không rõ | 7 | Mọi tổng thiếu phải nói thiếu bao nhiêu | In thêm số đó. Bốn loại token kia đã nói |
| F05. "Minimum" nói quá khi yêu cầu không có mã bị lưu hai lần | 11 | Câu cố định phải đúng trong mọi trường hợp báo cáo đã biết | Thêm điều kiện vào câu in ra, thiết kế, đặc tả và hướng dẫn. Câu về phiên không tên cũng được sửa |

**11 lens cho bản sửa:** 4, 7, 8, 11 fixed here như trên; 10 fixed here, mỗi bản sửa có test đỏ trên mã cũ; 9 holds, thêm một trường tên lạ của Codex không còn đổi cách xử lý; 1, 2, 3, 5, 6 not applicable, vì chỉ đổi một điều kiện khi đọc thông báo, một phép so và câu chữ.

## Vòng 2 (Codex, ở `92de47f7`): APPROVE

`cost capture`: vòng 2 (tổng khu vực: 2). Không có điểm chặn, năm điểm nhẹ. Chạy thật trên Windows với một thông báo có thêm `event_name` và nội dung: nội dung không có trong hàng chờ hay kho, và tổng bằng số cộng riêng.

- **R2-03, sửa:** câu về yêu cầu không có phiên nay nói mỗi checkout một phiên. Bất biến: câu in ra phải đúng khi có nhiều checkout. Đã rà các câu cố định khác của báo cáo. Lens 11 fixed here; các lens khác not applicable, vì chỉ đổi một câu.
- **Ghi lại, không sửa (F166):** bốn điểm chỉ xảy ra với dạng dữ liệu chưa từng thấy, và không điểm nào làm lộ nội dung khi đi qua hook.
