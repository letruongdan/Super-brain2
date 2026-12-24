# SP5 bước 5: agent đọc được toàn văn bài học

Ngày 2026-12-24, sau khi cập nhật bản cài lên `8222e753`, Codex thật nhận đúng bài học do Claude Code viết và chủ ký, rồi dùng nó. Lần chạy đó lộ ba lỗi. Khu vực giao bài học đã qua mốc dừng, nên chủ dự án được hỏi và chọn: "Sửa rồi mới đóng bước 5".

| Lỗi | Nguyên nhân đã xác minh | Cách sửa |
|---|---|---|
| 1. `get_artifact` với `kind: lesson` luôn trả `capability_unavailable` | Dịch vụ nền chọn nơi dựng câu trả lời theo bảng `_STORED_REF_TOOL`. Bảng thiếu `lesson_artifact_result`. Các test cũ gọi thẳng domain nên không đi qua bảng | Thêm một dòng vào bảng |
| 2. `uv sync` báo thành công nhưng giữ code cũ | Số phiên bản luôn là 0.1.0 nên `uv` coi gói đã có | Hướng dẫn cài có mục cập nhật với `--reinstall-package super-brain2` |
| 3. Codex chọn `mode: discover` cho việc chỉ đọc nên không nhận bài học | Mô tả `prepare_task` đưa sẵn một lời gọi `discover` rất ngắn. Đây là suy đoán hợp lý, chưa chứng minh | Bỏ lời gọi mẫu đó, nói rõ việc chỉ đọc cũng là một task và `discover` không bao giờ trả bài học |

Khu vực và số lượt: `lesson serving / lens 4`: vẫn ở trên mốc dừng, chủ dự án đã chọn sửa. `tool contract shown to agents / lens 9`: round 2, chỉ đổi câu chữ. Không thêm cơ chế, cờ hay trạng thái nào.

- **Bất biến 1:** mọi loại kết quả mà kho ghi được thì dịch vụ nền phải dựng lại được câu trả lời. Đã rà: cả 8 loại domain xử lý (một test đọc mã nguồn so với bảng, nên loại mới mà quên bảng sẽ làm test đỏ); `describe_artifact_send` dùng cùng bảng, nên biên nhận đọc bài học cũng hỏng và nay được ghi; ba loại của kiểm tra sâu đi đường riêng, không đổi.
- **Bất biến 2:** làm đúng hướng dẫn thì phải được đúng code mới. Đã rà: lệnh cài lần đầu (đúng, vì chưa có gói cũ).
- **Bất biến 3:** agent phải biết lời gọi nào không trả tri thức trước khi chọn nó. Đã rà: `search_knowledge` và `get_artifact` (không có chế độ như vậy).

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: không đổi thứ tự ghi |
| 2. Restore | not applicable: không thêm trạng thái |
| 3. Bản cũ, dữ liệu cũ | holds: digest schema đổi vì câu mô tả, bản cũ và bản mới từ chối nhau trước khi ghi |
| 4. Mọi đường | fixed here: test đi qua dịch vụ nền thật, gọi hai lần cùng key |
| 5. Tranh chấp | not applicable: không khóa, không luồng mới |
| 6. Quyền, danh tính | holds: domain vẫn tự kiểm chủ, repo và trạng thái bài học như cũ |
| 7. Không rõ | holds: loại không có trong bảng vẫn bị từ chối |
| 8. Dữ liệu gửi đi | holds: chỉ bài học đang hoạt động, đúng nội dung đã ký |
| 9. Bên ngoài daemon | fixed here: lỗi 2 và 3 là cách `uv` và Codex thật cư xử |
| 10. Bằng chứng | fixed here: hai test mới đỏ với đúng mã lỗi gặp trên máy trước khi sửa |
| 11. Tài liệu | fixed here: runbook và ghi chú này |

Giới hạn: phải thử lại với Codex thật trên máy mới biết câu mô tả mới có đổi cách nó chọn chế độ không. Bài học đã ký trước PR 26 vẫn còn `[redacted]` ở tên hàm; muốn có tên hàm thì phải ghi và ký bài mới.
