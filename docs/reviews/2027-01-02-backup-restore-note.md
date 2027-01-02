# Sao lưu và khôi phục (F190, F191, F107)

## Thiết kế

- **Sao lưu một brain đang mở** (`storage/live_backup.py`): chụp hai kho thành một cặp cùng thời điểm bằng cách doctor đã dùng (`snapshot_live_db_pair`), kiểm hai cơ sở dữ liệu vừa chụp, chép blob (kiểm từng blob khi chép), rồi mới ghi manifest. Không cần khóa ghi và không chặn brain, vì nó chỉ đọc và chỉ ghi vào thư mục mới của mình.
- **`brain backup`** chạy ngay trong tiến trình của lệnh, không qua brain, nên không vướng hạn 15 giây của lời gọi. Lệnh chỉ chạy khi brain trả lời: khi đó brain giữ khóa ghi nên không có `restore` hay `migrate` nào đang thay kho.
- **Mỗi ngày một bản** (`composition/_backup.py`): một luồng riêng trong brain. Không có file trạng thái: tên thư mục cho biết bản gần nhất có từ lúc nào. Việc đổi tên bản cũ cần khóa ghi nên chạy trên luồng chủ; việc xóa hàng nghìn file thì không, để không làm chậm lời gọi.
- **`restore --ssh-key`** (`composition/_restore_signing.py`): dùng lại bản xem trước và đường duyệt có sẵn. Chữ ký gắn với đúng bản sao lưu vừa hiện ra.
- **F107:** chủ dự án chọn cảnh báo trước khi ký, không đổi lược đồ kho. Kho đang dùng không đọc được thì nói rõ là không liệt kê được, không coi là "không có bài nào".

**Đối thủ:** không có đối thủ mới. Ai đọc được `data\backups` thì đã đọc được kho. Khôi phục vẫn cần chữ ký của chủ.

**Cách đã loại:** sao lưu qua đường lệnh của brain (vướng hạn thời gian, thêm một đường gọi và một khóa "đang sao lưu"); ghi trạng thái tạm dừng của bài học vào kho quyền (đổi lược đồ; khu vực này đã qua mốc dừng).

## Bất biến và các chỗ đã soát

1. *Một bản sao lưu hoặc dùng được, hoặc không được coi là bản sao lưu.* Lỗi ở bước nào cũng xóa thư mục; chết giữa chừng thì không có manifest. Đã soát: đếm bản để xóa, bản gần nhất của luồng hằng ngày, `storage.latest_backup` của doctor.
2. *Hai kho trong một lần sao lưu là cùng một thời điểm.* Năm lần không chụp được thì `store_busy`, không ghép đại.
3. *Chủ thấy mọi thứ mình đã bỏ mà sẽ quay lại, trước khi ký.* Bài tạm dừng và bài bị thay thế được liệt kê; bài thu hồi do kho quyền giữ.
4. *Kho quyền chỉ được tin khi còn nguyên.* Hỏng một phần thì coi như không đọc được: người ký lấy từ bản sao lưu, và khôi phục được mà không phải dời file.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: manifest ghi cuối; bản cũ được đổi tên trước khi xóa, lần sau xóa nốt |
| 2. Khôi phục | fixed here: F107. Khôi phục kho quyền vẫn có thể làm sống lại quyền đã thu hồi sau bản sao lưu, như trước; runbook nói rõ |
| 3. Bản cũ | holds: định dạng bản sao lưu không đổi |
| 4. Mọi đường | holds: `--preview`, `--ssh-key`, `--approval-file` dùng chung bản xem trước |
| 5. Đồng thời, tắt máy | holds: hai lần sao lưu cùng lúc ghi vào hai thư mục khác nhau. Luồng hằng ngày không giữ brain lại khi tắt |
| 6. Quyền | holds: chữ ký gắn mã băm của bản sao lưu, kho, loại và `trust_generation` |
| 7. Không rõ thì từ chối | holds: `lessons_in_use_again` là null khi không đọc được, và có lời cảnh báo |
| 8. Dữ liệu rời máy | not applicable: không gửi gì. Bản sao lưu giữ dữ liệu đã hết hạn thêm tối đa khoảng 7 ngày khi chạy hằng ngày; runbook nói rõ |
| 9. Thế giới bên ngoài | holds một phần: cùng ổ đĩa, xem F220 |
| 10. Bằng chứng | holds: test sao lưu một brain thật đang chạy, ký bằng `ssh-keygen` thật, làm hỏng một trang của kho quyền trong test (thử tay từng trang: không lần nào không khôi phục được) |
| 11. Tài liệu | fixed here: runbook, `--help`, danh sách việc hoãn |

`brain backup / design: round 0 (area total: 0)`

## Review lần 1 (Codex) và thử trên Windows

Kết quả trên Windows, 5.800 blob: mỗi bản 112 đến 116 giây, trong đó đọc lại để kiểm là 93 giây, gần hết ở lần mở đầu tiên của file vừa ghi. Có 5 điểm của Codex và 1 lỗi tự tìm thấy (điểm 6).

| | Điểm | Bất biến | Cách sửa |
|---|---|---|---|
| 1 | P1, lấy manifest trước khi kiểm | Một thư mục chỉ được tính là bản sao lưu sau bước kiểm cuối cùng | Bỏ lần đọc lại sau khi ghi manifest. Hai cơ sở dữ liệu được kiểm trước, blob được kiểm lúc chép, manifest là bước cuối. Cũng bỏ luôn phần chậm nhất |
| 2 | P1, kho bị thay giữa lúc chụp | Hai bản trong một cặp đọc từ đúng hai file đang dùng, từ đầu đến cuối | `snapshot_live_db_pair` so danh tính file trước và sau khi chụp; khác thì chụp lại |
| 3 | P1, xóa thư mục chủ tự đổi tên | Brain chỉ xóa thứ do chính nó đặt tên | So khớp cả tên, gồm mã ở cuối |
| 4 | P2, chỉ xem bản `store` | Bản của ngày là đủ cả hai loại | Thiếu hoặc cũ một trong hai thì làm lại cả cặp |
| 5 | P2, lỗi SQLite khi tìm người ký | Không đọc gì trong một bản sao lưu chưa được kiểm | Xem trước (có kiểm bản sao) chạy trước khi tìm người ký; lỗi SQLite thành lỗi thường của lệnh |
| 6 | Gõ nhầm thư mục để lại `policy.db` rỗng, bản tốt bị từ chối | Đọc một bản sao lưu không bao giờ tạo file | `open_immutable` và hai chỗ cùng kiểu trong `open_readonly` mở với `mode=ro` |

**Các chỗ cùng loại đã soát:**

1. `create_store_backup`, `create_policy_backup`, `create_maintenance_backup`: manifest đã là bước cuối; `migrate` kiểm bản sao của mình trước khi đổi kho. Giữa hai manifest của một cặp: nếu dừng ở đó thì chỉ có bản `policy`, nó đã được kiểm và điểm 4 khiến lần sau làm lại cả cặp.
2. Ảnh chụp của doctor dùng chung `snapshot_live_db_pair` nên được sửa cùng. Blob được kiểm theo mã băm nên không lẫn được.
3. `prune_backups` chỉ xóa tên nó vừa đặt. Thư mục `.incomplete` không bao giờ bị xóa.
4. Doctor chỉ xem bản mới nhất, không xem riêng từng loại: giữ nguyên.
5. `revived_lessons` chạy sau khi bản sao đã được kiểm. Khôi phục `store` khi kho quyền hỏng: `--preview` trước đây không nói phải khôi phục `policy` trước, nay nói như `--ssh-key`.
6. Mọi chỗ mở `immutable=1` trong `src` (ba chỗ, cùng `storage/sqlite.py`).

**Thêm mới:** `verify_backup` đọc blob bằng 8 luồng, vì `restore` và doctor vẫn đọc lại (thử riêng trên Windows: 1.000 file mới mất 18 giây với 1 luồng, 3,5 giây với 8 luồng). Thứ tự báo lỗi không đổi.

**Lens cho phần sửa:** 1 fixed here (điểm 1, 4); 2 holds (khôi phục vẫn tự kiểm bản sao); 3 holds (định dạng không đổi); 4 fixed here (`--preview` và `--ssh-key`, điểm 5); 5 fixed here (điểm 2), các luồng đọc kết thúc trong lời gọi; 6 fixed here (người ký chỉ lấy từ bản đã kiểm); 7 fixed here (điểm 3: tên lạ thì để yên); 8 not applicable, không gửi gì; 9 fixed here (điểm 2, 6); 10 holds, đã bỏ thử từng phần sửa 2, 3, 4, 5 và test hỏng theo; test của điểm 6 chỉ hỏng được trên Windows, vì Linux không tạo file; 11 fixed here (F220, runbook, note này).

`brain backup / durable steps: round 1 (area total: 1)`. Không thêm file đánh dấu, khóa hay trạng thái nào.

## Review lần 2 (Codex)

| | Điểm | Bất biến | Xử lý |
|---|---|---|---|
| 1 | P1, `backups` bị thay bằng junction khi brain đang mở | Brain chỉ xóa trong kho của chính nó | `look()` từ chối liên kết ở `backups` và các thư mục cha trước khi tạo, đổi tên hay xóa (lần 3 sửa tiếp) |
| 2 | P1, khôi phục khi brain mở không gắn danh sách bài sống lại vào chữ ký | Chủ ký đúng những gì đã thấy | Không sửa: chưa lệnh nào dùng đường này; ghi ở F220 (6). Đường `--offline` từ chối với `revision_conflict` nếu brain đã mở giữa lúc xem và lúc ký |
| 3 | P2, kho 0 byte cho danh sách rỗng | Không đọc được thì nói không đọc được | Kho đang dùng phải qua `integrity_check` và có bảng `lessons` như bản sao lưu; không thì là null |
| 4 | P2, phần xóa dở không được xóa tiếp khi sao lưu lỗi | Việc xóa đã quyết định không phụ thuộc bản sao mới | Xóa nốt phần dở (lần 3 đổi lại thứ tự); 7 bản mới nhất vẫn được giữ |

**Các chỗ cùng loại đã soát:** `brain backup` chỉ tạo thư mục mới, không xóa; `migrate` kiểm lại cả kho khi mở rồi mới dọn. `live_trust_generation` đã kiểm `integrity_check`. Bản sao lưu có trước khi có bài học thì danh sách rỗng là đúng.

**Lens cho phần sửa:** 1 fixed here (điểm 4); 2, 7 fixed here (điểm 3); 3 holds (kho cũ chưa có bảng `lessons`: có test); 4 holds (`--preview` và `--ssh-key` dùng chung); 5 holds, không thêm khóa; 6 accepted (điểm 2); 8 not applicable; 9 fixed here (điểm 1); 10 holds, mỗi phần sửa có test; 11 fixed here (F220, runbook).

`brain backup / outside world: round 2 (area total: 2)`. Không thêm file đánh dấu, khóa hay trạng thái nào.

## Review lần 3 (Codex)

Hai điểm, đều ở khối `finally` mà lần 2 thêm vào. Bất biến: *mỗi bước đổi tên hay xóa dựa vào một lần kiểm ngay trước nó, và việc dọn phần cũ không phụ thuộc bước nào sau nó.*

- P1: `backups` bị thay bằng junction trong lúc đang sao lưu, rồi sao lưu lỗi: khối `finally` vẫn dọn ở nơi junction trỏ tới.
- P2: bước đổi tên lỗi thì phần xóa dở vẫn không được xóa, và lỗi gốc bị che.

Cách sửa là bỏ `finally` và đổi thứ tự: kiểm liên kết, xóa phần dở, sao lưu, kiểm liên kết lần nữa, đổi tên, xóa. Sao lưu lỗi thì dừng, không đổi tên gì. Các chỗ đã soát: lần xem không cần bản mới thì chỉ cách lần kiểm đầu một lượt liệt kê thư mục. Còn một khe rất ngắn giữa lần kiểm và lần xóa; chấp nhận, vì chỉ chính chủ máy thay được thư mục này.

**Lens:** 1 fixed here (P2); 9 fixed here (P1); 5 holds, không thêm khóa; 10 holds, test thay thư mục trước và trong khi sao lưu; 11 fixed here; 2, 3, 4, 6, 7, 8 không đổi so với lần 2.

`brain backup / outside world: round 3 (area total: 3)`. Bớt một nhánh, không thêm trạng thái nào.

## Review lần 4 (Codex)

Hai điểm, ở thứ tự mới của lần 3. Bất biến: *dọn bản cũ không bao giờ cản việc tạo bản mới, và mỗi bước đổi tên hay xóa tự kiểm đường dẫn của nó.*

- P1: phần xóa dở có file đang mở thì bước dọn đầu tiên báo lỗi, và không có bản mới nào.
- P1: `backups` bị thay bằng junction trong lúc dọn, khi không cần tạo bản mới: lần kiểm thứ hai bị bỏ qua.

Cách sửa: một hàm `_clean` (kiểm liên kết, rồi xóa; xóa lỗi thì ghi log và để lần sau) dùng ở đầu và cuối; bước đổi tên tự kiểm liên kết ngay trước khi làm. `delete_set_aside` gặp một thư mục không xóa được thì vẫn xóa các thư mục khác. Các chỗ đã soát: `prune_backups` của `migrate` chạy khi brain đóng và vẫn báo lỗi như trước; tạo bản mới lỗi thì bản cũ không bị đổi tên.

**Chấp nhận:** giữa lần kiểm và lần xóa luôn còn một khe rất ngắn. Chỉ chính chủ máy thay được thư mục này, nên không vá tiếp (F220 (7)).

**Lens:** 1, 4 fixed here; 9 fixed here, phần còn lại chấp nhận; 5 holds, không thêm khóa; 7 holds, lỗi dọn được ghi log; 10 holds, test cho từng điểm và cho việc dọn nốt ở lần sau; 11 fixed here; 2, 3, 6, 8 không đổi.

`brain backup / outside world: round 4 (area total: 4)`. Không thêm file đánh dấu, khóa hay trạng thái nào. Lần sau là mốc dừng: không vá tiếp, chủ dự án chọn.

## Đo

Kho tạm 5.800 blob trên Linux: 1,9 đến 2,2 giây, trong lúc đó mọi lời gọi `get_health` đều trả lời, chậm nhất 0,3 giây. Trên Windows trước review lần 1: 112 đến 116 giây, không lời gọi nào hỏng, chậm nhất 1,34 giây (ngoài lúc sao lưu: 0,97 giây). Sau khi sửa: lần đầu 111 giây, các lần sau 18,7 giây; khi có lời gọi liên tục 26,5 giây, 27 lời gọi, không lời gọi nào hỏng, chậm nhất 1,23 giây. Lần đầu chậm vì Windows giữ lại lần mở đầu tiên của từng blob, nhiều khả năng do Defender quét. Khôi phục kho: 15,6 giây trước khi hỏi passphrase, 26,9 giây sau đó.
