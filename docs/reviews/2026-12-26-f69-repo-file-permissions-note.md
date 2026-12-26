# F69: `brain apply` không khóa file cấu hình trong repo nữa

Chủ dự án yêu cầu sửa ngày 2026-12-26. Vùng: `quyền file trong repo / lens 6`, vòng 4 (tổng vùng: 4); từ đây không sửa code nữa.

## Lỗi

Trên Windows, file thay thế được chuẩn bị ở chỗ riêng của brain với quyền chỉ cho chủ và SYSTEM, rồi đổi tên thành file đích. Quyền đi theo file, và bước trả quyền chỉ trả mode của POSIX. Thư mục brain tạo trong repo (`.codex`, `.codex/rules`) cũng bị khóa. Lệnh chạy trong sandbox của Codex dùng tài khoản khác nên không đọc được `AGENTS.md`.

Đây là điều đặc tả 5.9 ghi từ 2026-11-29, nên bản sửa đổi cả đặc tả.

## Invariant

Ghi nội dung vào một file ngoài kho của brain không được đổi việc ai đọc hay sửa được file đó; thứ brain tạo mới ở đó có quyền như mọi thứ khác được tạo tại chỗ ấy.

## Đã đổi

- File có sẵn: nhận lại đúng DACL đã lưu trong journal trước khi thay.
- File mới: giữ mục quyền của chủ và SYSTEM, bỏ khóa thừa hưởng, nên có thêm quyền của thư mục chứa nó.
- Thư mục mới trong repo: không đặt ACL. Vẫn ghim danh tính thư mục cha và con, vẫn từ chối link và đổi ổ đĩa giữa chừng.
- POSIX không đổi: file cũ giữ mode, file mới 0600, thư mục mới 0700.

Không thêm trạng thái, trường journal, file đánh dấu hay lần thử lại nào.

## Sibling sweep

| Chỗ | Kết quả |
|---|---|
| `apply` lần đầu | sửa |
| Mọi lần chạy tiếp một `apply` bị ngắt | không đặt DACL, xem vòng 1 và 2 |
| Rollback của `apply` dở dang và của `apply` đã xong | trả DACL lấy từ journal, file mới thì xóa; giới hạn có từ trước: F188 |
| Rollback giữ phần người dùng sửa sau | đúng từ trước: giữ DACL lúc lập kế hoạch; DACL đó giờ là của người dùng |
| Bản sao lưu và file chuẩn bị (`bak-*`, `rep-*`, `rb-*`) | giữ owner-only, có test |
| Thư mục chuẩn bị trong kho và cạnh repo ở ổ khác | giữ owner-only, có test |
| File cấu hình trong thư mục người dùng (`~/.claude/settings.json`) | cùng đường `apply`, nhận lại quyền cũ |
| Bí mật trong các file này | file chỉ chứa đường dẫn tới credential; credential nằm trong kho owner-only |

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | giữ. Chết giữa lúc file vào đích và lúc trả quyền thì file tạm owner-only; `continue` để nguyên như vậy (xem giới hạn) |
| 2. Restore, rollback, migration | giữ. Không có trạng thái mới; rollback của lần `apply` cũ trả DACL trong journal của lần đó |
| 3. Bản cũ, dữ liệu cũ | giữ. `original_acl` có sẵn trong journal; không đổi định dạng. Journal không có trường đó (`None`) thì không đặt ACL, như trước |
| 4. Mọi đường | sửa ở đây, xem sibling sweep |
| 5. Đồng thời, dừng | không áp dụng: không thêm khóa, luồng hay chờ |
| 6. Quyền và danh tính | sửa ở đây. DACL được ghi qua handle đã ghim danh tính. Hệ quả nêu dưới |
| 7. Giá trị lạ | giữ. DACL đọc được mà không phải dạng khóa thì để nguyên |
| 8. Gì đi ra ngoài | không áp dụng: không gửi hay ghi log thêm |
| 9. Thế giới bên ngoài | giữ. File đích hoặc thư mục cha bị tráo thì không ghi ACL, `apply` báo xung đột như trước |
| 10. Bằng chứng | sửa ở đây. Test so DACL trước và sau, có cả chiều ngược lại: file chủ tự khóa vẫn khóa; bản sao lưu vẫn owner-only |
| 11. Tài liệu khớp nhau | sửa ở đây: đặc tả 5.9, F69, hướng dẫn cài |

## Hệ quả và giới hạn

- Tài khoản nào sửa được repo thì sửa được `.mcp.json` và `.codex/hooks.json`. Ở ổ khác `C:`, mặc định là mọi tài khoản đăng nhập trên máy. Khớp với quyết định "repo đặt đâu cũng được" của chủ dự án ngày 2026-12-26.
- File bản cũ đã khóa vẫn khóa: brain không phân biệt được với file người dùng tự khóa. Cách mở một lần nằm trong hướng dẫn cài.
- `apply` bị ngắt rồi chạy tiếp, hoặc Windows từ chối bước trả quyền: file ghi trong lần đó ở lại dạng chỉ chủ đọc được, như bản trước F69. Chọn chiều này vì chiều kia có thể mở lại một file người dùng vừa khóa. Cách mở như trên.
- Người dùng đổi quyền file gốc sau khi journal ghi nó: file mới ở lại dạng chỉ chủ đọc được. Brain so quyền ngay trước khi dời file; thay đổi rơi vào khoảng giữa lần so và lần dời thì không thấy được.
- Rollback bị ngắt có hai giới hạn, ghi ở F188.

## Vòng 1: Codex review 30ea9d0c

Cả bốn điểm đều tái hiện được trên Windows và không có ở bản trước.

| Điểm | Invariant | Lens | Cách sửa |
|---|---|---|---|
| Chủ khóa file sau khi lệnh bị ngắt, `continue` mở lại | Quyền chỉ được trả cho file mà từ lúc brain đặt vào chưa ai khác có thể đụng tới | 1, 9 | `continue` không đặt DACL cho file đã ở đích. Bớt hai chỗ ghi quyền |
| Chủ khóa file gốc trước khi nó được dời, `continue` trả quyền cũ rộng hơn | Quyền ghi lại phải là quyền của đúng file được dời, lúc dời | 9 | lúc dời, so DACL với journal bằng phép so sẵn có; khác thì trả file về chỗ cũ và báo xung đột |
| Rollback bị ngắt để lại `rb-hold-*` tài khoản khác đọc được | Mọi file trong kho chỉ chủ đọc được khi lệnh kết thúc | 1 | lần rollback sau khóa lại file đó. Lỗi này có sẵn trên POSIX (file 0644) |
| File chuyển từ thư mục khác vào nhận thêm quyền của thư mục mới | Trả quyền là trả đúng DACL đã lưu, không tính lại | 6 | DACL có mục thừa hưởng được ghi nguyên văn, qua cùng handle đã ghim. Rollback dùng chung nên cũng hết lỗi |

Khi chạy lại trên Windows, bản sửa vòng 1 (69c8434a) hỏng với file có mục quyền theo điều kiện, vì pywin32 không liệt kê được loại mục đó. Nay nhận ra mục thừa hưởng từ chuỗi SDDL, nên mọi loại mục đều qua cùng một đường.

Đã soát thêm: `bak-*` và `rb-bak-*` dời xong mà chưa khóa thì các lần chạy lại đã khóa từ trước; rollback của `apply` đã xong đã so DACL lúc dời từ trước; file mới không có DACL cũ nên chỉ được đặt quyền một lần, ngay sau khi vào đích. Phần sửa không thêm trạng thái, file đánh dấu hay lần thử lại.

## Vòng 2: Codex review f96de2fd

Sáu điểm, đều tái hiện được. Sửa hai, bằng cách bớt đường đi chứ không thêm chốt chặn.

| Điểm | Mới do F69? | Xử lý |
|---|---|---|
| R2-01: chủ khóa file gốc, brain dừng ngay sau khi dời nó, `continue` trả quyền cũ | có | Lần chạy tiếp không đặt DACL cho file nào. Quyền chỉ được trả trong chính lần chạy đã đọc nó, không bị ngắt. Bỏ luôn phép so DACL khi chạy tiếp |
| R2-01 với rollback; R2-03: rollback chạy lại đặt lại DACL gốc dù chủ vừa khóa file | không | F188 |
| R2-02: file có quyền riêng, không thừa hưởng, chuyển vào thư mục khác thì nhận thêm quyền | có | DACL đọc từ file luôn được ghi nguyên văn. Chỉ file mới xin thừa hưởng, bằng dấu `D:AR` mà Windows không bao giờ lưu trên file |
| R2-04: rollback dừng trước khi khóa `rb-hold-*`, rồi bị từ chối vì file khác đã đổi | có | Không sửa, F188. Bản đó là nội dung brain vừa ghi vào repo với đúng quyền ấy, và nằm trong thư mục owner-only |
| R2-05: khóa file gốc lúc `apply` chạy thì lỗi ghi `integrity_failure` | có | Không còn lỗi này, xem vòng 3 |
| R2-06: trên POSIX, thư mục chương trình khác tạo trước vài phần nghìn giây giữ 0755 | có | POSIX làm lại đúng như trước F69, xem vòng 3 |

Các test theo dõi "không ghi ACL" nay theo dõi cả hai hàm ghi qua handle của Windows.

## Vòng 3: Codex review 536c4e79

Phần lớn điểm nằm ở những thứ vòng 1 và 2 thêm vào, nên cách sửa là gỡ chúng.

| Điểm | Invariant | Lens | Xử lý |
|---|---|---|---|
| R3-01: quyền của file mới đọc theo đường dẫn đích, nơi chương trình khác có thể tráo file | Quyền riêng của file mới lấy từ file brain đã chuẩn bị | 9, 6 | Đọc từ file trong chỗ chuẩn bị owner-only, trước khi đưa vào repo |
| R3-02 (không tái hiện được), và N1 do lần thử trên Windows tìm ra: Windows tính DACL đọc được theo thư mục đang chứa file, nên so trước và sau khi dời làm `apply` từ chối vĩnh viễn một số file không ai đụng tới | Chỉ so hai lần đọc ở cùng một chỗ | 9 | Bỏ phép so sau khi dời. So tại chỗ, trước khi dời; khác thì chỉ không trả quyền, không từ chối. R2-05 hết theo |
| R3-03: khóa lại `rb-hold-*` bị từ chối một lần thì file của người dùng không về | Việc dọn chỗ riêng của brain không được chặn việc trả file cho người dùng | 1, 7 | Khóa hết sức có thể; lỗi ở bước này được bỏ qua |
| R3-04: test không theo dõi lần ghi ACL, thiếu file mới | Test nói "không ghi" thì phải thấy được lần ghi | 10 | Thêm |
| R3-05, R2-06: POSIX đổi theo | Đổi cho Windows thì POSIX giữ nguyên | 4 | Trên POSIX thư mục mới lại được khóa 0700 và kiểm như trước |
| R3-06: hướng dẫn thiếu một trường hợp | | 11 | Sửa câu |

## Vòng 4: Codex review 1d9bcd21

Một điểm chặn, hai điểm không chặn. Không đổi code: vùng này đã ở vòng 4, và điểm chặn cùng loại với giới hạn đã ghi.

| Điểm | Invariant | Lens | Xử lý |
|---|---|---|---|
| R4-01: rollback của `apply` đã xong dừng ngay trước khi khóa `rb-bak-*`, rồi lần chạy lại dừng vì một file khác đã đổi: bản đó giữ quyền của repo | Bản sao lưu còn giữ lại phải theo luật quyền của kho | 1, 4 | Ghi vào F188, đặc tả 5.9 nêu ngoại lệ. Thư mục chứa nó vẫn owner-only; nội dung là file vừa nằm trong repo với đúng quyền ấy |
| R4-02: thiếu test rollback theo phần cho file có DACL không mang dấu thừa hưởng | Test phải dùng đúng dạng quyền đã gây lỗi | 10 | Chạy tay bốn dạng trên Windows, đều đúng. Chưa có test tự động |
| R4-03: test của `continue` không thấy lần ghi quyền theo đường dẫn | Test nói "không ghi" thì phải thấy mọi cách ghi | 10 | Thêm |

## Test đã đổi

- `test_connect_harness.py` từng đòi `.codex` mới tạo là owner-only; nay chỉ chỗ chuẩn bị của brain phải vậy.
- Sáu chỗ từng đòi file đích owner-only sau `apply` nay đòi đúng DACL trước đó.
- Các test tráo thư mục giữa chừng của `ensure_parent_dirs` nay tráo ngay sau khi thư mục được tạo, vì trên Windows không còn bước đặt ACL để móc vào. Ca chỉ nói về bước kiểm tra sau khi khóa thư mục trong repo nay chỉ chạy trên POSIX.
