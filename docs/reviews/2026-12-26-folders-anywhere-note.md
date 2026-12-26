# Người dùng quyết định chỗ đặt brain và repo (F60, F63)

Chủ dự án, ngày 2026-12-26: "thư mục của mcp phải do người dùng quyết định, đặt ở đâu là do người dùng", và chọn "Repo đặt đâu cũng được" sau khi được nêu đánh đổi: tài khoản khác trên máy có thể tráo thư mục repo; kho dữ liệu vẫn phải là thư mục riêng. Người dùng hiện nay: máy cá nhân, một người, nhiều hệ điều hành. Kho chung trên cloud cho nhóm có thành viên xác định là việc sau này.

## Nguyên nhân

`check_ancestors` được dùng cho hai thứ khác nhau: thư mục của brain (giữ bí mật) và checkout (nơi agent và nhiều tài khoản vốn đã sửa được).

Đo trên máy Windows của chủ, chỉ đọc:

| Thư mục | Quyền của tài khoản khác | Kết quả ở bản cũ |
|---|---|---|
| `D:\` | Authenticated Users: `0x1301bf` (Modify, không có `FILE_DELETE_CHILD`) | từ chối, báo nhầm |
| `D:\ensemble-agents` | thừa hưởng `0x1301bf` | từ chối |
| repo bên trong | thêm nhóm sandbox của Codex | dùng được, ghi cấu hình thì từ chối |

Trên Linux, thư mục cha `0775` cũng làm repo bị từ chối (đã thử).

## Cách sửa

- **Bỏ lớp chặn ở checkout**, không thêm cờ hay ngoại lệ. `verify_launch_checkout`, `verify_target`, `ensure_parent_dirs` và thư mục nháp cạnh repo thôi hỏi ai khác sửa được các thư mục đó.
- **Gốc ổ đĩa thật:** `DELETE` trên gốc ổ không cho ai chiếm gì, nên không tính. Nhờ vậy kho đặt được ở `D:\super-brain2`.
- **Chủ sở hữu checkout trên Windows:** nhận thêm nhóm Administrators, vì cửa sổ quản trị tạo thư mục thuộc nhóm này.
- **Thông báo:** `init`, lệnh nối, `serve`, `migrate`, `restore` nêu tên thư mục của brain chưa an toàn. Chỉ in ở cửa sổ dòng lệnh; stderr bị chuyển hướng vẫn chỉ có một mã lỗi.

## Đối thủ và phần yếu đi

Tài khoản OS khác trên cùng máy, có quyền sửa thư mục chứa repo. Người đó vốn sửa được file trong repo, gồm `.mcp.json` và hook mà công cụ sẽ chạy. Phần yếu đi: người đó có thể tráo thư mục giữa lúc brain ghi cấu hình. Còn giữ, và có test riêng:

- không đi qua link hay junction;
- định danh vật lý của thư mục cha và của đích phải đúng như lúc ký;
- nội dung ghi ra đúng như đã ký;
- thư mục brain tạo ra trong repo và cạnh repo chỉ chủ truy cập được;
- mọi thư mục của brain (kho, cấu hình, khóa, chứng chỉ) giữ nguyên luật cũ.

## Bất biến và các chỗ cùng loại

**Bất biến.** Chỉ dữ liệu của brain đòi thư mục riêng; chỗ đặt repo là việc của người dùng.

**Đã rà.** Shim MCP, hook (không kiểm quyền từ trước), `bootstrap`, lệnh nối, `doctor --checkout`; `apply`, tiếp tục, phục hồi journal, hai kiểu `rollback`; thư mục nháp khi repo và kho khác ổ. Kho: `init`, `serve`, `migrate`, `restore`, sao lưu, CAS, file cấu hình, khóa, TLS, thư mục nháp ký SSH: vẫn gọi `check_ancestors`. Hai hàm chỉ test dùng: F181.

`owner setup commands / lens 6`: khu vực này đã quá mốc dừng từ PR nối công cụ. Lần này không vá thêm mà bỏ một lớp chặn, do chủ dự án chọn.

| Lens | Kết quả |
|---|---|
| 1. Crash | holds: không thêm bước ghi hay trạng thái |
| 2. Restore | holds: không đổi dữ liệu lưu |
| 3. Bản cũ | holds: proposal và journal cũ đọc như trước; bản cũ chỉ chặt hơn |
| 4. Mọi đường | fixed here: dùng, đề nghị, ghi, phục hồi, hoàn tác cùng một luật |
| 5. Tranh chấp | holds: vẫn so định danh trước và sau; các ca tráo thư mục nay tráo ở bước kiểm link hoặc kiểm quyền thư mục vừa tạo |
| 6. Quyền, danh tính | fixed here: tách checkout khỏi thư mục của brain |
| 7. Không rõ | holds: không đọc được quyền của thư mục brain thì vẫn từ chối; `subst` coi như thư mục thường |
| 8. Dữ liệu gửi đi | holds: đường dẫn chỉ in ra cửa sổ của chủ, không vào log |
| 9. Bên ngoài daemon | fixed here: quyền do Windows, Linux và sandbox của Codex đặt sẵn |
| 10. Bằng chứng | fixed here: ca đi hết đường nay chạy trong thư mục mở cho tài khoản khác, gồm `bootstrap`, `apply` và `rollback` |
| 11. Tài liệu | fixed here: đặc tả 5.9, runbook cài đặt mục 1 và 5, F60, F63, F179 đến F183 |

## Test đã đổi

Ba ca dựa vào thứ tự gọi `check_ancestors` trên checkout được chuyển sang điểm kiểm còn lại; hai ca chỉ kiểm lớp chặn đã bỏ thì xóa (`cross_vol_aba_insecure_parent_app`, `ensure_parent_dirs_aba_insecure_ancestor`). Bản song song ở adapter còn giữ.

## Giới hạn

F179 (thư mục cha chỉ đọc ở ổ khác), F180 (FAT, exFAT, ổ mạng, điểm gắn), F182 (tráo thư mục lúc ghi), F183 (cách khôi phục khi `apply` lỗi giữa chừng). macOS chưa thử trên máy thật.

## Sửa sau lượt 1: chạy thật trên Windows và Codex duyệt `4044cbcb`

Test trên Windows đạt hết (540), nhưng chạy thật với repo ở `D:` thì `apply` báo `insecure_permissions` và để repo tạm thiếu `CLAUDE.md`. Codex: 4 lỗi cao, 2 lỗi vừa. `chỗ đặt thư mục / lens 9`: round 1 (area total: 1).

| Phát hiện | Bất biến bị vi phạm | Cách xử lý |
|---|---|---|
| R1. Chặn: `secure_file` luôn đặt lại chủ sở hữu, việc này cần `WRITE_OWNER`, mà ở `D:` chủ chỉ có Modify | Siết quyền chỉ đòi đúng quyền cần cho thay đổi thật | Đã là chủ thì chỉ đặt DACL. Cả đường theo tên và theo handle |
| R2. Cao: `apply` phát hiện không siết được quyền sau khi đã chuyển file gốc đi | Mọi điều kiện đã biết phải được kiểm trước bước đổi đầu tiên | Kiểm mọi file có sẵn lúc đề nghị, lúc `apply` trước khi dùng chữ ký, và lúc lập kế hoạch hoàn tác. Gồm cả POSIX: file của root hay tài khoản khác |
| C1, C2, C3 (Codex). Tài khoản khác tráo thư mục trong lúc ghi | Ghi vào đúng thư mục vật lý đã duyệt | Không sửa: nằm trong đánh đổi chủ dự án chọn; đối thủ vốn sửa được repo. F182 |
| C4 (Codex). Gốc ổ đĩa không xác định được vẫn có thể được coi là ổ thật | Không rõ thì từ chối | `realpath` ở chế độ nghiêm ngặt, lỗi thì không miễn |
| C5 (Codex). Thông báo không nêu tên file khóa hay chứng chỉ | Tài liệu nói đúng thứ thông báo nêu | Sửa đặc tả |
| C6 (Codex). Tài liệu nói ổ nào cũng được | Tài liệu nêu đủ chỗ bị từ chối | Sửa runbook, F179, F180 |

- **Đã rà cho R1:** `secure_directory`, `secure_file`, khóa thư mục qua handle; trả lại ACL và mode chỉ đặt DACL từ trước. Chủ là tài khoản khác hoặc nhóm Administrators thì vẫn đổi chủ như cũ.
- **Đã rà cho R2:** `create_proposal`, `apply_proposal`, `plan_rollback_targets` (dùng cả lúc đề nghị và lúc chạy). Tiếp tục và phục hồi journal làm việc với file đã được kiểm lúc bắt đầu.
- **Vì sao test không thấy:** test thêm quyền cho tài khoản khác nhưng để chủ giữ toàn quyền. Ca đi hết đường nay dựng đúng quyền mặc định của `D:` và có sẵn `CLAUDE.md`, `AGENTS.md`.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1. Crash | fixed here: R2, từ chối trước khi ghi journal |
| 2, 3 | not applicable: không đổi dữ liệu lưu |
| 4. Mọi đường | fixed here: đề nghị, `apply`, hoàn tác |
| 5. Tranh chấp | holds: theo handle vẫn so định danh trên chính handle sẽ sửa |
| 6. Quyền, danh tính | holds: kết quả sau khi siết giống trước, chỉ chủ và SYSTEM |
| 7. Không rõ | fixed here: C4; bộ kiểm quyền không trả lời được thì từ chối |
| 8. Dữ liệu gửi đi | holds |
| 9. Bên ngoài daemon | fixed here: R1 |
| 10. Bằng chứng | fixed here: ca mới cho R1, R2, C4; chạy thật lại trên Windows |
| 11. Tài liệu | fixed here: C5, C6, khóa riêng `init.json` |

Thấy thêm khi chạy thật, không do bản sửa này: Codex cấp quyền đọc cho tài khoản sandbox trên các thư mục trong `C:\Users\<tên>`, nên `init.json` không khóa riêng thì lệnh nối bị từ chối. Runbook có thêm bước khóa file.
