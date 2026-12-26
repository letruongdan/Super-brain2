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

## Chưa làm

- Sáu phiên thật làm tiếp việc dở và hai phiên làm việc khác. Codex cần có tín dụng.
- Review độc lập và lần chạy trên Windows.
