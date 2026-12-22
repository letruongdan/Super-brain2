# SP5 bước 1: thu lệnh thất bại và nhận cặp đỏ → xanh

Trạng thái: chờ duyệt độc lập. Phạm vi đã được chủ dự án duyệt ngày 2026-12-23 cùng bảng quyết định của bước 0.

## Thay đổi

- Bootstrap của Claude Code đăng ký thêm `PostToolUseFailure`; adapter ánh xạ nó thành `command_result`. Codex không đổi.
- Hook ghi `command_observation` vào `source_metadata` cho lệnh đơn của Bash và PowerShell (đặc tả §7.1).
- `adapters/os/source_snapshot.py` tính digest nội dung mã nguồn bằng một hoặc hai lệnh git, có hạn thời gian.
- `domain/capture/command_proof.py` tìm cặp đỏ → xanh từ các sự kiện đã lưu. Chưa có đường production nào gọi hàm này; bước 3 và 4 sẽ dùng.

## Khác với bảng đã duyệt

Bảng ghi digest gồm HEAD, phần chưa commit và file chưa theo dõi. Bản này bỏ HEAD. Nếu giữ HEAD thì chỉ một lượt `git commit` giữa lần trượt và lần đạt cũng bị coi là đổi mã nguồn, và một test chập chờn sẽ thành bằng chứng.

## Giới hạn

- **Host chưa bao giờ được xác minh trên đường thật.** Daemon chỉ gán `verified_host` khi sự kiện mang `host_version`, nhưng hook không ghi trường này. Vì vậy mọi cặp thu được có `host_verified` là false và chưa đủ để xác minh bài học. Theo dõi ở F15 trong [deferred-work](../deferred-work.md).
- Kiểm cùng task chưa có; hiện ràng theo cùng phiên. Bước 4 thêm điều kiện này.
- Mỗi hook của lệnh đủ điều kiện chậm thêm khoảng 80 ms trên Linux (trung vị 221 ms lên 302 ms, 15 lượt). Chưa đo trên Windows.
- Repo có repo lồng nhau chưa bị ignore, hoặc đang merge, thì không có digest nên không có cặp.
- Trọng số của hai file test mới trong `scripts/gate.py` là ước lượng, cần đo lại trên Windows.

## Kiểm tra theo 11 lens

| Lens | Kết quả |
|---|---|
| 1. Sập giữa hai bước | holds: chỉ một bản ghi outbox cho mỗi sự kiện; có `PreToolUse` mà không có sự kiện sau thì không thành cặp |
| 2. Restore | not applicable: không thêm trạng thái bền; quan sát nằm trong sự kiện đã có |
| 3. Bản cũ | holds: `source_metadata` vốn nhận khóa mới nên không đổi schema; quan sát có `version`; checkout cũ được nâng qua bootstrap, giữ hook của người dùng (có test) |
| 4. Mọi đường tới cùng quy tắc | holds: gửi lại giữ quan sát đầu tiên; gap và lượt ghi muộn không ghép cặp. Transcript không tạo quan sát |
| 5. Đồng thời, hạn chót | holds: digest tính trước khi giữ khóa spool, tối đa 800 ms, luôn chừa 400 ms; hết giờ thì sự kiện vẫn được ghi |
| 6. Danh tính | holds với giới hạn F15: quan sát do hook lập, trường cùng tên trong payload của host bị bỏ qua |
| 7. Không rõ thì từ chối | holds: trường lạ trong kết quả, mã khác 1, không có digest, thiếu sequence đều không thành cặp |
| 8. Dữ liệu rời máy | holds: chỉ thêm digest và lý do tĩnh; `error` đi qua bộ lọc riêng tư như mọi payload |
| 9. Thế giới bên ngoài | holds: không chạy `git` nằm trong checkout, bỏ biến `GIT_*`, không theo symlink. Git vẫn chạy clean filter của chính repo như `git add`; người có quyền ghi cấu hình đó đã có quyền của người dùng |
| 10. Bằng chứng | holds: mỗi ca bị loại có ca đối chứng đạt; 20 đột biến, 19 bị phát hiện (một ca thêm test sau khi sống sót), ca còn lại là lớp chặn PATH tương đối trùng với lớp chặn checkout |
| 11. Tài liệu khớp nhau | fixed here: đặc tả §7.1 và sổ việc hoãn |

`capture / command proof`: round 0 (area total: 0).
