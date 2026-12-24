# F33: nối phiên thật với task

Chủ dự án chọn ngày 2026-12-24: hook tự điền đúng mã phiên. Khu vực `session to task link`, sau vòng 3 (area total: 3); phần sửa từng vòng ở cuối.

## Nguyên nhân

Hook ghi `session_ref` là digest của mã phiên host. `submit_episode` lấy HMAC của mã do agent khai. Hai giá trị không bao giờ bằng nhau, và agent không được host cho biết mã phiên của mình nên cũng không khai đúng được. Trong `src` cũng không có đường nào gắn phiên với task.

## Cách làm

1. Một chỗ duy nhất tính mã phiên cho cả hai phía: `core/hook_session.py`.
2. Claude Code: hook `PreToolUse` trả `updatedInput` cho `mcp__super-brain__submit_episode`, chỉ thay `session_id` bằng `hook-session.<digest>`. Không trả `permissionDecision`, nên người dùng vẫn được hỏi quyền như cũ.
3. Codex: `updatedInput` của host này đòi kèm việc tự chấp thuận lượt gọi, nên không dùng. Shim đọc mã phiên trong `_meta` và điền vào.
4. Daemon nhận dạng mã theo mẫu cố định và dùng thẳng digest; mã khác vẫn qua HMAC.
5. Sự kiện được nối với task mà phiên đã gửi gần nhất **tính tới lúc sự kiện xảy ra**, và không được nối khi chưa rõ thuộc task nào (bảng có sẵn). Không thêm bảng, cờ hay migration.

**Khác với bản thiết kế nháp:** bản nháp định cho daemon HMAC thêm một lần lên digest của hook. Làm vậy thì sự kiện đã lưu trước nâng cấp mà được gửi lại sẽ mang mã khác, bị báo `idempotency_conflict` và chặn cả hàng đợi. Bản này giữ nguyên mã đã lưu nên không có vấn đề đó. Đặc tả 7.4 được ghi rõ ngoại lệ.

## Bằng chứng

- Claude Code 2.1.357 thật, model giả chạy tại máy, hook thật của kho này: server MCP nhận `hook-session.fa291546…`, đúng bằng `session_ref` trong hai bản ghi của hàng đợi; mã gốc không có trong hàng đợi. Không có luật cho phép thì lượt gọi vẫn bị từ chối quyền.
- `tests/integration/test_session_linking.py`, 37 ca, đi từ hook qua hàng đợi, dịch vụ nhận và kho. 26 đột biến đã chạy đều bị bắt.
- Chi phí tìm task cho một sự kiện: khoảng 1 đến 1,6 ms khi kho có 20.000 lần gửi, trên luồng chủ (bảng không có chỉ mục theo phiên).
- **Chưa có:** Codex thật (F44) và Windows ngoài CI.

## Bất biến và các chỗ cùng loại

- **Bất biến:** mọi bản ghi về cùng một phiên của host mang cùng một `session_ref`, dù đến từ hook hay từ lượt gọi của agent.
- **Đã rà:** `submit_episode` là tool duy nhất nhận `session_id`; `bind_session_for_episode` là nơi duy nhất đổi mã đó thành `session_ref`, cho cả nhánh có skill, có bài học và chỉ có sổ. Phía hook chỉ có `prepare_native_hook`. Rà soát skill sau phiên lấy phiên từ `tasks.holder_session_ref`, nay bằng mã của sự kiện. Bằng chứng của bài học đọc theo checkout, không theo phiên, nên không đổi. `rehearse_m2.py` ghi thẳng vào kho và vẫn dùng dòng `continuity_refresh_state` làm đường dự phòng.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: không thêm bước ghi nào; việc nối nằm trong transaction nhận sự kiện như trước |
| 2. Restore | holds: `episodes` và sự kiện cùng nằm trong kho chính nên lùi cùng nhau, trừ hàng đợi chưa gửi (F46); ràng buộc phiên trong policy store không đổi |
| 3. Bản cũ, dữ liệu cũ | holds: hook mới với daemon cũ thì mã được HMAC như mã thường, không nối như trước; hook cũ với daemon mới cũng vậy. Sự kiện đã lưu giữ nguyên mã. Task đang giữ bằng mã agent tự đặt thì lần ghi sổ đầu sau nâng cấp nhận `revision_conflict` và phải tiếp quản một lần |
| 4. Mọi đường | fixed here: xem phần rà. Gửi lại cùng khóa khi hook chạy đủ cả hai lần thì vẫn là một yêu cầu. Hook lỡ một lần thì xem F45 |
| 5. Tranh chấp, hạn giờ | holds: câu trả lời được in trước khi ghi hàng đợi, vẫn trong hạn 2 giây; tìm task là truy vấn có giới hạn |
| 6. Quyền, danh tính | holds: principal, repo và checkout của mã được kiểm ở lần dùng đầu như trước. Agent có thể tự viết mã đúng mẫu, nhưng nó đã có quyền khai mã bất kỳ của chính principal đó |
| 7. Không rõ | fixed here: thiếu mã gốc, đầu vào không phải object, `_meta` sai dạng thì lượt gọi giữ nguyên |
| 8. Dữ liệu gửi đi | fixed here: mã gốc không còn tới daemon; test tìm mã gốc trong hàng đợi và câu trả lời |
| 9. Bên ngoài daemon | holds: tên server lấy theo cấu hình do bootstrap ghi; người dùng đặt tên khác thì không nối, không sai |
| 10. Bằng chứng | fixed here: có cặp ca dương và âm; giới hạn nêu ở trên |
| 11. Tài liệu | fixed here: đặc tả 7.4, danh sách việc hoãn (F33 đóng, thêm F43 đến F51) |

## Sửa sau lượt duyệt 1

Một Claude mới duyệt commit `74468bc1` và từ chối với 3 lỗi vừa, 3 lỗi thấp. `session to task link / lens 4`: round 1 (area total: 1). Cả sáu đều tái hiện được.

| Phát hiện | Xử lý |
|---|---|
| 1. Bản ghi của lượt rà soát skill được tính là lần gửi của phiên | Sửa |
| 2. Việc của task sau vào task trước | Sửa cho task mới mở; phần còn lại ghi đúng ở F43 |
| 3. Hook lỡ một lần: giữ sổ bằng mã tự đặt, gửi lại cùng khóa bị từ chối | Ghi chú cũ nói sai, đã sửa; hành vi ghi ở F45 |
| 4. Kết quả phụ thuộc lúc sự kiện đến | Sửa |
| 5. Hook thoát mã 120 khi host không đọc câu trả lời | Sửa: ghi thẳng, không qua bộ đệm |
| 6. Ba điều kiện không có test bắt | Thêm test |

- **Bất biến (1, 2, 4):** task của một sự kiện chỉ phụ thuộc vào những gì chính phiên đó đã nói tính tới mốc giờ của sự kiện; chưa rõ thì để trống.
- **Cách sửa:** bỏ quy tắc cũ, viết lại `task_of_event` thành một quy tắc duy nhất chỉ so mốc giờ. Trạng thái của task lấy từ lịch sử `handoff_revision_headers` tại lúc đó, thay cho trạng thái hiện tại. Không thêm trạng thái lưu nào.
- **Đã rà:** bốn chỗ ghi `episodes`: ba chỗ dùng principal của người gọi, một chỗ của lượt rà soát skill. Câu hỏi "phiên đã từng gửi chưa" cũng lọc theo principal. Hai chỗ ghi `tasks` đều có `created_at`. Mở task mới ở một phiên khác trong cùng checkout cũng làm phiên này ngừng được nối cho tới lần gửi kế tiếp: chấp nhận, vì thiếu thì tốt hơn sai.
- **Bất biến (3):** một yêu cầu gửi lại giữ nguyên danh tính. Chưa giữ được khi hook lỡ lần đầu. Muốn sửa phải đổi cách tính dấu vân tay của yêu cầu, rủi ro lớn hơn lợi ích khi chưa gặp thật.
- **Bất biến (5):** hook luôn thoát 0 và im lặng, dù host làm gì với đầu ra. Đã rà: log tĩnh và bộ canh giờ không ghi ra stdout.
- **Thêm theo ghi nhận của người duyệt:** shim không ghi đè mã mà hook đã điền.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1, 2 | holds: chỉ đọc; các bảng được đọc cùng nằm trong kho chính |
| 3 | holds: kho v8 trở lên đều có `handoff_revision_headers`; thiếu dòng lịch sử thì coi task còn mở, như lúc chưa ghi sổ |
| 4, 5 | fixed here: một quy tắc cho mọi thứ tự đến |
| 6 | fixed here: lọc theo principal đã gắn với phiên |
| 7 | fixed here: chưa rõ thì không nối |
| 8 | not applicable: không đổi dữ liệu gửi đi |
| 9 | fixed here: đầu ra bị đóng |
| 10 | fixed here: 23 đột biến đều bị bắt |
| 11 | fixed here: đặc tả 7.4, F43, F45 và bảng lens ở trên |

## Sửa sau lượt duyệt 2

Một Claude mới khác duyệt `35d828dc` và **chấp nhận**, kèm 4 lỗi thấp. `session to task link / lens 11, 10`: round 2 (area total: 2). Lượt sau còn lỗi trong khu vực này thì dừng và hỏi chủ dự án.

| Phát hiện | Xử lý |
|---|---|
| 1. Lần gửi bị hook lỡ có thể làm việc vào task trước, đặc tả lại nói không nối | Sửa đặc tả và F45 |
| 2. Hai điều kiện chưa có test bắt (repo và checkout của task mới hơn; principal ở câu hỏi "đã từng gửi") | Thêm test |
| 3. Hàng đợi còn sót sau khi khôi phục kho | Ghi F46 |
| 4. Task `in_progress` không được nối; đường dự phòng không có trong đặc tả | Sửa điều kiện, thêm test và một câu trong đặc tả. Chỉ kịch bản diễn tập M2 gặp |

- **Bất biến:** chỉ task đã xong hẳn mới ngừng nhận việc, và tài liệu nêu đủ các trường hợp nối sai còn lại.
- **Đã rà:** `_handoff_reads.py` và `_handoff_rows.py` cũng coi `open` và `in_progress` là còn sống. Hai điều kiện nêu ở trên nay có ca âm và ca dương; các điều kiện còn thiếu test ghi ở F51.
- **Lens:** 2 (F46), 4, 10, 11 fixed here; 1, 3, 5, 6, 7, 8, 9 holds, không đổi so với bảng vòng 1 vì chỉ nới một phép so trạng thái, thêm test và sửa câu chữ.

## Sửa sau lượt duyệt 3

`agy` duyệt `35d828dc` và từ chối với 1 lỗi vừa, 6 lỗi thấp. `session to task link / lens 4, 6`: round 3 (area total: 3). Đã dừng và hỏi; chủ dự án chọn ngày 2026-12-24: **chỉ nối cho phiên đang giữ task**, các lỗi thấp ghi vào danh sách.

| Phát hiện | Xử lý |
|---|---|
| 1. Phiên khác tiếp quản task thì việc của phiên cũ vẫn vào task đó | Sửa. Tái hiện được cả khi task đang mở lẫn khi đã xong rồi mở lại |
| 2. Task `in_progress` không được nối | Đã sửa ở `58453a18` |
| 3 đến 7 | Ghi F47 đến F51 |

- **Bất biến:** một phiên chỉ góp việc vào một task khi, vào lúc việc xảy ra, không có phiên khác đang giữ sổ của task đó.
- **Cách sửa:** câu truy vấn lịch sử `handoff_revision_headers` có sẵn đọc thêm `holder_session_ref`. Không thêm truy vấn, trạng thái hay cờ. Sổ chưa ai giữ thì nối như trước.
- **Đã rà:** gửi không kèm sổ không đổi người giữ nên không lấy lại được task; tiếp quản lại thì được nối lại; sự kiện xảy ra trước lần tiếp quản nhưng đến muộn vẫn vào task. Phần quan sát do worker ghi giữ nguyên người giữ. Đường dự phòng không kiểm người giữ (F47). Phiên giữ sổ bằng mã tự đặt do hook lỡ (F45) hoặc từ trước nâng cấp thì không được nối cho tới khi tiếp quản: thiếu thì tốt hơn sai.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1, 5, 8, 9 | holds: chỉ đọc thêm một cột trong truy vấn đã có |
| 2 | holds: người giữ và sự kiện đã lưu lùi cùng nhau, trừ hàng đợi chưa gửi (F46); người giữ từ trước restore vẫn được tính cho tới lần tiếp quản kế tiếp, nêu ở đặc tả 7.4 |
| 3 | holds: cột có từ kho v8; giá trị trống được coi là chưa ai giữ |
| 4, 6 | fixed here: tiếp quản khi mở, khi đã xong, gửi không kèm sổ, tiếp quản lại |
| 7 | holds: không có lịch sử thì nối theo lần gửi như trước |
| 10 | fixed here: hai ca mới trượt trước khi sửa; bỏ từng nửa điều kiện đều bị bắt. Các điều kiện cũ còn thiếu test ở F51 |
| 11 | fixed here: đặc tả 7.4 và danh sách việc hoãn |

Một Claude mới duyệt `476cfaa9` và **chấp nhận**, kèm 3 lỗi thấp về câu chữ: người giữ sau restore (đặc tả 7.4), lần tiếp quản bị mất theo bản khôi phục (F46), và một câu ở phần vòng 2 nói quá về test. Cả ba đã sửa, chỉ đổi tài liệu.
