# SP6 bước 3, PR 1, việc 2: thu số token của Codex, ghi chú tự kiểm

- **Phạm vi:** hook `PostModelRequest` của Codex tới `capture_events`. Thiết kế: `docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md`. Chưa có `brain report cost` (việc 3).
- **Khu vực:** `codex usage capture`: vòng 0 (tổng khu vực: 0). Chưa có lượt duyệt độc lập nào.

## Đối thủ và điều được tin

- Chống: thông báo của Codex mang theo nội dung hoặc mã mà ta không được giữ, kể cả ở trường mới của bản Codex sau; đếm sai do trùng, thiếu hay sai kiểu; đổi số của các báo cáo cũ.
- Không chống chương trình cùng người dùng gửi số giả: nó đã ghi được vào hàng chờ của hook. Số này không cấp quyền và không chạm hạn mức. Thiết kế mục 2 đã nêu điều này.

## Cách làm

Trước khi bất cứ mã nào khác đọc thông báo, `reduce_model_request` thay nó bằng một thông báo nhỏ dựng từ danh sách cho phép. Vì vậy không cần lớp che nào cho từng trường. Không thêm bảng, cờ, trạng thái hay lần thử lại.

## Bất biến và những nơi đã kiểm

| Bất biến | Nơi đã kiểm |
|---|---|
| Chỉ trường trong danh sách mới tới được bản ghi, khóa hay phép kiểm phiên | Hook: đã rút gọn. Đường đọc transcript: không biết sự kiện này nên không nhận. Claude Code: không đổi |
| Mỗi lần gọi model đếm đúng một lần | Gửi lại; hai yêu cầu một lượt; hai lần thử; thiếu mã thì `usage_ref` là null và giữ cả hai |
| Không biết thì không bao giờ là 0 | Sáu số, số lần thử, model, loại, trạng thái; tên bị bộ lọc che thành `unknown` |
| Số đo không phải là việc của phiên | Bỏ qua: gắn với việc (`_sessions_worker.py`), gắn phiên mới (`sessions.py`), danh sách phiên và mốc giờ cạnh khoảng trống (`session_report.py`), số đếm thu thập (`usage_report.py`) |

Chỗ khác đọc `capture_events`, không phải sửa: `_lesson_work.py` và `_PART` của `session_report.py` chỉ lấy dòng có `call_ref`; `_skill_review_fence.py` chỉ đếm loại mở và đóng phiên; `_handoff_reads.py`, `_sessions_sources.py`, `_skill_review_provenance.py` đi qua bảng gắn việc, nơi loại này không có mặt; `capture_events.py` cần mọi dòng để biết số thứ tự liền nhau, và tổng số trong kiểm tra sức khoẻ có tăng như thiết kế đã nói. `record_session_event` không có nơi nào trong `src` gọi.

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: dùng hàng chờ và giao dịch sẵn có, một dòng cho một yêu cầu |
| 2. Restore | holds: số quay lui cùng kho; không giữ quyền hay hạn mức |
| 3. Binary và dữ liệu cũ | holds: không đổi schema. Bản cũ đọc kho mới chỉ đếm thừa. Checkout đã nối cần một lượt bootstrap mới |
| 4. Mọi đường | fixed here: bốn chỗ ở bảng trên; mỗi chỗ có một bài kiểm, bỏ phép lọc thì bài đó đỏ |
| 5. Đồng thời | holds: không thêm khóa hay luồng. Có thêm một tiến trình hook cho mỗi yêu cầu, chưa đo với Codex thật (F152) |
| 6. Quyền và danh tính | fixed here: phiên chỉ lấy từ `session_id`; phiên đã gắn vẫn bị từ chối nếu là của người khác; sự kiện khác vẫn từ chối `thread_id` lệch |
| 7. Giới hạn và điều chưa biết | fixed here: null, thiếu, sai kiểu, bool, số âm, số trên 2^53 - 1 đều là null |
| 8. Gì đã ra ngoài | fixed here: bài kiểm dò mọi byte của hàng chờ và của kho |
| 9. Bên ngoài daemon | holds: trường mới của Codex bị bỏ. Codex bỏ qua hook đã đổi tới khi Đan tin cậy lại |
| 10. Bằng chứng | holds: mỗi bài "không được có" đi cùng số phải có. Dữ liệu là tự đặt theo dạng đã thấy; chưa chạy với Codex thật |
| 11. Tài liệu tự khớp | fixed here: thiết kế nay ghi bốn chỗ; đặc tả 7.1 bỏ chữ "chưa có mã" |

## Giới hạn cần biết

- Cùng `usage_ref` mà số khác: hàng chờ coi là gửi lại và giữ bản đầu, vì nó không so `source_metadata`. Không đếm hai lần, nhưng không có dấu vết "mâu thuẫn" nào để `brain report cost` đếm.
- Một `model_request` bị mất để lại khoảng trống, nên phiên cạnh đó bị ghi là thiếu dữ liệu, như thiết kế mục 4 đã nói.
