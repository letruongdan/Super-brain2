# SP5 bước 5: lệnh nối Claude Code, Codex và lệnh ký bằng khóa SSH

Phạm vi được duyệt ngày 2026-12-24: "Một PR thêm lệnh nối Claude, Codex và hướng dẫn cài; thử cài ở thư mục tạm trên máy". Cài thật và chạy thật hỏi riêng. Khu vực mới `owner setup commands`: round 0 (area total: 0).

## Vì sao cần

Trước thay đổi này, chỉ script diễn tập và test mới cấp được credential và đăng ký checkout cho một harness. Chủ kho cũng không có cách ký nào chỉ bằng lệnh đã cài: chưa có trang đăng ký passkey, còn cách dùng `--challenge` đòi tự dựng đúng chuỗi byte và biết `signer_id`, mà không lệnh nào in ra.

## Cách làm

- `brain init --connect` (`composition/connect_entry.py`) chạy offline dưới khóa ghi. Nó dùng lại các hàm có sẵn: `provision_credential`, `register_authorized_workspace`, `publish_new_owner_file`, và phép kiểm hồ sơ của `brain bootstrap`.
- Hồ sơ của harness được ghi sau cùng và không bao giờ bị ghi đè. Đó là dấu "đã nối xong" duy nhất, nên không có thêm trạng thái, cờ hay bảng nào.
- Lệnh nằm dưới `brain init` để quy tắc hỏi chủ trước khi agent chạy `brain init` áp dụng luôn.
- `--ssh-key` (`composition/_ssh_approval.py`) gộp ba bước có sẵn: lấy challenge, `ssh-keygen -Y sign`, gửi approval. Daemon vẫn kiểm chữ ký như cũ; không có đường duyệt mới ở phía daemon.

Đối thủ: agent hoặc chương trình chạy cùng tài khoản với chủ nằm ngoài khả năng chặn, như đặc tả 11.3 đã ghi. Thứ cần tránh là nối nhầm kho, nhầm checkout, và ký thứ chủ chưa thấy.

## Bất biến và các chỗ cùng loại

- **Bất biến:** một hồ sơ kết nối chỉ được dùng khi nó trỏ đúng kho, đúng harness và đúng checkout mà policy store đang ghi.
- **Đã rà:** hồ sơ mới ghi, hồ sơ có từ trước của harness và của chủ, hồ sơ của lần chạy bị ngắt, `init.json` của kho khác, tên đã dùng cho checkout khác, checkout đã có tên khác, checkout người khác sửa được. `brain init` thường và `--reset-signers` trên kho đã nối: không đổi hành vi.
- **Bất biến:** chữ ký chỉ được tạo sau khi nội dung sẽ ký đã được in ra.
- **Đã rà:** `brain review approve|reject`, `brain apply`, `brain rollback`, `brain lesson confirm|revoke|suspend|narrow|supersede` đi chung một hàm. `list`, `show`, `continue`, `--challenge` và thăng hạng skill từ chối cờ này.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: hồ sơ ghi sau cùng. Bị ngắt thì chạy lại; phần dư là một credential và có thể một file credential không hồ sơ nào trỏ tới |
| 2. Restore | holds: không thêm trạng thái. Policy store lùi về trước lúc nối thì phép kiểm cuối báo lỗi, không cấp lại lặng lẽ |
| 3. Bản cũ, dữ liệu cũ | not applicable: không đổi schema hay dạng file; hồ sơ là dạng client profile đang có |
| 4. Mọi đường | holds: hồ sơ mới và hồ sơ cũ qua cùng một phép kiểm; mọi lệnh ký qua cùng một hàm |
| 5. Tranh chấp | holds: lệnh nối giữ khóa ghi, nên `brain serve` đang chạy thì trả `writer_held`. Lệnh ký chờ người dùng gõ passphrase, không giữ khóa nào |
| 6. Quyền, danh tính | holds: `owner_id`, `machine_id` và `data_root` phải khớp kho. Người ký tìm theo digest của khóa công khai trong danh sách của daemon |
| 7. Không rõ | holds: khóa lạ, thiếu `.pub`, `ssh-keygen` lỗi đều dừng trước khi gửi approval |
| 8. Dữ liệu gửi đi | holds: không in token. Mỗi file credential và hồ sơ chỉ chủ đọc được. Tên file chứa mã credential, không chứa phần bí mật |
| 9. Bên ngoài daemon | holds: checkout được kiểm quyền và đường dẫn vật lý trước khi ghi. Đường dẫn của `ssh-keygen` do hàm có sẵn tìm |
| 10. Bằng chứng | holds: 38 ca, trong đó một ca đi hết đường bằng tiến trình thật từ kho trống tới lúc hồ sơ Codex nhận bài. 20 đột biến đều bị bắt |
| 11. Tài liệu | holds: đặc tả 11.2, 11.3; runbook cài đặt; F60 đến F64 |

## Giới hạn

- Hồ sơ Claude Code và Codex được thử qua shim MCP, chưa phải hai công cụ thật.
- Trên máy Windows của chủ đã thử cài, `brain init`, `serve`, `doctor` và `lesson list` với bản trước thay đổi này. Lệnh nối và lệnh ký trên Windows dựa vào CI. Riêng `ssh-keygen` của Windows đã thử với khóa có passphrase: trong cửa sổ thật nó hỏi và ký được khi nội dung đi qua pipe; không có cửa sổ thì nó treo, nên lệnh ký có giới hạn 2 phút.
- Repo ở ổ D: chưa nối được (F60).

## Sửa sau lượt duyệt 1

Codex duyệt `df298b36` và từ chối: 2 lỗi cao, 3 lỗi vừa, 2 lỗi thấp. `owner setup commands / lens 6`: round 1 (area total: 1).

| Phát hiện | Bất biến bị vi phạm | Cách sửa |
|---|---|---|
| F1. Cao: ký nhiều hơn thứ chủ được xem | Chủ phải thấy đúng thứ mình ký | In toàn bộ approval message (thư mục, file, digest, kho, phạm vi) cùng proposal |
| F2. Cao: `operator.profile.json` có sẵn không được kiểm | Mọi hồ sơ lệnh trả về phải đăng nhập đúng kho, đúng chủ, đúng vai | Kiểm kho, credential, vai và danh tính TLS trước khi cấp gì cho harness |
| F3. Vừa: `--remote` khác lần nối đầu bị bỏ qua hoặc gắn nhầm hai repo | Danh tính repo của một checkout không đổi vì một lần nối sau | Lần nối sau phải lặp lại đúng remote, khác thì `revision_conflict` |
| F4. Vừa: hướng dẫn thiếu bước khóa quyền repo | Một repo cài theo hướng dẫn phải dùng được, và còn dùng được sau khi agent làm việc trong đó | Chủ dự án chọn nới luật: xem mục dưới |
| F5. Vừa: khóa thường không ký được khi khóa FIDO đăng ký trước | Khóa dùng được không phụ thuộc người ký khác | Digest chỉ tính một lần, theo loại của khóa được đưa vào |
| F6. Thấp: lệnh `brain` không có trên PATH | Hướng dẫn phải gọi đúng bản vừa cài | `Set-Alias` ở mỗi cửa sổ |
| F7. Thấp: thiếu `.pub` báo mã khác hướng dẫn | Hướng dẫn nêu đúng mã lệnh trả | Sửa bảng lỗi |

Tự tìm thêm khi thử trên Windows: `ssh-keygen` treo khi không có cửa sổ, nay hết 2 phút thì dừng. Tên đăng nhập có thể khác tên thư mục, nên lệnh `icacls` dùng `$env:USERNAME`.

- **Đã rà cho F1:** cả năm lệnh ký đi qua một hàm. Trang duyệt web dựng nội dung từ chính approval message, đúng từ trước.
- **Đã rà cho F2:** hồ sơ harness đã được `PolicyHarnessProfileValidator` kiểm. Hai hồ sơ là thứ duy nhất lệnh trả về.
- **Đã rà cho F3:** bỏ remote, thêm remote sau, đổi remote; ở cả harness đã nối và harness thứ hai. Checkout mới có remote đã biết vẫn dùng chung repo như thiết kế.
- **Đã rà cho F5:** `ssh_key`, `ssh_sk`, `ssh_sk_verified`, passkey, cả hai thứ tự đăng ký.

### F4: luật quyền của checkout

Đo trên máy Windows của chủ, codex-cli 0.180.0: mỗi lượt `workspace-write`, sandbox để lại trên checkout quyền sửa (M, `0x1301bf`) cho nhóm `CodexSandboxUsers` và cho một SID riêng của từng thư mục, kể cả khi thư mục đã khóa trước. Vì vậy đòi khóa quyền checkout thì Codex mất kết nối ngay sau lần ghi file đầu tiên.

Chủ dự án chọn ngày 2026-12-24: "Nới khi dùng, chặt khi ghi cấu hình". `verify_launch_checkout` bỏ kiểm quyền của checkout và thư mục đang đứng, giữ kiểm các thư mục phía trên checkout, link và danh tính.

- **Đã rà các nơi gọi:** shim MCP, `brain bootstrap`, lệnh nối, `brain doctor --checkout`, phép thử M1. Cả năm chỉ đọc checkout. Ghi vào checkout chỉ đi qua `verify_target`, còn nguyên luật cũ; có ca thử cho `rollback` bị từ chối và không file nào đổi.
- **Rủi ro còn lại:** tài khoản sandbox của Codex sửa được file cấu hình của Claude Code nằm trong checkout. Điều đó đúng cả khi không có brain; `brain doctor` báo khi phần brain quản lý bị đổi.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1. Crash | holds: không thêm bước ghi; kiểm hồ sơ của chủ xong mới cấp credential |
| 2. Restore | fixed here: hồ sơ của chủ khôi phục từ kho khác bị từ chối |
| 3. Bản cũ | holds: không đổi dạng dữ liệu. Checkout đã đăng ký không remote thì lần nối sau cũng phải không remote |
| 4. Mọi đường | fixed here: harness đã nối và harness thứ hai đi cùng một phép kiểm |
| 5. Tranh chấp, hạn giờ | fixed here: `ssh-keygen` có hạn 2 phút |
| 6. Quyền, danh tính | fixed here: F1, F2, F3, F5 |
| 7. Không rõ | holds: khóa sai dạng, hồ sơ hỏng, credential bị thu hồi đều là lỗi |
| 8. Dữ liệu gửi đi | holds: approval message in ra terminal của chủ chứa đường dẫn và digest, không chứa bí mật |
| 9. Bên ngoài daemon | fixed here: quyền do sandbox của Codex thêm |
| 10. Bằng chứng | fixed here: mỗi lỗi trong code có ca hỏng trước khi sửa; 9 đột biến mới đều bị bắt |
| 11. Tài liệu | fixed here: đặc tả 5.9, 11.2, 11.3; runbook; F60 |

## Sửa sau lượt duyệt 2

Codex duyệt `55069757`: F1, F3, F5, F7 đã đóng; từ chối vì 1 lỗi cao, 3 lỗi vừa, 1 lỗi thấp. `owner setup commands / lens 9`: round 2 (area total: 2). Lượt sau còn lỗi thật trong khu vực này thì dừng và hỏi chủ dự án.

| Phát hiện | Bất biến bị vi phạm | Cách xử lý |
|---|---|---|
| R2-1. Cao: cấu hình MCP ghi lệnh `brain`, mà host không thấy lệnh này | Mỗi lệnh ghi vào cấu hình host phải tự trỏ đúng bản đã cài | Ghi đường dẫn đầy đủ của Python, giống hook đã làm |
| R2-2. Vừa: `bootstrap` bị từ chối sau khi Codex ghi file | Tài liệu nói đúng luật đang chạy | Giữ code: chủ dự án chọn "cài hoặc cập nhật cấu hình vẫn đòi khóa quyền repo", và báo ngay lúc đề nghị tốt hơn báo sau khi đã ký. Sửa đặc tả và runbook |
| R2-3. Vừa: không mở được từ thư mục con do sandbox tạo | Trong checkout, ai sở hữu thư mục không quyết định việc dùng brain | Chỉ gốc checkout phải thuộc chủ |
| R2-4. Vừa: hồ sơ của chủ đi qua link vẫn được nhận | Hồ sơ lệnh trả về phải qua đúng luật của lệnh sẽ dùng nó | Hai phép kiểm hồ sơ dùng chung `check_endpoint_path` |
| R2-5. Thấp: `--remote` hỏng làm lệnh văng `ValueError` | Đầu vào sai là `invalid_input` | Bắt ngay trong `canonical_remote_locator` |

- **Đã rà cho R2-1:** `.mcp.json`, `.codex/config.toml`, hook của cả hai công cụ (đã dùng đường dẫn đầy đủ). Ca đi hết đường nay chạy đúng lệnh đọc từ hai file cấu hình, với PATH rỗng. Cấu hình đã ghi bằng bản cũ vẫn chạy như trước cho tới lần `bootstrap` sau.
- **Đã rà cho R2-3:** nơi gọi `physical_checkout` còn lại là gốc checkout (đăng ký, kiểm hồ sơ). Hook chỉ kiểm nằm trong checkout, không kiểm quyền.
- **Đã rà cho R2-5:** ngoặc IPv6 hở ở `https` và `ssh`, cổng không phải số, chuỗi không phải URL.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1, 2, 5 | holds: không thêm bước ghi, trạng thái hay khóa nào |
| 3 | holds: lệnh cũ trong cấu hình đã ghi vẫn hợp lệ; digest đã lưu so với chính nội dung đã ghi |
| 4 | fixed here: cả hai harness; gốc và thư mục con |
| 6 | holds: gốc checkout vẫn phải thuộc chủ, danh tính và link vẫn kiểm |
| 7 | fixed here: remote hỏng |
| 8 | holds: cấu hình chỉ thêm đường dẫn Python, hook đã có sẵn đường dẫn này |
| 9 | fixed here: host không có PATH hay alias; thư mục do tài khoản sandbox sở hữu |
| 10 | fixed here: ca cũ gọi thẳng module nên không thấy R2-1; nay chạy lệnh trong cấu hình |
| 11 | fixed here: đặc tả 5.9, runbook mục 5 |

## Lượt duyệt 3: dừng và hỏi chủ dự án

Codex duyệt `36f59703`: R2-1 đến R2-5 đã đóng; từ chối vì 1 lỗi vừa, 2 lỗi thấp. Cùng lúc, thử trọn hướng dẫn trên máy Windows của chủ thấy lệnh nối luôn bị từ chối. `owner setup commands / lens 9`: round 2, `lens 6`: round 2 (area total: 3). Đây là mốc dừng cứng, nên không sửa tiếp trước khi chủ dự án chọn.

Ba lựa chọn đã đưa ra: dùng cách của `serve`, không sửa mã và đi vòng khi cài, bỏ lệnh nối. Chủ dự án chọn ngày 2026-12-24: "Dùng cách của lệnh serve". Kèm theo đó là chấp nhận giới hạn R3-1.

| Phát hiện | Bất biến bị vi phạm | Cách xử lý |
|---|---|---|
| T3. Chặn cài đặt: `brain init --connect` báo `insecure_permissions` | Lệnh offline của chủ chỉ được phụ thuộc vào thư mục mà kho đã đòi hỏi | Thư mục nháp nằm cạnh kho, dùng chung một hàm với `serve`, `migrate`, `restore` |
| R3-1. Vừa: `App` và `app` trên thư mục phân biệt hoa thường | Thư mục đang đứng phải nằm trong checkout đã đăng ký | Không sửa, chủ dự án chấp nhận: F65 |
| R3-2. Thấp: cách lấy lại quyền thiếu `.claude`, `.codex\rules` | Hướng dẫn phục hồi phải phủ mọi thư mục có thể chặn lệnh | Lệnh trong hướng dẫn đi qua cả ba thư mục |
| R3-3. Thấp: hướng dẫn nói `--remote` phải viết giống hệt | Tài liệu nói đúng phép so đang chạy | Ghi rõ so sau khi chuẩn hóa |

Nguyên nhân của T3: thư mục nháp mặc định trên Windows là `%LOCALAPPDATA%\superbrain-scratch`, mà `%LOCALAPPDATA%` cho ứng dụng đóng gói sửa. `serve`, `migrate`, `restore` đã tự đặt thư mục nháp cạnh kho từ trước. CI không thấy vì `LOCALAPPDATA` ở đó trỏ tới một thư mục đã siết quyền.

- **Đã rà:** mọi nơi dùng thư mục nháp mặc định. Lệnh nối, `init` chạy tiếp sau khi bị ngắt và `init --reset-signers` cùng lỗi, đã sửa cả ba. `init` lần đầu không dùng thư mục nháp. Bên trong daemon (doctor, kiểm chữ ký) nhận sẵn thư mục cạnh kho từ `serve`.
- **Không thêm trạng thái hay lớp bảo vệ:** phép kiểm quyền của thư mục nháp giữ nguyên, chỉ đổi chỗ đặt. Bị tắt ngang thì có thể còn lại một thư mục `.<kho>.admit-<mã>` chỉ chủ đọc được, như `serve` từ trước.

Hướng dẫn cũng nói thêm ba điều thấy khi thử: Codex bỏ qua cấu hình của repo chưa được tin, `doctor` báo `warn` ngay sau khi cài, và `deadline_exceeded` thì chạy lại.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1. Crash | holds: thư mục nháp chỉ chứa bản sao để đọc; bị tắt ngang thì lần sau dùng thư mục khác |
| 2. Restore | holds: `restore` giữ nguyên hành vi, nay gọi hàm chung |
| 3. Bản cũ | not applicable: không đổi dữ liệu hay dạng file |
| 4. Mọi đường | fixed here: cả sáu lệnh offline của chủ dùng chung một hàm |
| 5. Tranh chấp | holds: mỗi lượt chạy một thư mục riêng, khóa ghi không đổi |
| 6. Quyền, danh tính | holds: vẫn kiểm quyền thư mục nháp và mọi thư mục cha. R3-1 được ghi lại, chưa sửa |
| 7. Không rõ | holds: không tạo được thư mục nháp thì vẫn dừng trước khi ghi |
| 8. Dữ liệu gửi đi | holds: bản sao tạm của kho nằm cạnh kho, chỉ chủ đọc được, xóa khi xong |
| 9. Bên ngoài daemon | fixed here: quyền của `%LOCALAPPDATA%` không còn ảnh hưởng |
| 10. Bằng chứng | fixed here: 3 ca mở quyền thư mục mặc định, cả ba hỏng với đúng lỗi thấy trên máy thật trước khi sửa |
| 11. Tài liệu | fixed here: runbook mục 4, 5, 6; F65 |

## Lượt duyệt 4

Codex duyệt `afa3aad1`: APPROVE, 3 lỗi thấp. Thử lại trọn hướng dẫn trên máy Windows của chủ, không đi vòng: lệnh nối, chạy lại, `--reset-signers`, `bootstrap`, `apply` và gọi `prepare_task` của cả hai công cụ đều đạt, kể cả sau khi Codex thật tạo `.codex\rules` và `.claude`.

Sau lượt này chỉ sửa tài liệu, không sửa code: `Test-Path -LiteralPath` cho đường dẫn có dấu `[ ]` (R4-3), hai dòng trong bảng lỗi, F66 (R4-1, R4-2 và thư mục nháp còn lại khi `serve` bị tắt cưỡng bức), F67.

## Sau lượt duyệt 4: CI trên Windows đỏ

`test_i3_wheel_synthetic_lifecycle_e2e` đỏ ở cả hai bản Python trên Windows: `brain doctor` báo `privacy.rescan` là FAIL cho file `.codex/config.toml`. Đây là báo nhầm, không có khóa nào trong file. `owner setup commands / lens 10`: round 1 (area total: 4), đã quá mốc dừng nên hỏi chủ dự án. Chủ chọn ngày 2026-12-24: "Sửa phép quét của doctor".

**Bất biến.** Một đoạn chữ mà luật dành cho nội dung đã lưu cho qua thì không bị báo, dù chỗ khác trong cùng nội dung có gì.

**Nguyên nhân.** Phép quét nội dung đã lưu chạy hai lượt. Lượt đầu dùng luật cho mã nguồn; nếu nó giữ lại thứ gì, lượt hai che đường dẫn rồi quét bằng luật chặt, bỏ qua luật cho mã nguồn. Đường dẫn cài đặt trông ngẫu nhiên làm lượt đầu giữ lại, và lượt hai báo `"superbrain.composition.shim_entry",`, chữ mà bản sửa R2-1 đưa vào cấu hình. Vì vậy lỗi chỉ hiện ở một số đường dẫn.

**Cách sửa.** Lượt hai dùng cùng luật với lượt đầu khi quét nội dung đã lưu. Không thêm luật hay danh sách ngoại lệ.

**Đã rà.**
- `scan_bytes`, dùng cho chữ `doctor` sắp in ra: không đổi, vẫn luật chặt.
- Các mẫu khóa cố định, `Authorization`, PEM, tên biến bí mật: chạy riêng trước hai lượt này, không đổi.
- Khóa ngẫu nhiên nằm cạnh đường dẫn: 3.000 khóa giả cho cùng kết quả trước và sau khi sửa (2.584 bị bắt).
- Mọi nội dung mà ca wheel lưu lại (48 file: cấu hình hai công cụ, hook, luật, đề nghị, nhật ký apply), thay bằng đường dẫn Windows ngẫu nhiên: 16.272 lượt quét, không báo nhầm.
- File log của `doctor` đi cùng hàm, nên cũng được sửa.

**Điều yếu đi.** Mật khẩu có dạng giống mã nguồn (nhiều từ nối bằng dấu câu) trước đây bị báo khi lượt đầu giữ lại thứ khác trong cùng nội dung, nay không. Ví dụ `C:\Users\Alice\passwords.txt Zebra!Coffee!Mountain!Blue!5742`: chữ `passwords` chỉ có trong đường dẫn, nên mất khi đường dẫn bị che. Luật chặt cho chữ sắp in ra vẫn bắt được.

| Lens | Kết quả |
|---|---|
| 1, 2, 5 | not applicable: phép quét chỉ đọc |
| 3. Dữ liệu cũ | fixed here: nội dung đã lưu từ trước cũng hết báo nhầm |
| 4. Mọi đường | holds: CAS và log cùng một hàm |
| 6 | not applicable: không đụng quyền hay danh tính |
| 7. Không rõ | holds: bộ lọc lỗi thì vẫn báo `privacy_filter_rejected` |
| 8. Dữ liệu gửi đi | holds: chữ in ra vẫn qua luật chặt |
| 9. Bên ngoài daemon | fixed here cho `.codex/config.toml`. Đường dẫn có dấu cách, `'` hoặc `@` vẫn làm hook bị báo nhầm, có từ trước: F68 |
| 10. Bằng chứng | fixed here: một ca với 100 đường dẫn ngẫu nhiên, hỏng trước khi sửa; cùng ca đó khóa thật vẫn bị báo |
| 11. Tài liệu | holds: đặc tả không nêu cách chia hai lượt |

## Lượt duyệt 5

Codex duyệt `b10ba169`: REJECT, 1 lỗi vừa, 1 lỗi thấp. Báo nhầm ở `.codex/config.toml` đã hết: 300 cấu hình với đường dẫn Windows ngẫu nhiên bị báo ở bản cũ, không bị báo ở bản mới; ca wheel từng đỏ nay đạt trên máy Windows của chủ.

- **R5-1.** Đường dẫn có dấu cách, `'` hoặc `@` làm `.codex/hooks.json` và `.claude/settings.local.json` bị báo nhầm. Có từ trước, kết quả ở bản cũ và bản mới như nhau, và không xảy ra với đường dẫn trên máy của chủ. Đã quá mốc dừng nên không sửa trong PR này, ghi F68, chờ chủ dự án chấp nhận.
- **R5-2.** Mục "Điều yếu đi" nói hẹp hơn thực tế; đã viết lại.
