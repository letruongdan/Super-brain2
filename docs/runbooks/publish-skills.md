# Phát hành skill cho người khác dùng

`brain skill publish` gom các skill bạn chọn thành một file zip. Brain không tải file đó lên mạng: bạn tự đưa nó lên nơi mình muốn.

## 1. Xem trước

```powershell
brain skill publish --profile <operator_profile> --to https://github.com/<bạn>/<kho> <skill_id> <skill_id>
```

Lệnh hiện toàn văn từng file, giấy phép, và skill nào không xuất được cùng lý do. Không có gì được ghi. Mã của skill nhập từ ngoài lấy từ `brain skill list`. Skill do agent viết phải được bạn cho dùng ở mọi repo trước; việc đó hiện chưa có lệnh gọn (F194).

| Lý do | Nghĩa là |
|---|---|
| `not_in_use_in_every_repository` | Skill chưa được bạn cho dùng ở mọi repo, hoặc không phải bản đang dùng |
| `names_something_private:<file>` | Có tên, đường dẫn hay mã của một repo hoặc công cụ mà brain biết, hoặc một mã nội bộ của brain |
| `secret_found:<file>` | Có thứ giống mật khẩu hay khóa |
| `P1_…` đến `P5_…` | Có đường dẫn máy, email, địa chỉ repo, số hiệu sự cố hay đường dẫn riêng của công cụ |
| `has_a_script` | Skill có script hay file nhị phân |
| `derived_from_third_party` | Agent sửa từ skill của người khác |
| `origin_unknown:…`, `origin_may_not_leave` | Không tìm lại được skill đến từ đâu, hoặc nguồn đã bị xóa hay cách ly |
| `licence_or_origin_missing` | Skill nhập từ ngoài mà thiếu giấy phép MIT hay Apache-2.0 |
| `withdrawn` | Skill đã bị gỡ hay cách ly |

Brain không sửa hộ. Muốn xuất thì sửa skill thành bản mới. Các phép kiểm bí mật chỉ là cố gắng hết sức, nên hãy đọc toàn văn trước khi ký.

## 2. Ký và ghi file

```powershell
brain skill publish --profile <operator_profile> --to https://github.com/<bạn>/<kho> <skill_id> --ssh-key <khóa> --out D:\goi.zip
```

Khi ký, bạn xác nhận mình có quyền phân phối từng file theo giấy phép ghi cạnh nó. `--out` phải là một file chưa có. Nếu ghi file bị lỗi, gói vẫn được tính là đã phát hành; chạy lại lệnh với tên file khác.

**Giữ lại `manifest.json` của mọi gói.** Nếu kho policy bị mất, `brain recover` sẽ hỏi các file đó.

## 3. Rút một skill đã phát hành

Gỡ skill bằng `brain skill remove`, rồi phát hành một gói mới; không nêu skill nào cũng được. Gói đó ghi skill đã gỡ trong mục `revoked`. Brain không lấy lại được file mà người khác đã tải.
