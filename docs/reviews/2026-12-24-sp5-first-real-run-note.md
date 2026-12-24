# SP5 bước 5: sửa bốn lỗi gặp khi chạy thật lần đầu

Ngày 2026-12-24 Claude Code thật ghi được một bài học và chủ đã ký, nhưng Codex thật (0.180.0) không nhận được bài đó ở cả hai lần thử. Chủ dự án chọn: "Sửa cả bốn lỗi rồi mới thử lại".

## Nguyên nhân và cách sửa

| Lỗi | Nguyên nhân đã xác minh | Cách sửa |
|---|---|---|
| R1. Codex gọi `prepare_task` sai | Schema chỉ gồm `oneOf` tới hai `$ref`, nên Codex hiện `args: unknown`. Mô tả không nói cách gọi. Lỗi trả về không nói sai trường nào | `core/_wire_call_schema.py` đưa mọi trường lên mức ngoài khi trả `tools/list`. Mỗi mô tả có ví dụ gọi chạy được. `core/_wire_hint.py` thêm `error.hint` nêu tên trường sai |
| R2. Tên hàm trong bài học thành `[redacted]` | Bài học đi qua mức lọc chặt, còn skill đã có `allow_code_tokens` | Bài học dùng cùng mức với skill. Dòng chứa tên khóa được xét theo từng câu, vì bài học thường là một dòng dài |
| R3. Mất sự kiện `PostToolUse` | Claude Code tự thêm `originSessionId` vào file ghi nhớ, và cổng riêng tư từ chối cả sự kiện có mã phiên | Hook thay mã phiên bằng `[session]` trong nội dung trước khi qua cổng |
| R4. Hook của Codex không chạy | Codex không chạy hook chưa được chủ tin trong `/hooks` | Không sửa được bằng code và không nên vượt qua. Hướng dẫn cài nói rõ bước này |

Khu vực và số lượt: `tool contract shown to agents / lens 9`: round 0. `lesson text filter / lens 4`: round 0 của phần bài học; bộ lọc skill đã qua mốc dừng, chủ dự án chọn sửa. `native hook capture / lens 9`: round 0.

## Bất biến và các chỗ cùng loại

- **R1.** Agent phải gọi đúng được một tool chỉ từ những gì công cụ của nó cho nó đọc. Đã rà cả 8 tool: `get_artifact` hỏng như `prepare_task`; `get_health` có `oneOf` ở mức ngoài; `submit_episode` dài hơn 5.000 byte nên Codex bỏ `$defs`, vì vậy `candidate_lesson` được viết thẳng tại chỗ. `outputSchema` không đổi ngoài trường `hint`.
- **R2.** Chữ agent viết để người khác làm theo phải giữ được tên của thứ nó nói tới. Đã rà: skill (đã giữ), bài học (sửa ở đây), sổ bàn giao và bằng chứng (vẫn chặt, F70), sự kiện hook (vẫn chặt, không ai làm theo).
- **R3.** Một sự kiện chỉ bị bỏ khi không có cách bỏ riêng phần nhạy cảm. Đã rà: nội dung và khóa trong `payload` (thay); mã sự kiện, tên luồng chứa mã phiên (vẫn từ chối, có test); đường nhận bản ghi đã chuẩn hóa và cổng ở daemon (giữ luật từ chối làm lớp cuối).
- **R4.** Hướng dẫn phải nêu mọi bước mà công cụ đòi chủ tự làm. Đã rà: tin repo, tin server MCP, duyệt lời gọi tool, duyệt hook.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không thêm bước ghi bền nào |
| 2. Restore | not applicable: không thêm trạng thái |
| 3. Bản cũ, dữ liệu cũ | holds: shim và daemon so digest của schema, nên bản cũ và bản mới từ chối nhau trước khi ghi; hướng dẫn nói phải khởi động lại. Bài học đã lưu không đổi |
| 4. Mọi đường | fixed here: lỗi do shim và lỗi do daemon đều qua cùng chỗ thêm `hint`; bài học chỉ có một đường vào |
| 5. Tranh chấp | not applicable: hàm thuần, không khóa |
| 6. Quyền, danh tính | holds: schema hiện ra không có trường danh tính; daemon vẫn kiểm đầy đủ như cũ |
| 7. Không rõ | holds: `hint` chỉ giải thích lời từ chối đã có, không quyết định gì. Quy tắc nó không biết thì bỏ qua. Độ sâu, số lỗi và độ dài đều có trần |
| 8. Dữ liệu gửi đi | holds: `hint` nêu tên trường và luật, không nêu giá trị, chỉ về đúng nơi đã gửi, không ghi log. Mã phiên thô không vào hàng đợi |
| 9. Bên ngoài daemon | fixed here: R1, R3, R4 đều là cách công cụ thật cư xử |
| 10. Bằng chứng | holds: ví dụ trong mô tả được chạy qua phép kiểm thật; test dùng đúng lời gọi của Codex, đúng câu chữ của bài học và đúng dạng ghi chú của Claude Code |
| 11. Tài liệu | fixed here: runbook mục 5, F69, F70 |

## Giới hạn

- Codex thật thấy schema mới ra sao phải thử trên máy của chủ; test ở đây chỉ kiểm cấu trúc.
- Quy tắc giữa các trường (ví dụ `handoff` cần `base_revision` và `fence`) nằm trong mô tả trường và trong `hint`, không còn trong schema hiện ra.
- Mật khẩu ghép từ các từ thường, nằm ở câu không nhắc tới mật khẩu, sẽ được giữ trong bài học, như với skill.
- F69 là lỗi thứ năm, chưa sửa.
