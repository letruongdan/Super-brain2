# F33: nối phiên thật với task

Chủ dự án chọn ngày 2026-12-24: hook tự điền đúng mã phiên. Khu vực `session to task link`, vòng 0 (chưa có lượt duyệt nào).

## Nguyên nhân

Hook ghi `session_ref` là digest của mã phiên host. `submit_episode` lấy HMAC của mã do agent khai. Hai giá trị không bao giờ bằng nhau, và agent không được host cho biết mã phiên của mình nên cũng không khai đúng được. Trong `src` cũng không có đường nào gắn phiên với task.

## Cách làm

1. Một chỗ duy nhất tính mã phiên cho cả hai phía: `core/hook_session.py`.
2. Claude Code: hook `PreToolUse` trả `updatedInput` cho `mcp__super-brain__submit_episode`, chỉ thay `session_id` bằng `hook-session.<digest>`. Không trả `permissionDecision`, nên người dùng vẫn được hỏi quyền như cũ.
3. Codex: `updatedInput` của host này đòi kèm việc tự chấp thuận lượt gọi, nên không dùng. Shim đọc mã phiên trong `_meta` và điền vào.
4. Daemon nhận dạng mã theo mẫu cố định và dùng thẳng digest; mã khác vẫn qua HMAC.
5. Sự kiện được nối với task mà phiên đã gửi gần nhất **tính tới lúc sự kiện xảy ra** (bảng `episodes` có sẵn). Không thêm bảng, cờ hay migration.

**Khác với bản thiết kế nháp:** bản nháp định cho daemon HMAC thêm một lần lên digest của hook. Làm vậy thì sự kiện đã lưu trước nâng cấp mà được gửi lại sẽ mang mã khác, bị báo `idempotency_conflict` và chặn cả hàng đợi. Bản này giữ nguyên mã đã lưu nên không có vấn đề đó. Đặc tả 7.4 được ghi rõ ngoại lệ.

## Bằng chứng

- Claude Code 2.1.357 thật, model giả chạy tại máy, hook thật của kho này: server MCP nhận `hook-session.fa291546…`, đúng bằng `session_ref` trong hai bản ghi của hàng đợi; mã gốc không có trong hàng đợi. Không có luật cho phép thì lượt gọi vẫn bị từ chối quyền.
- `tests/integration/test_session_linking.py`, 26 ca, đi từ hook qua hàng đợi, dịch vụ nhận và kho. 16 đột biến lên từng điều kiện đều bị bắt.
- Chi phí tìm task cho một sự kiện: khoảng 1,4 ms khi kho có 20.000 lần gửi, trên luồng chủ (bảng không có chỉ mục theo phiên).
- **Chưa có:** Codex thật (F44) và Windows ngoài CI.

## Bất biến và các chỗ cùng loại

- **Bất biến:** mọi bản ghi về cùng một phiên của host mang cùng một `session_ref`, dù đến từ hook hay từ lượt gọi của agent.
- **Đã rà:** `submit_episode` là tool duy nhất nhận `session_id`; `bind_session_for_episode` là nơi duy nhất đổi mã đó thành `session_ref`, cho cả nhánh có skill, có bài học và chỉ có sổ. Phía hook chỉ có `prepare_native_hook`. Rà soát skill sau phiên lấy phiên từ `tasks.holder_session_ref`, nay bằng mã của sự kiện. Bằng chứng của bài học đọc theo checkout, không theo phiên, nên không đổi. `rehearse_m2.py` ghi thẳng vào kho và vẫn dùng dòng `continuity_refresh_state` làm đường dự phòng.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: không thêm bước ghi nào; việc nối nằm trong transaction nhận sự kiện như trước |
| 2. Restore | holds: `episodes` và sự kiện cùng nằm trong kho chính nên lùi cùng nhau; ràng buộc phiên trong policy store không đổi |
| 3. Bản cũ, dữ liệu cũ | holds: hook mới với daemon cũ thì mã được HMAC như mã thường, không nối như trước; hook cũ với daemon mới cũng vậy. Sự kiện đã lưu giữ nguyên mã. Task đang giữ bằng mã agent tự đặt thì lần ghi sổ đầu sau nâng cấp nhận `revision_conflict` và phải tiếp quản một lần |
| 4. Mọi đường | fixed here: xem phần rà. Gửi lại cùng khóa cho cùng mã nên vẫn là một yêu cầu. Nếu hook lỗi đúng một lần thì lần đó dùng mã tự đặt và bị từ chối ghi sổ; gọi lại là đủ |
| 5. Tranh chấp, hạn giờ | holds: câu trả lời được in trước khi ghi hàng đợi, vẫn trong hạn 2 giây; tìm task là truy vấn có giới hạn |
| 6. Quyền, danh tính | holds: principal, repo và checkout của mã được kiểm ở lần dùng đầu như trước. Agent có thể tự viết mã đúng mẫu, nhưng nó đã có quyền khai mã bất kỳ của chính principal đó |
| 7. Không rõ | fixed here: thiếu mã gốc, đầu vào không phải object, `_meta` sai dạng thì lượt gọi giữ nguyên |
| 8. Dữ liệu gửi đi | fixed here: mã gốc không còn tới daemon; test tìm mã gốc trong hàng đợi và câu trả lời |
| 9. Bên ngoài daemon | holds: tên server lấy theo cấu hình do bootstrap ghi; người dùng đặt tên khác thì không nối, không sai |
| 10. Bằng chứng | fixed here: có cặp ca dương và âm; giới hạn nêu ở trên |
| 11. Tài liệu | fixed here: đặc tả 7.4, danh sách việc hoãn (F33 đóng, thêm F43 và F44) |
