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
| 11. Tài liệu | fixed here: đặc tả 5.9, runbook cài đặt mục 1 và 5, F60, F63, F179 đến F185 |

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

## Sửa sau lượt 2: chạy thật trên Windows và Codex duyệt `f2247aa8`

Test trên Windows 543 đạt, 0 lỗi. Chạy thật với quyền mặc định của `D:` đạt: `apply`, hook, MCP, `rollback`, nội dung có sẵn của người dùng còn nguyên. Codex nêu 7 điểm; 5 điểm dựng lại được đủ, D5 một phần, D4 chưa thử được trên Windows. `chỗ đặt thư mục / lens 9`: round 2 (area total: 2).

| Phát hiện | Bất biến bị vi phạm | Cách xử lý |
|---|---|---|
| D2, D3. Tiếp tục một lần ghi bị ngắt không kiểm quyền; thư mục chỉ đọc thì file gốc đi mà file mới không vào được | File của người dùng chỉ rời chỗ khi brain giữ kín được nó và đặt được file khác vào chỗ đó | Đưa phép kiểm vào `verified_move_to_backup`, nơi duy nhất chuyển file đi, nên không đường nào bỏ qua được. Kiểm thêm quyền tạo file ở thư mục đích, cả cho file chưa có |
| D1. File khóa đăng nhập được ghi nội dung trước khi khóa | Bí mật phải kín từ byte đầu tiên | Tạo file trống, khóa, rồi mới ghi. Khoảnh khắc file trống: F184 |
| D4. Chạy bằng root, file của tài khoản khác được coi là siết được | Bản lưu phải thuộc hẳn tài khoản của brain | Root cũng phải là chủ file |
| D5. Không tạo được thư mục nháp ở ổ khác thì chữ ký đã dùng | Tài liệu nói đủ hậu quả | Không thêm phép kiểm: repo không đổi, chỉ phải ký lại. Ghi ở F179 |
| D6. Lời khuyên thay file làm proposal cũ hết dùng được | Cách khôi phục phải nói khi nào cần làm lại từ đầu | Sửa runbook, thêm cách lấy lại file khi bị ngắt |
| D7. Nói sai chỗ giữ bản gốc | Tài liệu nêu đúng chỗ giữ file của người dùng | Sửa F183 và runbook |

- **Đã rà cho D2, D3:** ba nơi gọi hàm chuyển file (`apply` mới hay tiếp tục; `rollback`; hoàn tác một lần ghi bị ngắt, kể cả bước giữ tạm). Chỉ còn một lệnh khác lấy file ra khỏi repo: `rollback` rút lại bản lưu nó vừa trả về, trong cùng lệnh, khi phép kiểm ngay sau đó không khớp; bản đó đã được siết quyền từ trước.
- **Đã rà cho D1:** mọi file khóa, chứng chỉ, hồ sơ, `daemon.json` và dấu khởi tạo đi qua `publish_new_owner_file`. File nháp của `apply` và `rollback` được tạo trong thư mục đã khóa.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1. Crash | fixed here: từ chối khi file còn ở chỗ cũ. Ngắt giữa lúc tạo và ghi file khóa chỉ để lại file nháp, như trước |
| 2, 3 | not applicable: không đổi dữ liệu lưu |
| 4. Mọi đường | fixed here: một chỗ kiểm cho mọi lần chuyển |
| 5. Tranh chấp | holds: quyền đổi đúng giữa lúc kiểm và lúc chuyển thì như F183 |
| 6. Quyền, danh tính | fixed here: D1, D4 |
| 7. Không rõ | holds: không mở được thì coi là không có quyền |
| 8. Dữ liệu gửi đi | holds |
| 9. Bên ngoài daemon | fixed here: quyền trên thư mục đích |
| 10. Bằng chứng | fixed here: ca mới cho D1 đến D4; bỏ phép kiểm trong hàm chuyển file thì ca mới báo lỗi |
| 11. Tài liệu | fixed here: D5, D6, D7, đặc tả 5.9 |

## Sửa sau lượt 3: Codex duyệt `a005640d`

Dựng lại D1, D2, D3 trên Windows: không còn file nào mất khỏi repo. Codex nêu 4 điểm, đều đúng. `chỗ đặt thư mục / lens 9`: round 3 (area total: 3).

| Phát hiện | Bất biến bị vi phạm | Cách xử lý |
|---|---|---|
| R1. F182 nói không ghi đè, nhưng bản lưu cùng tên có thể bị đè khi thư mục nháp bị tráo | Rủi ro đã chấp nhận phải được mô tả đủ hậu quả | Sửa F182 |
| R2. F179 nói chỉ cần ký lại | Hướng dẫn phải tính tới chữ ký đã được ghi nhận | Sửa F179 theo ba kết quả đã thử |
| R3. Runbook dùng một lệnh cho cả `apply` và `rollback` | Lệnh nêu trong tài liệu phải chạy được đúng như viết | Mở lại `serve` cho cả hai; `review continue` kèm `--profile` chỉ cho `apply` |
| R4. Đòi quyền tạo thư mục khi chỉ cần tạo file | Phép kiểm trước chỉ đòi quyền mà bước sau dùng | Thư mục đích đã có thì hỏi quyền tạo file, chưa có thì hỏi quyền tạo thư mục |

**Đã rà cho R4:** `can_secure` chỉ xin `WRITE_OWNER` khi phải đổi chủ (R1 của lượt 1). Trên POSIX hai quyền là một. **Lens:** 9 và 11 fixed here, 10 fixed here (ca mới tách hai quyền); 1 đến 8 holds như lượt 2, vì không đổi thứ tự, dữ liệu hay nơi kiểm.

Khi máy bận, hook lại mất sự kiện (F185); phần đó không đổi trong nhánh này.

## Sửa sau lượt 4: Codex duyệt riêng phần sửa `a005640d..2a0072e0`

Test trên Windows 510 đạt, 0 lỗi; R4 chạy thật đạt. Codex không thấy lỗi trong code, còn 2 câu hướng dẫn sai, cả hai dựng lại được. `chỗ đặt thư mục / lens 11`: round 4 (area total: 4). Từ đây chỉ sửa chữ, không sửa code.

| Phát hiện | Bất biến bị vi phạm | Cách xử lý |
|---|---|---|
| N1. F179 khuyên ký lại, làm theo thì proposal kẹt ở `recovery_required` | Hướng dẫn khôi phục phải tính tới mọi việc đã ghi nhận mà chưa xong | Sửa F179: sửa quyền rồi mở lại `serve`, đừng ký lại |
| N2. Runbook hứa `serve` luôn tự làm nốt | Hướng dẫn phải tách việc tiếp tục được với việc cần sửa tay | Runbook thêm cách làm khi `recovery_required`; F186 |

**Đã rà:** mọi chỗ tài liệu của đợt này nói tới ký lại, `continue` và mở lại `serve`: F179, F183, dòng `insecure_permissions` và dòng "repo thiếu một file" trong runbook. **Lens:** 1 và 11 fixed here; các lens khác not applicable vì không đổi code hay dữ liệu.

## Sửa một test sau CI của `de2974ae`

Chỉ đổi test, không đổi `src`. Test tách quyền tạo file và tạo thư mục báo lỗi trên máy CI Windows, vì tài khoản ở đó có quyền quản trị và vượt được danh sách quyền của thư mục.

- **Bất biến:** test của một phép kiểm quyền phải so với việc Windows thật sự cho làm, không so với danh sách quyền vừa đặt.
- **Đã rà:** trong `test_permissions.py` chỉ test này so thẳng với danh sách quyền và báo lỗi trên CI. Các ca khác dùng `winacl.set_only` ở `tests/` đều đạt trong cùng lượt CI.
- **Lens:** 10 fixed here; các lens khác not applicable vì không đổi code, dữ liệu hay hướng dẫn.

Cùng lượt CI, `test_cli_review_continue_and_operator_proposal_continue` lỗi một lần trên Windows 3.11: đầu ra có byte NUL ở trước `not_found`. Chưa dựng lại được. Nhiều khả năng test xóa bộ đệm đầu ra đúng lúc luồng daemon đang ghi; nhánh này không đổi phần đó.
