# Đợt 3 sau SP7: F198, F101, F130, F138, F215

Chủ dự án chọn thứ tự ngày 2027-01-02, và cùng ngày chọn cho F101: "Thêm các lệnh skill, bài học còn thiếu". Kế hoạch: [mục 0](../superpowers/plans/2027-01-02-post-sp7.md). Năm mã gộp một PR để chủ ký lại cấu hình một lần.

**Đối thủ:** không có đối thủ mới. Ai sửa được file cấu hình hay gửi được sự kiện của hook thì đã chạy bằng tài khoản của chủ. Danh sách hỏi trước chỉ nhắc agent; thứ chặn thật là chữ ký.

Số lượt: `bootstrap spelling`: 3. `bootstrap drift report`: 1. `session end hooks`: 4. `authority command list`: khu vực lệnh cài đặt đã qua mốc dừng, chủ chọn đúng một thay đổi này; vòng 1 chỉ đưa nó về đúng lời chủ chọn.

## Từng mã

| Mã | Bất biến | Cách sửa |
|---|---|---|
| F198 | Phiên đã đóng thì nhả sổ ngay; phiên mở lại thì giữ tiếp | Claude Code và Codex thêm hook `SessionEnd` và `SessionStart`. `SessionStart` chỉ nghe `resume`, vì đặc tả 7.4 chỉ cho `session_resumed` đưa phiên đã đóng về đang làm, và phiên mới không có gì để khôi phục. Codex cho hook `SessionEnd` tối đa 3 giây |
| F101 | Mọi quyết định cần chữ ký về skill và bài học đều được nhắc trước | Thêm 7 quyết định bài học và 3 lệnh skill vào `AUTHORITY_ASK_COMMANDS`, một danh sách cho cả bốn công cụ |
| F130 | Một checkout của một công cụ có một hàng đợi, dù đường dẫn được gõ thế nào | `_first_spelling`: dùng lại cách viết của lần nối gần nhất đã áp dụng, chưa có thì dùng cách ổ đĩa viết |
| F138 | Báo lệch phải chỉ ra chỗ lệch | `drift_detail`: tên file và lý do, gom theo checkout |
| F215 | Hai báo cáo về cùng một file dùng cùng một định nghĩa "lệch" | Doctor hỏi chính bộ trộn cấu hình xem phần của brain còn nguyên không. File chỉ của brain vẫn so nguyên file |

**Cách đã loại.** F198: cho mọi sự kiện mới đưa phiên đã đóng về đang làm (trái đặc tả 7.4 và ca nghiệm thu 54; sự kiện tới muộn sẽ dựng dậy phiên đã đóng). F130: băm đường dẫn viết thường (đổi hàng đợi của mọi máy đã nối và gây đúng lỗi này). F215: lưu thêm mã băm phần của người dùng (thêm trạng thái).

## Các chỗ cùng loại đã soát

- **F198:** OpenCode và Antigravity không báo đóng phiên, xem F228. Transcript đọc nguyên vẫn hiểu `Stop` như cũ. Hook của người dùng ở cùng sự kiện được giữ.
- **F101:** Antigravity và OpenCode từ chối thay vì hỏi, như các lệnh cũ. `brain recover` cũng cần chữ ký mà chưa có trong danh sách: F229, chủ chưa được hỏi.
- **F130:** lần nối đã hoàn tác cũng tính, vì hàng đợi của nó còn đó. Mỗi công cụ xét riêng. Đường dẫn qua link vẫn bị từ chối như trước.
- **F138, F215:** bốn nơi đọc báo cáo (trực tiếp, `--config`, sau `--fix`, phép đo M1) dùng chung một hàm. Lựa chọn "luôn cho phép" của Codex không còn bị coi là lệch.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: không thêm bước ghi. Hook bị cắt ở 3 giây thì như mất một sự kiện: chờ 5 phút như trước (F228) |
| 2. Khôi phục | holds: cách viết đường dẫn đọc từ proposal trong kho; kho cũ không có thì dùng cách ổ đĩa viết |
| 3. Bản cũ | fixed here: checkout đã nối được báo "cũ" và nhận phần mới sau khi chủ ký; hàng đợi giữ nguyên |
| 4. Mọi đường | fixed here: xem phần trên |
| 5. Đồng thời, tắt máy | holds: file đổi giữa hai lần đọc thì báo lệch, lần sau đọc lại |
| 6. Quyền | holds: chỉ xét proposal của đúng chủ; không nới quyền nào |
| 7. Không rõ thì từ chối | holds: file không đọc được, quá lớn hay không phân tích được vẫn là lệch. Checkout khác không xem được thì không phải checkout này |
| 8. Giới hạn | holds: đọc tối đa 1 MiB mỗi file; dòng báo cáo dài tối đa 512 ký tự và nói còn bao nhiêu file chưa nêu |
| 9. Lời nói và việc làm | fixed here: doctor và `--outdated` nói khớp nhau |
| 10. Test | fixed here: 18 lần phá mã, 17 lần bị test bắt; lần sống là chỗ nối trong phép đo M1, chỉ dùng khi nghiệm thu. Ca chữ hoa thật chỉ chạy trên Windows |
| 11. Tài liệu | fixed here: đặc tả 7.1, 11.3, 13; runbook cài đặt và doctor; sổ việc hoãn |

## Vòng 1: chạy thật trên Windows và Codex review (`2de9b32d`)

Test trên Windows: 493 đạt, 10 bỏ qua, gồm cả ca đổi chữ hoa. Chạy thật thì F198 **chưa đạt**: hook ghi được tin đóng phiên, nhưng Claude Code đóng MCP server trước khi hook xong, nên không ai chuyển hàng đợi cho tới khi mở lại chính công cụ đó. Test cũ không thấy vì tự gọi bước chuyển. Codex kết luận NOT OK với 6 mục.

| # | Khu vực / lens | Bất biến | Sửa |
|---|---|---|---|
| 0 | `session end hooks` / 4: vòng 1 (tổng 1) | Tin đóng phiên tới được kho mà không cần mở lại công cụ vừa đóng | Hook đóng phiên tự chuyển hàng đợi bằng `CaptureDrainer` sẵn có, dừng ở 2,5 giây |
| 1 | `authority command list` / 6 | Lệnh chỉ xem thì chạy thẳng | Bỏ `brain skill publish`: chủ không chọn nó, và không có khóa thì nó chỉ hiện bản xem trước |
| 2 | `bootstrap spelling` / 3: vòng 1 (tổng 1) | Một checkout của một công cụ là một bản cài ở mọi nơi | Báo cáo gom theo cách so đường dẫn của hệ điều hành, như doctor |
| 3 | `bootstrap drift report` / 4: vòng 1 (tổng 1) | Mọi báo cáo xét cùng một lần cài | Doctor và `--outdated` dùng chung một câu truy vấn, theo thứ tự áp dụng |
| 4 | `bootstrap drift report` / 7, cùng vòng | Báo cáo bị cắt thì nói là đã cắt | Dòng báo lệch ghi "N more not named here" |
| 5 | `session end hooks` / 5, cùng vòng | Tin tới muộn không lật tin mới hơn | Tin đóng hoặc mở lại chỉ đổi trạng thái khi không có tin nào cùng loại muộn giờ hơn |
| 6 | `authority command list` / 10 | Đổi danh sách thì phải có test hỏng | Danh sách đầy đủ viết tay trong test, cùng ba lệnh chỉ xem |

**Cách đã loại cho mục 0.** Để MCP server của công cụ khác chuyển hộ: trái quyết định ngày 2026-12-24 của chủ, rằng mỗi công cụ chỉ gửi dòng hook của chính nó.

**Các chỗ cùng loại đã soát.** Mục 0: `SessionStart` không cần, vì MCP server của công cụ vừa mở chuyển trong 5 giây; hook khác không được chuyển, vì chúng chạy giữa lúc agent làm việc. Mục 2: đề xuất đang chờ gom cùng cách; trên macOS cách so này vẫn phân biệt chữ hoa, chấp nhận. Mục 3: đồng hồ lùi, đề xuất cũ áp dụng muộn, hoàn tác. Mục 5: đóng tới muộn, mở tới muộn, cả hai đường ghi vào kho; `submit_episode` và sự kiện thường không đổi.

| Lens (phần mới thêm) | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: sự kiện ghi bền trước khi chuyển; bị tắt giữa lúc chuyển thì gửi lại và kho bỏ trùng |
| 2. Khôi phục | holds: không thêm gì vào kho |
| 3. Bản cũ | holds: lệnh hook đã cài không đổi, nên phần chuyển có hiệu lực ngay khi cài bản mới |
| 4. Mọi đường | fixed here: xem trên |
| 5. Đồng thời, tắt máy | fixed here: mục 5; hai bên cùng chuyển một hàng đợi đã được thử từ trước |
| 6. Quyền | holds: dùng đúng credential của công cụ đó |
| 7. Không rõ thì từ chối | holds: profile không đọc được thì không chuyển |
| 8. Giới hạn | holds: 2,5 giây; Codex cho 3 giây |
| 9. Lời nói và việc làm | fixed here: mục 1, 4 |
| 10. Test | fixed here: 7 lần phá mã, bị bắt cả 7; ca F198 chạy tiến trình hook thật với brain thật, không có MCP server nào mở |
| 11. Tài liệu | fixed here: đặc tả 7.1, 7.4, 11.3; F228 |

## Vòng 2: chạy thật và Codex review (`36ea104c`)

Windows: 482 đạt, 10 bỏ qua. Chạy thật: đóng Claude Code hoặc Codex, phiên mới hay phiên mở lại, thì kho ghi `ended` ngay và công cụ kia không phải hỏi trước. Hook đóng phiên mất 0,6 giây. Codex: NOT OK, 4 mục; 4 trong 7 mục vòng 1 đã đóng cả loại.

| # | Khu vực / lens | Bất biến | Sửa |
|---|---|---|---|
| 1 | `session end hooks` / 5: vòng 2 (tổng 2) | Mọi bước chuyển của hook nằm trong thời gian còn lại | Cả phần chuyển, từ nạp mã, chạy bên cạnh một lần chờ duy nhất; bỏ tham số thời gian đã thêm ở vòng 1 |
| 2 | `session end hooks` / 8, cùng vòng | Giới hạn thật thì phải ghi ra | Không thêm cơ chế ưu tiên: hậu quả là chờ 5 phút như trước. Ghi vào F228 mục 5 |
| 3 | `bootstrap spelling` / 2: vòng 2 (tổng 2) | Lần nối kế tiếp dùng hàng đợi mà cấu hình đang cài dùng | Ưu tiên lần nối đang có hiệu lực; lần đã hoàn tác chỉ tính khi không còn lần nào |
| 4 | `session end hooks` / 5, cùng vòng | Tin cũ không lật tin mới, kể cả khi trùng giờ hay đồng hồ lùi | Cùng dòng sự kiện thì so số thứ tự; khác dòng mới so giờ |

**Các chỗ cùng loại đã soát.** Mục 1: nạp mã, đọc profile, ghi log, brain không trả lời, và khi đã hết giờ. Mục 3: báo cáo vốn không tính lần đã hoàn tác. Mục 4: đóng và mở tới ngược, trùng giờ, đồng hồ lùi, hai dòng khác nhau. Còn lại: hàng đợi bị xóa và đếm lại từ 1 giữa một phiên thì tin của phiên đó có thể bị coi là cũ; chấp nhận.

Lens: 2, 5, 8 fixed here; 10 fixed here (ca cho từng mục); 11 fixed here (đặc tả 7.4, F228); 1, 3, 4, 6, 7, 9 holds: không thêm kho, trạng thái, quyền hay cấu hình.

## Vòng 3: chạy thật và Codex review (`0259953a`)

Windows: 140 đạt. Chạy thật cả hai công cụ: đạt. Codex: NOT OK, 4 mục, không mục nào làm mất dữ liệu đã có trong kho.

| # | Khu vực / lens | Bất biến | Xử lý |
|---|---|---|---|
| 1 | `session end hooks` / 5: vòng 3 (tổng 3) | Chuyển lỗi thì hook vẫn kết thúc bình thường, và mở luồng cũng tính vào thời gian | Sửa: bắt lỗi mở luồng, tính lại thời gian còn lại sau khi mở |
| 2 | `bootstrap spelling` / 2: vòng 3 (tổng 3) | Nối lại thì dùng tiếp hàng đợi được ghi sau cùng | Không vá: cần hai cách viết từ bản cũ và gỡ hết. Ghi F230, xin chủ chấp nhận |
| 3 | `session end hooks` / 5, cùng vòng | Mốc 5 phút theo hoạt động thật | Không vá: có từ trước, hậu quả là hỏi thừa. Ghi F228 mục 7, xin chủ chấp nhận |
| 4 | `session end hooks` / 8, cùng vòng | Chuyển lỗi thì để lại dấu cho chủ | Không vá: brain đóng là chuyện thường, và doctor đã báo sự kiện chờ quá 10 phút. Ghi F228 mục 6, xin chủ chấp nhận |

**Các chỗ cùng loại đã soát (mục 1).** `CaptureDrainer` của MCP server đã chịu được lỗi mở luồng từ trước. Hai luồng khác của hook mở trước khi có sự kiện nào để mất. Lens: 5, 10 fixed here; các lens khác holds: không thêm trạng thái.

## Vòng 4: chỉ xem bản sửa của vòng 3 (`520cd1ee`)

Windows: 29 đạt. Codex: NOT OK, 2 mục. Không đổi mã, và dừng vá ở đây: một vòng nữa là tới mốc dừng của `session end hooks`.

| # | Khu vực / lens | Bất biến | Xử lý |
|---|---|---|---|
| 1 | `session end hooks` / 5: vòng 4 (tổng 4) | Cả việc mở luồng và ghi log lỗi nằm trong thời gian còn lại | Không vá: không có cách giới hạn chính lệnh mở luồng, và sự kiện đã nằm trong hàng đợi. Ghi F228 mục 8, xin chủ chấp nhận |
| 2 | F230 / 11 | Ghi giới hạn thì phải nói đúng nó có tự hết không | Sửa câu chữ của F230 |
