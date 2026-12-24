# Bốn lỗi sửa trước bước 5: F28, F29, F35, F36

Chủ dự án duyệt ngày 2026-12-24: sửa cả bốn trong một PR. Đây là các lỗi đã ghi từ những lượt duyệt trước, không phải phát hiện mới. Không thêm bảng, cờ, trạng thái hay migration.

Số vòng, giữ nguyên cách đếm cũ: `lesson decisions / lens 1, 2` (F28) và `lens 4` (F29): lần sửa đầu của hai lỗi đã ghi. `lesson evidence shown to the owner / lens 4` (F35) và `refused notification gap / lens 4` (F36): cả hai khu vực đang ở vòng 3 (area total: 3), sửa theo lựa chọn của chủ dự án. Còn lỗi mới ở hai khu vực này thì dừng và hỏi.

## F28: thu hồi bị ngắt giữa chừng

- **Bất biến:** điều policy store đã quyết phải có ở main store trước khi policy store có thể mất.
- **Cách sửa:** `LessonStore.finish_revocations` ghi `revoked` cho mọi dòng mà policy store đã ghi thu hồi, kèm một bước trong sổ cái (`policy`, `revoked_in_policy_store`). Chạy lại nhiều lần không đổi gì thêm. Chỉ ghi vào dòng, không đọc câu chữ, nên bài đã hỏng hay đã xóa vẫn được đánh dấu.
- **Đã rà:** mọi nơi mở kho: `open_runtime`, `open_runtime_under_lease`, và restore ngay trong daemon (`_post_restore_reconcile`, cho cả hai kho). Restore ngoại tuyến không tự mở kho; lần mở kế tiếp sẽ làm. Bản sao lưu mới hơn mà bài đó đang `superseded` cũng được đánh dấu. Các quyết định khác không cần: policy store không giữ kết quả của chúng, chủ chỉ hỏi lại. Tombstone và quarantine đã có `reconcile_policy`.
- **Còn lại, chấp nhận:** chết giữa hai kho rồi mất luôn policy store trước lần khởi động kế tiếp thì lần thu hồi đó mất, như đã ghi ở `recover_lesson_revocations`.

## F29: một bài học hỏng chặn mọi lệnh

- **Bất biến:** một bản ghi hỏng chỉ ảnh hưởng tới chính nó, và người quyết định được biết nó đã bị bỏ qua.
- **Cách sửa:** `tx_owned` trả các bài đọc được và ID các bài hỏng. Mọi câu trả lời có `damaged` và `damaged_total`, kể cả trang passkey; chữ ký phủ danh sách này, nên một bài hỏng thêm sau khi xin ký làm chữ ký hết giá trị. Gọi đích danh bài hỏng thì nhận `integrity_failure`, không phải `not_found`. Doctor đọc câu chữ của từng bài còn mở và nêu ID.
- **Chỉ tính là hỏng** khi lỗi nói về dòng hoặc file của chính bài đó. Lỗi khác, ví dụ kho đang bận, vẫn dừng cả lệnh.
- **Đã rà:** `read` và `tx_find_identical` hỏi về đúng một bài nên vẫn báo lỗi. Gửi bài học mới chỉ gặp bài hỏng khi trùng y hệt. Câu chữ đã xóa hoặc bị cách ly không phải là hỏng, như trước.

## F35: mốc giờ so theo chữ

- **Bất biến:** thứ tự của hai mốc giờ không phụ thuộc vào cách viết chúng.
- **Cách sửa:** `canonical_time_sql` đưa mốc giờ về đủ 6 chữ số ngay trong câu truy vấn, nên dòng đã lưu cũng so đúng. `CapturedCall.recorded_at` nay luôn đủ 6 chữ số, nên `observed_fixes.py` và `lesson_decisions.py` so chữ là so giờ, không cần sửa.
- **Đã rà:** `capture_exposure`, `skill_usage_events`, `tasks`, `episodes`, `committed_at` do daemon ghi, luôn đủ 6 chữ số. `task_of_event` đã đổi dạng trước khi so. `MIN(recorded_at)` ở `_sessions_sql.py` và `_continuity_schema.py` chỉ dùng để hẹn giờ làm mới, lệch dưới 1 giây (F52), không sửa.
- **Chi phí:** 100.000 dòng thêm khoảng 80 ms cho mỗi lần đọc.

## F36: dùng lại số 1

- **Bất biến:** một số đã được daemon nhận thì không cấp lại.
- **Cách sửa:** `persist_cursor_ack` cũng tạo con trỏ khi thứ được nhận chỉ có khoảng trống. `_apply_ack_update` vốn đã tính khoảng trống.
- **Đã rà:** dòng đã có con trỏ thì đúng từ trước. Hai nơi cấp số (`_outbox_slots.py`, `_outbox_fallback.py`) đều lấy `max(next_seq, số lớn nhất còn trong hàng đợi + 1)`. ACK không nhận gì thì vẫn không tạo con trỏ.
- **Hàng đợi đã kẹt từ trước:** bản sửa không tự gỡ một sự kiện đã xếp với số trùng. Bootstrap không cài loại hook gây ra lỗi này nên khó gặp.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | fixed here: F28; `finish_revocations` nằm trong một transaction và chạy lại được. F36: con trỏ được ghi trước khi xóa khung, như nhánh sự kiện |
| 2. Restore | fixed here: F28, cả hai kho, trong daemon và ngoại tuyến, bản cũ hơn và mới hơn |
| 3. Bản cũ, dữ liệu cũ | fixed here: dòng v15 chưa có `text_key` được điền; mốc giờ đã lưu so đúng. Kho dưới v16/v13 bỏ qua. Chữ ký xin trước khi nâng cấp phải xin lại |
| 4. Mọi đường | fixed here: xem các phần đã rà |
| 5. Tranh chấp, hạn giờ | holds: mọi thứ trên luồng chủ hoặc dưới khóa hàng đợi như trước; mở kho thêm một truy vấn khi không có gì để làm |
| 6. Quyền, danh tính | holds: `finish_revocations` chỉ chép quyết định đã ký, không tạo quyết định. ID bài hỏng chỉ hiện cho chính chủ của nó |
| 7. Không rõ | fixed here: bài hỏng được nêu tên thay vì bỏ qua im lặng; doctor nói số bài chưa kiểm |
| 8. Dữ liệu gửi đi | holds: chỉ thêm ID; doctor không ghi câu chữ |
| 9. Bên ngoài daemon | fixed here: file câu chữ mất hoặc bị đổi trên đĩa |
| 10. Bằng chứng | fixed here: các test tái hiện trượt trước khi sửa; 14 đột biến đã thử, tất cả đều bị bắt sau khi thêm ba test |
| 11. Tài liệu | fixed here: đặc tả 8.3, runbook doctor, danh sách việc hoãn (đóng F28, F29, F35, F36; thêm F52, F53) |
