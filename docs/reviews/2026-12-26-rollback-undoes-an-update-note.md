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

1. Bản ghi của một proposal `rolled_back` không còn được tính. Phần đó thuộc về proposal cũ hơn còn hiệu lực. Bản ghi của proposal ở `recovery_required` vẫn che như cũ, nên `bootstrap` coi file là chưa có phần nào của brain.
2. Markdown và JSON, như TOML, trả phần của brain về giá trị trong file trước thay đổi. File đó chưa có phần này thì gỡ.
3. File ở đích là của brain khi đúng digest **và** đúng định danh: định danh lúc áp dụng, hoặc định danh mà journal của một lần hoàn tác sau đó ghi khi đưa chính bytes này về. Khi đó quyền truy cập cũng về bản gốc.
4. Có thay đổi mới hơn đang áp dụng, hoặc chưa xong, ở cùng phần thì từ chối.
5. Journal kết thúc và trạng thái cuối của proposal được ghi trong một transaction, thay cho hai.

Không thêm trạng thái, cờ, bảng hay schema; dữ liệu cũ đọc như trước. Phần lập kế hoạch hoàn tác chuyển nguyên sang `_review_apply_rollback_plan.py` vì file cũ sát trần 600 dòng.

**Kẻ địch nào?** Không chống chương trình chạy cùng tài khoản. Chủ dự án vẫn ký từng lần hoàn tác, trên digest và định danh thật của file.

## Hai test cũ phải đổi

`test_f4_r2_f4_1_mixed_case_active_slice_digests_and_rollback` ghi rõ hành vi cũ: hoàn tác P2 xong thì brain không quản lý gì (`{}`), và khối trong `CLAUDE.md` mất hẳn. Hai kỳ vọng đó chính là F172, nên được đổi thành: P1 lại có hiệu lực, khối về bản của P1. Phần còn lại của bài (đường dẫn viết khác hoa thường) giữ nguyên.

`test_r01_pins_replacement_physical_id_before_publish_and_closes_grant_before_store` đòi một lần ghi trạng thái proposal riêng, sau khi đóng quyền phục hồi. Lần ghi riêng đó chính là khoảng hở ở điểm 3 của review, nên bài nay đòi: không có lần ghi riêng, và trạng thái đã đúng ngay khi journal kết thúc. Thứ tự "đóng quyền trước, ghi kho sau" vẫn được kiểm.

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
| 1. Dừng giữa hai bước | Sửa ở đây: bỏ khoảng hở giữa journal kết thúc và trạng thái của proposal |
| 2. Khôi phục và hoàn tác | Sửa ở đây, cả khi kho được khôi phục về trước một proposal |
| 3. Bản cũ, dữ liệu cũ | Giữ: không đổi dạng dữ liệu. Kho đã hoàn tác bằng bản cũ được gỡ kẹt ngay nếu file chưa sửa thêm; file bị bản cũ gỡ hẳn khối thì vẫn bị từ chối và phải đưa khối về tay |
| 4. Mọi đường tới bất biến | Sửa ở đây: xem bảng trên |
| 5. Đồng thời | Giữ: kế hoạch được so lại với file thật ngay trước khi dời, như trước |
| 6. Quyền | Giữ: mỗi lần hoàn tác vẫn cần chữ ký riêng |
| 7. Đóng khi không rõ | Giữ: phần của brain bị sửa, trạng thái dở, thay đổi mới hơn đều là từ chối |
| 8. Thứ gì đi ra | Giữ: thông báo lỗi là chữ cố định |
| 9. Thế giới bên ngoài | Giữ: phần người dùng sửa ở ngoài khối được giữ. File do người khác tạo lại không bị nhận nhầm dù trùng nội dung |
| 10. Bằng chứng | Sửa ở đây: test đi qua `bootstrap`, `apply`, `rollback` thật cho cả hai công cụ, so toàn bộ file và bản ghi sau mỗi bước |
| 11. Tài liệu khớp nhau | Sửa ở đây: đặc tả 11.2, `deferred-work.md` |

## Chạy thật trên Windows (ở `632b007c`)

Kho, checkout và khóa tạm; `brain serve` và dòng lệnh thật; cả hai công cụ. Cập nhật, hoàn tác, cập nhật lại, hoàn tác lại, rồi hoàn tác lần đầu: mỗi lần file giống từng byte với trạng thái trước đó. Sửa thêm ở mọi file sau bản cập nhật rồi hoàn tác: phần của brain về bản cũ, phần người dùng viết còn nguyên. Codex thật đọc được cấu hình sau mọi bước. Quyền truy cập không về bản gốc sau P1, P2 rồi hoàn tác cả hai; sửa ở dưới (điểm 2).

## Review của Codex: vòng 1 của phần này (ở `632b007c`): REJECT

`shared config merge / lens 1, 2, 4, 6, 9`: round 1 của phần này (area total: 4). Tôi kiểm lại từng điểm trong mã.

| # | Mức | Điểm | Xử lý |
|---|---|---|---|
| 1 | Cao | File tạo lại, trùng nội dung, bị coi là của brain | Sửa: bỏ hẳn nhánh nhận bằng nội dung |
| 2 | Cao | Hoàn tác hết mà quyền truy cập không về bản gốc | Sửa, cùng một chỗ với điểm 1 |
| 3 | Cao, có từ trước | Dừng giữa hai lần ghi cuối thì proposal kẹt ở `rolling_back` và che bản cũ mãi | Sửa: một transaction |
| 4 | Cao, một phần có từ trước | Bản cập nhật dở dang chưa có bản ghi nên không được coi là thay đổi mới hơn | Sửa: journal chưa xong cũng tính |
| 5 | Cao, có từ trước | Kho khôi phục về trước một proposal: phục hồi báo `not_found` và brain không khởi động được | Sửa: bỏ qua lượt đó và kết thúc quyền phục hồi của nó; file giữ nguyên |
| 6 | Cao, tôi xếp thấp | Tên file khác hoa thường; bản ghi cũ không có thư mục gốc | F175: tên file là hằng số trong mã, không đến từ người dùng |
| 7 | Vừa | Proposal ở `recovery_required` chặn mãi bản cũ hơn | Sửa: chỉ `applied` hoặc chưa xong mới chặn; lối ra bằng tay ghi trong hướng dẫn cài |
| 8 | Vừa, có từ trước | Hook của brain đổi chỗ trong mảng; sự kiện rỗng của người dùng bị xóa | Sửa: đặt vào đúng chỗ cũ, giữ sự kiện rỗng |

**Bất biến.**

1. Và 2: chủ quyền với một file đến từ định danh đã ghi trước, và thứ gì về theo chủ quyền đó thì về đủ, cả bytes lẫn quyền.
3. Hai sự kiện phải cùng đúng thì ghi cùng lúc.
4. Và 7: thứ tự hoàn tác tính mọi thay đổi còn sẽ được hoàn tất hay hoàn tác, và chỉ những thay đổi đó.
5. Kho cũ hơn kho quyền không được làm brain ngừng chạy.
8. Thay phần của brain không được đổi thứ tự hay xóa phần của người dùng.

**Các chỗ cùng loại.**

| Chỗ | Kết quả |
|---|---|
| Sáu nơi kết thúc journal: apply, hai kiểu hoàn tác, hai nhánh khi quyền đã hết, `recovery_required` | Cùng đi qua `update_journal`; sáu lần ghi trạng thái riêng đã bỏ |
| Journal chưa kết thúc (`applying`, `partially_applied`, `rolling_back`) | Vẫn hai lần ghi; dừng ở giữa thì journal vẫn nằm trong danh sách chưa xong nên được xử lý khi mở lại |
| `_save_recovery_marker` | Vẫn hai lần ghi; dừng ở giữa thì proposal giữ trạng thái cũ (xem B4 ở vòng 2) |
| Hoàn tác một `apply` dở | Đưa chính file gốc về, định danh không đổi |
| Kho đã kẹt vì điểm 3 trước bản sửa | Không tự gỡ; chưa thấy kho nào như vậy |

**Test.** 14 bài trong `test_rollback_undoes_an_update.py`, 13 bài trong `test_rollback_edges.py`; bỏ từng phần sửa thì có bài đỏ (8 chỗ). Quyền truy cập được so sau mỗi bước, trên Windows là danh sách quyền thật.

## Chạy lại trên Windows (ở `5351fd02`)

Python 3.14, mọi thư mục: 7.449 bài đạt, 63 bỏ qua, 1 đỏ vì máy đang bận nên mất một lần thu phiên (F152); chạy riêng cả file đó thì 39 bài đều đạt. Chạy thật với `brain serve` và dòng lệnh, nhóm Users được cho đọc `CLAUDE.md` và `AGENTS.md` từ đầu:

| Bước | Bản này | Main `14677650` |
|---|---|---|
| Hoàn tác P2 | Giống từng byte sau P1 | Giống từng byte |
| Hoàn tác tiếp P1 | Giống từng byte lúc đầu | Claude Code: file còn khác; Codex: bị từ chối |
| Quyền truy cập ở cuối | Như lúc đầu ở cả bốn file | Khác lúc đầu, Users mất quyền đọc |
| Khôi phục kho về trước P1, hoặc giữa P1 và P2, rồi mở `serve` | Mở được, file không đổi | Không mở được, `not_found` |

## Review của Codex: vòng 2 của phần này (ở `5351fd02`): REJECT, dừng, không sửa

`shared config merge / lens 1, 2, 4, 6, 9`: round 2 của phần này (area total: 5). Tới mốc dừng, nên phần còn lại do chủ dự án quyết. Codex xác nhận: quyền truy cập, việc ghi journal và proposal trong một transaction, và lỗi khôi phục kho đã đóng; chuỗi hoàn tác thông thường đúng.

| # | Mức theo Codex | Điểm | Khi nào gặp | Main |
|---|---|---|---|---|
| B1 | Cao | Phép nhận "file do một lần hoàn tác đưa về" không so checkout, nên nhận cả file `rules` được chuyển từ checkout khác sang | Tự tay chuyển file `rules` giữa hai checkout, rồi hoàn tác lần cài đầu. Đã chạy thật | Không |
| B2 | Cao | Proposal ở `recovery_required` che một proposal còn `applied` ở dưới nó | Ba lần thay đổi, lần cuối hoàn tác hỏng, sửa tay về bản giữa, rồi hoàn tác bản đầu | Main không có phép kiểm thứ tự nào |
| B3 | Vừa | Journal chưa xong được so theo chữ của đường dẫn checkout | Cùng checkout viết khác hoa thường, và đang có thay đổi dở dang | Như B2 |
| B4 | Vừa | `_save_recovery_marker` vẫn ghi hai lần | Dừng hai lần liền nhau, lần hai đúng giữa hai lần ghi | Có |
| B5 | Cao | Khôi phục kho về trước một thay đổi còn dở dang: quyền phục hồi kết thúc mà không báo | Brain dừng giữa lúc `apply`, rồi khôi phục kho cũ | Main không khởi động được |
| B6 | Vừa | Hook của người dùng nằm **chung nhóm** với hook của brain thì bị tách nhóm; mảng rỗng có sẵn ở sự kiện brain dùng thì mất | Tự thêm hook vào nhóm của brain. Lệnh hook vẫn còn. Đã chạy thật | Có |

Cả sáu được ghi ở F177.
