# SP6 bước 6: mở khóa sau khôi phục thảm họa (F108) và gói skill công khai

Trạng thái: bản thiết kế, chưa có mã, chưa review. Chủ dự án chọn giấy phép **MIT** cho mã nguồn và gói skill ngày
2026-12-26 18:51 (+07), đóng O1. Đặc tả gốc: mục 8.7 "Xuất gói công khai", 5.7, 14.2, kịch bản 104.

Bước này là hai phần, làm theo thứ tự. Phần A phải xong trước vì phần B dùng lại đúng cửa đó khi mất hồ sơ xuất.

## A. `brain recover`: mở khóa sau khi policy store được khôi phục mà không đọc được bản đang sống

### A1. Có thật hôm nay

- Khi khôi phục policy store mà không đọc được bản đang sống, danh sách thu hồi và cách ly có thể thiếu. Brain đặt khóa
  `skill_block_reconcile_locks`, và mọi skill lẫn bài học ngừng được phục vụ. Không có lệnh nào gỡ khóa.
- `reconcile_skill_blocks` đã kiểm đủ phần skill: phân loại 100% phiên bản trong kho chính, ghim `restore_epoch`,
  `policy_revision`, `trust_generation`, giữ khóa ghi kho chính tới lúc commit. Nó không xét bài học.
- `recover_lesson_revocations` đã lấy lại các bài học mà kho chính biết là đã thu hồi. Còn lọt: tiến trình chết giữa hai kho, và
  kho chính cũng hỏng hoặc bị khôi phục về bản cũ. Từ bước 4, bài học được phục vụ không cần chữ ký, nên bài lọt sẽ tự hoạt động lại.

### A2. Hành vi

- `brain recover --profile P` hiện mọi skill và bài học **sẽ được phục vụ lại** nếu mở khóa: tên hoặc câu chính, ID, trạng thái.
  Các bản đã bị thu hồi hay cách ly được đếm riêng. Lệnh này chỉ đọc. Không có khóa thì báo không có gì phải làm.
- `brain recover --profile P --ssh-key K [--drop ID ...]` ký **một lần** cho cả danh sách. Mục được nêu trong `--drop` bị thu hồi,
  phần còn lại được xác nhận. ID không có trong danh sách thì từ chối.
- Không có cách ly bằng lệnh này: với chủ, bỏ một skill hay bài học là một việc, và thu hồi đã đủ để ngừng phục vụ.
- `brain doctor` nêu khóa đang bật và tên lệnh.

### A3. Cơ chế

- Mở rộng `reconcile_skill_blocks`, không viết đường thứ hai. Bản kê được ký thêm phần bài học: mọi bài học của kho chính, không
  phân biệt chủ, chia hết vào `thu hồi` và `xác nhận`. Mỗi mục ghim `(lesson_id, revision_epoch, revision, digest)`.
- Bản kê cũ không có phần bài học bị từ chối, nên không thể mở khóa mà quên bài học.
- Ghi thu hồi bài học, thu hồi skill và gỡ khóa trong **một** transaction của policy store. Kho chính không bị ghi: mọi đường phục vụ đã
  hỏi policy store trước.
- Kho chính đổi giữa lúc hiện và lúc ký, kể cả thêm một bài học mới, thì chữ ký không khớp và phải chạy lại lệnh.
- Mọi `active` trong khi khóa bật vẫn bị từ chối (F109), không đổi.

### A4. Giới hạn nói thẳng

Brain không biết đã mất bản ghi nào. Nó chỉ bảo đảm rằng không thứ gì hoạt động lại mà chủ chưa thấy tên trong danh sách đã ký.

## B. Gói skill công khai

### B1. Quyết định làm phép này nhỏ lại

1. **Lọc là từ chối, không phải sửa.** Skill có bí mật, đường dẫn máy, tên dự án hay định danh nội bộ thì không xuất được, và lệnh nêu
   lý do. Bytes xuất ra vì vậy **bằng đúng** bytes trong kho. Ánh xạ "digest nguồn sang digest đã xuất" mà đặc tả đòi trở thành
   ánh xạ đồng nhất, vẫn được ghi theo từng resource. Muốn xuất thì sửa skill thành bản mới rồi xuất bản đó.
2. **Không có trạng thái "đang xuất".** Hồ sơ xuất được ghi một lần, trước khi bytes rời daemon, và không bao giờ đổi. Ghi rồi thì coi
   như **có thể đã xuất** mãi mãi. Crash sau đó không cần dọn. Chạy lại là một lần xuất mới, cần chữ ký mới.
3. **Brain không tải gói lên mạng.** Lệnh ghi một thư mục mới trên máy chủ dự án; chủ tự đẩy lên kho công khai.

### B2. Hành vi

- `brain skill publish --profile P --to <https://...> <skill_id>...` chỉ hiện: manifest, bytes, lý do bị chặn của từng skill, danh sách
  thu hồi sẽ kèm. Không ghi gì.
- Thêm `--ssh-key K --out DIR`: ký một lần (action `skill_publish`, rủi ro cao), rồi ghi gói. `DIR` phải tuyệt đối và chưa tồn tại;
  kiểm trước khi xin chữ ký.
- Danh sách skill rỗng được phép khi có mục thu hồi: đó là cách phát hành một bản chỉ để báo thu hồi.
- Mỗi gói là trọn vẹn những skill được nêu; brain không tự thêm skill từ lần trước.

### B3. Nội dung gói

```
manifest.json
LICENSE                     MIT, cho phần của chủ dự án
skills/<tên>/SKILL.md
skills/<tên>/<resource>
```

`manifest.json` là JSON chuẩn tắc:

- `format: 1`, `recipient`, `created_at`;
- mỗi skill: `public_id` (`<tên>@<digest của skill>`), `name`, `summary`, `license`, `files` gồm tên và digest từng file;
- `revoked`: danh sách `public_id`.

Không có `skill_id`, `revision_epoch`, task, repo, checkout, owner hay đường dẫn. Tên công khai là `[a-z0-9-]`, tối đa 64 ký tự, dựng từ
tiêu đề; hai skill trùng tên trong một gói thì từ chối.

### B4. Kiểm từng skill, lúc hiện và lặp lại lúc commit

| Kiểm | Bị chặn khi |
|---|---|
| Phạm vi, trạng thái | Không phải `owner` và `active`, hoặc không phải bản đang phục vụ |
| Khóa khôi phục | Khóa còn bật: từ chối cả lệnh |
| Thu hồi, cách ly | Bản đó, hoặc digest của bất kỳ resource nào |
| Lineage | `has_restricted_skill_lineage`: nguồn không rõ hoặc bị hạn chế |
| Quyền phân phối | Skill nhập: phải có `LICENSE.txt` và `ORIGIN.json`, giấy phép MIT hoặc Apache-2.0; hai file đó đi cùng gói. Skill do agent ghi: của chủ, theo MIT. Skill do agent ghi mà tổ tiên là skill nhập: bị chặn ở bản đầu (`derived_from_third_party`) |
| Nội dung | Bộ lọc bí mật, và P1 đến P5 với tên repo, checkout và định danh nội bộ của mọi dự án đang nối |
| Script | Skill có script hay file nhị phân: bị chặn ở bản đầu |

Kết quả P1 đến P5 của skill nhập chỉ là cảnh báo, như lúc nhập: địa chỉ nguồn và tên tác giả luôn khớp mẫu.

### B5. Hồ sơ xuất và thu hồi

- Policy store thêm bảng `skill_exports`, chỉ thêm dòng: `export_id`, `approval_id`, `recipient`, `manifest_digest`, `exported_at`, và mỗi
  resource một dòng với `public_id`, ref đầy đủ của skill, digest. Tăng version policy và store như các bước trước, để
  binary cũ không mở và không khôi phục đè được.
- Tiêu chữ ký và ghi hồ sơ trong một transaction. Chỉ sau khi commit daemon mới trả bytes.
- `revoked` là phép tính, không lưu: mọi `public_id` trong hồ sơ của cùng chủ mà `skill_id` có bản nào bị thu hồi, hoặc có resource nào
  bị cách ly. Tính cho mọi nơi nhận. Không đọc kho chính, nên khôi phục kho chính không làm mất mục nào.
- Lúc commit daemon dựng lại toàn bộ manifest từ kho hiện hành. Khác bản đã ký một byte thì từ chối: một phép so phủ cả resource bị
  thay, skill mới bị cách ly và danh sách thu hồi đã đổi. `created_at` lấy từ lúc cấp nonce và nằm trong bản được ký.

### B6. Khôi phục

- Khôi phục policy store khi đọc được bản đang sống: hồ sơ được mang sang, như các bảng thu hồi.
- Không đọc được: khóa ở phần A chặn xuất. `brain recover` khi đó đòi thêm đúng một trong hai: `--published <manifest.json>` (lặp lại
  được, cho mọi gói đã phát hành) hoặc `--nothing-published`. Hồ sơ được dựng lại từ manifest, vì bytes xuất bằng bytes trong kho:
  digest của skill trong `public_id` khớp với phiên bản trong kho chính. `public_id` nào kho chính không còn thì được ghi là đã xuất
  và **đã thu hồi**, vì từ đó brain không theo dõi được nó nữa.
- Lựa chọn này nằm trong bản được ký, nên hồ sơ mất không thể bị bỏ qua im lặng.

### B7. Kẻ đối đầu và phần không làm

- Phòng: nhầm lẫn của chủ, nội dung lạ trong skill do agent viết, crash, khôi phục. Không phòng người đã có quyền ghi vào máy hay sửa gói
  sau khi nó rời brain. Digest trong manifest cho người nhận kiểm gói nguyên vẹn, không chứng minh ai phát hành.
- Không ký gói, không tải lên, không có chế độ cập nhật gói đã phát hành, không lấy lại được bytes đã phát hành.
- Bộ lọc bí mật vẫn là phép cố gắng hết sức. Vì vậy lệnh luôn hiện toàn văn trước khi ký.

## C. Thứ tự làm và kiểm thử

1. PR A: `brain recover`, phần bài học, doctor, runbook. Đóng F108.
2. PR B: `LICENSE`, bảng `skill_exports`, `brain skill publish`, phần `--published` của `brain recover`.

Mỗi lệnh chạy thật qua `serve` và dòng lệnh thật trên bản sao kho trước khi xin merge. Mỗi kịch bản có cặp âm và dương:

- A: bài học thu hồi mà chỉ policy store cũ biết không hoạt động lại sau khi bị `--drop`, còn bài được xác nhận thì có; thiếu phần bài học thì từ
  chối; bài học thêm vào giữa lúc hiện và ký thì từ chối; khôi phục thảm họa lần hai khóa lại.
- B: toàn bộ kịch bản 104; gói xuất ra không chứa định danh nội bộ nào của kho; crash ngay sau commit thì lần sau vẫn liệt kê khi thu hồi;
  skill nhập giữ nguyên giấy phép; mọi dòng ở bảng B4.
