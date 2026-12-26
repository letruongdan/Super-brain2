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
5. File đổi giữa lúc có proposal và lúc áp dụng thì `apply` từ chối. Phép so digest cả file này có từ trước, nên tên trong lý do luôn đúng với thứ được ghi.

Không thêm trạng thái, cờ hay schema. Digest lưu cho các bản đã cài không đổi, nên bản cài cũ cập nhật được ngay.

**Kẻ địch nào?** Không chống chương trình chạy cùng tài khoản: nó sửa thẳng được file. Phép so chỉ giúp chủ thấy cấu hình đã đổi. Các tool được giữ không tự duyệt được việc gì của brain.

## Bất biến

| # | Bất biến | Test |
|---|---|---|
| 1 | Chỉ lựa chọn "luôn cho phép" cho một tool của brain là không bị coi là sửa từ ngoài | `test_any_other_change_of_the_table_is_still_refused` (10 dạng, cả `bootstrap` và `rollback`) |
| 2 | Lựa chọn của người dùng không bị brain sửa, xoá hay đưa trở lại, trừ khi cả server bị gỡ | `test_an_update_keeps_…`, `test_rolling_an_update_back_…`, `test_rolling_back_never_brings_back_…` |
| 3 | Dòng chủ đọc trước khi ký đúng với thứ được ghi | `test_a_choice_made_after_the_proposal_needs_a_new_proposal` |
| 4 | Sau mỗi bước, Codex vẫn đọc được file | `test_rolling_the_first_bootstrap_back_takes_the_approvals_along` và lượt chạy thật |

## Các chỗ cùng dựa vào bất biến

| Chỗ | Kết quả |
|---|---|
| `merge_toml_table`, `remove_toml_table`, `restore_toml_table` | Cùng dùng `_split_approvals` |
| Ghi chú của người dùng ở cuối bảng, khi gỡ bảng | Trước đây chỉ tìm ở mức ngoài; nay tìm cả trong bảng con cuối |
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
| 5. Đồng thời | Giữ: file đổi sau proposal thì `apply` từ chối |
| 6. Quyền | Giữ: vẫn cần chữ ký của chủ; tool được giữ không duyệt được gì |
| 7. Đóng khi không rõ | Giữ: dạng lạ, dù chỉ một mục, làm cả `tools` thành sửa từ ngoài |
| 8. Thứ gì đi ra | Giữ: lý do chỉ có tên trong danh sách của brain; lỗi không chép chữ trong file |
| 9. Thế giới bên ngoài | Sửa ở đây: dạng Codex ghi và file Codex từ chối đều kiểm với Codex 0.180.0 |
| 10. Bằng chứng | Giữ: 21 bài đi qua `bootstrap`, `apply`, `rollback` thật; 11 chỗ cố ý làm hỏng đều bị bắt |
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
