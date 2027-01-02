# Runbook · Cài brain và nối Claude Code, Codex, OpenCode, Antigravity

Đặc tả §11.2, §11.3. Làm theo thứ tự từ trên xuống. Mọi đường dẫn trong lệnh `brain` phải là đường dẫn tuyệt đối. Ví dụ dùng PowerShell trên Windows; thay `<tên>` bằng tên thư mục của tài khoản trong `C:\Users` (có thể khác tên đăng nhập).

## 1. Chọn chỗ đặt

| Thứ | Đặt ở đâu | Không đặt ở đâu |
|---|---|---|
| Mã nguồn và phần mềm | Tùy bạn | |
| Repo muốn nối | Tùy bạn, ổ đĩa nào của máy cũng được | Ổ FAT hoặc exFAT, ổ mạng, thư mục dùng làm điểm gắn của một ổ khác |
| Thư mục của brain | Thư mục riêng của bạn: `C:\Users\<tên>\super-brain2`, hoặc ngay dưới gốc ổ khác như `D:\super-brain2` | `%LOCALAPPDATA%`, hoặc trong một thư mục mà tài khoản khác sửa được |

Thư mục của brain giữ khóa đăng nhập và toàn bộ trí nhớ, nên brain từ chối (`insecure_permissions`) khi tài khoản khác sửa được nó hoặc thư mục chứa nó, và nêu tên thư mục đó. Trên Windows, thư mục tạo ở ổ khác `C:` mặc định cho mọi tài khoản sửa: đặt brain ngay dưới gốc ổ rồi khóa như mục 3, hoặc khóa cả thư mục chứa nó bằng cùng lệnh `icacls`. Trên Linux và macOS: `chmod 700 <thư mục của brain>` và `chmod go-w <thư mục chứa nó>`. Các ví dụ bên dưới dùng `C:\Users\<tên>\super-brain2`; thay bằng chỗ bạn chọn.

## 2. Tạo khóa để ký

Mọi thay đổi cấu hình đều cần chủ ký. Bài học thì không cần: agent viết xong là dùng được trong đúng repo đó. Chỉ ký bài học khi muốn dùng nó ở mọi repo, hoặc muốn tạm dừng hay thu hồi nó. Tạo một khóa riêng cho việc này và **đặt passphrase**: lệnh ký in đề nghị và toàn bộ nội dung sẽ ký (thư mục, file, digest) rồi ký luôn, passphrase là lúc duy nhất để dừng lại đọc. Lệnh ký phải chạy trong một cửa sổ dòng lệnh thật.

```powershell
ssh-keygen -t ed25519 -f C:\Users\<tên>\.ssh\super-brain2
```

Giữ file khóa riêng cho mình. Agent không cần khóa này và không nên biết passphrase.

## 3. Cài và tạo kho

```powershell
cd <thư mục mã nguồn Super-brain2>
uv sync --locked --no-dev --no-editable --python 3.14

mkdir C:\Users\<tên>\super-brain2
icacls C:\Users\<tên>\super-brain2 /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F"
```

Lệnh `brain` không nằm trên PATH. Trong **mỗi** cửa sổ PowerShell mới, chạy dòng này trước, để không gọi nhầm bản khác:

```powershell
Set-Alias brain "<thư mục mã nguồn Super-brain2>\.venv\Scripts\brain.exe"
```

Khóa quyền thư mục **trước** khi tạo file trong đó. File cấu hình của Claude Code và Codex sẽ trỏ tới bản cài này, nên đừng chuyển hay xóa nó.

Tạo `C:\Users\<tên>\super-brain2\init.json` với đúng sáu trường. `owner_id` và `machine_id` là hai tên ngắn không dấu, không khoảng trắng do chủ tự đặt, và không đổi về sau. `public_key` là nguyên dòng trong file `.pub`.

```json
{
  "version": 1,
  "data_root": "C:\\Users\\<tên>\\super-brain2\\data",
  "config_dir": "C:\\Users\\<tên>\\super-brain2",
  "owner_id": "chu-kho",
  "machine_id": "may-nha",
  "signer": {"channel": "ssh_key", "public_key": "ssh-ed25519 AAAA…"}
}
```

Khóa riêng file này. Codex tự cấp quyền đọc cho tài khoản sandbox của nó trên các thư mục trong `C:\Users\<tên>`, kể cả thư mục đã khóa, và brain từ chối một `init.json` mà tài khoản khác đọc được:

```powershell
icacls C:\Users\<tên>\super-brain2\init.json /inheritance:r /grant:r "${env:USERNAME}:F"
```

Nên đóng Codex tới khi `brain init` xong: Codex đang chạy có thể thêm lại quyền đọc đó vào chính thư mục của brain. Nếu `brain init` vẫn báo `insecure_permissions` và nêu thư mục này, khóa lại nó bằng lệnh `icacls` ở đầu mục 3 rồi chạy lại ngay.

```powershell
brain init --config C:\Users\<tên>\super-brain2\init.json
```

Giữ lại `init.json`: lệnh nối ở bước 4 cần nó.

## 4. Nối từng công cụ với từng repo

Lệnh này cần kho đang đóng, nên chạy khi brain **chưa** chạy. Nếu đã chạy thì đóng bằng `brain stop` (mục 5), nối xong thì `brain start`.

```powershell
brain init --connect claude-code --config <init.json> --checkout <repo> --name <tên-repo>
brain init --connect codex       --config <init.json> --checkout <repo> --name <tên-repo>
brain init --connect opencode    --config <init.json> --checkout <repo> --name <tên-repo>
brain init --connect antigravity --config <init.json> --checkout <repo> --name <tên-repo>
```

- `--name` là tên ngắn của repo. Một tên chỉ trỏ tới một repo.
- `--remote <url>` là tùy chọn: hai bản clone có cùng remote thì dùng chung bài học và skill. Giá trị được chốt ở lần nối đầu; viết cùng một địa chỉ cho mọi bản clone.
- Chỉ chạy dòng của công cụ bạn dùng. Các lệnh cho cùng một repo phải có cùng `--name`, và `--remote` phải chỉ tới cùng một địa chỉ. Brain so địa chỉ sau khi chuẩn hóa: chữ hoa ở tên máy chủ, cổng mặc định và đuôi `.git` không tính, còn dạng `https` và dạng `ssh` là hai địa chỉ khác nhau. Khác thì lệnh báo `revision_conflict` và không đổi gì.
- Chạy lại lệnh không đổi gì. Bị ngắt giữa chừng thì chạy lại.
- Lần đầu, lệnh hỏi bạn có đồng ý cho brain **tự chạy khi công cụ mở** không. Chỉ `y` hay `yes` là đồng ý; Enter là không. Câu trả lời được nhớ cho mọi công cụ. Muốn trả lời ngay trong lệnh thì thêm `--autostart on` hoặc `--autostart off`. Khi không có ai ở cửa sổ lệnh (ví dụ agent chạy), brain coi là chưa đồng ý và lần nối sau hỏi lại.

Mỗi lệnh in ra hai đường dẫn: `harness_profile` (của công cụ đó) và `operator_profile` (của chủ, file `operator.profile.json` trong thư mục cấu hình). Các lệnh đọc, duyệt và ký ở mục 5 và 6 nhận `--profile <operator_profile>`; các lệnh chạy, đóng, sao lưu brain nhận `--config <daemon.json>`. Đưa hồ sơ của công cụ vào lệnh của chủ thì lệnh báo `identity_mismatch`.

## 5. Chạy brain và ghi cấu hình

```powershell
brain start --config <daemon.json>
```

Brain chạy ẩn, không có cửa sổ, nên không thể bấm đóng nhầm. Đóng cửa sổ vừa gõ lệnh cũng không sao.

| Lệnh | Việc |
|---|---|
| `brain start --config <daemon.json>` | Mở brain và chờ tới khi nó trả lời. Brain mở cách này không tắt theo công cụ nào; brain do Codex tự mở thì tắt khi Codex đóng, và lần gọi sau của bất kỳ công cụ nào mở lại nó |
| `brain stop --config <daemon.json>` | Đóng brain, chờ tới khi kho được nhả. Brain **không tự mở lại** cho tới khi bạn chạy `brain start` |
| `brain autostart --config <daemon.json>` | Xem đang cho phép tự chạy hay không |
| `brain autostart on --config <daemon.json>` | Cho phép. Mỗi khi một công cụ đã nối được mở, hoặc gọi brain mà thấy nó đã tắt, brain được mở lại |
| `brain autostart off --config <daemon.json>` | Không cho phép nữa. Brain đang chạy thì vẫn chạy. Cả `on` và `off` đều không bỏ trạng thái đóng của `brain stop` |

`<daemon.json>` là đường dẫn đầy đủ tới file đó trong thư mục cấu hình, như trong lệnh `serve` dưới đây. Các lệnh này là việc trên máy của bạn nên không cần profile hay chữ ký.

`brain serve --config C:\Users\<tên>\super-brain2\daemon.json` vẫn dùng được: nó chạy brain ngay trong cửa sổ và hiện lý do khi brain không mở được. Brain chạy kiểu này thì tắt khi đóng cửa sổ. Sau `brain stop`, lệnh này bị từ chối với `store_busy` cho tới khi bạn chạy `brain start`.

Làm lần lượt cho từng công cụ đã nối (`claude-code`, `codex`, `opencode`, `antigravity`):

```powershell
brain bootstrap --harness claude-code --checkout <repo> --profile <operator_profile> --harness-profile <harness_profile>
brain review show <proposal_id> --profile <operator_profile>
brain review approve <proposal_id> --profile <operator_profile> --ssh-key C:\Users\<tên>\.ssh\super-brain2
brain apply <proposal_id> --profile <operator_profile> --ssh-key C:\Users\<tên>\.ssh\super-brain2
```

Sau khi cập nhật bản cài, cấu hình đã ghi trong các repo có thể là của bản cũ. `brain serve` báo điều này lúc mở, `brain doctor` nối với `serve` báo ở mục `harness.settings_version`. Một lệnh soạn đề xuất cho mọi repo và công cụ cần sửa:

```powershell
brain bootstrap --outdated --profile <operator_profile>
```

Lệnh in từng `proposal_id` cùng các lệnh xem, duyệt và áp dụng để dán vào PowerShell, không phải `cmd` (trên macOS và Linux là shell thường); bạn ký từng đề xuất. Chạy lệnh hai lần thì có hai đề xuất: chỉ áp dụng một cái, cái còn lại bị từ chối với `revision_conflict` và đóng được bằng `brain review reject`. Mã thoát 1 nghĩa là có repo chưa soạn được đề xuất, kèm mã lỗi. Repo đã xóa hoặc đã chuyển chỗ mà chưa `rollback` vẫn bị báo, và lệnh trả `not_found`. Phép dò chỉ đọc kho của brain, nên không thấy file trong repo bị sửa tay; phần đó `brain doctor --profile <operator_profile> --checkout <repo>` kiểm.

`bootstrap` chỉ đề nghị thay đổi và in `proposal_id`. File trong repo chỉ được ghi ở bước `apply`:

- Claude Code: `.mcp.json`, `CLAUDE.md`, `.claude/settings.local.json`.
- Codex: `.codex/config.toml`, `.codex/hooks.json`, `.codex/rules/super-brain-layer2.rules`, `AGENTS.md`.
- OpenCode: `.opencode/opencode.json`, `.opencode/super-brain.md`. Cần OpenCode 2; file `opencode.json` ở gốc repo không bị đụng tới. Nếu `.opencode/opencode.json` đã có `permissions` hoặc `instructions` của bạn thì lệnh báo `revision_conflict`: chuyển chúng sang `opencode.json` ở gốc.
- Antigravity: `.agents/mcp_config.json`, `.agents/hooks.json`, `.agents/rules/super-brain.md`.

OpenCode và Antigravity cũng đọc `AGENTS.md`, nên khi repo đã nối Codex thì chúng thấy phần chỉ dẫn hai lần. Việc này chỉ tốn thêm token.

Cấu hình MCP và hook gọi thẳng Python của bản cài bằng đường dẫn đầy đủ, nên không cần PATH hay alias. Các file này chứa đường dẫn riêng của máy. Repo dùng chung thì xem lại trước khi commit. Hoàn tác bằng `brain rollback <proposal_id> --profile <operator_profile> --ssh-key <khóa>`.

Khi bạn chọn "luôn cho phép" một tool của brain trong Codex, Codex ghi lựa chọn đó vào bảng của brain trong `.codex/config.toml`. Brain giữ nguyên lựa chọn này khi cập nhật, và nêu tên từng tool trong dòng `reason` mà bạn thấy trước khi ký, ví dụ `bootstrap codex; keeps your Codex approvals: record_outcome`. Mọi thay đổi khác trong bảng đó vẫn bị từ chối với `revision_conflict`. Hoàn tác lần cài đầu gỡ cả bảng, gồm các lựa chọn này. Đừng hoàn tác một bản cập nhật nếu còn muốn `bootstrap` lại (F172).

Sau đó mở lại Claude Code và Codex trong repo, và tự trả lời khi công cụ hỏi có tin repo, server MCP và hook không:

- **Codex chỉ đọc `.codex` của repo đã được tin.** Chưa tin thì nó báo `Untrusted project-local configuration is disabled`, bỏ qua cấu hình của repo và chạy không có brain.
- **Codex không chạy hook nào chưa được duyệt**, kể cả khi repo đã được tin. Mở Codex trong repo, gõ `/hooks`, xem các hook của `super-brain` (`PreToolUse`, `PostToolUse`, `PostModelRequest`, `SessionStart`, `SessionEnd`) rồi chọn tin. Mỗi lần cấu hình hook đổi, Codex đòi tin lại. Chưa làm bước này thì brain vẫn trả lời Codex, nhưng không thu được việc Codex làm. `codex exec` không có chỗ để duyệt. Lệnh của hook đổi (ví dụ cài lại ở thư mục khác) thì phải duyệt lại.
- Codex hỏi trước khi gọi tool của brain. `codex exec` không hỏi được nên hủy lời gọi (`interactive approval is unavailable in exec mode`), trừ khi chủ đã cho phép sẵn các tool đó trong cấu hình Codex.
- Claude Code hỏi trước khi dùng server trong `.mcp.json`. Từ chối thì nó chạy không có brain.
- **OpenCode và `agy` từ chối, không hỏi,** các lệnh chỉ chủ được chạy (`brain apply`, `brain review approve`…). Bạn tự chạy chúng ở cửa sổ của mình. Đây chỉ là lớp nhắc: một cách viết lạ vẫn lọt, và khi đó brain vẫn đòi chữ ký của bạn.
- Antigravity hỏi trước khi gọi tool của brain. `agy -p` không hỏi được nên từ chối lời gọi, trừ khi bạn đã cho phép sẵn các tool đó.
- OpenCode và Antigravity tự ghi lời gọi công cụ và số token sau khi nối, không cần duyệt hook riêng. Checkout đã nối bằng bản trước 2027-01-01 (PR 58) thì phải đề xuất và ký lại cấu hình mới có phần này.
- Việc hook thu được nằm trong `capture-outbox` cạnh các file profile, rồi vào kho khi công cụ đó đang mở và `brain serve` đang chạy. Đóng brain không làm mất gì: phiên sau chuyển tiếp.

### Cập nhật bản cài

Chạy `brain stop --config <daemon.json>` (bản cài trước 2027-01-02 chưa có lệnh này: bấm Ctrl+C ở cửa sổ `serve`) và đóng mọi công cụ đã nối, rồi chạy:

```powershell
$src = "<thư mục mã nguồn Super-brain2>"
& {
  $ErrorActionPreference = "Stop"
  git -C $src fetch origin main
  if ($LASTEXITCODE) { throw "CHUA CAP NHAT" }
  git -C $src checkout --detach origin/main
  if ($LASTEXITCODE) { throw "CHUA CAP NHAT" }
  uv sync --project $src --locked --no-dev --no-editable --python 3.14 --reinstall-package super-brain2
  if ($LASTEXITCODE) { throw "CHUA CAP NHAT" }
  "DA CAP NHAT: " + (git -C $src rev-parse HEAD)
}
```

Chỉ dùng khối này khi thư mục mã nguồn không có file sửa tay: `git -C $src status --short` không in gì. Nếu có, bản cài sẽ gồm cả phần sửa đó. Chỉ khi thấy `DA CAP NHAT` kèm mã commit mới nhất của `main` thì mới xong. Mọi lỗi khác, kể cả máy không tìm thấy `git` hay `uv`, đều dừng cả khối: sửa lỗi đó rồi chạy lại từ đầu.

Phải có `--reinstall-package super-brain2`. Số phiên bản không đổi giữa các lần cập nhật, nên thiếu nó `uv` báo thành công mà vẫn giữ code cũ.

Chạy `brain start`, rồi mở lại các công cụ. Nếu brain không mở được, chạy `brain serve` để xem lý do. Nếu lý do là `migration_required` thì bản mới cần nâng cấp kho. Chép cả thư mục kho ra chỗ khác để phòng, rồi chạy lệnh dưới khi không có chương trình nào khác mở kho, và chạy lại `brain start`. Kho đã nâng cấp thì bản cài cũ không mở được nữa.

```powershell
brain migrate --offline --config C:\Users\<tên>\super-brain2\daemon.json
```

Bản cũ và bản mới không nói chuyện với nhau nếu danh sách tool đã đổi.

## 6. Kiểm tra và dùng hằng ngày

```powershell
brain doctor --config <daemon.json>
brain lesson list --profile <operator_profile>
brain lesson show <lesson_id> --profile <operator_profile>
brain lesson confirm <lesson_id> --profile <operator_profile> --ssh-key <khóa>
```

Xem skill và bài học được dùng ra sao:

```powershell
brain report --profile <operator_profile>
brain report --profile <operator_profile> --since 2026-12-25T10:36:00+07:00
brain report --profile <operator_profile> --json
```

Lệnh chỉ đọc. `--since` nhận một ngày (tính từ 0 giờ UTC) hoặc một thời điểm có múi giờ. Mọi số chỉ là tương quan. "Declared" là lời agent tự khai, không phải bằng chứng đã dùng.

Xem lệnh nào lỗi y hệt nhiều lần liên tiếp, và dòng lỗi nào được in lại ở phiên khác (Claude Code, OpenCode và Antigravity; thông báo của Codex không nói lệnh kết thúc ra sao):

```powershell
brain report sessions --profile <operator_profile>
```

Báo cáo chỉ nêu dữ kiện: lệnh nào, lỗi y hệt mấy lần liên tiếp, mấy lần đến sau khi sửa file. Phiên có chạy vòng quanh một lỗi hay không là do bạn kết luận. "With missing records" nghĩa là phiên đó bị mất một số thông báo, nên con số có thể thấp hơn thật. "Ended with 0" chỉ là mã thoát: script, hoặc lệnh có `|` hay `;`, vẫn có thể trả 0 khi một phần bên trong đã lỗi. Lệnh đọc từng phần nhỏ nên agent vẫn dùng được trong lúc đó. Mỗi lần đọc nhiều nhất 3.000 thông báo; phiên không đọc tới được đếm ở cuối báo cáo. Trên Windows, lần chạy đầu với hàng nghìn thông báo mới có thể mất tới 40 giây; các lần sau nhanh hơn nhiều.

Xem mỗi công cụ đã dùng bao nhiêu token:

```powershell
brain report cost --profile <operator_profile>
brain report cost --profile <operator_profile> --since 2026-12-25
```

Số là ít nhất, vì phần bị mất không đếm được, trừ khi một yêu cầu không kiểm trùng được bị lưu hai lần. Số có thể cao hơn số Codex tự hiện vì gồm cả agent con và review. "Unknown" nghĩa là không biết, không phải 0. "Not reconciled" nghĩa là các số của yêu cầu đó không khớp nhau, hoặc có ghi cache. Checkout Codex đã nối từ trước cần chạy lại bootstrap, duyệt proposal và tin cậy hook trong `/hooks` thì mới có số. Checkout Claude Code đã nối từ trước cũng cần chạy lại bootstrap và duyệt proposal có hook `Stop`. Với Claude Code, "incomplete" nghĩa là có lần không đọc được đủ transcript; lần sau có thể đã bù. Không có token nén hội thoại, và lượt cuối của phiên có thể thiếu. Với OpenCode, số nhà cung cấp không nêu được ghi là 0, nên tổng có thể thấp hơn thật. Không bao giờ cộng số của hai công cụ, vì nghĩa của chúng khác nhau.

Xem tất cả các số trên trong một trang, tự làm mới ([hướng dẫn](dashboard.md)):

```powershell
brain dashboard --profile <operator_profile>
```

Nhập skill của bên thứ ba từ một danh sách tự soạn:

```powershell
brain skill import <danh_sach.json> --profile <operator_profile>
brain skill import <danh_sach.json> --profile <operator_profile> --ssh-key <khóa>
brain skill list --profile <operator_profile>
brain skill remove <skill_id> --profile <operator_profile> --ssh-key <khóa>
```

Lệnh đầu chỉ hiện nội dung và kết quả kiểm; hãy đọc xong rồi mới chạy lệnh có khóa, vì lệnh đó hỏi passphrase ngay. File danh sách có dạng dưới đây; đường dẫn tính từ thư mục chứa nó (hoặc là đường dẫn tuyệt đối), tên file phải đúng chữ hoa chữ thường như trên đĩa, và thư mục của `SKILL.md` không được có file khác.

```json
{"skills": [{"name": "ten-skill", "summary": "Dùng khi nào, nên viết tiếng Anh", "file": "ten-skill/SKILL.md",
  "source": "https://...", "version": "1.2.0 hoặc mã commit", "license": "MIT", "license_file": "LICENSE", "changes": ""}]}
```

Muốn thay nội dung một skill đã nhập: gỡ bản cũ rồi nhập bản mới. Bản đã gỡ không nhập lại y hệt được, nên phải bỏ mục đó khỏi danh sách trước khi nhập danh sách lần nữa.

Xem skill do agent viết, và cho một skill dùng ở mọi repo:

```powershell
brain skill list --profile <operator_profile>
brain skill share <skill_id> --profile <operator_profile>
brain skill share <skill_id> --profile <operator_profile> --ssh-key <khóa>
```

`list` để skill của agent ở mục `written_by_agents`, kèm tên repo bạn đặt khi nối. Mục này có mọi bản agent còn có thể nhận, kể cả bản cũ đang được ghim, và bản mới nhất nếu nó đang chờ duyệt hay đã bị từ chối. `active` là đang được đưa ra; `only_where_pinned` là chỉ ở repo đã ghim; `not_offered` là không được đưa ra vì có bản hay biến thể khác thay chỗ, hoặc không công cụ nào có năng lực nó cần. Skill nhập từ ngoài ở mục `skills` dùng cùng các trạng thái này. Mục hiện tối đa 200 bản, bản đang dùng đứng trước; `not_shown` là số bản chưa hiện.

 Lệnh `share` không có khóa chỉ hiện toàn văn từng file và lý do nếu không đưa ra được; hãy đọc xong rồi mới chạy lệnh có khóa, vì lệnh đó hỏi passphrase ngay. Skill nêu tên, đường dẫn hay mã của một repo thì bị từ chối, và brain không sửa hộ: cần một bản mới không có phần đó. Nếu chia sẻ sẽ thay một skill đang dùng chung, lệnh nói tên skill đó; gỡ bản mới không đưa bản bị thay trở lại. Muốn rút lại thì dùng `brain skill remove`; bản đó ngừng được đưa ra ở mọi repo, kể cả repo đã viết ra nó, và không lấy lại được. Mọi skill có nội dung y hệt cũng bị gỡ (`same_content` nêu mã của chúng). Các bản khác của skill vẫn dùng được, nhưng không bản nào phát hành được nữa.

| Lý do không chia sẻ được | Nghĩa là |
|---|---|
| `shared_already` | Đã dùng ở mọi repo |
| `not_in_use` | Đang chờ duyệt, đã bị từ chối hay đã ngừng dùng |
| `not_the_latest_version` | Repo đó có bản mới hơn, kể cả bản đang chờ duyệt hay đã bị từ chối |
| `another_variant_is_shared` | Một cách giải khác của cùng việc đang dùng chung, nên bản này sẽ không được đưa ra |
| `needs_something_no_tool_has` | Skill ghi một năng lực không công cụ nào có, nên sẽ không được đưa ra |
| `withdrawn` | Đã bị gỡ |
| `quarantined_or_made_from_something_withdrawn` | Bị cách ly, hoặc viết từ một skill hay nguồn đã bị gỡ hay không rõ |
| `repository_is_turned_off`, `blocked_until_recovery`, `damaged` | Repo bị tắt, cần `brain recover`, hoặc nội dung trong kho bị hỏng |
| `<file>:…` | Kiểm tra nội dung riêng, giống bảng ở [phát hành skill](publish-skills.md) |
| `rejected_before`, `approved_before` | Bạn đã quyết định về đúng bản này |

Ngay sau khi cài, `harness.layer2` trong `brain doctor` là `never_verified`. Đó là trạng thái bình thường, không phải cài hỏng.

Một bài học do Claude Code ghi tới Codex ngay ở việc kế tiếp trong cùng repo, có nhãn "Written by an agent, not checked by anyone.", nếu nó khớp mô tả việc. Bài bị một việc sau báo sai thì ngưng được đưa ra. `brain lesson show <lesson_id>` cho biết ở mục `serving` bài còn được đưa ra không, vì sao, và có bao nhiêu việc báo có ích hay sai.

| Lỗi | Thường là do |
|---|---|
| `insecure_permissions` | Thư mục của brain hoặc một thư mục chứa nó cho tài khoản khác sửa: tên thư mục hiện ngay dưới lỗi (mục 1, mục 3). Khi nối: repo thuộc tài khoản khác. Ở `bootstrap`, `apply`, `rollback`: một file cấu hình có sẵn trong repo thuộc tài khoản khác, ví dụ do sandbox của Codex tạo, hoặc bạn không tạo được file trong thư mục chứa nó; brain để nguyên file đó. Với file của tài khoản khác: chép ra tên khác, xóa bản cũ, đổi tên lại, rồi chạy `bootstrap` **lại từ đầu**, vì proposal đã có gắn với đúng file cũ. Chỉ thiếu quyền thì sửa quyền rồi chạy lại đúng lệnh đó |
| Windows: lệnh trong sandbox của Codex báo `Permission denied` với `AGENTS.md`, `CLAUDE.md`, `.mcp.json` hay `.codex` | Bản cài trước 2026-12-26 khóa các file đó cho riêng bạn. Bản mới chỉ để file ở dạng khóa khi `apply` bị ngắt rồi chạy tiếp, khi bạn đổi quyền file đúng lúc `apply` chạy, hoặc khi Windows từ chối bước trả quyền; nó không tự mở file đã khóa. Mở một lần, trong thư mục repo: `icacls AGENTS.md /inheritance:e`, rồi làm tương tự với `CLAUDE.md`, `.mcp.json`, `.codex` và từng mục bên trong nó (`icacls .codex /inheritance:e /T`), `.claude\settings.local.json`. File khi đó nhận quyền của thư mục repo, nên ai sửa được repo thì cũng sửa được nó |
| Repo thiếu một file cấu hình sau khi `apply` hay `rollback` báo lỗi | Lệnh bị ngắt khi đang thay file. Đừng tạo lại file đó. Sửa nguyên nhân (đóng chương trình đang mở file, trả lại quyền ghi) rồi đóng và mở lại `brain serve`: nó tự làm nốt. Riêng `apply` có thể tiếp tục khi `serve` vẫn chạy: `brain review continue <proposal_id> --profile <operator_profile>`; lệnh này từ chối (`invalid_input`) một `rollback` dở dang. Nếu `brain review show <proposal_id> --profile <operator_profile>` ghi `recovery_required` thì brain không tự làm nốt được: chép tay bản gốc `bak-*` (khi `rollback`: `rb-bak-*`) về chỗ cũ, gỡ phần của brain trong file nếu có, rồi `bootstrap` lại. Bản gốc còn trong `data\apply_staging\<mã>` của kho hoặc, khi repo ở ổ khác với kho, trong `.ensemble-brain-apply-…\<mã>` cạnh repo (thư mục ẩn trên Linux và macOS) |
| `revision_conflict` ở `bootstrap` | Phần của brain trong file cấu hình đã bị sửa tay, hoặc một thay đổi trước đang ở `recovery_required`. Gỡ tay phần của brain trong các file đó rồi chạy lại |
| `revision_conflict` ở `rollback` | Có thay đổi mới hơn ở cùng file: hoàn tác thay đổi mới nhất trước. Hoặc phần của brain đã bị sửa tay |
| `revision_conflict` ở `apply` | File đổi sau khi có proposal, gồm cả một lựa chọn "luôn cho phép" mới. Chạy `bootstrap` lại |
| `writer_held` | Brain đang chạy trong lúc nối (mục 4), hoặc bạn chạy `brain serve` khi brain đã mở: đóng bằng `brain stop` |
| `revision_conflict` khi nối | Tên này đã trỏ tới repo khác, repo này đã có tên khác, hoặc `--remote` khác lần nối đầu |
| `identity_mismatch` khi nối | `init.json` không phải của kho này, hoặc một hồ sơ có sẵn (của công cụ hay của chủ) trỏ tới kho khác |
| `unauthenticated` khi ký | Khóa chưa đăng ký, sai passphrase, hoặc quá 2 phút chưa gõ passphrase |
| `invalid_input` ở `brain init` | `init.json` sai, hoặc kho đã tạo xong rồi: khi đó không cần chạy lại |
| `integrity_failure` ở lần `brain init` đầu tiên | Lần tạo kho trước bị ngắt rất sớm. **Chỉ khi `brain init` chưa từng thành công**, xóa thư mục `data` rồi chạy lại. Kho đã dùng thì không xóa, xem [doctor](doctor.md) |
| `io_error` khi ký | Không đọc được file `.pub` cạnh khóa |
| `daemon_unavailable` | Brain chưa chạy: `brain start`. Nếu đã cho phép tự chạy mà vẫn gặp, có thể bạn đã `brain stop` trước đó, hoặc brain không mở được: `brain serve` cho biết lý do |
| `deadline_exceeded` ở `bootstrap` | Brain chưa trả lời kịp, thường do máy đang bận. Chạy lại lệnh |

### Sao lưu và khôi phục

Brain đang mở tự sao lưu mỗi ngày một lần, lần đầu khoảng 2 phút sau khi mở nếu bản gần nhất đã quá 24 giờ. Muốn có ngay một bản:

```powershell
brain backup --config <daemon.json>
```

Lệnh in đường dẫn hai thư mục trong `data\backups` của kho: `store-…` (tri thức) và `policy-…` (quyền, người ký, khóa). Hai bản là cùng một thời điểm. Trên Windows, với khoảng 6.000 mục, lần đầu mất gần 2 phút và các lần sau khoảng 20 giây; brain vẫn trả lời trong lúc đó. Brain giữ 7 bản mới nhất của mỗi loại và xóa bản cũ hơn. Mỗi bản là bản sao đầy đủ, nên cần chỗ trống gấp khoảng 7 lần kích thước kho.

- Bản sao nằm **cùng ổ đĩa** với kho. Để phòng hỏng ổ, chép hai thư mục đó sang ổ khác. Chúng chứa mọi thứ trong kho, chưa mã hóa.
- Dữ liệu hết hạn lưu (mặc định 90 ngày) hoặc đã xóa vẫn còn trong các bản sao lưu cũ cho tới khi chúng bị xóa.
- Bản sao nhiều ngày không mới thì `brain doctor` báo ở `storage.latest_backup`.

**Khôi phục:**

1. `brain stop --config <daemon.json>` và đóng các công cụ đã nối.
2. Khôi phục tri thức:

   ```powershell
   brain restore --offline --kind store --backup <đường dẫn thư mục store-…> --ssh-key <khóa riêng của bạn> --config <daemon.json>
   ```

   Trước khi hỏi passphrase, lệnh hiện những gì sẽ đổi. `lessons_in_use_again` là các bài học **bạn đã tạm dừng hoặc thay thế sau khi có bản sao lưu**: khôi phục xong thì chúng được dùng lại. Bấm Ctrl+C để không đổi gì. Nếu vẫn khôi phục, dừng lại từng bài bằng `brain lesson suspend <id>`. Bài đã thu hồi (`revoked`) không sống lại.
3. `brain start --config <daemon.json>`.

Chỉ thêm `--kind policy` (cùng cú pháp, thư mục `policy-…`) khi kho quyền hỏng. Nếu lệnh ở bước 2 báo `The policy store cannot be read`, khôi phục `policy` trước rồi chạy lại bước 2. Quyền đã thu hồi sau bản sao lưu có thể có lại khi khôi phục kho quyền, nên kiểm tra lại người ký và công cụ đã nối.

Đừng khôi phục khi một lần `apply` hay `rollback` còn dở dang: mở `brain serve` để nó xử lý xong trước. Nếu bản sao lưu có trước một lần `bootstrap`, brain vẫn mở được và không đụng tới file cấu hình, nhưng không còn nhận phần của mình trong các file đó. Khi ấy gỡ tay phần của brain rồi `bootstrap` lại.

Chi tiết hơn: [đọc log](logs.md), [doctor](doctor.md).
