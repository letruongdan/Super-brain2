# Hoàn tác một bản cập nhật trả lại đúng trạng thái trước đó (F172)

Ngày 2026-12-26. Nhánh từ main `14677650` (PR 44). Khu vực `shared config merge`: vòng 3 trước lượt review này.

## Lỗi

Sau `bootstrap` lần đầu (P1), một bản cập nhật (P2) và `brain rollback` P2:

- file cấu hình về đúng bản của P1, nhưng brain không còn coi phần đó là của mình, nên `bootstrap` lại bị từ chối với `revision_conflict` ở cả hai công cụ;
- hoàn tác tiếp P1 ở Codex cũng bị từ chối, vì file `rules` đưa về là một file mới (định danh khác);
- nếu file đã được sửa thêm sau P2 thì khối trong Markdown và khóa trong JSON bị gỡ hẳn, còn bảng TOML về giá trị cũ.

Nguyên nhân chung: bản ghi mới nhất của mỗi phần luôn che bản cũ, kể cả khi nó đã được hoàn tác; và phép gỡ không biết trước thay đổi có gì.

## Cách làm

**Bất biến: hoàn tác là phép ngược của đúng thay đổi mới nhất, trong file và trong bản ghi.**

1. Bản ghi của một proposal `rolled_back` không còn được tính. Phần đó thuộc về proposal cũ hơn còn hiệu lực. Các trạng thái dở dang (`rolling_back`, `partially_applied`, `recovery_required`) vẫn che như cũ, nên lúc đó `bootstrap` vẫn bị từ chối.
2. Markdown và JSON, như TOML, trả phần của brain về giá trị trong file trước thay đổi. File đó chưa có phần này thì gỡ.
3. File ở đích có đúng bytes mà proposal đã ghi thì được đưa về bản gốc, kể cả khi định danh đã đổi vì một lần hoàn tác trước đó.
4. Đã có thay đổi mới hơn ở cùng phần thì từ chối, và nói phải hoàn tác thay đổi đó trước.

Không thêm trạng thái, cờ, bảng hay schema; dữ liệu cũ đọc như trước. Phần lập kế hoạch hoàn tác chuyển nguyên sang `_review_apply_rollback_plan.py` vì file cũ sát trần 600 dòng.

**Kẻ địch nào?** Không chống chương trình chạy cùng tài khoản. Chủ dự án vẫn ký từng lần hoàn tác, trên digest và định danh thật của file.

**Về điểm 3 và quy tắc "không nhận chủ quyền bằng nội dung".** Quy tắc đó bảo vệ bytes của người dùng. Ở đây bytes bị thay chính là bytes brain đã ghi và còn trong kho, nên không mất gì; file đang có được ghim định danh trong kế hoạch chủ ký, và được dời ra nơi giữ chứ không xóa. Phục hồi sau sự cố không dùng nhánh này, vẫn đòi đúng định danh.

## Một test cũ phải đổi

`test_f4_r2_f4_1_mixed_case_active_slice_digests_and_rollback` ghi rõ hành vi cũ: hoàn tác P2 xong thì brain không quản lý gì (`{}`), và khối trong `CLAUDE.md` mất hẳn. Hai kỳ vọng đó chính là F172, nên được đổi thành: P1 lại có hiệu lực, khối về bản của P1. Phần còn lại của bài (đường dẫn viết khác hoa thường) giữ nguyên.

## Các chỗ cùng dựa vào bất biến

| Chỗ | Kết quả |
|---|---|
| `active_slice_digests` (đầu vào của `bootstrap` và phép kiểm khi ký) | Sửa ở đây |
| `list_latest_manifests_for_owner` | Sửa ở đây; nơi dùng duy nhất là `newest_manifests` |
| Kế hoạch hoàn tác khi chạy lệnh và khi phục hồi sau sự cố | Cùng một hàm, sửa ở đây |
| Hoàn tác một `apply` dở dang | Cũng thành `rolled_back`, nên bản cũ hơn có hiệu lực trở lại; file luôn về đúng bản gốc |
| Markdown, JSON một khóa, JSON nhiều phần, hook, TOML | Cùng dùng `earlier_text` |
| Hook dạng cũ (`super_brain`) trong file trước thay đổi | Không viết lại dạng đó; từ chối khi file đã được sửa thêm. File chưa sửa thì bytes cũ về nguyên vẹn |
| Checkout khác, cùng chủ | Không tính là thay đổi mới hơn (có test) |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Dừng giữa hai bước | Giữ: journal và các pha không đổi; trạng thái dở dang vẫn che bản cũ |
| 2. Khôi phục và hoàn tác | Sửa ở đây |
| 3. Bản cũ, dữ liệu cũ | Giữ: không đổi dạng dữ liệu. Kho đã hoàn tác bằng bản cũ được gỡ kẹt ngay nếu file chưa sửa thêm; file bị bản cũ gỡ hẳn khối thì vẫn bị từ chối và phải đưa khối về tay |
| 4. Mọi đường tới bất biến | Sửa ở đây: xem bảng trên |
| 5. Đồng thời | Giữ: kế hoạch được so lại với file thật ngay trước khi dời, như trước |
| 6. Quyền | Giữ: mỗi lần hoàn tác vẫn cần chữ ký riêng |
| 7. Đóng khi không rõ | Giữ: phần của brain bị sửa, trạng thái dở, thay đổi mới hơn đều là từ chối |
| 8. Thứ gì đi ra | Giữ: thông báo lỗi là chữ cố định |
| 9. Thế giới bên ngoài | Giữ: phần người dùng sửa ở ngoài khối được giữ. Trên Windows, file có định danh mới giữ quyền truy cập đang có, vì không còn bằng chứng về quyền trước đó |
| 10. Bằng chứng | Sửa ở đây: test đi qua `bootstrap`, `apply`, `rollback` thật cho cả hai công cụ, so toàn bộ file và bản ghi sau mỗi bước |
| 11. Tài liệu khớp nhau | Sửa ở đây: đặc tả 11.2, `deferred-work.md` |
