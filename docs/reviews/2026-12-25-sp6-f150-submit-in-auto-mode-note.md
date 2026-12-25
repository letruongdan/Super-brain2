# F150: Claude Code ở chế độ auto từ chối `submit_episode`

- **Phạm vi:** một hàm trong `composition/_hook_adapter_bridge.py`. Không đổi quyền, cấu hình, kho, schema MCP hay danh sách hook.
- **Khu vực:** `session to task link`, đã tới mốc dừng ở SP5. **Đan chọn "Sửa hook, không đổi quyền" ngày 2026-12-25 18:19 (+07).** `session to task link / lens 9`: round 1 (area total: 4).

## Nguyên nhân

Hook thay `session_id` của lượt gọi bằng `updatedInput`. Ở chế độ auto, Claude Code đã xét duyệt lượt gọi trước đó, nên từ chối lượt gọi có đầu vào bị đổi, kèm mọi lượt gọi khác trong cùng câu trả lời. Gặp ở hai lần chạy thật với Claude Code 2.1.358.

## Cách sửa

1. Khi agent gọi `prepare_task`, hook báo mã phiên bằng `additionalContext`.
2. Khi `submit_episode` đã mang đúng mã, hook im lặng, nên lượt gọi không bị đổi.
3. Mã thiếu hoặc khác thì hook vẫn điền như trước. Ở chế độ auto lượt gọi đó vẫn bị từ chối như hiện nay, không tệ hơn.

- **Bất biến:** một lượt gọi đã đúng thì không bị hook thay đổi.
- **Đã rà:** `submit_episode` là tool duy nhất nhận `session_id`. Codex đi qua shim, không dùng hook để điền, và shim đã giữ nguyên mã đúng mẫu. Sau khi nén ngữ cảnh agent có thể quên mã; lần `prepare_task` kế tiếp báo lại, trước đó thì rơi vào điểm 3. Agent con có cùng mã phiên của host nên nhận cùng mã.

| Lens | Kết quả |
|---|---|
| 1, 2, 3 | holds: không ghi gì mới. Hook mới với daemon cũ và ngược lại đều dùng cùng dạng mã |
| 4. Mọi đường | holds: mã đúng, thiếu, khác, của phiên khác; `prepare_task` sau sự kiện, thiếu mã gốc, đầu vào sai dạng, Codex: đều có test |
| 5 | holds: không thêm chờ hay khóa |
| 6. Quyền | holds: không trả quyết định quyền. Agent biết mã của chính phiên mình; trước đây nó đã thấy mã này trong kết quả bị thay |
| 7 | holds: không rõ mã gốc thì im lặng |
| 8. Dữ liệu gửi đi | fixed here: câu báo cho agent chỉ có digest, không có mã gốc; có test |
| 9. Bên ngoài | fixed here: đây là lens của lỗi. Tài liệu hook của Claude Code nêu `additionalContext` dùng được cho `PreToolUse` |
| 10 | fixed here: có ca dương và âm, test đi qua lượt gọi mà brain nhận thật, và đã thử với Claude Code thật (dưới đây) |
| 11 | fixed here: đặc tả 7.4, F150 |

## Duyệt và thử thật (bản ac6029cc)

**Codex (gpt-6.3-astra): APPROVE**, hai điểm thấp, đều về test:

| Điểm | Bất biến | Nơi khác đã kiểm | Lens |
|---|---|---|---|
| 1. Test không phân biệt "không in gì" với `{}`, không kiểm tên sự kiện | Lượt nộp đã đúng thì hook không in gì | Test nay kiểm danh sách câu trả lời rỗng và toàn bộ câu trả lời của `prepare_task`. Ba đột biến (in `{}`, sai tên sự kiện, luôn thay mã) đều làm test hỏng | 10: fixed here |
| 2. Test dùng lượt gọi mà MCP không nhận | Test chuyển mã giữa hai tool dùng lượt gọi hợp lệ ở cả hai | Test nay cho hook xem đúng đầu vào mà brain nhận, rồi kiểm sự kiện vào đúng task | 10: fixed here |

**Claude Code 2.1.358 ở chế độ auto, trên Windows:** 3 trên 3 lượt với bản sửa ghi được `submit_episode`, mang đúng mã hook báo, hook không in gì. Lượt đối chứng với hook của `main` bị từ chối. Không thêm quyền. Hook là hook thật; máy chủ MCP là bản dựng riêng trên phần lõi thật với kho tạm, nên **chưa thử** daemon, shim và bản cài thật.

Khi bốn phiên chạy cùng lúc, hook có lúc quá hạn 2 giây (khi máy rảnh mất 388 đến 492 ms). Nếu quá hạn đúng lúc `prepare_task`, agent không được báo mã, và lần nộp có thể bị từ chối như trước.

Windows: 270 bài kiểm tra đạt, 8 bỏ qua. F150 chỉ đóng sau khi bản này được cài và một phiên thật ghi được qua daemon.
