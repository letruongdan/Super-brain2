# SP6 bước 2: `brain report sessions`, ghi chú tự kiểm và ghi chú sửa

- **Phạm vi:** lệnh mới chỉ đọc. Tỷ lệ lệnh lỗi, thời gian tới lúc đạt, lệnh lỗi y hệt nhiều lần liên tiếp, lỗi quay lại ở phiên khác, và trước, sau khi có skill hoặc bài học. Đặc tả 12.1, 12.3, 12.4.
- **Khu vực:** `session signals`: **vòng 6** (tổng khu vực: 6), quá mốc dừng 5 vòng (PR 39), mỗi lần sửa sau đó đều do chủ dự án chọn. Lens 7 (điều chưa biết): vòng 6. Bản đầu (a42daf6c) bị agy từ chối với 14 điểm, thêm 5 điểm tự tìm. Bản thứ hai (a4ff8481) bị từ chối với 11 điểm, thêm 2 điểm tự tìm. Bản thứ ba (6a8910e0) bị từ chối với 6 điểm, thêm 1 điểm tự tìm, nên đã dừng và hỏi. **Đan chọn "Cho sửa thêm một vòng" ngày 2026-12-25 17:54 (+07).** Bản thứ tư (b14f0142) bị từ chối với 4 điểm chặn, nên lại dừng và hỏi. **Đan chọn "Thay nhãn bằng dữ kiện" ngày 2026-12-25 18:19 (+07):** bỏ `stuck` và `productive`, sửa hai lỗi đếm, sửa đặc tả 12.4, rồi agy duyệt lại. Bản đó (f505f573) bị Codex (gpt-6.3-astra) từ chối với 10 điểm. **Đan chọn "Thu hẹp rồi sửa một lượt" ngày 2026-12-25 18:49 (+07).** Bản 607f63cc bị từ chối với 11 điểm. **Đan chọn "Bớt tiếp rồi chốt" ngày 2026-12-25 19:08 (+07):** Codex duyệt lần cuối, điểm thấp còn lại ghi vào việc hoãn. Ba mục cuối là bản hiện hành, mục sau thay cho mục trước; các mục trước đó chỉ còn giá trị lịch sử ở chỗ nào nói về xếp loại. Phần sau của ghi chú thay cho những chỗ khác với nó ở phần trước. Mã của `brain report` (đã ở mốc dừng) chỉ đổi ba câu trong `not_measured`, phần đọc `--since` được tách thành hàm dùng chung, và có thêm hai hàm để đọc trạng thái skill, bài học theo đúng luật có sẵn.
- **Không gồm:** token và tiền (bước 3), tự sinh đề xuất (bước 5), Codex (F145).

## Đối thủ và điều được tin

- Chống: kết luận sai do thiếu dữ liệu, ghép nhầm phiên hay phép kiểm, và câu chữ khiến người đọc tưởng là đã chứng minh.
- Không chống agent cố ý tạo lệnh giả: nó chạy được mọi lệnh trên máy của chủ, và kết quả này không cấp quyền gì.

## Thiết kế sau vòng 1

19 điểm có chung bốn gốc, nên sửa bốn luật thay vì vá từng ca:

1. **Chỉ kết luận khi biết đủ.** `stuck` chỉ nói về đoạn cuối của phiên: 4 lần thử cuối lỗi y như nhau, và phiên kết thúc ở đó. Bất cứ điều gì sau hoặc trong đoạn đó mà không rõ đều chặn kết luận. Luật "ít lỗi hơn là tiến triển" và luật "lượt sửa bị hoàn lại" bị bỏ hẳn.
2. **Lệnh nào không biết chắc thì không dùng để ghép hay để tính là đạt.** Lệnh bị che một phần không ghép với lệnh nào. Lệnh có thể giấu lỗi được đếm riêng.
3. **Phiên luôn được đọc trọn vẹn hoặc không đọc.** Không còn cắt giữa phiên theo giờ hay theo trần.
4. **Daemon chỉ trả lời câu ngắn.** Mỗi phần nhiều nhất 100 thông báo, 2 MiB, khoảng 200 ms. Dòng lệnh hỏi lần lượt, ghép và kết luận. Không thêm luồng, khóa, con trỏ lưu hay trạng thái nào.

Vẫn không thêm bảng, cờ, job. Mọi thứ được tính lại mỗi lần hỏi.

30 phiên mẫu được gán nhãn và commit (831cdf51) trước khi viết phần xếp loại; nhãn không đổi. Bản này: 25 phiên đúng nhãn, 6 phiên bị xếp `stuck` đều đúng, 5 phiên thành `unknown` (1 `stuck` thật, 4 `productive`). Vì bản này viết sau khi đã thấy bộ mẫu, con số không phải là tỷ lệ trên phiên thật (F144). 13 phiên từ lượt duyệt nằm ở danh sách riêng và không tính vào đó.

Đo trên Linux: 4.000 thông báo mất 1,4 giây cả lệnh, lời gọi lâu nhất giữ luồng chủ 65 ms. Chưa đo trên Windows với bản này.

## Ghi chú sửa: từng điểm

| Điểm | Bất biến bị vi phạm | Nơi khác cùng bất biến đã kiểm | Lens |
|---|---|---|---|
| D1. Nội dung bị cách ly vẫn hiện; repo tắt thu vẫn được tính | Một báo cáo chỉ nêu skill và bài học mà chính sách hiện tại cho dùng, trong repo đang được thu | Skill: digest, bản L1, tài nguyên (cùng hàm với `brain report`). Bài học: trạng thái, thu hồi, nội dung. Phiên, từng phần của phiên, tên repo, lỗi lặp: lọc theo cùng danh sách repo | 4, 6: fixed here |
| D2. Phiên bị cắt không được ghi là thiếu | Phần đã đọc của một phiên phải là toàn bộ, hoặc phiên được nói rõ là thiếu | `--since`, trần số phiên, trần thông báo, trang bị cắt vì số lượng, byte, thời gian hay cỡ trả lời; nội dung hết hạn; kết quả không có lượt bắt đầu | 7: fixed here |
| D3. Tiến triển sớm che vòng lặp dài | Kết luận về đoạn cuối chỉ phụ thuộc đoạn cuối | Khoảng trống trước vòng lặp, lượt sửa xong trước vòng lặp, lượt chạy không rõ trước vòng lặp | 7: fixed here |
| D4. Kết quả không rõ trong hoặc sau vòng lặp vẫn thành `stuck` | Điều không rõ không bao giờ được coi là "không có gì" | Lệnh không có kết quả, bị ngắt, chạy nền, có thể giấu lỗi, bị che; lệnh chạy song song kết thúc sau; lượt sửa cuối chưa được kiểm | 7: fixed here |
| D5. Phiên thiếu dữ liệu bị tính là "không gặp lỗi" | Chỉ nói "không có" khi đã xem hết | Trước, sau; tỷ lệ lệnh lỗi (giờ là khoảng); lỗi lặp chỉ đếm điều đã thấy; `not_known` có cột riêng | 7: fixed here |
| D6. Giữ luồng chủ quá lâu | Mỗi lời gọi chiếm luồng chủ ngắn hơn nhiều so với hạn chờ của agent | Danh sách phiên, từng phần, nội dung nằm trong file riêng (chậm nhất trên Windows): trần thời gian kiểm sau mỗi thông báo. `brain report` cũ không đổi | 5: fixed here |
| D7. Phiên còn chạy bị coi là đã dừng | "Im lặng" phải tính trên mọi dấu hiệu nhận được | Giờ bắt đầu, giờ cuối, `--since`, khoảng trống gần phiên: đều dùng mọi loại thông báo | 7: fixed here |
| D8. Hai lệnh bị che bị coi là một | Chỉ ghép hai lượt chạy khi biết chúng giống nhau | Vòng lặp, lượt sửa xong, thời gian tới lúc đạt, lượt chạy lại không rõ | 6, 7: fixed here, phần mất đi ghi ở F146 |
| D9. Trước, sau tính từ lúc nộp | Mốc so sánh là lúc thứ được đo bắt đầu có tác dụng | Skill và bài học đều lấy lần đầu được đưa ra trong chính repo đó; đưa ra ở repo khác không tính; phiên đang chạy lúc đó không ở bên nào | 10: fixed here |
| D10. Thời gian tới lúc đạt đi qua khoảng trống, hoặc âm | Một khoảng thời gian chỉ được báo khi hai đầu và phần giữa đều biết | Lượt chạy không rõ ở giữa, đồng hồ bị chỉnh lùi, thiếu thông báo | 7: fixed here |
| D11. Khoảng trống chỉ gắn với một phiên | Dữ liệu mất mà không rõ của ai thì tính cho mọi phiên có thể liên quan | Hai phiên song song, khoảng trống trước phiên đầu, sau phiên cuối, giữa hai phiên xa nhau, khoảng trống đã đóng | 7: fixed here |
| D12. Phiên không dùng được bị bỏ im lặng | Mọi thứ bị loại đều được đếm và nêu lý do | Không có lệnh, không mã phiên, Codex, repo tắt thu, phiên cũ, phiên không vừa, skill chưa đưa ra lần nào, skill không rõ lỗi gốc | 7: fixed here |
| D13. Giờ của lỗi lấy theo giờ phiên; ghi chú sai mã lỗi | Một mốc giờ phải là giờ của chính điều nó mô tả | Lần đầu, lần cuối của lỗi lặp; giờ bắt đầu và kết thúc phiên; ghi chú này: daemon cũ trả `invalid_input` | 10, 11: fixed here |
| D14. Bản ghi hỏng gây lỗi không có mã | Mọi lỗi ra ngoài đều có mã đã định | Nội dung và siêu dữ liệu, JSON sai và JSON không phải object, SQLite; thân câu hỏi sai kiểu | 7: fixed here |
| T0. Test dùng đường dẫn chỉ đúng trên Linux | Test chỉ dựa vào điều đúng trên mọi hệ điều hành | Các test khác của hai file: chạy trên Windows ở lượt duyệt | 10: fixed here |
| T1. `pytest -v` đạt sau vòng lặp `pytest` | Như D4 | Như D4 | 7: fixed here |
| T2. `pytest \| tail` lỗi mà tính là đạt | Mã thoát chỉ được dùng cho điều nó chứng minh | Số lệnh đạt, tỷ lệ lỗi, `productive`, "không gặp lỗi", thời gian tới lúc đạt | 10: fixed here |
| T3. Crash bị coi là "ít lỗi hơn" | Ít dòng lỗi hơn không chứng minh tiến triển | Luật này bị bỏ, không còn nơi nào so số dòng | 10: fixed here |
| T4. Số sau dấu hai chấm bị xóa hết | Chỉ bỏ phần chắc chắn đổi theo lượt chạy | Số dòng của file, giờ, thời lượng, UUID, địa chỉ, thư mục tạm: đều có cặp test giống và khác | 10: fixed here |

Ba gợi ý của agy: tách việc khỏi luồng chủ thành từng phần đã làm; rút gọn đường dẫn trong dòng lỗi và ghép phiên qua hai luồng để ở F147.

## 11 lens cho phần mới viết

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không ghi gì (có test so file kho trước và sau) |
| 2. Restore | holds: không thêm trạng thái. Thu hồi và cách ly đọc từ kho chính sách, kể cả khi kho chính về bản cũ (có test) |
| 3. Binary và dữ liệu cũ | holds: không đổi schema. Thông báo trước SP5 không có `call_ref` nên phiên đó được đếm là không có lệnh. Daemon cũ trả `invalid_input` cho đường dẫn mới |
| 4. Mọi đường | holds: JSON và bản chữ dùng cùng dữ liệu; phần của phiên lọc repo như danh sách phiên. Sau khôi phục trực tuyến, dịch vụ được dựng lại qua cùng một hàm như lúc khởi động |
| 5. Tranh chấp | holds: mỗi phần là một giao dịch đọc ngắn. Giữa hai phần, phiên có thể có thêm thông báo; khi đó phiên vừa được làm tiếp, và kết quả tính trên những gì đã đọc. Không có khóa giữ giữa hai phần |
| 6. Quyền và danh tính | holds: cả hai đường dẫn qua cửa của lệnh chủ dự án (có test). Biết mã phiên của repo khác không đọc được phiên đó |
| 7. Giới hạn và điều chưa biết | fixed here: xem bảng trên. Phiên mới nhất luôn được đọc, để một phiên rất dài không làm báo cáo trống. Quá 20 khoảng trống thì gộp thành một khoảng phủ hết, chỉ làm kết luận thận trọng hơn |
| 8. Điều gì đã ra ngoài | holds: daemon trả dòng lỗi đã lọc, mã băm của lệnh, không trả lệnh hay đường dẫn thư mục. Bản chữ không in mã phiên. Chỉ ra kênh của chủ |
| 9. Bên ngoài daemon | holds: nếu Claude Code đổi hình dạng kết quả thì lệnh thành "không rõ kết quả". `bashEditDiff` được bỏ qua khi đọc mã thoát, trường lạ khác vẫn làm kết quả thành không rõ |
| 10. Bằng chứng | holds: 137 test, đi từ hook thật tới câu trả lời. Cố ý làm hỏng 75 chỗ, test bắt đủ sau khi thêm test cho 12 chỗ lọt lần đầu và bỏ 4 điều kiện thừa |
| 11. Tài liệu | fixed here: đặc tả 12.3, hướng dẫn cài đặt, F144 đến F147 |

## Giới hạn

- Vòng lặp chỉ sửa file bằng lệnh shell, phiên luân phiên hai lỗi, và phiên bớt dần lỗi đều thành `unknown` (F144).
- Lệnh bị che không ghép được (F146).
- Cùng một phép kiểm chạy bằng lệnh khác (`pytest` và `pytest -v`) là hai phép kiểm. Lượt đạt của lệnh kia vẫn chặn `stuck`.
- Dòng lỗi chung chung (như `KeyError: 'id'`) có thể nối hai lỗi khác nhau ở hai phiên.

## Vòng 2: sửa cho a4ff8481

Lỗi của vòng 2 có một gốc chung: bản trước liệt kê từng trường hợp phải nghi ngờ, nên trường hợp chưa kể tới thành kết luận. Bản này đảo lại: liệt kê điều phải biết, thiếu bất cứ điều gì thì là `unknown`. Hai hàm `_ended_there` và `_may_be_fixed` bị bỏ, thay bằng một điều kiện: từ lần đầu của 4 lần thử cuối, mọi lệnh đều thấy rõ là lệnh nào và kết thúc ra sao. Không thêm trạng thái lưu, cờ hay khóa.

Cái giá là bỏ sót nhiều hơn: 30 phiên mẫu còn 24 phiên đúng nhãn (trước là 25), 5 phiên bị xếp `stuck` đều đúng. Trên máy thật, phần lớn lệnh có `|` hoặc bị che, nên `stuck` sẽ hiếm khi xuất hiện (F144, F146).

| Điểm | Bất biến bị vi phạm | Nơi khác cùng bất biến đã kiểm | Lens |
|---|---|---|---|
| A1. Lệnh bị che đạt giữa vòng lặp | Chỉ gọi `stuck` khi biết mọi lệnh trong đoạn đó | Lệnh bị che đạt, lỗi, không kết quả; lệnh có thể giấu lỗi; trước đoạn đó thì không tính | 7: fixed here |
| A2. Phiên mất hết nội dung biến khỏi trước, sau | Phiên không đọc trọn thì vào "không rõ" | Hết hạn, chỉ có lượt sửa kèm khoảng trống, không vừa trần, không có lệnh mà có khoảng trống. Phiên còn mở và phiên của Codex không thuộc phạm vi; phiên cũ không liệt kê được đếm riêng | 7: fixed here |
| A3. Giờ hỏng gây lỗi không mã | Bản ghi hỏng luôn cho `integrity_failure` | Giờ ở đầu, giữa, cuối phiên, cạnh khoảng trống; JSON sai, không phải object, lồng quá sâu | 7: fixed here |
| A4. Phiên đổi trong lúc đọc | Nhiều lượt đọc phải cho kết quả của một thời điểm, hoặc nói là thiếu | Phiên chạy tiếp: chỉ lấy tới vị trí cuối lúc lập danh sách. Tắt thu, khôi phục, xóa: số nhận được khác số đã liệt kê thì cả phiên là thiếu dữ liệu | 5: fixed here |
| A5. Lệnh chạy song song không có kết quả | Như A1 | Lệnh bắt đầu trước đoạn đó mà chưa thấy kết thúc, hoặc kết thúc bên trong | 7: fixed here |
| A6. Danh sách phiên không có trần thời gian | Tài liệu không hứa điều mã không làm | Sửa câu trong đặc tả; 180.000 thông báo mất 0,52 giây; ghi F148. `brain report` cũng đọc hết lịch sử (F140) | 5, 11: fixed here phần tài liệu |
| A7. Một phiên bị đếm hai lần | Các nhóm bị loại không chồng nhau | Còn mở, không có lệnh, chưa đọc, đã xếp loại: mỗi phiên vào đúng một nhóm. Thêm số chưa đọc theo từng repo | 10: fixed here |
| A8. `stuck` bị cắt khỏi bản chữ | Phần bị lược phải thấy được ở cả hai bản | Phiên `stuck` đứng đầu danh sách nên chỉ bị cắt khi có trên 50, và khi đó có dòng đếm. Danh sách repo, lỗi, skill đều có dòng đếm riêng | 4: fixed here |
| A9. Khoảng trống `closed` bị bỏ qua | Mọi dòng trong `capture_gaps` là dữ liệu thiếu | `open`, `closed`, `producer`, sau thông báo cuối. Phần bài học vẫn theo F40 | 7: fixed here |
| A10. `--since` đếm cả thông báo cũ | Mỗi số chỉ tính trong khoảng đã hỏi | Phiên được lấy trọn theo định nghĩa, có ghi; thông báo không phiên được lọc từng cái | 10: fixed here |
| A11. Hai tầng hiểu khác nhau về công cụ đọc được | Một câu hỏi chỉ có một nơi trả lời | `READABLE_TOOL` dùng ở cả phần đọc, nhóm, trước và sau. Thiếu `tool_name` là thiếu dữ liệu | 4: fixed here |
| N1. Dòng lỗi bị che được coi là giống nhau | Phần bị che không chứng minh hai thứ giống nhau | Dòng bị che, dòng dài trên 2.000 ký tự, quá 50 dòng, kết quả bị công cụ cắt: phiên không còn là trọn vẹn. Dòng trên 200 ký tự có mã của cả dòng để so. `stuck`, lỗi lặp, trước và sau đều dùng chung | 7: fixed here |
| N2. Thời lượng đang được kiểm bị xóa | Chỉ bỏ phần không thể là giá trị đang được kiểm | Thời lượng, ngày, UUID, số hệ 16 nay được giữ. Còn bỏ: giờ ở đầu dòng, số dòng, địa chỉ của object, thư mục tạm | 10: fixed here |

Gợi ý của agy: `!` đảo mã thoát (đã làm, coi như không rõ); cắt danh sách skill từ bản được đưa ra gần nhất (đã làm).

| Lens, cho phần mới viết | Kết quả |
|---|---|
| 1, 2, 3, 6, 8, 9 | holds: như bảng vòng 1; phần sửa không thêm ghi, đường dẫn, quyền hay dữ liệu trả ra ngoài. Daemon trả thêm vị trí cuối của phiên và một cờ cho biết dòng lỗi có đủ không |
| 4 | holds: `stuck`, `productive`, thời gian, lỗi lặp, trước và sau dùng chung một luật về điều không rõ |
| 5 | fixed here: kết quả là của lúc lập danh sách |
| 7 | fixed here: bảng trên |
| 10 | holds: 171 test ở hai file. Cố ý làm hỏng khoảng 110 chỗ; còn 2 chỗ lọt: một mốc lệch đúng một thông báo, và một lượt dừng đọc sớm không đổi kết quả |
| 11 | fixed here: đặc tả 12.3, hướng dẫn, F144, F146, F148 |

## Vòng 3: sửa cho 6a8910e0

Hai trong bốn lỗi chặn có cùng gốc: "lỗi giống nhau" được suy ra từ vài dòng được chọn, nên điều nằm ở dòng khác bị bỏ qua. Bản này không chọn dòng nữa: hai lần lỗi giống nhau khi **toàn bộ** kết quả giống nhau. Danh sách dòng lỗi chỉ còn dùng để tìm lỗi lặp giữa hai phiên. Lỗi chặn thứ ba được sửa bằng một luật đối xứng: mọi phép kiểm khác phải luôn kết thúc như nhau. Không thêm trạng thái lưu, cờ, khóa hay đường dẫn.

30 phiên mẫu: vẫn 24 phiên đúng nhãn, 5 phiên bị xếp `stuck` đều đúng.

| Điểm | Bất biến bị vi phạm | Nơi khác cùng bất biến đã kiểm | Lens |
|---|---|---|---|
| J1. Test khác nhau hỏng mà chữ ký giống nhau | Hai kết quả chỉ giống nhau khi mọi phần của chúng giống nhau | jest, vitest, mocha, go, cargo, gradle, dotnet, pytest rút gọn: so toàn bộ kết quả nên không phụ thuộc trình chạy test. Lỗi lặp giữa hai phiên: dòng chỉ gồm số và từ chung bị bỏ | 7, 9, 10: fixed here |
| B2. Phần bị che ở dòng không có từ khóa lỗi | Có phần bị che hoặc bị cắt ở bất cứ đâu thì chưa biết hết kết quả | Dòng thường, dòng lỗi, cả dòng bị che, kết quả bị công cụ cắt, dòng quá dài; dùng cho `stuck`, phiên trọn vẹn, trước và sau | 7: fixed here |
| B1. Phép kiểm khác đạt sau một khoảng không rõ | Không chứng minh được có tiến triển thì không có nghĩa là không có | Lần lỗi trước nằm trong khoảng trống, lần chạy không có kết quả, bị ngắt, hết hạn, bị che, có thể giấu lỗi; phép kiểm khác vẫn lỗi nhưng lỗi đã khác | 7: fixed here |
| B3. Phiên gốc không trọn vẹn | "Không gặp" cần biết hết cả hai phía | Phiên gốc có khoảng trống, lệnh giấu lỗi, kết quả bị che hoặc cắt. Báo cáo có thêm `all_errors_known` | 7, 10: fixed here |
| O1. Giờ hỏng ở sát biên | Bản ghi hỏng và câu hỏi sai đều cho lỗi có mã | Năm 1, năm 9999, giờ cạnh khoảng trống, giờ đưa ra skill và bài học, `after` quá lớn | 7: fixed here |
| O2. Cổng bị coi là số dòng | Chỉ bỏ phần không thể là giá trị đang kiểm | Chỉ còn đuôi file mã nguồn, không nằm trong URL; `line N` chỉ trong traceback của Python; giờ chỉ ở đầu dòng nhật ký; dạng `(12,5)` chỉ ở đầu dòng của trình biên dịch | 10: fixed here |
| O3. Tên skill khác nhau ở hai báo cáo | Hai báo cáo đặt tên và xét "đang dùng" theo một luật | Dùng chung một hàm với `brain report` (thêm hàm đọc, không đổi hành vi của báo cáo đó) | 4: fixed here |

| Lens, cho phần mới viết | Kết quả |
|---|---|
| 1, 2, 3, 6 | holds: không thêm ghi, quyền hay định dạng lưu |
| 4 | holds: `stuck` và mọi phép kiểm khác dùng chung một phép so; phiên trọn vẹn dùng chung cho cả hai phía của trước, sau |
| 5 | holds: vẫn đọc từng phần; mã băm tính trên một thông báo mỗi lần |
| 7 | fixed here: bảng trên |
| 8 | holds: daemon trả thêm mã băm của kết quả lệnh, không trả kết quả. Phần bị che thì không có mã băm |
| 9 | holds: trình chạy test đổi cách in thì hai kết quả khác nhau, thành `unknown` |
| 10 | holds: 219 test ở hai file; cố ý làm hỏng khoảng 100 chỗ, chỗ còn lọt đều là điều kiện chỉ để chạy nhanh |
| 11 | fixed here: đặc tả 12.3, F144, F146 |

Các biện pháp cũ vẫn giữ và vẫn có test: khoảng trống tính cho mọi phiên có thể liên quan, phiên xét theo lúc lập danh sách, lệnh có thể giấu lỗi không tính là đạt, phần đọc từng đoạn ngắn.

## Thiết kế lại sau vòng 4

Cả bốn vòng đều tìm được một phiên mà nhãn nói sai, vì thông báo không chứa đủ điều cần để kết luận. Vì vậy phần kết luận bị bỏ hẳn, không vá thêm:

- Bỏ: nhãn phiên và lý do, `complete`, `all_errors_known`, cột "không gặp", 30 phiên mẫu có nhãn và 13 phiên từ các lượt duyệt. Phần quy tắc từ 429 còn khoảng 375 dòng, bài kiểm tra kèm dữ liệu mẫu bớt hơn 500 dòng.
- Thay bằng: lệnh nào lỗi với cùng kết quả bao nhiêu lần liên tiếp, bao nhiêu lần sau khi sửa file, từ giờ nào tới giờ nào, dòng lỗi đầu tiên. Người đọc tự kết luận.
- Không thêm trạng thái lưu, cờ, khóa, đường dẫn hay loại dữ liệu mới. Báo cáo của chủ dự án nay hiện 200 ký tự đầu của lệnh, lấy từ bản đã qua bộ lọc riêng tư, qua cùng kênh chỉ chủ dự án gọi được.

| Điểm | Bất biến bị vi phạm | Nơi khác cùng bất biến đã kiểm | Lens |
|---|---|---|---|
| B-2. Phép kiểm khác đã tiến triển trước vòng lặp mà vẫn là `stuck` | Không kết luận điều mà dữ liệu không chứng minh được | Nhãn `stuck`, `productive`, `unknown`, "không gặp" ở phần trước và sau: đều bỏ. Các câu chữ của báo cáo, đặc tả, hướng dẫn không còn kết luận thay người đọc | 7: fixed here, bằng cách bỏ tính năng |
| J3. Sửa bằng `--fix` rồi kiểm bằng lệnh khác | Như trên | Báo cáo chỉ nói về lần chạy kế tiếp của chính lệnh đó; giới hạn ghi ở 12.3 và F144 | 7: fixed here, như trên |
| B-1. Lệnh bị che một phần được tính là đạt | Một lệnh chỉ là đạt khi thấy hết lệnh và không phần nào giấu được lỗi | Đếm lệnh, tỷ lệ lệnh lỗi, thời gian tới lúc đạt: dùng chung một hàm. Lệnh bị che mà lỗi thì vẫn là lỗi. `!` nay cũng vào nhóm này thay vì "không rõ" | 7: fixed here |
| J2. Lệnh mất thông báo bắt đầu không được đếm | Mỗi lệnh có dấu vết trong kho được đếm đúng một lần | Chỉ có bắt đầu, chỉ có kết quả, cả hai, nội dung hết hạn (đếm riêng), thiếu tên công cụ; dòng lỗi của lệnh mất phần bắt đầu cũng được dùng cho lỗi lặp | 7, 10: fixed here |
| O-1. Giờ sát biên làm `brain report` lỗi không mã | Bản ghi hỏng luôn cho lỗi có mã | Giờ của thông báo, khoảng trống và lượt đưa ra đúng. Giờ của skill đọc bằng hàm chung với `brain report` (khu vực đã dừng) nên cả hai lệnh còn lỗi: ghi F149 | 7: chuyển thành F149 |
| O-2. Gộp khoảng trắng làm hai kết quả khác nhau thành giống | Chỉ bỏ qua phần đã nêu tên | Mã băm giữ nguyên khoảng trắng. Dòng lỗi hiển thị vẫn được gộp để dễ đọc | 10: fixed here |
| O-3. Cổng trong `proxy.cc:8080`; J4. Cùng câu lỗi ở dòng khác | Điều bị bỏ qua khi so phải được nói rõ | Định nghĩa trong báo cáo và đặc tả 12.3 nêu đủ danh sách và ví dụ cổng | 11: fixed here |
| O-4. Thời gian tới lúc đạt đi qua lần chạy bị che | Khoảng thời gian chỉ tính trên các lần chạy của cùng một lệnh thấy rõ | Lệnh bị che không bao giờ là cùng lệnh với lệnh thấy rõ, vì bộ lọc luôn che giống nhau. Kết quả bị che mà mã khác 0 thì vẫn là một lần lỗi, nên thời gian vẫn tính từ lần lỗi đầu | 7: holds |

| Lens, cho phần mới viết | Kết quả |
|---|---|
| 1, 2, 3, 6 | holds: không thêm ghi, quyền hay định dạng lưu |
| 4 | holds: tổng của nhóm, từng phiên, lỗi lặp, trước và sau đều lấy từ một lần đếm |
| 5 | holds: vẫn đọc từng phần ngắn, không đổi |
| 7 | fixed here: bảng trên. Phiên thiếu dữ liệu có cờ riêng, chuỗi lỗi không đi qua chỗ thiếu |
| 8 | holds: có thêm chữ của lệnh, đã qua bộ lọc, chỉ tới chủ dự án. Không vào nhật ký, không gửi ra ngoài |
| 9 | holds: trình chạy test đổi cách in thì chuỗi bị ngắt, tức là báo ít đi chứ không báo sai |
| 10 | holds: 167 test ở hai file; cố ý làm hỏng 58 chỗ, hai chỗ còn lọt không đổi kết quả (đã bỏ hẳn hoặc trùng với điều kiện khác) |
| 11 | fixed here: đặc tả 12.3 và 12.4, hướng dẫn, F144 đến F147, thêm F149 đến F154 |

## Duyệt và đo bản 17195c0f

- **Codex (gpt-6-luna, thiết lập mặc định): APPROVE, không có phát hiện.** Đây là một lượt duyệt nhẹ: Codex chỉ đọc mã, không chạy test, không nêu phản ví dụ đã thử, và không xem đường gọi của chủ dự án hay hook. agy không duyệt bản này, vì chủ dự án đã đổi người duyệt chính sang Codex ngày 2026-12-25.
- **Windows:** 250/250 test của hai báo cáo đạt.
- **Kho thật, đếm bằng một chương trình viết riêng:** tổng số lệnh khớp (71). 11 lệnh thiếu ở vòng 4 nay được đếm. Còn khác 2 lệnh in kết quả rất dài (F154). Kho chưa có lệnh nào lỗi, nên phần lỗi nhiều lần được thử bằng một phiên dựng qua hook thật: khớp hết.
- **Các ca của vòng 4 chạy lại:** đều hết, trừ giờ hỏng của skill (F149). Hai điểm thấp tìm thêm: câu sai về F149 (đã sửa ở trên) và F153.
- Lời gọi lâu nhất giữ luồng chủ 219 ms. Sau lượt duyệt chỉ sửa tài liệu, không sửa mã.

## Thu hẹp sau vòng 5

Codex (gpt-6.3-astra) duyệt f505f573: REJECT, 10 điểm, cả 10 tái hiện được. Không điểm nào là kết luận sai về phiên; chúng nằm ở chỗ báo cáo nói nhiều hơn dữ liệu cho biết, và ở thời gian xử lý. Cách sửa chung là nói ít lại:

- Bỏ "đạt". Báo cáo chỉ nói mã thoát là 0, nên không còn phải đoán lệnh nào giấu được lỗi. Tỷ lệ lệnh lỗi thành một con số thay cho một khoảng.
- Bỏ việc gộp khoảng trắng. Chỉ còn một danh sách những gì không so, dùng cho cả kết quả lẫn dòng lỗi, và báo cáo in danh sách đó.
- Không thêm trạng thái lưu, khóa, cờ hay đường dẫn. Phần rút gọn thông báo chuyển vào trong vòng đọc có hạn giờ.

| Điểm | Bất biến bị vi phạm | Nơi khác cùng bất biến đã kiểm | Lens |
|---|---|---|---|
| B1. Phiên hết hạn nội dung được tính là đã đọc | Chỉ phiên cho thấy ít nhất một lệnh kết thúc ra sao mới nằm trong mẫu số | Hết hạn toàn bộ, chỉ còn lệnh chưa có kết quả, chỉ có lượt sửa và thiếu dữ liệu: vào `not_read`. Đọc được một phần: có cột `partly_read`. Chỉ có lượt sửa và không thiếu gì: không tính. Phiên gốc hết hạn: vào `without_a_known_error` | 7: fixed here |
| B2. Khác biệt không nêu vẫn bị bỏ qua | Chỉ bỏ qua đúng những gì danh sách nêu | Xuống dòng ở cuối, `\v`, `\r\n`, mã xóa dòng và di chuyển con trỏ, `line N` ngoài traceback, kết quả chứa sẵn chữ thay thế | 10: fixed here |
| B3. `cat <(pytest)` được tính là đạt | Một con số không khẳng định nhiều hơn mã thoát cho biết | `make`, `sh x.sh`, `>( )`, shell lồng nhau, PowerShell: đều chỉ là "kết thúc bằng 0". Phần lệnh lỗi rồi kết thúc bằng 0, tỷ lệ lỗi, câu chữ, đặc tả, hướng dẫn | 7: fixed here |
| B4. Hạn 200 ms không tính phần xử lý | Hạn của luồng dùng chung bao trọn việc chiếm luồng đó | Đọc file, lọc dòng lỗi và so khớp nay cùng một hạn. Có thể vượt nhiều nhất một thông báo, mà bộ lọc giới hạn kết quả ở 64 KiB: dưới 120 ms ở ca xấu nhất trên Linux. Danh sách phiên: F148 | 5: fixed here |
| B5. Lỗi khác nhau ở hai phiên bị gộp | Cách hiển thị không đổi danh tính của lỗi | Khoảng trắng, tab, thụt lề, `line N`; dùng cho lỗi lặp, trước và sau | 10: fixed here |
| B6. Không nêu lệnh đã hết lỗi | Điều đặc tả hứa phải có trong cả bản chữ và JSON | Nhiều lệnh trong một phiên, một lệnh nhiều lần, đồng hồ bị chỉnh lùi (vẫn nêu tên, không có thời gian), danh sách bị cắt có số còn lại | 11: fixed here |
| L1. Nội dung bị thay cùng số lượng | Lời hứa về thời điểm không vượt quá điều được kiểm | Đặc tả và chú thích chỉ còn nói "đọc tới thông báo cuối đã liệt kê"; phần còn lại là F155 | 2: thu hẹp lời hứa |
| L2. `--since` bị làm tròn khi in | Mốc in ra là mốc đã dùng | Phần lẻ của giây, múi giờ. `brain report` ở khu vực đã dừng, không đổi | 11: fixed here |
| L3. Câu về thông báo không đọc được | Thông báo và lệnh là hai số khác nhau | Định nghĩa, bản chữ, đặc tả | 11: fixed here |
| L4. Bốn chỗ hỏng mà test không bắt | Test của một luật phải hỏng khi luật đó bị bỏ | Định nghĩa, `actual: N`, lần đưa ra mới nhất, quyền gọi với yêu cầu đúng và đúng mã lỗi: đều có test | 10: fixed here |
| Thêm: lần chạy thiếu thư mục nằm giữa chuỗi lỗi | Điều không rõ thì ngắt chuỗi | Thông báo thiếu thư mục nay là thông báo không đọc được | 7: fixed here |

| Lens, cho phần mới viết | Kết quả |
|---|---|
| 1, 2, 3, 6 | holds: không thêm ghi, quyền hay định dạng lưu |
| 4 | holds: tổng nhóm, từng phiên và các danh sách lấy từ một lần đếm |
| 5 | fixed here: B4 |
| 7 | fixed here: B1, B3 |
| 8 | holds: như vòng trước, chữ của lệnh đã qua bộ lọc và chỉ tới chủ dự án |
| 9 | holds: trình chạy test đổi cách in thì chuỗi bị ngắt, tức là báo ít đi |
| 10 | fixed here: L4 |
| 11 | fixed here: đặc tả 12.3, 12.4, hướng dẫn, F146, F155 |

## Bớt tiếp sau vòng 6

Codex (gpt-6.3-astra) duyệt 607f63cc: REJECT, 11 điểm, cả 11 tái hiện được. Sửa bằng cách bớt đi; không thêm cơ chế nào.

| Điểm | Bất biến bị vi phạm | Nơi khác cùng bất biến đã kiểm | Lens |
|---|---|---|---|
| R1. URL và `/opt/tmp` bị coi là thư mục tạm | Chỉ bỏ qua đúng những gì danh sách nêu | Phải là đầu đường dẫn: `/tmp`, `/private/tmp`, `/var/folders`, `X:\...\Temp`. Danh sách nay nêu đúng các đường dẫn đó. Ổ Windows có thư mục `Temp`: F156 | 10: fixed here |
| R2. Chữ thay thế trùng chữ có sẵn | Chữ do báo cáo thay vào phân biệt được với chữ có sẵn | Mọi chỗ thay dùng ký tự NUL; kết quả tự có NUL thì không được coi là giống kết quả nào. Dòng lỗi không còn bị thay gì ngoài màu | 10: fixed here |
| R3. Dòng tổng kết bị coi là lỗi chung | Hai phiên chỉ có chung lỗi khi dòng đó nêu lỗi | `deselected`, `xfailed`, `rerun`, tên test hỏng, `raise X`, tên lỗi không có nội dung: đều bị bỏ. Dùng cho lỗi lặp, trước và sau. Câu chữ nói rõ nguyên nhân có thể khác | 7: fixed here |
| R4, R8. Nói sai về cấu trúc lệnh, đặc tả và mã khác nhau | Thấy một ký tự không chứng minh ý nghĩa của nó | Bỏ hẳn số đó và mọi mã đọc cú pháp shell. Một câu chung nói mã 0 không chứng minh mọi phần đều chạy được | 7, 11: fixed here |
| R5. Định nghĩa thiếu lý do | Định nghĩa nêu mọi lý do được đếm | Công cụ, lệnh, thư mục, mã lời gọi | 11: fixed here |
| R6. Phép so không nói phần bỏ qua | Mỗi phép so nói rõ nó bỏ qua gì | Kết quả lệnh: in danh sách. Dòng lỗi: so nguyên văn, chỉ bỏ màu, định nghĩa có nói | 11: fixed here |
| R7. Bỏ một định nghĩa mà test vẫn đạt | Test của một luật phải hỏng khi luật bị bỏ | Test nêu đủ 12 định nghĩa | 10: fixed here |
| R9. Lệnh bị cắt không có dấu | Phần bị cắt phải nhận ra được | Lệnh kết thúc bằng `...`; dòng lỗi đã có `...` và mã | 10: fixed here |
| R10. Phiên bắt đầu đúng mốc | Câu chữ khớp phép so | "Từ lần đầu trở đi" ở định nghĩa và đặc tả | 11: fixed here |
| R11. Nói chắc điều chưa kiểm về Codex | Điều chưa biết ghi là chưa biết | Câu trong báo cáo khớp F145 | 7, 11: fixed here |

Lens 1, 2, 3, 5, 6, 8, 9: holds, như bảng vòng 5; vòng này chỉ bớt mã đọc lệnh, thu hẹp hai biểu thức và đổi câu chữ.

Kết quả của 607f63cc trên Windows: 265/265 bài kiểm tra đạt; lời gọi dài nhất trên luồng chủ 203 đến 241 ms (383 đến 402 ms với kết quả một ký tự mỗi dòng); kho thật có 71 lệnh ở cả báo cáo lẫn cách đếm độc lập (57 so với 59 lệnh kết thúc bằng 0, khác nhau vì F154).

## Lượt duyệt cuối (vòng 7)

Codex (gpt-6.3-astra) duyệt 1ea4da94: **REJECT**, 7 điểm, cả 7 tái hiện được. Tổng khu vực: 7. Codex xếp B1 đến B4 là chặn, L1 đến L3 là thấp. Mã không được sửa thêm: khu vực đã quá mốc dừng, nên việc merge với các giới hạn này do chủ dự án quyết định.

| Điểm | Đánh giá của người sửa | Nơi ghi |
|---|---|---|
| B1. Hai đường dẫn tạm nối liền nhau | Thấp, hiếm | F160 |
| B2. Dòng tổng kết của cargo là lỗi chung | Vừa. Câu trong báo cáo vẫn đúng (cùng một dòng, nguyên nhân có thể khác), nhưng gây nhiễu, và đặc tả đã nói quá | F157; sửa đặc tả và định nghĩa |
| B3. Bỏ dòng lỗi sau dòng thứ 50 mà không báo | Thấp đến vừa | F158; định nghĩa và đặc tả nay nêu mức 50 |
| B4. Bỏ vài lỗi chỉ gồm từ chung | Thấp, báo thiếu | F159 |
| L1, L3. Bản cắt trùng bản gốc; danh sách bỏ qua thiếu hai dạng | Thấp | F160 |
| L2. Phiên không có mã lời gọi nào | Thấp | F161 |

Sau lượt duyệt chỉ có câu chữ thay đổi: một định nghĩa trong báo cáo, đặc tả 12.3, và các mục F157 đến F161.

Windows, bản 1ea4da94: 257/257 bài kiểm tra đạt; lời gọi dài nhất trên luồng chủ 204 đến 238 ms (320 đến 369 ms với kết quả một ký tự mỗi dòng). Kho thật: 71 lệnh ở cả hai cách đếm (57 so với 59 kết thúc bằng 0 vì F154); không có lệnh lỗi nào, nên phần so lỗi giữa các phiên **chưa được kiểm trên dữ liệu thật**.

## Lỗi trên daemon thật sau khi merge

Sau khi cài `ce0371fc`, `brain report sessions` luôn trả `invalid_input` trên kho có ít nhất một phiên. Bảy lượt duyệt và mọi lần đo đều không thấy, vì test và script đo gọi thẳng phần tính rồi tự chuyển sang JSON. `session signals / lens 10`: vòng 8 (tổng khu vực: 8). Khu vực đã quá mốc dừng, nên việc merge bản sửa này cần chủ dự án đồng ý.

- **Bất biến:** câu trả lời của daemon chỉ gồm các kiểu mà lớp kiểm đường truyền nhận.
- **Nguyên nhân:** `asdict` giữ `tuple` của `holes` và `errors`; `core/_json_parse.py` chỉ nhận `list`.
- **Cách sửa:** đổi hai trường đó thành `list` trong `application/session_report.py`. Không đổi cách tính.
- **Test:** mọi lượt gọi trong `tests/integration/test_session_report.py` nay đi qua `encode_envelope` và `parse_json` như daemon và dòng lệnh. Trước khi sửa, 27 trong 46 test hỏng theo cách này; sau khi sửa, cả 46 đạt.
- **Nơi khác đã rà:** cho mọi câu trả lời của `brain report`, `brain lesson`, `brain skill` và `signer list` trong test đi qua cùng lớp kiểm (292 test): không có lỗi tương tự.

| Lens | Kết quả |
|---|---|
| 1, 2, 3, 5, 6, 8, 9 | holds: không đổi ghi, khóa, quyền, nơi nhận hay dữ liệu gửi đi |
| 4. Mọi đường | fixed here: cả danh sách phiên lẫn từng phần của phiên |
| 7. Giới hạn | holds: nhiều nhất 200 phiên, 20 khoảng trống, 100 thông báo, 50 dòng lỗi, 500 nguồn, dưới mức 1.024 của một mảng |
| 10. Bằng chứng | fixed here: đây là lens của lỗi. Đã thử với daemon thật (dưới đây) |
| 11 | holds: không có câu chữ nào đổi |

**Thử thật trên Windows, bản `0d56ec0f`:** `serve` riêng trên bản sao kho, lệnh gõ như người dùng. `brain report sessions` chạy được với chữ, `--json` và `--since`; cùng kho với mã `ce0371fc` thì trả `invalid_input`. Tổng khớp bộ đếm riêng (71 lệnh). Vì kho thật không có lệnh lỗi, thông báo dựng sẵn được đưa vào bản sao qua hook, hàng đợi và shim thật: báo cáo nêu đúng 3 lần lỗi giống nhau, lần đạt sau đó, một dòng lỗi ở 2 phiên, và phiên thiếu thông báo. 174 test của báo cáo đạt.

**Codex (gpt-6.3-astra): REJECT**, 1 điểm chặn và 7 điểm thấp, tất cả có từ trước bản sửa. Hai câu trả lời của báo cáo phiên được xác nhận là không còn `tuple`. Điểm chặn nằm ở phần gộp skill và chưa có đường nào gọi tới (F163). Bảy điểm thấp là các câu trả lời chưa có trần (F164).
