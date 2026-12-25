# Phiên sau mở được sổ bàn giao của phiên trước (F165)

Ngày 2026-12-25. Khi viết phần đo token qua super-brain trên máy thật, phiên 2 gọi `prepare_task` với `mode=discover` và thấy đúng sổ của phiên 1. Nó gọi `get_artifact` với đúng mã sổ và đúng bản, nhưng `task_id` là việc của chính nó, nên nhận `not found`. Phiên 3 gửi `task_id` của sổ thì đọc được. Trước ba phiên này kho thật có 21 sổ và 0 lần đọc sổ.

**Nguyên nhân.** Mô tả `get_artifact` ghi `"task_id":"<from prepare_task>"`, đúng với bài học và sai với sổ. Câu trả lời của `discover` không có `task_id`. Lỗi không nói gì thêm. Chủ dự án chọn sửa bằng một PR nhỏ riêng.

## Thay đổi
- Mỗi sổ trong câu trả lời `discover` có thêm `task_id`, và câu `next_step` nói gửi mã đó khi đọc sổ.
- Mô tả `get_artifact` có thêm câu về sổ. Mô tả `prepare_task` nói `delivery_id` là để cho `record_outcome`.
- `get_artifact` cho sổ mà trả `not_found` thì shim thêm một câu gợi ý cố định.

Không đổi quyền đọc, schema của kho hay thứ gì được ghi.

Khu vực `tool contract shown to agents / lens 9`: round 4 (area total: 4). Lần phát hiện kế tiếp trong khu vực này là mốc dừng.

- **Bất biến:** điều agent đọc được phải đủ để nó thực hiện đúng lời gọi tiếp theo.
- **Đã rà:** bài học và skill từ `prepare_task` (gửi `task_id` của mình là đúng); skill từ `delivery_id` (câu gợi ý không áp dụng); sổ đã bị ẩn trong `discover` (không đọc được, nên không có `task_id`); đọc sổ khi không ghi `kind` (cũng là sổ, có gợi ý); `search_knowledge` (không trả sổ); `request_improvement` và `get_job` (dùng mã đúng như mẫu); nối lại việc bằng `resume_ref` (cần `task_id` của sổ, nay có sẵn trong câu trả lời).

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không ghi thêm gì |
| 2. Restore | not applicable: không thêm trạng thái |
| 3. Bản cũ, dữ liệu cũ | holds: digest schema đổi, nên shim và dịch vụ khác bản từ chối nhau trước khi ghi; `task_id` là trường tùy chọn trong schema |
| 4. Mọi đường | holds: xem phần đã rà |
| 5. Tranh chấp | not applicable: không khóa, không luồng mới |
| 6. Quyền, danh tính | holds: phép kiểm `task_id`, checkout và chủ không đổi; `task_id` của sổ vốn bằng `id` đã được đưa ra |
| 7. Không rõ | holds: gợi ý chỉ có với `not_found` của sổ |
| 8. Dữ liệu gửi đi | holds: gợi ý là câu cố định, giống nhau dù sổ có tồn tại hay không |
| 9. Bên ngoài daemon | fixed here: đây là cách một phiên Claude Code thật đã hiểu mô tả |
| 10. Bằng chứng | fixed here: test đi đúng đường của agent mới, có việc riêng rồi đọc sổ chỉ bằng những gì câu trả lời đưa ra; cặp phủ định gửi `task_id` của mình và bị từ chối |
| 11. Tài liệu | fixed here: đặc tả mục 7.4 |

## Giới hạn
- Phải chạy lại với phiên Claude Code và Codex thật mới biết câu mới có đủ không.
- `submit_episode` có 9 tên bị cấm trong `evidence.data` mà mô tả không nêu. Mô tả đã gần mức 850 ký tự Codex đọc, và lỗi đã nói rõ tên nào sai, nên giữ nguyên.
