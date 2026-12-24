# Bốn lỗi sửa trước bước 5: F28, F29, F35, F36

Chủ dự án duyệt ngày 2026-12-24: sửa cả bốn trong một PR. Đây là các lỗi đã ghi từ những lượt duyệt trước, không phải phát hiện mới. Không thêm bảng, cờ, trạng thái hay migration.

Số vòng, giữ nguyên cách đếm cũ: `lesson decisions / lens 1, 2` (F28) và `lens 4` (F29): lần sửa đầu của hai lỗi đã ghi. `lesson evidence shown to the owner / lens 4` (F35) và `refused notification gap / lens 4` (F36): cả hai khu vực đang ở vòng 3 (area total: 3), sửa theo lựa chọn của chủ dự án. Còn lỗi mới ở hai khu vực này thì dừng và hỏi.

Phần F28 và F29 dưới đây là bản làm lại sau lượt duyệt 1; xem cuối ghi chú.

## F28: thu hồi bị ngắt giữa chừng

- **Bất biến:** điều policy store đã quyết phải có ở main store trước khi policy store có thể mất.
- **Cách sửa:** `LessonStore.finish_revocations` ghi `revoked` cho mọi dòng mà policy store đã ghi thu hồi, kèm một bước trong sổ cái (`policy`, `revoked_in_policy_store`, đúng revision mà main store đang giữ). Chạy lại không đổi gì thêm. Bài mất câu chữ hay đã xóa vẫn được đánh dấu. Dòng không có revision hợp lệ thì ghi log và bỏ qua: không gì đọc được nó thành bài học, và nó không được chặn việc mở kho.
- **Đã rà:** mọi nơi mở kho: `open_runtime`, `open_runtime_under_lease`, và restore ngay trong daemon (`_post_restore_reconcile`, cho cả hai kho). Restore ngoại tuyến không tự mở kho; lần mở kế tiếp sẽ làm. Bản sao lưu mới hơn mà bài đó đang `superseded` cũng được đánh dấu. Các quyết định khác không cần: policy store không giữ kết quả của chúng, chủ chỉ hỏi lại. Tombstone và quarantine đã có `reconcile_policy`.
- **Còn lại, chấp nhận:** chết giữa hai kho rồi mất luôn policy store trước lần khởi động kế tiếp thì lần thu hồi đó mất, như đã ghi ở `recover_lesson_revocations`.

## F29: một bài học hỏng chặn mọi lệnh

- **Bất biến:** một bản ghi hỏng chỉ chặn những gì phụ thuộc vào nó; thứ chưa so được thì không tính là không mâu thuẫn.
- **Cách sửa:** `tx_owned` trả các bài đọc được và ID các bài hỏng. Xem, thu hồi, tạm dừng, thay thế và xác nhận tới `pending_conflict_check` chạy bình thường. Kết quả nào là `active` thì bị từ chối khi còn bài hỏng, ở một chỗ duy nhất cho mọi quyết định, trước khi tiêu chữ ký. Không cần thêm gì vào chữ ký hay trang duyệt. Gọi đích danh bài hỏng thì nhận `integrity_failure`.
- **Chỉ `INTEGRITY_FAILURE` là hỏng.** Mọi lỗi đọc khác vẫn dừng cả lệnh, vì có thể là lỗi của cả kho hoặc chỉ thoáng qua.
- **Bài hỏng đã bị thu hồi** không chặn gì: policy store vẫn nhớ câu chữ đã thu hồi.
- **Đã rà:** `read` và `tx_find_identical` hỏi về đúng một bài nên vẫn báo lỗi. Gửi bài học không bao giờ kích hoạt. Câu chữ đã xóa hoặc bị cách ly không phải là hỏng, như trước. Doctor kiểm vị trí file bằng cùng hàm với đường đọc.

## F35: mốc giờ so theo chữ

- **Bất biến:** thứ tự của hai mốc giờ không phụ thuộc vào cách viết chúng.
- **Cách sửa:** `canonical_time_sql` đưa mốc giờ về đủ 6 chữ số ngay trong câu truy vấn, nên dòng đã lưu cũng so đúng. `CapturedCall.recorded_at` nay luôn đủ 6 chữ số, nên `observed_fixes.py` và `lesson_decisions.py` so chữ là so giờ, không cần sửa.
- **Đã rà:** `capture_exposure`, `skill_usage_events`, `tasks`, `episodes`, `committed_at` do daemon ghi, luôn đủ 6 chữ số. `task_of_event` đã đổi dạng trước khi so. `MIN(recorded_at)` ở `_sessions_sql.py` và `_continuity_schema.py` chỉ dùng để hẹn giờ làm mới, lệch dưới 1 giây (F52), không sửa.
- **Chi phí:** 100.000 dòng thêm khoảng 80 ms cho mỗi lần đọc.

## F36: dùng lại số 1

- **Bất biến:** một số đã được daemon nhận thì không cấp lại.
- **Cách sửa:** `persist_cursor_ack` cũng tạo con trỏ khi thứ được nhận chỉ có khoảng trống. `_apply_ack_update` vốn đã tính khoảng trống.
- **Đã rà:** dòng đã có con trỏ thì đúng từ trước. Hai nơi cấp số (`_outbox_slots.py`, `_outbox_fallback.py`) đều lấy `max(next_seq, số lớn nhất còn trong hàng đợi + 1)`. ACK không nhận gì thì vẫn không tạo con trỏ.
- **Còn lại (F54):** số ở giới hạn trên, và dòng mà bản cũ đã nhận khoảng trống.
- **Hàng đợi đã kẹt từ trước:** bản sửa không tự gỡ một sự kiện đã xếp với số trùng. Bootstrap không cài loại hook gây ra lỗi này nên khó gặp.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | fixed here: F28; `finish_revocations` nằm trong một transaction và chạy lại được. F36: con trỏ được ghi trước khi xóa khung, như nhánh sự kiện |
| 2. Restore | fixed here: F28, cả hai kho, trong daemon và ngoại tuyến, bản cũ hơn và mới hơn |
| 3. Bản cũ, dữ liệu cũ | fixed here: dòng v15 chưa có `text_key` được điền; mốc giờ đã lưu so đúng. Kho dưới v16/v13 bỏ qua. |
| 4. Mọi đường | fixed here: xem các phần đã rà |
| 5. Tranh chấp, hạn giờ | holds: mọi thứ trên luồng chủ hoặc dưới khóa hàng đợi như trước; mở kho thêm một truy vấn khi không có gì để làm |
| 6. Quyền, danh tính | holds: `finish_revocations` chỉ chép quyết định đã ký. ID bài hỏng chỉ hiện cho chính chủ của nó. Chữ ký bị từ chối vì bài hỏng không bị tiêu |
| 7. Không rõ | fixed here: chưa so được thì không kích hoạt; lỗi thoáng qua không bị coi là hỏng; doctor nói số bài chưa kiểm |
| 8. Dữ liệu gửi đi | holds: chỉ thêm ID; doctor không ghi câu chữ |
| 9. Bên ngoài daemon | fixed here: file câu chữ mất hoặc bị đổi trên đĩa |
| 10. Bằng chứng | fixed here: các test tái hiện trượt trước khi sửa. Đã thử 25 đột biến ở cả hai vòng, tất cả bị bắt sau khi bổ sung test |
| 11. Tài liệu | fixed here: đặc tả 8.3, runbook doctor, danh sách việc hoãn (đóng F28, F29, F35, F36; thêm F52, F53, F54) |

## Lượt duyệt 1: từ chối

Một Claude mới duyệt `15c09fc4`: 1 lỗi cao, 2 vừa, 4 thấp. Lỗi 1 và 2 đã được chạy lại và đúng. `lesson decisions / lens 7`: khu vực này đã ở vòng 3 từ trước (area total: 4), nên việc sửa dừng lại và hỏi. Chủ dự án chọn ngày 2026-12-24: **còn bài hỏng thì tạm ngừng kích hoạt**.

| Phát hiện | Xử lý |
|---|---|
| 1. Một dòng thu hồi sai dạng làm brain không mở được | Làm lại: không dựng định danh từ policy store; dòng main store sai dạng thì bỏ qua |
| 2. Bài chồng với bài hỏng được kích hoạt | Làm lại theo lựa chọn trên |
| 3. Lỗi thoáng qua hay lỗi cả kho bị coi là hỏng | Làm lại: chỉ `INTEGRITY_FAILURE` |
| 4. Doctor và `brain lesson` dùng hai quy tắc, doctor đi theo link | Sửa: dùng `check_blob_location` |
| 5. Bước sổ cái ghi revision main store không có | Sửa: lấy từ dòng của main store |
| 6. Khoảng trống ở số lớn nhất | Ghi F54: khu vực này ở vòng 3, rất khó gặp |
| 7. Ghi chú nói quá, thiếu test | Thêm test, sửa ghi chú và F54; doctor nêu số đếm trước ID |

Bản làm lại ít hơn bản đầu: bỏ danh sách mã lỗi, bỏ phần thêm vào chữ ký và trang duyệt. Khi viết test cho lựa chọn mới, `not_conflicting` lọt qua lần kiểm đầu tiên vì đi nhánh khác; phép kiểm đã chuyển ra ngoài mọi nhánh.
