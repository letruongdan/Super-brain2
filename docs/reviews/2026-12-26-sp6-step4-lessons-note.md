# SP6 bước 4: ghi chú sửa theo review mã

Codex (gpt-6.3-astra) review `e137c2f4...fef5b731` và từ chối với 5 điểm. Đây là vòng 1 của khu vực `lesson feedback`
(khu vực mới, tổng 1). Bản thiết kế đã qua một vòng review riêng, 12 điểm, ghi ở mục 11 của
[thiết kế](../superpowers/specs/2026-12-26-sp6-step4-automatic-lessons-design.md).

## F1 (nặng) · đã sửa

- **Invariant:** một lần gửi chỉ được trả lời "đã lưu" khi mọi thứ nó mang theo đã được lưu, hoặc đã bị bỏ qua vì một
  lý do không đổi được khi gửi lại.
- **Sửa:** `tx_named` đọc bài đang được nêu tên và để lỗi đọc đi ra ngoài; cả giao dịch bị hủy. `tx_readable` (bỏ qua
  và ghi log) chỉ còn dùng khi đưa bài ra.
- **Sibling sweep:** báo có ích (`record_outcome`): cùng lỗi, sửa cùng chỗ. Báo sai kèm `skill_draft` và kèm bài mới:
  cùng một hàm. `serving_facts`, `was_handed_out`, `record_verdict`: vốn đã báo lỗi. Bài bị xóa hay cách ly: trả `None`,
  lần gửi vẫn qua, có test. Đưa bài ra, tìm kiếm, `get_artifact`: giữ cách bỏ qua, vì một bài hỏng không được chặn việc
  (chủ dự án chọn ngày 2026-12-24).

## F2 (vừa) · đã sửa

- **Invariant:** câu chữ đã ngưng chỉ được dùng lại ở đúng bài chủ đã ký, không ở bài khác.
- **Sửa:** số đếm giữ theo từng revision. Revision hiện tại quyết định chính bài đó; revision cũ đã ngưng vẫn chặn câu
  chữ với bài `candidate`.
- **Sibling sweep:** thu hẹp nhiều lần, loại hay chủ đề khác, repo khác: cùng một tập `text_key`. Bài bị rút: dùng
  `withdrawn_texts`, đã đúng. Bài đã ký có cùng câu chữ: vẫn được đưa, đúng ý định. Khôi phục kho: giới hạn đã ghi (F187).

## F3 (thấp) · ghi giới hạn

- **Invariant:** chi phí của một yêu cầu nhỏ không nên tăng theo toàn bộ lịch sử.
- **Quyết định:** 10.000 lời báo thêm khoảng 20 ms, nên chưa thêm chỉ mục hay bộ nhớ đệm. Số ở F187 (5). `record_outcome`
  không nêu bài nào thì không còn đọc lịch sử.
- **Sibling sweep:** số bài trong repo ảnh hưởng nhiều hơn số lời báo; ghi cùng chỗ.

## F4 (vừa) · đã sửa

- **Invariant:** test cho một lần từ chối phải chứng minh điều ngược lại có thể xảy ra, và chính chỗ được kiểm là lý do.
- **Sửa:** cả năm test; revision cũ nay dùng một lần thu hẹp thật; thêm lỗi được chèn sau khi đã ghi lời báo.
- **Sibling sweep:** làm hỏng lần lượt sáu chỗ (quyền của người viết, cấm tự khen, đọc nghiêm ngặt, revision cũ, câu chữ
  bị rút, so revision lúc đưa): chỗ nào cũng có test hỏng theo.

## F5 (thấp) · đã sửa phần test, thu hẹp lời khẳng định

- **Invariant:** lời khẳng định chỉ tới những gì đã chạy.
- **Sửa:** test từ chối so cả hai file kho. Nâng cấp thật từ cặp 16/13, và từ hai trạng thái dở 16/14, 17/13. Thiết kế nói
  rõ đâu là mô phỏng, đâu là bản cài thật.
- **Sibling sweep:** cặp backup khi khôi phục đã có trong danh sách của `restore.py` và test của nó.

## Vòng 2 (`6b3b5a33`)

Codex xác nhận F2, F4, F5 đã đóng và F1 đã sửa cho cả hai loại lời báo, và vẫn từ chối vì một điểm mức vừa: việc kết thúc
với `failure` hoặc `unknown` mà nêu tên một bài không đọc được thì vẫn được nhận.

**Không sửa.** Kết quả đó không ghi gì về bài học, dù bài có đọc được hay không, nên không có lời báo nào bị mất. Bắt nó
thất bại sẽ làm một file bài hỏng chặn việc lưu kết quả thất bại, là thứ chủ dự án yêu cầu phải lưu. Thiết kế và đặc tả
đã viết lại cho rõ: chỉ "bài mà lời báo cần ghi". Invariant của F1 giữ nguyên.

Đã chạy thật trên Windows với một bản sao của kho: nâng cấp, Claude Code gửi bài, Codex nhận, báo sai, bài ngưng ở cả ba
đường, bản cài cũ từ chối kho đã nâng cấp. Báo sai khi file bị chương trình khác khóa: lỗi, không ghi gì, gửi lại thì ghi
đúng một lần.

## Lens

| Lens | |
|---|---|
| 1 Dừng giữa hai bước | fixed here: lời báo cùng giao dịch với lần gửi, có test hủy sau khi ghi |
| 2 Khôi phục, lùi bản | fixed here: revision cũ; khôi phục kho là giới hạn đã ghi |
| 3 Bản cũ | fixed here: ba cặp nâng cấp, so cả hai kho |
| 4 Mọi đường | holds: một `LessonGate`; hai loại lời báo cùng đi qua `tx_named` |
| 5 Đồng thời | not applicable: không thêm khóa, luồng hay việc chờ |
| 6 Quyền, phạm vi | fixed here: F2; lời báo chỉ tính cho bài đã đưa, cùng chủ |
| 7 Đóng khi không biết | fixed here: không đọc được thì từ chối |
| 8 Dữ liệu ra ngoài | holds: lỗi chỉ mang mã; lý do trong evidence qua bộ lọc riêng tư |
| 9 Thế giới bên ngoài | holds: file bị khóa hay mất nay báo lỗi, gửi lại được |
| 10 Bằng chứng | fixed here: F4, F5 |
| 11 Tài liệu | fixed here: thiết kế, đặc tả 8.4, F187 |
