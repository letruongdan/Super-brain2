# Phiên sau mở được sổ bàn giao của phiên trước (F165)

Ngày 2026-12-25. Khi viết phần đo token qua super-brain trên máy thật, phiên 2 gọi `prepare_task` với `mode=discover` và thấy đúng sổ của phiên 1. Nó gọi `get_artifact` với đúng mã sổ và đúng bản, nhưng `task_id` là việc của chính nó, nên nhận `not found`. Phiên 3 gửi `task_id` của sổ thì đọc được. Trước ba phiên này kho thật có 21 sổ và 0 lần đọc sổ.

**Nguyên nhân.** Mô tả `get_artifact` ghi `"task_id":"<from prepare_task>"`, đúng với bài học và sai với sổ. Câu trả lời của `discover` không có `task_id`. Lỗi không nói gì thêm. Chủ dự án chọn sửa bằng một PR nhỏ riêng.

## Thay đổi
- Mỗi sổ trong câu trả lời `discover` có thêm `task_id`, và câu `next_step` nói gửi mã đó khi đọc sổ.
- Mô tả `get_artifact` có thêm câu về sổ. Mô tả `prepare_task` nói `delivery_id` là để cho `record_outcome`.

Không đổi quyền đọc, schema của kho hay thứ gì được ghi.

Khu vực `tool contract shown to agents / lens 9`: round 4 (area total: 4). Lần phát hiện kế tiếp trong khu vực này là mốc dừng.

- **Bất biến:** điều agent đọc được phải đủ để nó thực hiện đúng lời gọi tiếp theo.
- **Đã rà:** bài học và skill từ `prepare_task` (gửi `task_id` của mình là đúng); skill từ `delivery_id` (không cần `task_id` của sổ); sổ đã bị ẩn trong `discover` (không đọc được, nên không có `task_id`); đọc sổ khi không ghi `kind` (cũng là sổ, cần cùng `task_id`); `search_knowledge` (không trả sổ); `request_improvement` và `get_job` (dùng mã đúng như mẫu); nối lại việc bằng `resume_ref` (cần `task_id` của sổ, nay có sẵn trong câu trả lời).

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không ghi thêm gì |
| 2. Restore | not applicable: không thêm trạng thái |
| 3. Bản cũ, dữ liệu cũ | holds: digest schema đổi, nên shim và dịch vụ khác bản từ chối nhau trước khi ghi; `task_id` là trường tùy chọn trong schema |
| 4. Mọi đường | holds: xem phần đã rà |
| 5. Tranh chấp | not applicable: không khóa, không luồng mới |
| 6. Quyền, danh tính | holds: phép kiểm `task_id`, checkout và chủ không đổi; `task_id` của sổ vốn bằng `id` đã được đưa ra |
| 7. Không rõ | holds: lỗi `not_found` giữ nguyên như trước |
| 8. Dữ liệu gửi đi | holds: chỉ thêm `task_id`, vốn bằng `id` đã được đưa ra; mọi lần từ chối vẫn cùng một câu trả lời |
| 9. Bên ngoài daemon | fixed here: đây là cách một phiên Claude Code thật đã hiểu mô tả |
| 10. Bằng chứng | fixed here: test đi đúng đường của agent mới, có việc riêng rồi đọc sổ chỉ bằng những gì câu trả lời đưa ra; cặp phủ định gửi `task_id` của mình và bị từ chối |
| 11. Tài liệu | fixed here: đặc tả mục 7.4 |

## Giới hạn
- Chưa thử được với Codex thật: `codex exec` không cho duyệt lời gọi MCP (F151).
- `submit_episode` có 9 tên bị cấm trong `evidence.data` mà mô tả không nêu. Mô tả đã gần mức 850 ký tự Codex đọc, và lỗi đã nói rõ tên nào sai, nên giữ nguyên.

## Thử với phiên Claude Code thật, ở `20b25faf`

Phiên đầu làm một trong ba bước rồi để lại sổ. Phiên sau chỉ nhận một câu thường, bảo làm tiếp việc dở. Ba lần mỗi bên, cùng trạng thái ban đầu.

| | Bản sửa | main `add1a8af` |
|---|---|---|
| Mở được sổ ở lời gọi thứ | 1, 1, 1 | 2, 2, 2 |
| Lời gọi bị từ chối | 1, 0, 0 | 2, 2, 2 |
| Dùng đúng điều đã chốt trong sổ | 3/3 | 3/3 |

Trên main cả ba phiên đều gửi `task_id` của việc mình trước, rồi tự tìm ra. Phiên thật hôm 25 thì bỏ cuộc. Câu gợi ý lỗi mới chưa phiên thật nào cần tới. Phép thử nhỏ: ba lần mỗi bên, một việc nhỏ.

## Vòng 4 (Codex, ở `20b25faf`): REJECT

`tool contract shown to agents`: round 4 (area total: 4). Codex xác nhận F165 đã được sửa và gợi ý không cho biết sổ có tồn tại hay không. Bốn điểm chặn nằm ở các bước sau khi mở sổ, đều có trên main từ trước. Không vá tiếp từng câu ở khu vực này.

- **Sửa:** câu gợi ý từng nói `discover` nêu mọi sổ, trong khi nó chỉ đưa ba sổ mới nhất. Bất biến: câu cố định không được hứa nhiều hơn câu trả lời. Đã rà `next_step` và mô tả `get_artifact`: cả hai chỉ nói về sổ được nêu. Lens 11 fixed here; các lens khác not applicable, vì chỉ đổi một câu.
- **Ghi lại:** F167 (kết quả bị ghi vào việc mới, làm lệch số liệu) và F168 (chữ còn thiếu). Đề nghị viết lại một lần cho cả chuỗi, kèm một test chỉ dùng những gì câu trả lời đưa ra.

## CI: câu gợi ý lỗi được bỏ

CI trên Windows 3.11 (part 10/11) thất bại ở `test_same_repo_other_checkout_outcome_and_artifact_are_refused`. Test đó đòi mọi lần từ chối giữa hai checkout trả đúng một câu `not found`, còn câu gợi ý làm lần từ chối của `get_artifact` khác đi. Lần chạy test trên Linux và Windows trước khi mở PR không gồm file này.

`tool contract shown to agents`: round 5 (area total: 5), mốc dừng. Cách xử lý là bỏ câu gợi ý, không sửa test cũ và không thêm điều kiện: `mcp/stdio.py` và `tests/mcp/test_call_hints.py` trở lại như main. Phần đã thử với phiên thật (`task_id` trong `discover`, câu `next_step`, mô tả) không cần tới nó. Các đoạn ở trên nói về câu gợi ý là lịch sử của vòng 4.

- **Bất biến:** một lần từ chối không được khác các lần từ chối khác, dù chỉ ở phần chữ.
- **Đã rà:** gợi ý cho đối số sai (`invalid_input`, `unsupported_version`) có từ trước và không đổi; `record_outcome` và `submit_episode` không có gợi ý `not_found`.
- **Lens 6, 8, 10:** fixed here (bỏ phần khác biệt; test cũ giữ nguyên và chạy lại). **Lens 11:** fixed here (ghi chú này, F168). **Lens 1, 2, 3, 4, 5, 7, 9:** not applicable, vì chỉ bỏ mã vừa thêm.
