# Giữ lựa chọn "luôn cho phép" của Codex khi `bootstrap` (F171)

Ngày 2026-12-26. Nhánh từ main `7cdcf5b7`. Khu vực `shared config merge`: vòng 0 trước lượt review này; `docs/reviews` không có vòng nào về phần gộp TOML.

## Lỗi

Khi người dùng chọn "luôn cho phép" một tool của brain trong Codex, Codex ghi vào `.codex/config.toml` của checkout:

```toml
[mcp_servers.super-brain.tools.record_outcome]
approval_mode = "approve"
```

Dạng này đọc từ mã nguồn công khai của Codex 0.180.0 (`rust-v0.180.0`, hàm `persist_custom_mcp_tool_approval_with` trong `codex-rs/core/src/mcp_tool_call.rs`), và khớp với một mục có thật trên máy chủ dự án. Chưa ai bấm thử nút đó để kiểm.

Brain so digest của cả bảng, nên coi mục này là sửa từ ngoài: `bootstrap` và `rollback` đều bị từ chối với `revision_conflict`.

## Cách làm

1. Khi so và khi ghi, brain tách `tools` ra khỏi phần của mình, chỉ khi `tools` có ít nhất một mục và **mọi** mục là `<một trong 8 tool của brain> = { approval_mode = "approve" }`. Không khớp thì cả `tools` ở lại trong phần của brain, và phép so báo xung đột như trước.
2. Cập nhật thay giá trị tại chỗ, không xoá rồi viết lại cả bảng. Phần còn lại của bảng giữ nguyên từng byte, kể cả ghi chú.
3. Lý do của proposal nêu tên các tool được giữ. Tên lấy từ danh sách tool của brain, không lấy chữ nào khác trong file.
4. Hoàn tác khi file đã đổi thêm: bảng có trong file trước proposal thì trả về giá trị ở đó, không có thì gỡ cả bảng.
5. Mỗi file được đọc một lần khi lập kế hoạch, và proposal chỉ được tạo khi file vẫn đúng như lúc đó. File đổi sau khi có proposal thì `apply` từ chối. Vì vậy tên trong lý do luôn đúng với thứ được ghi.

Không thêm trạng thái, cờ hay schema. Digest lưu cho các bản đã cài không đổi, nên bản cài cũ cập nhật được ngay.

**Kẻ địch nào?** Không chống chương trình chạy cùng tài khoản: nó sửa thẳng được file. Phép so chỉ giúp chủ thấy cấu hình đã đổi. Các tool được giữ không tự duyệt được việc gì của brain.

## Bất biến

| # | Bất biến | Test |
|---|---|---|
| 1 | Chỉ lựa chọn "luôn cho phép" cho một tool của brain là không bị coi là sửa từ ngoài | `test_any_other_change_of_the_table_is_still_refused` (10 dạng, cả `bootstrap` và `rollback`) |
| 2 | Lựa chọn của người dùng không bị brain sửa, xoá hay đưa trở lại, trừ khi cả server bị gỡ | `test_an_update_keeps_…`, `test_rolling_an_update_back_…`, `test_rolling_back_never_brings_back_…` |
| 3 | Dòng chủ đọc trước khi ký đúng với thứ được ghi, và cả hai dựa trên cùng một lần đọc file | `test_a_choice_made_after_the_proposal_needs_a_new_proposal`, `test_a_file_that_changes_while_the_proposal_is_made_refuses_it` (7 file, lần đầu và lần cập nhật) |
| 4 | Sau mỗi bước, Codex vẫn đọc được file | `test_rolling_the_first_bootstrap_back_takes_the_approvals_along` và lượt chạy thật |

## Các chỗ cùng dựa vào bất biến

| Chỗ | Kết quả |
|---|---|
| `merge_toml_table`, `remove_toml_table`, `restore_toml_table` | Cùng dùng `_split_approvals` |
| Ghi chú của người dùng ở cuối bảng, khi gỡ bảng | Trước đây chỉ tìm ở mức ngoài; nay tìm cả trong bảng con cuối, với cả ba cách viết `tools` |
| `.mcp.json`, `.claude/settings.local.json` | Không cần: Claude Code ghi `permissions.allow` và `permissions.deny`, brain chỉ giữ `permissions.ask` và nhóm hook của mình |
| `AGENTS.md`, `CLAUDE.md`, `.codex/hooks.json`, `.codex/rules` | Codex không ghi lựa chọn này vào đó |
| `_checkout_config.py` (digest cấu hình của checkout) | Vẫn đổi khi có lựa chọn mới; đúng, vì nó nói về file thật |
| Vỏ bọc `ConfigMergerPort` trong `_daemon_restore.py` | Chuyển tiếp tham số mới |
| Cấu hình chung `~/.codex/config.toml` | Brain không ghi file này |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Dừng giữa hai bước | Không áp dụng: journal của `apply` và `rollback` không đổi |
| 2. Khôi phục và hoàn tác | Sửa ở đây: hoàn tác một bản cập nhật; phần còn hở có từ trước ghi ở F172 |
| 3. Bản cũ, dữ liệu cũ | Giữ: digest lưu không đổi; đã chạy thật từ bản cũ sang bản mới |
| 4. Mọi đường tới bất biến | Sửa ở đây: xem bảng trên |
| 5. Đồng thời | Sửa ở đây: file đổi trong lúc tạo proposal thì từ chối; đổi sau đó thì `apply` từ chối như trước |
| 6. Quyền | Giữ: vẫn cần chữ ký của chủ; tool được giữ không duyệt được gì |
| 7. Đóng khi không rõ | Giữ: dạng lạ, dù chỉ một mục, làm cả `tools` thành sửa từ ngoài |
| 8. Thứ gì đi ra | Giữ: lý do chỉ có tên trong danh sách của brain; lỗi không chép chữ trong file |
| 9. Thế giới bên ngoài | Sửa ở đây: dạng Codex ghi và file Codex từ chối đều kiểm với Codex 0.180.0 |
| 10. Bằng chứng | Giữ: 53 bài, phần lớn đi qua `bootstrap`, `apply`, `rollback` thật; 14 chỗ cố ý làm hỏng, 13 bị bắt, chỗ còn lại không đổi kết quả của cách viết nào đã biết |
| 11. Tài liệu khớp nhau | Sửa ở đây: đặc tả 11.2, hướng dẫn cài, `deferred-work.md` |

## Đã chạy thật trên Windows

Kho, checkout và khóa tạm; `brain serve` thật; mục trong file chép từ cấu hình thật của chủ; file gốc không bị đụng.

| Bước | Kết quả |
|---|---|
| Bản cũ cài, thêm mục của Codex, bản cũ `bootstrap` lại | `revision_conflict` (đúng lỗi F171) |
| Bản mới `bootstrap` | Lý do trước khi ký: `bootstrap codex; keeps your Codex approvals: record_outcome` |
| `apply` | Mục giữ nguyên từng byte, `command` mới, Codex đọc được |
| Thêm một lựa chọn rồi hoàn tác bản cập nhật | File cũ cộng đúng lựa chọn mới, Codex đọc được |
| Hoàn tác lần cài đầu khi file có lựa chọn | Gỡ sạch, Codex đọc được |
| `bootstrap` sau khi hoàn tác bản cập nhật | `revision_conflict`; main cũng vậy (F172) |

## Review của Codex: vòng 1 (ở `0894da87`): REJECT

`shared config merge / lens 5`: round 1 (area total: 1). Tôi tái hiện hoặc đọc lại mã cho cả năm điểm; điểm nào cũng đúng.

| # | Mức | Điểm | Xử lý |
|---|---|---|---|
| 1 | Cao | File được đọc hai lần, lúc lập kế hoạch và lúc lưu proposal. Người dùng gỡ một lựa chọn đúng vào giữa thì `apply` đưa nó trở lại | Sửa |
| 2 | Vừa | Gỡ bảng làm mất ghi chú đứng sau lựa chọn viết kiểu có dấu chấm | Sửa |
| 3 | Vừa, tôi xếp thấp | Bảng của brain bị tách nhiều chỗ thì gỡ bảng làm mất ghi chú | F173: Codex không ghi như vậy, và không mất cấu hình |
| 4 | Thấp | Ghi chú nằm trong danh sách `args` mất khi cập nhật | F173, có từ trước |
| 5 | Thấp | `mcp_servers` viết một dòng thì lần cài đầu lỗi | F173, có từ trước |

**Điểm 1.**

1. **Bất biến.** Nội dung sẽ ghi, lý do chủ đọc và bản gốc được duyệt phải đến từ cùng một lần đọc file.
2. **Các chỗ cùng loại.** Cả bảy file của hai công cụ, không riêng `.codex/config.toml`: trước đây chỉ file `rules` có phép kiểm này. Nay planner trả về bản nó đã đọc cho từng file (`base_text`, trường bắt buộc), và mọi file đi qua cùng một phép so. `apply` và `rollback` đã so digest cả file từ trước.
3. **Lens.** 5 sửa ở đây; 4 sửa ở đây (mọi file); 7 giữ (khác là từ chối); 2, 6, 8 giữ; 1, 3 không đổi vì proposal lưu như cũ.

Hai lớp `BootstrapPlan` và `BootstrapTargetPlan` của adapter trùng hệt lớp của port nên đã bỏ; `bootstrap_templates.py` còn 565 dòng, trước là 597.

**Điểm 2.**

1. **Bất biến.** Gỡ bảng của brain không được gỡ ghi chú đứng sau bảng.
2. **Các chỗ cùng loại.** Ba cách viết `tools`, đứng trước ba kiểu nội dung (hết file, bảng khác, server khác); bảng bị tách ra nhiều chỗ là phần còn lại ở F173.
3. **Lens.** 4 và 9 sửa ở đây; các lens khác không đổi so với bảng trên.

## Xác nhận của Codex: vòng 2 (ở `0b41caa0`): REJECT, đã sửa

`shared config merge / lens 4`: round 2 (area total: 2). Điểm 1 và 2 của vòng 1 đã đóng. Bản sửa điểm 2 mở ra một lỗi mới, mức vừa: khi quyền được viết trong ngoặc nhọn trải nhiều dòng và có ghi chú bên trong, hoàn tác lần cài đầu ghi ra file TOML hỏng, vì dấu phẩy trong ngoặc bị coi là ghi chú đứng sau bảng.

1. **Bất biến.** Mọi file TOML brain ghi ra phải đọc lại được, chứa đúng bảng của brain như dự định, và ngoài bảng đó thì giống hệt file vào.
2. **Các chỗ cùng loại.** `merge_toml_table` (thêm mới và cập nhật), `remove_toml_table`, và `restore_toml_table` (đi qua hai hàm kia). Cả ba nay lấy chữ để ghi từ một hàm, `_written`; hàm này đọc lại kết quả, so phần của brain và phần còn lại, khác thì báo xung đột và không có gì được ghi. Nhánh "không đổi gì" trả lại đúng chữ cũ nên không cần. Markdown và JSON: không thuộc lỗi này; JSON được ghi từ dữ liệu đã đọc nên luôn đọc lại được.
3. **Giới hạn của phép kiểm.** Nó so dữ liệu, không so ghi chú; ghi chú do test giữ, và phần còn thiếu là F173.

Ngoài phép kiểm chung, `_extract_trailing_trivia` không còn nhìn vào trong ngoặc, nên cách viết trên được gỡ đúng chứ không bị từ chối.

| Lens | Kết quả |
|---|---|
| 4. Mọi đường tới bất biến | Sửa ở đây: một chỗ kiểm cho mọi lần ghi TOML |
| 7. Đóng khi không rõ | Sửa ở đây: kết quả lạ thì từ chối, không ghi |
| 9. Thế giới bên ngoài | Sửa ở đây: không tin thư viện TOML giữ đúng mọi cách viết |
| 10. Bằng chứng | Sửa ở đây: 8 cách viết, 4 kiểu nội dung đứng sau, qua `bootstrap`, cập nhật và cả hai kiểu hoàn tác; 5 kiểu hỏng cố ý trên 5 thao tác. Thử thêm trong bộ nhớ 1.200 cách xếp file: không lần nào bị từ chối nhầm, và hoàn tác bản cập nhật trả lại đúng từng byte |
| 11. Tài liệu | Giữ: hướng dẫn và đặc tả không đổi nghĩa |
| 1, 2, 3, 5, 6, 8 | Không đổi: journal, digest lưu, phép so lúc `apply` và nội dung lý do như cũ |

## Xác nhận của Codex: vòng 3: REJECT, dừng, không sửa

`shared config merge`: round 3 (area total: 3). Lỗi của vòng 2 đã đóng, và Codex không thấy lối nào bỏ qua `_written`. Bốn điểm còn lại, tôi đã kiểm từng điểm:

| # | Mức Codex cho | Điểm | Có xảy ra khi dùng thật không |
|---|---|---|---|
| 1 | Vừa | `_written` coi `1`, `1.0` và `true` trong bảng của brain là bằng nhau | Chỉ khi thư viện TOML tự ghi sai kiểu; Codex phải cố ý làm hỏng nó. Bảng của brain hiện chỉ có chữ và danh sách chữ |
| 2 | Vừa | `_written` coi một ngày và chữ `datetime.date(…)` là bằng nhau | Như trên |
| 3 | Vừa | Hoàn tác về một bảng cũ có `tools = {}` thì mất lựa chọn hiện có | Không: brain từ chối cập nhật từ một file như vậy, nên không có bản cập nhật nào để hoàn tác. Có từ `0b41caa0` |
| 4 | Thấp | Ghi chú nằm **trong** ngoặc của một quyền mất khi gỡ cả bảng | Có, khi viết tay như vậy. Đây là chủ ý: ghi chú đó thuộc về quyền bị gỡ, giống ghi chú cùng dòng ở dạng Codex tự ghi |

Điểm 1 và 2 ghi ở F173. File test sau đó được làm nhẹ (104 bài còn 53, cùng các trường hợp, dùng chung kho) để không vượt mức 60 giây của lịch chạy CI; mã trong `src` không đổi so với bản Codex đã đọc.
