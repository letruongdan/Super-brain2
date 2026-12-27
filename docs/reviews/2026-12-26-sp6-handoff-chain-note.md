# Làm tiếp việc dở bằng một lời gọi (F167, F168)

Thiết kế: `docs/superpowers/specs/2026-12-26-sp6-handoff-chain-design.md`, chủ dự án chọn "Viết lại cả chuỗi" ngày 2026-12-26. Khu vực `tool contract shown to agents` đã ở mốc dừng (area total: 5), nên đây là một lần viết lại theo lựa chọn đó, không phải vòng vá thứ sáu.

## Đã đổi

- Mỗi sổ còn mở mang `continue_call`, trong cả `mode=discover` lẫn câu trả lời của một việc mới (`open_handoffs`).
- `prepare_task` với `task_id` của sổ trả nội dung sổ (hoặc `read_call` khi sổ dài hơn nửa ngân sách) và `continue_with`.
- ACK của lần ghi sổ mang `continue_with` cho lần sau, hoặc `next_step` khi không còn giữ sổ hay repo không lưu sổ.
- Mỗi skill có `skill_ref` đúng dạng phải gửi lại.
- Đoạn quy tắc trong `CLAUDE.md` và `AGENTS.md` còn ba câu; phần còn lại do câu trả lời nói. Hai test cũ đòi các chữ đó trong đoạn quy tắc nay đòi chúng ở câu trả lời.

Mã mới nằm ở `application/_handoff_continue.py`. Không đổi kho, không thêm trạng thái: mọi trường mới được tính lúc trả lời.

## Fix note

- **Bất biến:** điều một câu trả lời đưa ra phải đủ để làm đúng lời gọi kế tiếp, và lời gọi đó phải thuộc về đúng việc.
- **Đã rà:** `discover`; việc mới khi có sổ mở; gửi lại cùng khóa; `task_id` do người gọi tự đặt; làm tiếp với phiên trước im lặng, đang hoạt động, và chính phiên đó; sau khi khôi phục kho, cả với sổ đã có người giữ lẫn việc chưa từng ghi; đọc bằng `get_artifact`; ghi lần hai; mất quyền giữ sổ; repo không lưu sổ; sổ đã bị ẩn; checkout khác; skill từ `prepare_task` và từ `search_knowledge`. `record_outcome` dùng `delivery_id` của câu trả lời, không cần đổi.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không thêm bước ghi nào |
| 2. Restore | fixed here: `continue_with` lấy fence sống; test ở cả hai loại sổ |
| 3. Bản cũ, dữ liệu cũ | holds: digest schema đổi, nên shim và dịch vụ khác bản từ chối nhau trước khi ghi; kho không đổi |
| 4. Mọi đường | fixed here: xem phần đã rà |
| 5. Tranh chấp | holds: không khóa mới; `base_revision` và fence vẫn được kiểm trong giao dịch ghi |
| 6. Quyền, danh tính | fixed here: nội dung sổ trong `prepare_task` cần quyền `get_artifact`; brain không điền sẵn sự đồng ý của người dùng; sổ của checkout khác không được nêu |
| 7. Giới hạn, không rõ | fixed here: danh sách và nội dung sổ nằm trong ngân sách; phần bị bỏ có `continuity_truncated`; sổ bị ẩn không có lời gọi nào |
| 8. Dữ liệu gửi đi | holds: Delivery vẫn ghi đúng revision và digest đã đưa ra; giới hạn ở F195 |
| 9. Bên ngoài daemon | holds: agent vẫn có thể không làm theo. Cần phép thử với phiên thật, chưa chạy |
| 10. Bằng chứng | fixed here: test đóng vai agent chỉ dùng câu trả lời; mọi câu trả lời được kiểm theo schema |
| 11. Tài liệu | fixed here: đặc tả mục 7.4, F167, F168, F195 |

## Phép kiểm

- 29 test mới trong `tests/integration/test_resume_open_work.py`.
- 18 đột biến: lần chạy đầu không có giá trị, vì bản chép thiếu `docs/` nên cả bản không đổi cũng lỗi. Chạy lại có đối chứng thì 8 đột biến sống; đã bỏ một điều kiện thừa và thêm test. Còn một đột biến sống: bỏ sổ khi tổng vượt ngân sách, vì phần tính trước nay đã giữ tổng trong ngân sách. Điều kiện đó có từ trước và được giữ.

## Phiên thật (Windows, 0bdaacf0)

Sổ đã yên hơn 5 phút: 6 trên 6 phiên (3 Claude Code, 3 Codex) ghi đúng việc của sổ và giữ các quyết định; trước đây 1 trên 6. Sổ vừa ghi dưới 5 phút: 6 trên 6 tìm đúng sổ, dừng lại hỏi, không ghi gì. Hai phiên làm việc khác có việc riêng. Bước đầu luôn do Claude Code làm; chiều Codex sang Claude Code chưa thử.

## Trả lời review mã lần 1 (Codex, 0bdaacf0)

`tool contract shown to agents`: vòng 6 (tổng vùng: 6), sau lần viết lại mà chủ dự án chọn. Vì đã qua mốc, chủ dự án được hỏi và chọn "Sửa một lượt" ngày 2026-12-27. Còn lỗi nặng thì dừng và hỏi lại.

Cách sửa là **bớt đi**: `prepare_task` không còn trả nội dung sổ. Quyền ghi chỉ đi cùng lời mới nhất, ở một nơi duy nhất là `get_artifact`. Không có trạng thái mới trong kho.

| Điểm | Bất biến | Đã rà | Sửa |
|---|---|---|---|
| R1 quyền ghi lên lời mới đi cùng lời cũ | Ai được đưa trường để ghi thì đã được đưa lời đang hiệu lực | Gửi lại `prepare_task`; gửi lại `get_artifact`; đọc bản cũ; L0; bị ghi giữa hai lần gọi; việc mới gửi lại sau khi người khác đã ghi; bản chỉ thêm quan sát (vẫn được ghi); sổ bị ẩn (không còn gì để đọc) | `read_call` luôn trỏ bản mới nhất; `continue_with` khi phần agent viết trùng digest |
| R2 người vừa ghi bị coi là im lặng | Ghi sổ là dấu hiệu còn sống | Bốn nơi đọc trạng thái: lời nhắc hỏi, cửa tiếp quản, tóm tắt L0, nội dung L1; phiên đã kết thúc vẫn là kết thúc; phiên im lặng thật vẫn được tiếp quản | Một hàm dùng chung, tính từ giờ ghi sổ đã có trong kho |
| R3 việc đã mất thành việc mới mà không nói | Làm tiếp thứ không còn thì phải thấy được | Lần gọi đầu và gửi lại; việc mới mà người gọi tự đặt tên vẫn được tạo | Mã `task_id_not_found` và câu bảo không sửa |
| R4 ngân sách nhỏ bỏ sổ mà không nói | Phần bị bỏ phải thấy được và lấy lại được | Lúc tạo và lúc gửi lại | `continuity_truncated`, và `read_call` luôn có |
| R5 gửi lại vượt ngân sách | Câu trả lời gửi lại theo cùng ngân sách | Không còn nội dung để chọn lại; `read_call` có cỡ cố định, ghi ở F195 | Bỏ nhánh đó |
| G1, G2 trạng thái ẩn và quyền đọc | Chỉ một nơi quyết định ai đọc được lời của sổ | `get_artifact` đã kiểm cả hai | Bỏ nhánh thứ hai |

Từ phiên thật: Codex bốn lần gửi `task_state` là `completed`; câu dẫn nay nêu ba giá trị đúng. Phiên vừa đóng vẫn bị coi là đang làm: F198, chưa sửa vì cần thêm hook.

| Lens | Kết quả |
|---|---|
| 1 | not applicable: không thêm bước ghi |
| 2 | fixed here: R3; digest của lời thay cho số revision nên khôi phục rồi ghi lại không gây nhầm |
| 3 | holds: Delivery cũ đọc như trước; mã mới chỉ là một chuỗi trong `degraded_codes` |
| 4 | fixed here: R1, R2 |
| 5 | holds: `base_revision` và fence vẫn được kiểm trong giao dịch ghi |
| 6 | fixed here: G1, G2 |
| 7 | fixed here: R4 |
| 8 | holds: `prepare_task` nay gửi đi ít hơn |
| 9 | holds: agent vẫn có thể bỏ qua câu dẫn; không có `continue_with` thì lần ghi bị từ chối |
| 10 | fixed here: mỗi điểm có ca từ chối và ca được nhận |
| 11 | fixed here: đặc tả 7.3, 7.4, thiết kế, F195, F198 |

`handoff_live` trong câu trả lời của `prepare_task` vẫn mang số và fence hiện hành như trước nay: đó là dữ kiện cho người gọi tự khôi phục sau `revision_conflict`, không phải trường để chép vào lần ghi.

19 lần phá mã: một lần sống là mã `continuity_truncated` khi gửi lại mà tóm tắt dài ra; chưa có đường nào tạo ra trường hợp đó, giữ lại vì trước đây nhánh này bỏ sổ mà không nói. Các lần sống khác ở lượt đầu nay đã có test.

## Review mã lần 2 (Codex, 6f986fdc), dừng

`tool contract shown to agents`: vòng 7 (tổng vùng: 7). R4, G1, G2 và các ca gốc của R1, R2, R3, R5 đã đóng. Codex nêu thêm 6 điểm tới được, hai điểm xếp HIGH (F199 (1) và (2)), và một điểm chỉ tới được bằng lỗi trong mã của brain (`agent_state` rỗng mà digest vẫn trùng). Tất cả đều tái hiện được hoặc đọc thấy đúng. Không điểm nào xảy ra trong đường dùng thường: mỗi điểm cần hai phiên chung mã, một lần tiếp quản trái câu dẫn, hoặc một lần khôi phục giữa hai lời gọi. Lần sửa duy nhất được phép đã dùng, nên không sửa thêm; F199 chờ chủ dự án chấp nhận.
