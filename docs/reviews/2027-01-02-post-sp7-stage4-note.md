# Đợt 4 sau SP7: báo cáo và doctor

Gồm F201, F9 (phần skill), F83, F96, F117, F227 và phần đối chiếu W10 đến W12. Kế hoạch: [mục 0](../superpowers/plans/2027-01-02-post-sp7.md).

**Chủ chọn ngày 2027-01-02** cho F96, F117, F227 (khu vực `doctor privacy rescan` đã qua mốc dừng): mỗi lần quét đọc một phần khác của kho, nhật ký luôn được đọc, mã do brain tạo không bị coi là bí mật, không lưu thêm trạng thái. Chỉ làm đúng thiết kế này.

**Chủ chọn cùng ngày** cho F146 và F154 (phần đọc mã thoát đã qua mốc dừng): "Sửa cả hai chỗ". Sự kiện mới thu giữ đường dẫn và tên thường; hiểu thêm kết quả PowerShell và kết quả dài.

**Đối thủ:** không có. Doctor giúp chủ thấy lỗi của chính brain. Người đã ghi được vào kho thì có cùng quyền với brain, nên không có lớp chống họ giấu dữ liệu.

Số lượt: `doctor privacy rescan`: thiết kế mới, chưa qua vòng nào. `doctor skill status`, `outcome next step`, `doctor layer 2`: 0.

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
| F148 (một phần) | Mỗi file chỉ đọc một lần cho một câu hỏi | `read_held_blob_or_none` để `read` tự kiểm vị trí và mã băm |

**Cách đã loại.** F146: lưu mã băm của lệnh gốc (lệnh ngắn bị dò ngược được). F201: brain tự đóng việc khi có `success` (một việc có thể gồm nhiều lần áp dụng, và lời agent khai không phải bằng chứng). F96: lưu vị trí đã quét (thêm trạng thái phải khôi phục và khóa); quét hết mỗi lần (kho lớn dần). F227: bỏ qua mọi chuỗi giống UUID (giấu được bí mật có dạng đó).

## Các chỗ cùng loại đã soát

- **F201:** gọi lại cùng khóa trả đúng câu cũ; việc không có sổ, sổ của công cụ khác, sổ đã đóng, kết quả không phải `success` đều không có câu nhắc. Mẫu chung của câu trả lời khai trong schema.
- **F9:** dùng chung phần đọc câu chữ hỏng với bài học. Nội dung chủ đã xóa không phải là hỏng. Bản gộp chờ và bản bị thay cũng đã xét. `index.status` vẫn hoãn theo F6.
- **F83, F96:** `storage.cas_sample` dùng cùng chỗ bắt đầu ngẫu nhiên. `get_health` sâu, doctor gộp và doctor trực tiếp dùng chung cách xét lớp 2.
- **F146:** hook và brain cùng đi qua một cổng, nên lọc lại không đổi kết quả; quét của doctor vốn đã dùng luật này cho kho; canary nay thử với luật rộng nhất mà một đường vào dùng. Sổ bàn giao, `record_outcome` và tin gửi tay giữ luật cũ.
- **F154:** dùng chung cho phần quan sát của bài học và báo cáo phiên. Đối chiếu với kết quả thật của Claude Code 2.1.358 trên Windows: kết thúc 0, mã khác 0, kết quả dài, `grep` không thấy. Lỗi cmdlet rồi chạy tiếp vẫn tới dưới dạng đạt; đó là lời của công cụ, và báo cáo chỉ nói "kết thúc bằng 0".
- **F117:** `brain.log`, `brain.log.N`, nhật ký của hook; file bị khóa, bị xóa giữa chừng, quá dài.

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
| 10. Test | fixed here: 9 lần phá mã của F9 và phần doctor, bị bắt cả 9. Phần thêm sau: 4 lần, 3 lần bị bắt ngay, lần còn lại (F148) nay có test |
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
