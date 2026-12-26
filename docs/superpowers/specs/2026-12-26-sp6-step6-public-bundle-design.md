# SP6 bước 6: mở khóa sau khôi phục thảm họa (F108) và gói skill công khai

Trạng thái: phần A đã có mã, chưa review mã; phần B đã có mã và test, chưa review mã. Codex REJECT bản đầu (90e1fdaf) với 12 điểm; bản này trả lời ở mục D, và 5 điểm của vòng 2 ở mục E. Chủ dự án chọn giấy phép **MIT** cho mã nguồn và gói skill ngày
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

- `brain recover --profile P` hiện **một bản kê**: mọi phiên bản skill và mọi bài học trong kho chính, không phân biệt chủ hay trạng thái.
  Bản kê chia bốn nhóm, và chữ ký phủ đúng bốn nhóm đó. Nhóm được tính bằng đúng phép quyết định việc phục vụ (`ServingRule` cho bài học, digest cho skill):
  - **có thể được dùng lại**: ngay sau khi mở khóa, ở nơi hợp điều kiện của nó (điều kiện của bài học tùy task hỏi, nên không tính ở đây), gồm skill `active` và `dormant`, bài học `active` và `candidate`;
  - **chưa hoạt động nhưng có thể sau này**: `pending_approval`, `suspended` và tương tự, bài đã bị báo sai, và bài `candidate` cùng câu chữ với một bài bị thu hồi;
  - **vẫn bị chặn**: brain còn giữ bản ghi thu hồi hay cách ly, hoặc chính bản kê này cách ly. Nhóm này giữ nguyên lệnh chặn, không được tính là đã xác nhận.
  - **sẽ bị bỏ khi ký**: mục được nêu ở `--drop`, mọi skill có cùng nội dung với nó, và bài học không đọc được câu chữ, dù đã xóa hay bị mất. Một bài như vậy không thể được xác nhận, vì câu chữ có thể trở lại sau khi ký mà chủ chưa từng thấy.
  Mỗi dòng có tên hoặc câu chính, ID, phiên bản, trạng thái, và digest của từng file. Không có khóa thì báo không có gì phải làm.
- `brain recover --profile P --ssh-key K [--drop ID ...] [--quarantine DIGEST ...]` ký **một lần** cho cả bản kê.
  - `--drop ID` thu hồi **mọi phiên bản** của skill đó, hoặc bài học đó. Mỗi lệnh nêu được tối đa 1.024 mục, như mọi danh sách gửi tới daemon. Danh sách trả về đi theo trang, không quá 1.024 dòng và 800.000 byte một trang.
  - `--quarantine DIGEST` cách ly lại một file. Bản kê hiện mọi skill và bài học dùng file đó. Hàm hiện có đã hỗ trợ việc này.
  - Không nêu gì thì hai nhóm đầu được xác nhận. ID hay digest không có trong bản kê thì từ chối.
- Bản kê là của cả kho, nên chỉ chủ của kho chạy được; người khác bị từ chối trước khi thấy nội dung.
- `brain doctor` nêu khóa đang bật và tên lệnh.

### A3. Cơ chế

- Mở rộng `reconcile_skill_blocks`, không viết đường thứ hai. Bản kê được ký thêm phần bài học, mỗi mục ghim
  `(lesson_id, revision_epoch, revision, digest)`. Bản kê không có phần bài học bị từ chối.
- Phần hiện ra và phần được ký dựng từ **cùng một hàm** đọc kho chính. Hàm đó chạy lại lúc commit, ngay trước khi lấy khóa ghi, trên cùng luồng là luồng duy nhất ghi kho chính. Dưới khóa, cửa ở kho policy đối chiếu lại tập phiên bản skill và digest của chúng, và mọi cột của bài học mà chữ ký dựa vào.
- Cửa đó tự kiểm từng câu trả lời về bài học: `blocked` phải có cách ly, `confirmed` phải đọc được và không bị thu hồi hay cách ly. `text_key` nằm trong bản được ký, và khóa đã ghi ở kho chính thì không bao giờ được tính lại.
- Giới hạn: với bài cũ chưa có `text_key`, cửa không tự tính lại khóa từ nội dung; nó tin hàm dựng bản kê, vốn nằm cùng tiến trình.
- Dòng thu hồi bài học lấy đủ `owner_id` và `text_key` từ chính bản đọc dưới khóa. `text_key` rỗng (dòng cũ hơn v16) thì được tính lại từ nội dung;
  không đọc được nội dung thì bài đó không phục vụ được, và vẫn được thu hồi với khóa chữ là digest nội dung.
- Ghi thu hồi, cách ly và gỡ khóa trong **một** transaction của policy store. Kho chính không bị ghi.
- `policy_revision()` chỉ đếm vài loại bản ghi, nên không dùng nó làm bằng chứng rằng danh sách chặn chưa đổi: danh sách đó được đọc lại
  trong transaction và phải khớp nhóm "vẫn bị chặn" đã ký.
- **Lệnh ký tự hiện bản kê của chính nó** rồi mới xin chữ ký, đúng như `brain skill import` hôm nay: daemon trả bản kê cùng thông điệp cần ký, lệnh in ra cả bản kê
  lẫn từng quyết định, và chữ ký ghim digest của đúng bản vừa in. Lần chạy chỉ xem trước đó là để tham khảo, không mang quyền gì.
- Kho chính đổi giữa lúc in và lúc commit thì chữ ký không khớp và phải chạy lại lệnh.
- Mọi `active` trong khi khóa bật vẫn bị từ chối (F109), không đổi.

### A4. Giới hạn nói thẳng

Brain không biết đã mất bản ghi nào. Nó chỉ bảo đảm rằng không thứ gì hoạt động lại mà chủ chưa thấy tên trong danh sách đã ký.

## B. Gói skill công khai

### B1. Quyết định làm phép này nhỏ lại

1. **Lọc là từ chối, không phải sửa.** Skill có bí mật, đường dẫn máy, tên dự án hay định danh nội bộ thì không xuất được, và lệnh nêu
   lý do. Bytes xuất ra **bằng đúng** bytes trong kho. Muốn xuất thì sửa skill thành bản mới rồi xuất bản đó.
2. **Không có trạng thái "đang xuất".** Hồ sơ xuất được ghi một lần, trước khi gói được trả, và không bao giờ đổi. Ghi rồi thì coi
   như **có thể đã xuất** mãi mãi. Crash sau đó không cần dọn. Chạy lại là một lần xuất mới, cần chữ ký mới.
3. **Brain không tải gói lên mạng.** Lệnh ghi một file trên máy chủ dự án; chủ tự đẩy lên kho công khai.
4. **Xem trước không phải là xuất.** Chủ xem nội dung skill của chính mình, trên máy mình, qua kênh operator đã xác thực, giống `brain review`.
   Lời hứa "không có gói nào ra trước hồ sơ" nói về file gói, thứ chỉ lệnh đã ký mới tạo. Brain không ngăn được chủ tự chép chữ trên màn hình.

### B2. Hành vi

- `brain skill publish --profile P --to <https://...> <skill_id>...` hiện toàn văn từng file của skill dưới dạng chữ, những gì manifest sẽ nói, lý do bị chặn của từng
  skill, danh sách thu hồi sẽ kèm. Không ghi gì.
- Thêm `--ssh-key K --out FILE.zip`: ký một lần (action `skill_publish`, rủi ro cao), rồi ghi **một file zip**, tạo với điều kiện file chưa tồn tại.
  Lệnh từ chối sớm nếu file đã có, và bước tạo độc quyền lúc ghi mới là bước quyết định. Ghi hỏng thì chạy lại từ đầu.
- Trước khi ký, lệnh hiện câu: *"Tôi có quyền phân phối từng file dưới đây theo giấy phép ghi cạnh nó."* Câu này nằm trong bản được ký.
- Danh sách skill rỗng được phép khi có mục thu hồi.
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
tiêu đề; hai skill trùng tên thì từ chối, và hai file có tên chỉ khác chữ hoa chữ thường cũng vậy. Tối đa 20 skill và 1.000 file, dưới trần
1.024 digest của một chữ ký. Tối đa 1.024 định danh **từng phát hành, cộng với gói này**, vì một lần khai `--published`
sau sự cố phải nêu được hết; vượt thì từ chối trước khi ký.

### B4. Kiểm từng skill, lúc hiện và lặp lại lúc commit

| Kiểm | Bị chặn khi |
|---|---|
| Phạm vi, trạng thái | Không phải `owner` và `active`, hoặc không phải bản đang phục vụ |
| Khóa khôi phục | Khóa còn bật: từ chối cả lệnh |
| Thu hồi, cách ly | Skill nằm trong **tập skill bị chặn** ở B5, hoặc closure hay file nào của bản này bị cách ly |
| Nguồn gốc | Hàm nguồn gốc ở B4a trả "không rõ" hoặc "bị hạn chế" |
| Quyền phân phối | Skill nhập: thiếu `LICENSE.txt` hay `ORIGIN.json`, hoặc giấy phép không phải MIT hay Apache-2.0; hai file đó đi cùng gói, và `text_digest` trong `ORIGIN.json` phải đúng với `SKILL.md`. Skill do agent ghi mà có file tên `LICENSE.txt` hay `ORIGIN.json`: bị chặn, vì gói gán nghĩa cho đúng hai tên đó. Mọi file khác được phát hành theo MIT như dòng in ngay trên nó; một câu trái lại viết trong file là điều người ký phải đọc. Skill do agent ghi mà tổ tiên là skill nhập: bị chặn ở bản đầu (`derived_from_third_party`). Mọi trường hợp đều cần câu xác nhận quyền ở B2: nhãn `agent_reported` chỉ nói ai gửi, không chứng minh quyền |
| Nội dung | Có dấu hiệu ở một trong hai phép kiểm nêu ngay dưới bảng, trong bất kỳ file nào hay trường nào của manifest, kể cả `recipient` |
| Script | Skill có script hay file nhị phân: bị chặn ở bản đầu |

Skill nhập không được miễn. Phép kiểm chia hai loại:

- **Bắt buộc, không ngoại lệ, trên mọi trường và mọi file:** bộ lọc bí mật; tên, đường dẫn và ID của **mọi** repo và checkout mà policy store còn ghi, kể cả
  đã ngắt; và mọi chuỗi có dạng ID của brain (UUID, có hay không có gạch nối), dù brain còn nhận ra nó hay không. Tên công khai dựng từ tiêu đề
  cũng là một trường: nó được so với tên nội bộ sau khi cả hai cùng qua phép dựng tên. Mỗi chỗ được xét cả dạng viết lẫn dạng đã đọc
  (`\n`, `\u0020`, `%20`), vì tên đứng sau dấu thoát không còn là một từ riêng.
- **Mẫu chung của P1 đến P5:** áp cho mọi chỗ trừ hai trường ghi công là `source` và văn bản giấy phép, vì địa chỉ và email tác giả là nội dung hợp lệ ở đó.
  Đổi lại, `source` và `recipient` phải là `https://` tới một tên máy công cộng (không phải số IP, dù viết cách nào), không có tên đăng nhập, tham số `?` hay phần `#`.
  Nơi nhận cũng qua mẫu chung. Chỉ đúng giá trị của trường `source` được miễn; cùng chuỗi đó ở trường khác vẫn bị kiểm.

### B4a. Một hàm nguồn gốc

`has_restricted_skill_lineage` chưa đủ: nó chỉ lấy skill cha ở phạm vi dự án, và bỏ qua dòng ghi nhận đọc không được. Hàm mới bọc nó và thêm:

- mỗi phiên bản do agent ghi trong chuỗi tổ tiên phải có đúng dòng ghi nhận lúc gửi (`skill_submission_outcomes`) hoặc bản ghi gộp đã duyệt.
  Không có, đọc không được, hay thiếu bằng chứng: **không rõ**;
- lineage của task đã gửi nó (`p_task_lineage_sources`) được gộp vào; task có dấu nguồn không rõ: **không rõ**;
- mọi nguồn phải đọc lại được: repo còn đó, đúng chủ, nguồn không bị cách ly hay xóa. Nguồn là bài học thì nội dung phải còn đọc được; bài bị báo sai không chặn;
- cờ `provider_egress` của repo **không** được hỏi (sửa khi viết mã). Cờ đó nói về thứ brain tự gửi đi; ở đây chủ đọc từng byte và ký cho đúng một nơi nhận. Trong mã cờ này
  mặc định tắt và chưa có lệnh nào bật, nên hỏi nó thì không skill nào do agent viết xuất được (F193);
- skill nhập kết thúc chuỗi: nguồn là `ORIGIN.json` mà chủ đã ký lúc nhập.

Không rõ thì chặn. Lệnh nêu nguồn nào chặn, chỉ trên máy của chủ.

### B5. Hồ sơ xuất và thu hồi

- Policy store thêm hai bảng chỉ thêm dòng:
  - `skill_exports`: `export_id`, `owner_id`, `approval_id`, `recipient`, **bytes của manifest**, `exported_at`; và mỗi file một dòng con với
    `public_id`, ref đầy đủ của skill, tên file, digest;
  - `public_skill_revocations`: `(owner_id, public_id)`. Một `public_id` đã vào đây thì không bao giờ ra.
- Tăng version policy và store theo cặp, với `min_reader` mới, để binary cũ không mở và không khôi phục đè được.
- **Tập skill bị chặn** được tính ở một chỗ, và dùng cho cả hai việc: từ chối xuất và dựng `revoked`. Một skill bị chặn khi có bất kỳ phiên bản nào
  bị thu hồi, hoặc closure hay file của bất kỳ phiên bản nào còn biết tới (trong kho chính hoặc trong hồ sơ xuất) bị cách ly, hoặc có `public_id` đã xuất nằm trong
  `public_skill_revocations`. Khi đó mọi
  bản đã xuất của skill vào `revoked`, và mọi bản của nó thôi không xuất được, kể cả bản đã bỏ file bị cách ly (đúng câu chữ 8.7). `revoked` là
  hợp của phép tính này và bảng trên, cho mọi nơi nhận. Ngoài ra, một bản có đúng `public_id` nằm trong `revoked` luôn bị từ chối, dù có hồ sơ hay không.
- **Thứ được ký là một bản riêng, không phải manifest.** Bản riêng gồm: ref đầy đủ của từng skill theo thứ tự, `restore_epoch`, nơi nhận, digest
  của manifest, digest từng file, câu xác nhận quyền. Hai phiên bản khác nhau có cùng bytes vì vậy không dùng chung chữ ký được.
- Lúc commit daemon dựng lại bản riêng từ kho hiện hành, tính lại mọi phép kiểm ở B4 và tập skill bị chặn **trong transaction** ghi policy store, dưới khóa ghi
  kho chính. Khác một byte thì từ chối. Tiêu chữ ký, ghi hồ sơ và ghi thêm `revoked` vào bảng thu hồi công khai là một transaction. Chỉ sau commit daemon mới trả các
  file để dựng gói. `created_at` lấy lúc cấp nonce và nằm trong bản được ký.

### B6. Khôi phục

- **Đọc được policy store đang sống:** cả hai bảng được mang sang. Khôi phục kiểu này có thể bỏ lệnh cách ly, và đó là điều chủ đã thấy và ký. Vì vậy, trước khi
  bỏ, bản đang dựng nhận thêm mọi `public_id` mà kho đang sống coi là bị thu hồi. Skill có thể được phục vụ lại trong nhà, nhưng bản đã xuất vẫn nằm trong `revoked`.
- **Không đọc được:** khóa ở phần A chặn xuất. `brain recover` khi đó đòi thêm đúng một trong hai: `--published <manifest.json>` (lặp lại được) hoặc
  `--nothing-published`. Lựa chọn nằm trong bản được ký.
- **Mọi `public_id` có trong các manifest đó, dù ở phần skill hay phần `revoked`, vào bảng thu hồi công khai.** Brain không dựng lại hồ sơ và không đoán skill nào là gốc.
  Các bản đã phát hành trước thảm họa vì vậy được báo là đã rút, và muốn phát hành lại thì cần một bản có nội dung mới. Đây là cái giá có chủ ý: việc này chỉ xảy ra khi mất
  hẳn policy store, còn mọi cách ghép lại theo digest đều có thứ tự khôi phục làm nó ghép sai.
- Skill từng bị thu hồi mà bản ghi đã mất thì hiện trong bản kê ở A2. Chủ xác nhận nó là một quyết định mới, đã ký; `public_id` cũ vẫn ở trong `revoked`.
- **Giới hạn:** kho chính bị khôi phục về trước một phiên bản **chưa từng xuất** thì brain không còn biết phiên bản đó dùng file bị cách ly nào, nên skill có thể xuất lại được.
  Phiên bản đã xuất thì luôn còn trong hồ sơ.
- **Giới hạn:** sau khi mất hết hồ sơ, brain không chứng minh được chủ đã đưa đủ manifest, kể cả gói đã ghi hồ sơ rồi crash. Lệnh nói rõ điều này trước khi ký.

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
- Cả hai: khôi phục từng kho, cả hai kho theo hai thứ tự, và lặp lại hai lần; mỗi lần có một skill đã xuất rồi bị thu hồi, một bị cách ly qua file
  đính kèm, và một không bị gì (vẫn xuất được, không bị liệt kê).
- B: toàn bộ kịch bản 104; cách ly file, khôi phục policy đọc được, `revoked` vẫn có; hai skill cùng bytes; mất hẳn policy store rồi khôi phục kho chính hai lần, không định danh đã phát hành nào rời `revoked`; skill nhập có đường dẫn máy trong phần sửa đổi bị chặn; gói xuất ra không chứa định danh nội bộ nào của kho; crash ngay sau commit thì lần sau vẫn liệt kê khi thu hồi;
  skill nhập giữ nguyên giấy phép; mọi dòng ở bảng B4.

## D. Trả lời Codex vòng 1

Khu vực `public bundle` và `disaster recovery`, vòng 1. Mỗi điểm là một quy tắc, không phải một ví dụ.

| Điểm | Quy tắc bị vi phạm | Chỗ sửa | Nơi khác cùng quy tắc đã soát |
|---|---|---|---|
| B1 | Đã phải báo thu hồi công khai thì không khôi phục nào được xóa nghĩa vụ đó | B5 bảng thu hồi công khai, B6 | Thu hồi skill và bài học vốn đã được mang sang; tombstone không đưa `public_id` vào danh sách nhưng chặn xuất qua B4a |
| B2 | Khôi phục phải giữ mọi định danh có thể đã ra ngoài, và không đoán bản gốc | B6, cách làm ở mục E | Mục chỉ có trong `revoked`; manifest trùng |
| B3 | File gói không được có trước hồ sơ | B1.4: nói rõ xem trước là xem tại máy. Không đổi cơ chế | Lệnh `get_artifact` và `brain review` cũng cho xem như vậy |
| B4 | Mọi trường ra ngoài qua cùng một phép lọc, bất kể nguồn | B4, đoạn "không được miễn". Câu giải thích cũ về lúc nhập là sai và đã bỏ | `recipient`, tên, tóm tắt, tên file |
| B5 | Thứ được duyệt phải là đúng phiên bản sẽ xuất | B5 bản riêng được ký | Bản kê của phần A đã ghim ref đầy đủ |
| B6 | Không rõ nguồn thì không ra ngoài | B4a | Phép thăng hạng lên `owner` dùng hàm cũ: không đổi ở bước này, ghi thành việc hoãn F189 |
| H1 | Thứ hiện ra và thứ được ký là một tập | A2, A3 | `dormant`, bài `candidate`, chủ khác, mục còn bị chặn |
| H2 | Cách ly theo bytes khác thu hồi theo phiên bản | A2 `--quarantine`, A3 `text_key` | Sản phẩm hôm nay chưa có lệnh nào tạo cách ly; chỉ hàm nội bộ |
| H3 | Một tập chặn cho cả từ chối và liệt kê | B5 tập skill bị chặn | Gói chỉ để báo thu hồi |
| H4 | Quyền phân phối phải được khẳng định | B2 câu xác nhận trong bản được ký | File đính kèm do agent đưa |
| M1 | Hồ sơ phải dựng lại được điều đã công bố | B5 lưu bytes manifest và `owner_id` | Hồ sơ dựng lại ở B6 |
| M2 | Chỉ ghi vào đích vừa tạo | B2 một file zip, tạo độc quyền | Tên file khác nhau chỉ ở chữ hoa |

| Lens | Kết quả |
|---|---|
| 1 Crash giữa hai bước | Sửa: một transaction, rồi mới trả file; không có trạng thái dở |
| 2 Khôi phục | Sửa: B1, B2 |
| 3 Binary cũ | Đúng: tăng version theo cặp |
| 4 Mọi đường | Sửa: B4, H1, H3 |
| 5 Đồng thời | Sửa: tính lại dưới khóa, M2 |
| 6 Thẩm quyền | Sửa: B5, H4; bản kê cả kho cần chủ của kho |
| 7 Không rõ, vượt trần | Sửa: B4a, trần 20 skill và 1.000 file |
| 8 Cái gì đã ra ngoài | Sửa: B1.4, B4 |
| 9 Thế giới ngoài daemon | Sửa: M2 |
| 10 Bằng chứng | Sửa: phần kiểm thử có cặp dương cho mỗi cặp âm |
| 11 Tài liệu | Đặc tả 8.7 sẽ được sửa cùng PR B: thêm bảng thu hồi công khai và quy tắc dựng lại hồ sơ |

## E. Trả lời Codex vòng 2

`public bundle`: vòng 2. `disaster recovery`: vòng 2.

| Điểm | Quy tắc bị vi phạm | Cách sửa | Nơi khác cùng quy tắc |
|---|---|---|---|
| R1, R2 | Dựng lại quan hệ giữa định danh công khai và skill sau khi mất hồ sơ không bao giờ chắc chắn | **Bỏ hẳn phép ghép.** B6: mọi định danh đã phát hành thành đã rút. Không còn gì phải ghép lại khi kho chính đổi lần nữa | Khôi phục đọc được: hồ sơ thật được mang sang, không cần ghép |
| R3 | Chỉ được ký đúng bản đã in ra | A3: lệnh ký tự in bản kê của nó | `publish` theo cùng cách; `skill import` đã làm vậy |
| R4 | Dấu vết nội bộ không được miễn ở trường nào | B4: tách phép kiểm bắt buộc khỏi mẫu chung; cấm `?` và `#` trong địa chỉ | `recipient`, `ORIGIN.json`, repo đã ngắt |
| R5 | Một quy tắc chặn ở cấp skill cho mọi phiên bản | B5: tính trên mọi phiên bản còn biết; giới hạn sau khôi phục được nói rõ ở B6 | Bản `pending`, `dormant` |

Lens: 2 và 6 sửa ở R1 đến R3, bằng cách bớt cơ chế; 4, 8 và 11 sửa ở R4 và R5. Các lens khác không đổi so với mục D. Dòng B2 của mục D được thay bằng dòng R1, R2 ở đây.
