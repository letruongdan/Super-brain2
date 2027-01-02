# Đợt 4 sau SP7: báo cáo và doctor

Gồm F201, F9 (phần skill), F83, F96, F117, F227 và phần đối chiếu W10 đến W12. Kế hoạch: [mục 0](../superpowers/plans/2027-01-02-post-sp7.md).

**Chủ chọn ngày 2027-01-02** cho F96, F117, F227 (khu vực `doctor privacy rescan` đã qua mốc dừng): mỗi lần quét đọc một phần khác của kho, nhật ký luôn được đọc, mã do brain tạo không bị coi là bí mật, không lưu thêm trạng thái. Chỉ làm đúng thiết kế này.

**Chủ chọn cùng ngày** cho F146 và F154 (phần đọc mã thoát đã qua mốc dừng): "Sửa cả hai chỗ". Sự kiện mới thu giữ đường dẫn và tên thường; hiểu thêm kết quả PowerShell và kết quả dài.

**Đối thủ:** không có. Doctor giúp chủ thấy lỗi của chính brain. Người đã ghi được vào kho thì có cùng quyền với brain, nên không có lớp chống họ giấu dữ liệu.

Số lượt: `doctor privacy rescan` (thiết kế mới): 1. `doctor skill status`, `outcome next step`, `doctor layer 2`, `command exit code`: 1 mỗi khu vực.

## Từng mã

| Mã | Bất biến | Cách sửa |
|---|---|---|
| F201 | Câu trả lời cho agent nêu bước còn thiếu khi việc nó báo xong vẫn đang mở | `record_outcome` với `success` trả `next_step` khi sổ của việc đó còn mở và chính công cụ gọi đang giữ. Brain không tự đóng |
| F9 | Mục kiểm tra chỉ PASS khi đã thật sự kiểm | `skill.status` đọc trạng thái và file của skill. Hỏng là FAIL, chờ chủ là WARN, không đọc được là WARN |
| F83 | Cảnh báo phải có việc để làm | Đọc một phần sạch là PASS `sampled`; lớp 2 chưa từng xác minh là PASS `never_verified`, đã có rồi mất là WARN |
| F96 | Mọi file trong kho đều có lúc được đọc | Bắt đầu ở một chỗ ngẫu nhiên mỗi lần, đọc 128 mục |
| F117 | Kho lớn không làm mất lượt của nhật ký | Nhật ký có giới hạn riêng, đọc cả bản đã xoay vòng; file không mở được thì đếm và cảnh báo |
| F227 | Mã do brain tạo không phải bí mật | Bỏ qua khi cả giá trị JSON đúng là mã sự kiện hoặc mã dòng hook |
| F146 | Hai lần chạy cùng một lệnh thì so được với nhau, trừ khi trong lệnh có bí mật | Cổng riêng tư của sự kiện dùng luật `allow_code_tokens` đang dùng cho skill và bài học. Chỉ nới luật chuỗi ngẫu nhiên; mẫu bí mật, `tên=giá trị` và dòng có tên bí mật vẫn bị che như trước |
| F154 | Kết quả mà công cụ nói rõ thì báo cáo hiểu đúng | `noOutputExpected` không bắt buộc; nhận `persistedOutputPath` và `persistedOutputSize`. Trường lạ khác vẫn là không rõ |

**Cách đã loại.** F234: bỏ lần đọc thứ hai của mỗi file (đổi cách báo lỗi đọc mà job, bài học và doctor dựa vào; 16 test hỏng, nên đã hoàn lại). F146: lưu mã băm của lệnh gốc (lệnh ngắn bị dò ngược được). F201: brain tự đóng việc khi có `success` (một việc có thể gồm nhiều lần áp dụng, và lời agent khai không phải bằng chứng). F96: lưu vị trí đã quét (thêm trạng thái phải khôi phục và khóa); quét hết mỗi lần (kho lớn dần). F227: bỏ qua mọi chuỗi giống UUID (giấu được bí mật có dạng đó).

## Các chỗ cùng loại đã soát

- **F201:** gọi lại cùng khóa trả đúng câu cũ; việc không có sổ, sổ của công cụ khác, sổ đã đóng, kết quả không phải `success` đều không có câu nhắc. Mẫu chung của câu trả lời khai trong schema.
- **F9:** dùng chung phần đọc câu chữ hỏng với bài học. Nội dung chủ đã xóa không phải là hỏng. Bản gộp chờ và bản bị thay cũng đã xét. `index.status` vẫn hoãn theo F6.
- **F83, F96:** `storage.cas_sample` dùng cùng chỗ bắt đầu ngẫu nhiên. `get_health` sâu, doctor gộp và doctor trực tiếp dùng chung cách xét lớp 2.
- **F146:** hook và brain cùng đi qua một cổng, nên lọc lại không đổi kết quả; quét của doctor vốn đã dùng luật này cho kho; canary nay thử với luật rộng nhất mà một đường vào dùng. Sổ bàn giao, `record_outcome` và tin gửi tay giữ luật cũ.
- **F154:** dùng chung cho phần quan sát của bài học và báo cáo phiên. Đối chiếu với kết quả thật của Claude Code 2.1.358 trên Windows: kết thúc 0, mã khác 0, kết quả dài, `grep` không thấy. Lỗi cmdlet rồi chạy tiếp vẫn tới dưới dạng đạt; đó là lời của công cụ, và báo cáo chỉ nói "kết thúc bằng 0".
- **F117:** `brain.log`, `brain.log.N`; file bị khóa, bị xóa giữa chừng, quá dài.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | not applicable: không thêm bước ghi nào |
| 2. Khôi phục | holds: không lưu trạng thái mới; "đã từng xác minh" đọc từ sổ policy, không lùi theo kho chính |
| 3. Bản cũ | holds: không đổi schema kho; `next_step` là trường tùy chọn của câu trả lời |
| 4. Mọi đường | fixed here: xem phần trên |
| 5. Đồng thời, tắt máy | holds: chỉ đọc; mọi lần quét có trần |
| 6. Quyền | holds: câu nhắc chỉ tới công cụ đang giữ sổ, trong đúng phạm vi nó được đọc |
| 7. Không rõ thì từ chối | fixed here: file không đọc được, danh sách không đọc được đều là WARN, không phải sạch |
| 8. Cái gì đã rời máy | holds: báo cáo chỉ nêu ID và số đếm |
| 9. Bên ngoài tiến trình | holds: tên file nhật ký được đối chiếu cả tên, link không được đi theo |
| 10. Test | fixed here: 9 lần phá mã của F9 và phần doctor, bị bắt cả 9. Phần F146 và F154: 3 lần, bị bắt cả 3 |
| 11. Tài liệu | fixed here: đặc tả 7.3 và 13, runbook doctor và cài đặt, sổ việc hoãn |

## W10 đến W12: đối chiếu với kho thật

Đã đọc 27 dòng của ba gói. Ngoài F201, không dòng nào tới điều kiện làm, trừ F146 và F154 ở trên. F105 và F149 đã qua mốc dừng, chờ chủ. Không sửa phòng xa.

Số đo chỉ đọc trên kho thật ngày 2027-01-02 (6.652 sự kiện):

| Mục | Số |
|---|---|
| Thời gian | `brain report` 1,0 giây; `report sessions` 11,1 đến 12,4 giây; `report cost` 1,3 đến 1,5 giây |
| Việc | 80: 68 mở, 12 xong; 40 việc mở đã có kết quả `success`; 6 việc mở có sổ |
| Lệnh Claude Code | 1.025 kết thúc 0, 28 lỗi, 493 không rõ kết quả (32%) |
| Token | Claude Code 1.626 yêu cầu, Codex 366 (1 yêu cầu thiếu số), OpenCode 4, Antigravity 4; không yêu cầu nào lệch tổng |
| Bản ghi token chưa đủ | 43, đều của Claude Code |

**Thấy khi đo.** F201 chỉ nhắc được khi việc có sổ, nên phần lớn trong 40 việc kia vẫn mở; trạng thái đó không ảnh hưởng nơi nào khác. 493 lệnh không rõ kết quả gồm 241 kết quả có dạng chưa được nhận ra (F154), 151 lệnh chạy nền, 101 lệnh không có thông báo kết thúc (F232). Bản ghi token chưa đủ: F233. Tốc độ: F234.

Ma trận TE2 (kế hoạch [TokenEconomizer](../superpowers/plans/2027-01-02-token-economizer.md)):

| Ca | Bằng chứng |
|---|---|
| Codex: cache nằm trong input, reasoning nằm trong output | `tests/domain/test_cost_accounting.py`, đúng số của kế hoạch |
| Claude: cache đứng riêng, ghi 5 phút và 1 giờ không cộng lại | cùng file |
| ID trùng tính một; hai ID cùng số tính hai; không gộp giữa công cụ | cùng file |
| Cache lớn hơn input: nêu bất hợp lệ, không âm | cùng file |
| Bộ đếm lũy kế quay về 0 | not applicable: brain đọc số của từng yêu cầu, không dùng bộ đếm lũy kế |
| Thiếu lượt cuối, dữ liệu mâu thuẫn | `test_cost_report.py`, `test_claude_cost_report.py`: số thành không rõ, bản ghi chưa đủ được đếm |

TE3 và TE4 chưa làm: TE3 cần nhiều việc có kết quả và token nối được với nhau hơn hiện nay; TE4 là một thí nghiệm, chờ chủ quyết.

## Vòng 1: bản sao kho thật, Windows và Codex review (`f4bae01c`)

Windows: 1.492 đạt. Trên bản sao kho thật doctor vẫn báo nhầm "lộ bí mật" ở 3 trong 4 lần chạy: 58 trong 7.131 file bị nghi. Codex: NOT OK, 5 mục P2 và một mục P3. Lệnh không rõ kết quả còn 276, trước là 493. Lệnh bị che một phần còn 681 trong 1.546 nếu thu lại bằng luật mới, trước là 1.417; lệnh lỗi so được tăng từ 0 lên 13 trong 28.

| # | Khu vực / lens | Bất biến | Sửa |
|---|---|---|---|
| 0 | `doctor privacy rescan` / 4: vòng 1 (tổng 1) | Chữ bộ lọc đã che, hoặc đã xét và giữ, không bị nghi khi quét lại | Với dữ liệu trong kho, câu hỏi nay là: lọc lại thì có gì bị lấy đi thêm không? Không thì sạch. Đường dẫn và mã do brain tạo chỉ được bỏ qua ở luật chuỗi ngẫu nhiên |
| 1 | `doctor privacy rescan` / 4, cùng vòng | Mọi nơi brain ghi nhật ký đều được quét | Quét thêm `capture-logs` của hook, ở cả doctor trực tiếp và qua daemon. Trần 512 file |
| 2 | `doctor layer 2` / 4: vòng 1 (tổng 1) | Công cụ chưa từng xác minh không gây cảnh báo, dù công cụ khác thế nào | Xét từng công cụ đang kết nối: đã từng xác minh mà nay không còn. Ba nơi báo dùng cùng câu hỏi |
| 3 | `doctor skill status` / 7: vòng 1 (tổng 1) | Chỉ báo `ok` khi đã kiểm hết | File không đọc được là WARN `skills_not_readable`; chưa tới lượt là PASS `sampled`, mỗi lần bắt đầu ở chỗ khác. Lỗi đọc không còn làm mục kiểm tra database báo hỏng |
| 4 | `outcome next step` / 6: vòng 1 (tổng 1) | Lời hướng dẫn cho người giữ sổ không được đúng với người khác | `record_outcome` không mang mã phiên, nên brain không biết phiên nào gọi. Câu nhắc nay tự nêu điều kiện: chỉ đóng khi không phiên nào khác đã nhận việc. Làm sai thì kho từ chối bằng `revision_conflict`, sổ không bị đổi |
| 5 | `doctor privacy rescan` / 7, cùng vòng | Không xem được khác với cố ý bỏ qua | Xem từng file bằng một lần `lstat`: link thì bỏ, file mất thì thôi, lỗi khác thì đếm. Cả thư mục nhật ký cũng vậy |
| 6 | `command exit code` / 7: vòng 1 (tổng 1) | Chỉ nhận đúng dạng mà công cụ gửi | Hai trường kết quả dài phải đi cùng nhau, kích thước phải là số nguyên |

**Cách đã loại.** Mục 0: thêm ngoại lệ cho từng mẫu (`Authorization: [redacted]`, `--password=[redacted]`...), vì mẫu sau lại sót. Mục 4: thêm mã phiên vào `record_outcome` (đổi giao diện công cụ cho một câu nhắc).

**Các chỗ cùng loại đã soát.** Mục 0: JSON và chữ thường, sự kiện lọc bằng luật cũ và mới, bí mật thật nằm cạnh chỗ đã che; lọc rồi quét 2.332 đoạn từ 900 file của repo: còn 2 đoạn bị nghi, đều từ một file test có ba dấu che dính liền trong một địa chỉ. File cấu hình do chủ viết không đi qua bộ lọc nên vẫn có thể bị nghi, đúng ý nghĩa. Mục 1: nhật ký có ngày và không ngày, nhiều công cụ. Mục 2: công cụ đã ngắt, công cụ mới nối, biên nhận cũ sau khôi phục. Mục 3: bài học dùng chung hàm đọc và giữ cách báo đã ghi trong runbook. Mục 5: danh sách file của kho dùng hàm khác, lỗi ở đó đã vào lỗi toàn vẹn.

**Phá mã:** 8 lần, bị bắt 7 lần ngay; lần còn lại (tên và giá trị nằm ở hai đoạn 32 KB) nay có test.

Lens: 4, 6, 7, 10, 11 fixed here; 1, 2, 3, 5, 8, 9 holds: không thêm kho, trạng thái, quyền hay cách gửi dữ liệu.

## Vòng 2: kiểm lại trên máy và Codex review (`ea710d51`)

Windows: 256 đạt, 2 hỏng vì test tạo symlink mà tài khoản thường không được phép. Bản sao kho thật: còn 12 trong 7.131 file bị nghi (trước là 58), doctor báo nhầm ở 2 trong 4 lần. Codex: NOT OK, bốn mục P2 và một mục P3.

| # | Khu vực / lens | Bất biến | Sửa |
|---|---|---|---|
| 1 | `doctor privacy rescan` / 4: vòng 2 (tổng 2) | Bí mật bị tìm thấy dù văn bản bị chia ở đâu | Chữ thường dài được đọc theo đoạn chồng lên nhau 4.096 ký tự và cắt ở khoảng trắng khi có thể. JSON có tên trùng được đọc như chữ thường, để không giá trị nào bị bỏ |
| 2 | `doctor privacy rescan` / 4, cùng vòng | Dữ liệu được xét đúng dạng mà bộ lọc đã xét lúc nhận vào | File được đọc trọn tới 1 MiB, bằng trần của bộ lọc, nên sự kiện dài không còn bị cắt thành chữ dính liền. Mã của máy chủ MCP trong tên công cụ (`mcp__<uuid>__`) được bỏ qua ở riêng luật chuỗi ngẫu nhiên; phần đứng sau vẫn bị xét |
| 3 | `doctor layer 2` / 4: vòng 2 (tổng 2) | Công cụ không còn kết nối thì không gây cảnh báo ở bất kỳ mục nào | Phép dò SP2 chỉ xét công cụ đang kết nối, như `harness.layer2` và `get_health` |
| 4 | `doctor skill status` / 7: vòng 2 (tổng 2) | Không đọc được khác với hỏng, ở mọi mục kiểm cùng file đó | `storage.cas_sample` có WARN `files_not_readable`; lỗi đọc file không còn vào lỗi toàn vẹn |
| 5 | `doctor privacy rescan` / 7, cùng vòng | Không xem được khác với liên kết, và không được coi là sạch | Danh sách file của kho và phép dò liên kết phân biệt ba trường hợp: liên kết, đã mất, không xem được. File không xem được được đếm ở cả `storage.cas_sample` và `privacy.rescan` |
| 6 | `command exit code` / 7: vòng 2 (tổng 2) | Chỉ nhận đúng dạng mà công cụ gửi | Kích thước không âm, đường dẫn không rỗng |

**Cách đã loại.** Mục 2: tách chuỗi dài theo dấu câu JSON (phải đoán lại cấu trúc đã mất); bỏ qua mọi UUID (che mất mã thật nằm cạnh).

**Các chỗ cùng loại đã soát.** Mục 1: cả hai nơi quét theo đoạn dùng chung một hàm cắt; bí mật đặt ở mọi chỗ quanh bốn mép cắt, tám loại. Nhật ký vẫn đọc tối đa 64 KiB chữ lạ mỗi file và báo `scan_cap_reached` khi dài hơn. Mục 2: file lớn nay được đọc cả khi lượt quét không bắt đầu ở nó, nên một lượt có thể đọc tới gần 2 MiB. Mục 3: bốn nơi hỏi về layer 2 đều chỉ xét công cụ đang kết nối. Mục 4: file bị dọn giữa lúc quét không còn bị gọi là hỏng; bài học vẫn báo lỗi đọc vào lỗi toàn vẹn như runbook và test cũ quy định (F231). Mục 5: `writer.lock` và `endpoint.json` vẫn coi không xem được là không an toàn, đúng ý: hai file đó phải đọc được.

**Kiểm.** Linux: 8.215 đạt, một test hỏng sẵn vì container chạy bằng root. Phá mã 10 lần, bị bắt cả 10. Lọc rồi quét 1.242 mẫu từ file của repo: 2 mẫu bị nghi, cùng một file. Test mới đi qua cả doctor trực tiếp và doctor trong brain đang chạy.

Lens: 4, 7, 8, 11 fixed here (8: trần đọc mới và số chữ chồng nhau); 1, 2, 3, 5, 6, 9, 10 holds: không thêm kho, trạng thái, quyền hay cách gửi dữ liệu, và runbook đã đổi theo.
'
## Vòng 3: kiểm lại trên máy và Codex review (`9e62ef49`)

Bản sao kho thật: quét đủ 7.131 file, không còn file nào bị nghi; cấy bí mật giả vào 440 file trong bộ nhớ thì bắt đủ 440. Doctor chạy 4 lần, lần nào các mục này cũng PASS, khoảng 3 giây. Windows: 444 đạt, 2 hỏng vì test giả lập `entry.stat` mà mã mới không gọi. Codex: NOT OK, hai mục P2 chỉ đóng một phần, một mục P2 về cách chia đoạn và một mục P3. Cả bốn đã được tái hiện; kho thật chưa gặp mục nào.

| # | Khu vực / lens | Bất biến | Sửa |
|---|---|---|---|
| 1 | `doctor privacy rescan` / 4: vòng 3 (tổng 3) | Thứ bộ lọc che hoặc giữ lúc thu thì doctor cũng thấy đúng như vậy | Văn bản tới 64 KiB, tính theo byte như bộ lọc, được xét nguyên vẹn. Chỉ văn bản dài hơn mới phải chia, mà bộ lọc không nhận văn bản như thế. Sửa cả ca sót lẫn ca báo nhầm do cắt giữa từ |
| 2 | `doctor skill status` / 7: vòng 3 (tổng 3) | Không xem được khác với hỏng, ở mọi mục dùng lần xem đó | Phép kiểm quyền cả thư mục ghi riêng những gì nó không xem được: `permissions.tree` WARN `files_not_readable`, không còn FAIL ở mục database. Liên kết và quyền sai vẫn là FAIL |
| 3 | `doctor skill status` / 7, cùng vòng | Không vào được thư mục gốc thì mọi mục dựa vào nó phải nói ra | Khi cả thư mục `cas` không xem được hoặc là liên kết, `storage.cas_sample`, `privacy.rescan` và `skill.status` đều WARN |

**Cách đã loại.** Mục 1: tăng phần chồng nhau (chuỗi dài hơn nữa lại sót).

**Giới hạn đã biết.** Văn bản dài hơn 64 KiB không đi qua bộ lọc: bí mật dài hơn phần chồng nhau (4.096 ký tự, xem vòng 4), hoặc đứng xa tên của nó hơn mức đó, có thể nằm ở hai đoạn.

**Các chỗ cùng loại đã soát.** Mục 1: nhật ký, chữ nhiều byte, chữ không có khoảng trắng. Mục 2: file, thư mục con, cả `cas`; khi cả phép kiểm quyền bị từ chối, nhãn lỗi của nó nay nằm ở `permissions.tree`, và test F8.5 tìm ở đó. Thư mục của hai database không xem được vẫn là FAIL: khi đó không biết gì về kho. Mục 3: bài học đếm là `not checked`; `cas` bị mất thì skill và bài học báo hỏng. Nhật ký và kho nay dùng chung một hàm xem file, nên hai test Windows cũ chạy lại đúng mà không phải sửa.

**Kiểm.** Linux: cả bộ test đạt, trừ một test hỏng sẵn trong container. Phá mã 6 lần, bị bắt cả 6. Hai test Windows được giả lập trên Linux và đạt; Windows thật kiểm ở vòng 4.

Lens: 4, 7, 10 fixed here; 1, 2, 3, 5, 6, 8, 9 holds: không thêm kho, trạng thái, quyền hay cách gửi dữ liệu; 11 fixed here (runbook đổi theo).

## Vòng 4: kiểm lại trên máy và Codex review (`e69ae165`)

Windows: 503 đạt, không hỏng. Bản sao kho thật: 7.131 file, không file nào bị nghi; 440 bí mật giả đều bị bắt; doctor 4 lần đều PASS ở các mục trên. Codex: NOT OK, ba mục P2 và hai mục P3, trong đó hai mục P2 do chính bản sửa vòng 3. Tất cả hiếm gặp trên kho thật.

Hai mục P2 mới cùng do trạng thái WARN của `permissions.tree` thêm ở vòng 3. Nên vòng này bỏ trạng thái đó chứ không vá quanh nó.

| # | Khu vực / lens | Bất biến | Sửa |
|---|---|---|---|
| 1, 2 | `doctor skill status` / 7: vòng 4 (tổng 4) | Lượt kiểm quyền chưa trọn thì không được nhẹ hơn một lỗi quyền | `permissions.tree` FAIL `could_not_check`. Kết quả chung lại là fail như trước vòng 3, báo cáo cũ không che được lỗi mới, và mục database vẫn không bị đổ lỗi |
| 3 | `doctor skill status` / 4, cùng vòng | Không xem được khác với hỏng, dù file thuộc về ai | File của đề xuất đã áp dụng mà không đọc được thì vào `storage.cas_sample`, không vào mục database; các đề xuất khác vẫn được so. Lỗi của lần xem `cas` đầu tiên được dùng luôn, không xem lại lần hai |
| 4 | `doctor skill status` / 7, cùng vòng | Mục nào cần file thì phải nói khi không xem được | `harness.bootstrap_drift` và `storage.orphan_blobs` có WARN `files_not_readable` |
| 5 | `doctor privacy rescan` / 7: vòng 4 (tổng 4) | Phần chồng nhau dài ít nhất như đã ghi | Đoạn sau bắt đầu lùi lại từ 4.096 đến 6.144 ký tự, cả khi không có khoảng trắng |

**Cách đã loại.** Mục 1, 2: dạy chỗ dùng lại báo cáo phân biệt WARN với FAIL, và giữ lại các lỗi quyền đã thấy khi lượt kiểm bị ngắt (hai chỗ vá cho một trạng thái không cần có).

**Các chỗ cùng loại đã soát.** Ba nơi đọc trạng thái `permissions.tree`: dùng lại báo cáo, sửa bằng `--fix`, `get_health`; cả ba vốn chỉ biết PASS và khác PASS. Mọi mục đọc file trong `cas`: skill, bài học, đề xuất, file mồ côi, mẫu kiểm, quét bí mật. File cấu hình trong thư mục làm việc dùng cách báo riêng, không đổi. Nội dung sai mã băm, file bị mất hay bị thay bằng liên kết vẫn là lỗi toàn vẹn.

**Giới hạn đã biết.** Nếu `cas` xem được ở lần đầu rồi bị từ chối ngay sau đó, doctor vẫn có thể gọi nó là đường dẫn không an toàn: báo nặng hơn thực tế, lần sau tự hết.

**Kiểm.** Linux: 8.225 đạt, một test hỏng sẵn trong container. Phá mã 6 lần, bị bắt cả 6.

Lens: 4, 7, 9, 11 fixed here; 5 holds: báo cáo cũ chỉ được dùng lại khi khớp quyền hiện tại; 1, 2, 3, 6, 8, 10 holds: không thêm kho, quyền hay cách gửi dữ liệu. Vòng 5 ở một trong hai khu vực là mốc dừng: khi đó chủ chọn cách làm.

## Vòng 5: so với main (`52509a77`)

**Codex: MERGE OK.** Windows: 558 đạt, không hỏng. Bản sao kho thật: 7.131 file, không file nào bị nghi; 440 bí mật giả đều bị bắt; doctor 4 lần, mỗi lần dưới 3 giây.

| Ca, trên cùng bản sao kho và quyền Windows thật | Main hiện nay | PR này |
|---|---|---|
| Kho khỏe | fail: báo nhầm lộ bí mật | warn, chỉ do bản sao có trước lúc ký cấu hình |
| Một file mở cho mọi người | fail, đúng mục quyền | fail, đúng mục quyền |
| Thêm một thư mục không liệt kê được | fail, đổ cho database | fail `could_not_check`, database PASS |
| Một file đề xuất không đọc được | fail, đổ cho database; phần so cấu hình PASS sai | warn, nói đúng file; vẫn so phần còn lại |
| `cas` không liệt kê được | fail, đổ cho database; hai mục PASS sai | fail `could_not_check`; các mục liên quan WARN |

Còn bốn mục P3 (`doctor skill status` / 5, 7: vòng 5, tổng 5), chỉ gặp khi một file bị từ chối hoặc biến mất đúng lúc quét. Khu vực này đã tới **mốc dừng**, nên không vá thêm: ghi ở F235, chủ dự án chọn nhận giới hạn hay làm lại phần đọc đề xuất. Hai mục có từ main; hai mục mới nhẹ tay hơn hoặc nêu sai tên file trong một lần quét, đổi lại main báo database hỏng ở cùng lỗi đó.
