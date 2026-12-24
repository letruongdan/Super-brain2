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

- Quy tắc giữa các trường (ví dụ `handoff` cần `base_revision` và `fence`) nằm trong mô tả trường và trong `hint`, không còn trong schema hiện ra.
- Mật khẩu ghép từ các từ thường, nằm ở câu không nhắc tới mật khẩu, sẽ được giữ trong bài học, như với skill.
- F69 là lỗi thứ năm, chưa sửa.

## Vòng review 1 (Codex, ở `59d224e4`): REJECT, đã sửa

Trước đó Codex thật đã gọi đúng `prepare_task`, `submit_episode` và `record_outcome` ở một kho tạm trên Windows. Nó vẫn thấy `handoff` là `unknown`, vì schema hơn 5.000 byte.

Khu vực và số lượt: `tool contract shown to agents / lens 9`: round 1 (area total: 1). `lesson text filter / lens 4`: round 1 (area total: 1), không sửa.

| Phát hiện | Cách xử lý |
|---|---|
| 1. Medium. Sai tổ hợp trường thì gợi ý không nói thiếu gì | Sửa. Gợi ý nêu tên trường thiếu hoặc trường phải bỏ. Khi có nhiều cách sửa, nó chọn cách thêm trường trước cách bỏ trường, và nêu cả hai khi ngang nhau |
| 2. Medium. Tạo gợi ý cho lời gọi gần 1 MB mất gần 5 giây | Sửa. Mỗi lần xét nhiều nhất 5.000 giá trị; quá mức đó chỉ xét tên trường ở mức ngoài cùng |
| 3. Low. Khóa ngẫu nhiên đứng sau dấu `?` có thể được giữ | Chấp nhận. Đo 20.000 khóa ngẫu nhiên ở mỗi độ dài: 1 khóa lọt ở độ dài 32, 1 ở 40, 0 ở 48. Chủ dự án chỉ cần che ở mức hợp lý, và bộ lọc đã qua mốc dừng |

Ba gợi ý khác được sửa cùng lúc: `mode` sai nêu đủ `work, discover`; `kind` sai nêu cả `skill`; thiếu trường ở `get_artifact` nêu cả `artifact_id` lẫn `skill_ref`. Mô tả `submit_episode` có thêm ví dụ sổ bàn giao chạy được.

- **Bất biến 1:** từ lời từ chối, agent phải biết đổi trường nào để lời gọi thành đúng. Đã rà: chọn workspace, trường chỉ dành cho `work`, `get_health` nông và sâu, sổ bàn giao đi cùng thao tác skill, `delivery_id` chỉ dành cho skill, `takeover`.
- **Bất biến 2:** công sức giải thích một lời gọi sai phải có trần, không theo kích thước lời gọi. Đã rà: mảng lồng nhau, object rộng, nhiều object nhỏ, trường sai đứng trước hoặc sau, sai `schema_version`.

| Lens | Kết quả với phần vừa thêm |
|---|---|
| 1, 2, 3 | not applicable: không ghi gì, không thêm trạng thái; digest schema đổi như ở lần sửa đầu |
| 4 | fixed here: mọi tool và mọi quy tắc giữa các trường đi qua cùng một chỗ chọn gợi ý |
| 5 | fixed here: có trần số giá trị được xét, nên một lời gọi lớn không giữ kết nối |
| 6 | holds: gợi ý không quyết định việc nhận hay từ chối |
| 7 | holds: vượt trần thì nói ít hơn, không nói sai |
| 8 | holds: chỉ có tên trường và luật; tên dài bị cắt |
| 9 | fixed here: ví dụ sổ bàn giao nằm trong mô tả, vì Codex không hiện schema của nó |
| 10 | holds: test đếm số giá trị được xét thay vì đo giờ; ví dụ chạy qua phép kiểm thật |
| 11 | fixed here: ghi chú này |

Giới hạn: lời gọi vừa có trên 5.000 giá trị vừa chỉ sai quy tắc giữa các trường thì có thể không có gợi ý, chỉ có mã lỗi như trước.

## Vòng review 2 (Codex, ở `7c52d089`): REJECT, ghi vào giới hạn

Đo lại trên Windows thì cả bốn phát hiện đều đúng nhưng nhẹ. Không lời gọi nào được nhận sai hay bị từ chối sai; chỉ câu gợi ý chưa trọn. Khu vực `tool contract shown to agents / lens 4`: round 2 (area total: 2). Không vá từng ca, vì một vòng nữa là chạm mốc dừng.

| Phát hiện | Ảnh hưởng đo được |
|---|---|
| 1. Gợi ý bảo sửa một trường vốn phải bỏ (`get_health` nông, `prepare_task` discover, `get_artifact` bài học) | Agent mất thêm một lượt, lượt sau gợi ý đúng |
| 2. Trần 5.000 giá trị tính riêng cho mỗi lượt xét | Trần thật khoảng 10.000. Từ khoảng 620 phần tử, lỗi chỉ thuộc quy tắc giữa các trường thì không có gợi ý |
| 3. Object rộng chưa bị tính vào trần | 100.000 trường mất 22 ms |
| 4. Gợi ý không nêu lỗi nằm ở phần tử nào của mảng | Agent phải tự tìm |

## Lỗi do lần chạy thật thứ hai: cập nhật sổ bàn giao

Codex thật ghi sổ đúng ngay lần đầu. Khi cập nhật, nó gửi lại quyết định đã lưu, bị từ chối 4 lần liền và chỉ thấy `invalid input`. Kho có sẵn câu nêu lý do, nhưng câu đó không nằm trong danh sách câu được phép gửi ra. Khu vực mới `handoff refusal message / lens 9`: round 0.

Cách sửa: 17 câu từ chối cố định của `merge_rules.py` và `budget.py` được thêm vào danh sách; bốn câu về mã trùng nói luôn phải làm gì; mô tả `submit_episode` nói lần sau chỉ gửi phần mới.

- **Bất biến:** khi kho từ chối vì một luật agent không thấy trong schema, câu từ chối phải nói luật đó.
- **Đã rà:** cả 17 chỗ từ chối của hai file (test đọc thẳng mã nguồn, nên câu mới thêm mà quên danh sách sẽ làm test đỏ); lỗi hình dạng ở `_wire_handoff.py` (đã có `hint`); `revision_conflict` (mã đã nói rõ); các câu trong `_handoff_prepare.py` và `handoff_service.py` (chỉ gặp khi hình dạng sai, `hint` đã nêu).

| Lens | Kết quả |
|---|---|
| 1, 2, 5 | not applicable: không đổi việc ghi, trạng thái hay khóa |
| 3 | holds: digest schema đổi, bản cũ và bản mới từ chối nhau trước khi ghi |
| 4 | fixed here: mọi câu của hai file, không chỉ mã quyết định trùng |
| 6 | holds: điều kiện nhận hay từ chối không đổi |
| 7 | holds: câu ngoài danh sách vẫn thành câu chung |
| 8 | holds: câu cố định, không chứa giá trị; test chặn câu ghép |
| 9 | fixed here: đúng cách Codex thật cập nhật sổ |
| 10 | holds: test đi qua kho thật, đã đỏ trước khi sửa |
| 11 | fixed here: mô tả tool và ghi chú này |
