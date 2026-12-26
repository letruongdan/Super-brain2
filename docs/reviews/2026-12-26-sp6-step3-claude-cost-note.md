# SP6 bước 3, PR 2: token của Claude Code từ transcript, ghi chú tự kiểm

- **Phạm vi:** hook `Stop` của Claude Code đọc số token của hai lượt cuối và ghi một bản ghi; `brain report cost` đọc cả hai công cụ. Thiết kế: `docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md`. Đan chọn đường transcript ngày 2026-12-26.
- **Khu vực:** `cost capture`: **vòng 5 (tổng khu vực: 5), đã chạm mốc dừng.** Vòng 1 và 2 là mã của PR 1, vòng 3 và 4 là bản thiết kế, vòng 5 là mã đầu của PR 2. Ngày 2026-12-26 Đan chọn làm lại đơn giản hơn, không vá. Phần đầu, bảng bất biến và bảng lens dưới đây nói về cách mới; cách mới chưa có ai rà. Số vòng không quay về 0.
- **Commit:** phần thu `80aa6c8f`, phần báo cáo `c1763ff0`; phần làm lại là commit có dòng này.

## Đối thủ và điều được tin

- Chống: nội dung hoặc mã lọt ra khỏi transcript, kể cả từ trường mới; đọc nhầm phiên khác; số bị hiểu sai (thiếu mà trông như đủ, 0 thay cho không biết, đếm hai lần, cộng chung hai công cụ); người dùng phải chờ lâu; `Stop` đóng phiên trong sổ bàn giao.
- Không chống chương trình cùng người dùng: nó đã đọc và sửa được transcript. Số này không cấp quyền và không chạm hạn mức.

## Cách làm

Trước khi mã nào khác đọc thông báo `Stop`, `reduce_stop` thay nó bằng một thông báo nhỏ và danh sách số dựng từ danh sách cho phép. Không lưu vị trí đã đọc: mỗi lần đọc lại lượt này và lượt trước, báo cáo bỏ trùng theo mã băm của yêu cầu. Không thêm bảng, cờ, chỉ mục, hay lần thử lại.

- **Đủ hay chưa đủ.** Hàm đọc bắt đầu từ "chưa đủ". Nó đếm mỗi dòng, thư mục và file agent hai lần: lúc thấy, và lúc đã hiểu hay đọc tới hết. Chỉ một chỗ, ở cuối hàm, được nói "đủ", khi hai số bằng nhau, lượt trước có giờ bắt đầu, lượt này có yêu cầu, và không chạm trần nào. Từ chỉ lý do chỉ là thông tin thêm; `not_proven` là từ chung.
- **Hai lần thấy một yêu cầu** phải giống hệt nhau ở bốn số, hai số TTL và tên model. Không thì mọi số của nó là `unknown`, và không bao giờ trở lại thành số.

## Bất biến và những nơi đã kiểm

| Bất biến | Nơi đã kiểm |
|---|---|
| Chỉ trường trong danh sách rời hàm đọc | Hàng chờ, kho, log, stdout; tên sự kiện ở mọi trường; `record_kind` giả; tên thư mục và tên agent; lời lỗi. Đường `read_scoped_transcript` không đổi |
| Mỗi yêu cầu tính một lần, cho một phiên | Hai `Stop` một lượt; gửi lại; phiên tách nhánh có dấu và không dấu; hai phần của báo cáo; file chính và file agent |
| Hai lần thấy một yêu cầu không giống hệt nhau thì mọi số của nó là `unknown`, theo mọi thứ tự | Từng thứ được giữ: bốn số, hai số TTL, tên model; trong một file, file chính và file agent, hai và ba bản ghi, cùng phần và khác phần; hai tầng nối nhau: một `Stop` thấy mâu thuẫn, `Stop` trước và sau thì không. Giờ, phiên, loại luồng không thuộc phép so. Codex không đổi |
| Chỉ nói đủ khi chứng minh được, và không bịa yêu cầu | Dòng không hiểu được ở trong hai lượt, trước hai lượt và trong file agent; file agent lỗi lúc xem hoặc lúc mở; thư mục mất hoặc bị cấm; liên kết; file ngắn đi; lượt không có giờ; lượt không có yêu cầu; đầu lượt bị cắt; mọi trần; hai lượt hỏng giống nhau vẫn là hai bản ghi; danh sách sai dạng và phần tử không có mã trong kho. Chiều ngược lại: phiên bình thường có agent con, nén, dòng lạ, dòng chép là đủ |
| Mọi việc đọc có trần | Hạn được xem trước khi mở file chính, mỗi thư mục và mỗi file agent; mỗi file chỉ đọc tới cỡ đã xem; 8 MiB, 16 MiB, 500 yêu cầu, 500 ms và hạn của hook; 1.000 yêu cầu một phần, 200 ms, 100 phần, 20.000 yêu cầu khác nhau; đúng trần và trần cộng một |
| Hai công cụ không cộng chung | Tổng, nhóm, phiên, input mới, xếp hạng, "chưa đối soát" |
| Hành vi cũ không đổi | `Stop` không đóng phiên; `SessionEnd` và `Stop` của Codex như cũ; `brain report` và `brain report sessions` cùng số; báo cáo chỉ có Codex giữ số cũ |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: một bản ghi trong một lần ghi hàng chờ; không có vị trí đọc để lệch |
| 2. Restore | holds: số quay lui cùng kho, báo cáo nói ra; không giữ quyền hay hạn mức |
| 3. Binary và dữ liệu cũ | holds: không đổi schema; mã của PR 1 bỏ qua bản ghi Claude Code. Dạng trả lời của đường báo cáo đổi, nên dòng lệnh mới cần daemon mới; bản cài cập nhật cả hai cùng lúc |
| 4. Mọi đường | fixed here: hàm đọc và báo cáo dùng cùng một luật so hai lần thấy; mọi đường hỏng của hàm đọc rơi vào cùng một phép đếm. `Stop` được rút gọn ở mọi trường tên sự kiện, trước mã chung, trừ đường ở điểm B5 của vòng 5, có sẵn và được xem riêng; `is_gap` lấy từ bản đã rút gọn, nên cũng sửa một thông báo Codex tự gọi mình là `capture_gap` |
| 5. Đồng thời | holds: đọc file trước khi giữ khóa hàng chờ; file bị xoá, cắt ngắn hay ghi thêm lúc đang đọc thì là chưa đủ, hoặc chỉ đọc tới cỡ đã xem; không khóa hay luồng mới. Thêm một tiến trình cho mỗi `Stop` |
| 6. Quyền và danh tính | holds cho phần mới: file phải tên đúng phiên, không đi qua liên kết. Còn mở và có sẵn với mọi hook: tắt thu không dừng việc ghi hàng chờ (F169) |
| 7. Giới hạn và điều chưa biết | fixed here: mặc định là chưa đủ, chỉ một chỗ nói đủ; số sai kiểu, thiếu hay quá lớn là null và lần đọc là chưa đủ; mọi trần đều được nói ra |
| 8. Gì đã ra ngoài | holds: không gửi gì ra; bài kiểm dò chữ mồi ở mọi nơi lưu |
| 9. Bên ngoài daemon | fixed here: dòng dở, file mất hay ngắn đi thành chưa đủ; định dạng đổi thành chưa đủ hoặc unknown. Đổi nghĩa một trường thì không thấy được (F170) |
| 10. Bằng chứng | holds: mỗi bài "không được có" đi cùng số phải có; sau khi làm lại, làm hỏng mã ở 30 chỗ, test bắt được cả 30. Phần chạy thật ở dưới là của mã trước khi làm lại |
| 11. Tài liệu tự khớp | fixed here: thiết kế mục 2, 3, 6, 10, 11 và đặc tả 12.3 theo cách mới; đặc tả 7.1, 12.4, hướng dẫn cài đặt và việc hoãn lại không cần đổi thêm |

## Đã chạy thật trên Windows, 2026-12-26

Trừ mục ghi "hàm đọc mới", các số ở đây là của mã **trước khi làm lại** (`cef2c9f0`).

- **Claude Code 2.1.358, 15 phiên `claude -p` trên kho và checkout tạm:** 34 yêu cầu (24 chính, 10 agent con); báo cáo bằng số đếm riêng từ transcript ở cả bốn tổng, không thiếu, không thừa. Có agent con, agent nền, mở lại, tách nhánh, phiên bị giết rồi mở lại.
- **Hàm đọc mới trên 218 phiên thật của dự án, chỉ đếm số:** khớp số đếm riêng ở cả 218. 199 phiên đọc đủ; 18 phiên có lượt cuối không gọi model lần nào và 1 phiên quá trần, đúng như mã cũ. Không dòng nào trong 151.964 dòng bị coi là không hiểu.
- **Codex 0.180.0 (phần của PR 1, hook sản phẩm):** luồng chính bằng số Codex tự in, sau khi cộng một yêu cầu còn trong hàng chờ. Khi CPU bão hòa thì mất số.
- **Test:** 7.500 bài đạt và 63 bài bỏ qua trên Python 3.14 (mọi thư mục test, gồm toàn bộ `tests/integration`); 353 bài của chín file liên quan đạt trên Python 3.11. ruff, mypy và lint-imports sạch.
- **Thời gian hook, trung vị và lâu nhất:**

| Transcript giả | Máy rảnh | CPU bão hòa |
|---|---|---|
| Rất nhỏ | 430 và 560 ms | 1.516 và 2.046 ms |
| 6 MB, 100 yêu cầu | 470 và 510 ms | 1.595 và 1.751 ms |
| 3 file agent 1,6 MB | 585 và 671 ms | 1.735 và 2.072 ms |
| 10 file agent 1,6 MB | 671 và 817 ms | 1.925 và 2.069 ms |

## Giới hạn cần chấp nhận lúc gộp

F169 và F170 trong `docs/deferred-work.md`. Chưa kiểm: lượt bị ngắt trong phiên tương tác, ứng dụng desktop, bản Claude Code khác, macOS và Linux.

## Vòng 5 (Codex, ở `cef2c9f0`): REJECT, chưa sửa

Các bảng ở trên nói quá ở ba chỗ mà vòng này chỉ ra: "đọc thiếu thì nói thiếu", "số không phụ thuộc thứ tự", và "`Stop` được rút gọn ở mọi đường".

| Điểm | Đã tái hiện | Trên transcript thật của dự án (228 phiên, 224 file agent, 180.496 dòng) |
|---|---|---|
| B1. Một file agent biến mất giữa lúc liệt kê và lúc xem giờ: các file còn lại bị bỏ qua, không báo thiếu | Có | Chưa thấy ca nào; chưa đo được trực tiếp |
| B2. Một lần `Stop` thấy hai số khác nhau nên ghi `null`; báo cáo lấy lại số của lần trước như số chắc chắn | Có | 0 trên 10.188 nhóm dòng khác số |
| B3. Dòng mở đầu lượt trước bị hỏng: yêu cầu của lượt đó bị bỏ, không báo thiếu | Có | 0 dòng hỏng |
| B4. Lượt không có giờ: agent con cũ hơn dòng có giờ đầu tiên bị bỏ, không báo thiếu | Có | 0 trên 12.006 dòng mở lượt thiếu giờ |
| B5. `run_hook` gọi không kèm checkout và profile nhận nguyên một `Stop` đã ở dạng phong bì | Đọc mã | Có từ trước PR này; hook do bootstrap ghi luôn có `--checkout` và `--profile` nên không đi đường đó |

Điểm nhẹ: L1 file chính vẫn được mở khi đã hết giờ đọc; L2 file ngắn đi hoặc dài ra giữa lúc đọc; L3 xếp giờ theo chữ, sai khi hai dòng viết phần lẻ của giây khác nhau; L4 bản ghi hỏng trong kho có thể thành một yêu cầu, và có reasoning cho Claude Code; L5 chữ in nói dừng sau 20.000 dù có thể đã đếm tới 20.999.

**Gốc chung của B1 đến B4:** mã liệt kê từng lý do thiếu, nên đường nào quên lý do thì trông như đủ.

**Ba lựa chọn cho Đan**

1. **Thiết kế đơn giản hơn (đề nghị).** Đổi chiều câu hỏi: một lần đọc chỉ là "đủ" khi mọi dòng đã đọc đều hiểu được, mọi file đã thấy đều đọc được, và lượt có giờ bắt đầu. Còn lại là chưa đủ. Với số khác nhau: hai lần thấy của cùng một yêu cầu không giống hệt nhau thì mọi số của nó là `unknown`, thay cho việc xét từng số. Không thêm cờ hay trạng thái. Bớt mã ở phần gộp.
2. **Bỏ phần Claude Code**, chỉ giữ Codex.
3. **Chấp nhận rủi ro, gộp như hiện nay.** Khi một trong các ca trên xảy ra, báo cáo có thể thiếu yêu cầu mà không nói.

## Làm lại sau vòng 5

Ngày 2026-12-26 Đan chọn lựa chọn 1: "Làm lại đơn giản hơn: đọc được mọi dòng và mọi file thì mới tính là đủ, còn lại báo là thiếu". Đây là làm lại, không phải vá. `cost capture / 7. Giới hạn và điều chưa biết`: vòng 5 (tổng khu vực: 5), chưa có vòng rà mới.

**Hai luật mới**

1. Một lần đọc chỉ là đủ khi chứng minh được. Hàm đếm thứ đã thấy và thứ đã xong; chỉ một chỗ nói đủ. Bỏ danh sách lý do quyết định kết quả.
2. Hai lần thấy cùng một yêu cầu không giống hệt nhau thì mọi số của nó là `unknown`, mãi mãi. Bỏ phần xét từng số và tập `_disputed`.

**Ghi chú sửa theo từng điểm**

| Điểm | Bất biến | Những nơi cùng bất biến đã xem |
|---|---|---|
| B1 | Thứ đã thấy mà chưa xem hết thì lần đọc là chưa đủ, và không làm mất thứ khác | Lỗi lúc xem giờ, lúc mở, lúc liệt kê, lúc hết hạn, ở thư mục đầu và thư mục con; liên kết. Riêng thư mục `subagents` không tồn tại là không có agent |
| B2 | Điều không biết không bao giờ trở lại thành điều đã biết | Trong file, hai file, hai và ba bản ghi, hai tầng nối nhau; TTL và tên model. Codex giữ bản mới nhất như cũ |
| B3 | Dòng không hiểu được có thể là bất kỳ dòng nào, kể cả dòng mở lượt | Dòng trước, trong và sau hai lượt; file agent. Thêm: yêu cầu đứng trước lượt đầu tiên nhận ra được thì được giữ |
| B4 | Mốc chọn file agent là giờ của chính dòng mở lượt, không đoán | Giờ thiếu, giờ sai dạng, đầu lượt bị cắt |
| B5 | Không thuộc lần làm lại này | Ghi ở F174: chỉ test dùng đường chung của `run_hook` |

Bảng 11 lens ở trên áp dụng cho cả bốn điểm và cho mã mới.

**Điểm nhẹ:** L1 đến L5 đều xong. L1, L2 và L3 nằm trong cách đọc mới; L4 và L5 là vài dòng ở phần kho và chữ in. Hai số TTL được thêm vào câu trả lời giữa daemon và dòng lệnh, vì không có chúng thì không so được hai bản ghi theo luật 2; schema của kho không đổi.

**Số dòng (`wc -l`)**

| File | Trước | Sau |
|---|---|---|
| `adapters/harness/claude_usage.py` | 229 | 228 |
| `domain/cost_report.py` | 167 | 158 |
| `storage/session_report.py` | 348 | 348 |

**Hệ quả cần biết.** Một dòng hỏng trong phần file đã đọc làm mọi `Stop` sau đó của phiên là chưa đủ, cho tới khi dòng đó ra khỏi 8 MiB cuối. Số vẫn đúng; chỉ có báo cáo nói là có thể thiếu.

## Review của lần làm lại (Codex, ở `25b497bc`): REJECT, đã sửa ở mục sau

`cost capture`: vòng 6 (tổng khu vực: 6). Tôi tái hiện được ba điểm đầu bằng file tự tạo và đọc mã xác nhận điểm bốn. 8.631 yêu cầu trong các phiên thật của dự án không có trường hợp nào của điểm 1 và 2.

| # | Mức | Bất biến bị vi phạm | Khi nào |
|---|---|---|---|
| R1 | Cao | Mọi lần thấy một yêu cầu đều phải tham gia so | Một yêu cầu xuất hiện lại ở lượt cách từ hai lượt trở lên, với số khác. Bản cũ được đọc nhưng không được so |
| R2 | Vừa | Yêu cầu chỉ chứng minh cho lượt của chính nó | `Stop` của một lượt không có yêu cầu nào đọc file sau khi lượt kế tiếp đã có yêu cầu |
| R3 | Vừa | Chạm trần thì là chưa đủ | Hạn giờ tới đúng trong lần đọc cuối. Mọi thứ đã đọc xong, nên số vẫn đúng và đủ |
| R4 | Vừa | Thứ đã thấy mà chưa xem hết là chưa đủ | Thư mục `subagents` biến mất giữa lúc xem và lúc liệt kê |

Đo lại với cách mới, trên bản đã gộp F171:

- 12 phiên `claude -p` thật trên kho tạm: 58 yêu cầu (42 chính, 16 agent con), bốn tổng bằng số đếm riêng từ transcript, không thiếu, không thừa. Có phiên bị giết rồi mở lại, tách nhánh và agent nền.
- Python 3.14, mọi thư mục test: 7.605 bài đạt, 63 bài bỏ qua, 1 bài đỏ vì một phần trả lời chạm mốc 200 ms thật khi máy bận; bài đó nay dùng mốc rộng. Python 3.11: 407 bài của mười file liên quan đạt.

Codex xác nhận 96 phép kiểm phần gộp và phiên bình thường (agent, nén, dòng lạ, dòng chép) đều đúng, và không thấy nội dung hội thoại nào đi ra.

## Sửa một lượt sau vòng 6

Ngày 2026-12-26 Đan chọn "Sửa thêm một lượt" cho bốn điểm R1 đến R4. Một luật bao cả bốn, không thêm trạng thái, cờ hay vị trí lưu:

> Thứ gì đã đọc hay đã thấy thì đều tính, và trần chỉ làm một lần đọc thành chưa đủ khi nó để lại thứ chưa đọc hay chưa ghi.

| Điểm | Bất biến | Các chỗ cùng loại đã xem |
|---|---|---|
| R1 | Mọi dòng đã đọc của một yêu cầu đều tham gia phép so, dù ở lượt nào | Dòng cũ trước hoặc sau khác dòng mới; file chính với file agent; hai dòng cũ khác nhau mà yêu cầu không được ghi: vẫn là chưa đủ. Báo cáo: `UniqueRequests` so mọi bản ghi nó đọc, qua mọi phần, và nói ra khi dừng sớm |
| R2 | Yêu cầu chỉ chứng minh cho lượt chứa nó | Một hay hai lượt sau; lượt này chỉ có dòng `<synthetic>` hay dòng chép; lượt đi tiếp sau khi nén vẫn là lượt đó. Yêu cầu của lượt sau vẫn được ghi, vì nó có thật và chỉ tính một lần |
| R3 | "Đủ" nghĩa là đã đọc hết, không phải đọc nhanh | Hết giờ sau file cuối, sau thư mục cuối, hay khi không có agent: đủ. Hết giờ khi còn file: chưa đủ. Vừa đúng 16 MiB hay 500 yêu cầu: đủ. Mã đã làm vậy; thiết kế nay nói cùng một câu |
| R4 | Thứ đã thấy rồi mất là chưa đủ | Thư mục `subagents`, thư mục con, file agent: cùng một luật. Chỉ thư mục `subagents` không có ngay từ lần xem đầu là không có agent; không xem được vì quyền thì là chưa đủ |

**Giới hạn còn lại của R1.** Phép so chỉ có trong phần đã đọc: 8 MiB cuối của transcript, và các yêu cầu trong khoảng thời gian người dùng hỏi bằng `--since`.

**Lens.** 4 và 7: sửa ở đây (mọi dòng, mọi trần). 5 và 9: sửa ở đây (hết giờ, thư mục biến mất). 6: sửa ở đây (yêu cầu thuộc lượt nào). 10: 30 bài mới, và 10 chỗ cố ý làm hỏng đều bị bắt. 11: thiết kế mục 2 đổi cùng lúc. 1, 2, 3, 8: không đổi; bản ghi giữ đúng dạng cũ, nên bản ghi đã lưu vẫn đọc được.

**Đo lại trên 218 phiên thật, chỉ đếm số.** Số khớp ở cả 218. Lượt cuối: 199 đủ, 18 không có yêu cầu, 1 quá trần, như trước. Đọc lại ở lượt giữa phiên thì có hai lượt không có yêu cầu nào mà mã cũ báo là đủ (R2); nay được báo đúng. Không dòng nào trong 152.808 dòng bị coi là không hiểu. `claude_usage.py` 228 dòng thành 241.

## Review của lần sửa này (Codex, ở `5599a35e`): REJECT, dừng, không sửa

`cost capture`: vòng 7 (tổng khu vực: 7). R1, R2 và R3 đã đóng. Codex không thấy số nào sai ở phiên bình thường.

| # | Mức | Điểm | Khi dùng thật |
|---|---|---|---|
| S1 | Vừa, lần sửa này mở ra | Một yêu cầu xuất hiện ở lượt cũ rồi xuất hiện lại **giống hệt** ở lượt mới thì giữ giờ và loại luồng của lần cũ. Số vẫn đúng. Quá 500 yêu cầu thì nó có thể bị xếp là cũ và bị cắt; bản ghi khi đó vẫn nói là chạm trần | 0 trên 8.631 yêu cầu thật xuất hiện ở hai lượt |
| S2 | Thấp, phần còn hở của R4 | Thư mục `subagents` bị thay bằng một **file** cùng tên đúng giữa hai lần xem | Claude Code không làm vậy |

**Test trên bản gộp cả F171:** Python 3.14, mọi thư mục: 7.645 bài đạt, 63 bỏ qua, 0 đỏ. Python 3.11: 446 bài của mười file liên quan đạt. ruff, mypy và lint-imports sạch.

Chủ dự án chấp nhận S1 và S2 ngày 2026-12-26; ghi ở F176.
