# SP6 bước 2: `brain report sessions`, ghi chú tự kiểm và ghi chú sửa

- **Phạm vi:** lệnh mới chỉ đọc. Tỷ lệ lệnh lỗi, thời gian tới lúc đạt, xếp phiên `stuck`, `productive`, `unknown`, lỗi quay lại ở phiên khác, và trước, sau khi có skill hoặc bài học. Đặc tả 12.1, 12.3, 12.4.
- **Khu vực:** `session signals`: **vòng 1** (tổng khu vực: 1). Bản đầu (a42daf6c) bị agy từ chối với 14 điểm; tự tìm thêm 5 điểm khi chạy trên máy thật. Ghi chú này mô tả bản đã thiết kế lại. Mã của `brain report` (đã ở mốc dừng) chỉ đổi ba câu trong `not_measured`, phần đọc `--since` được tách thành hàm dùng chung, và có thêm hai hàm để đọc trạng thái skill, bài học theo đúng luật có sẵn.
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
