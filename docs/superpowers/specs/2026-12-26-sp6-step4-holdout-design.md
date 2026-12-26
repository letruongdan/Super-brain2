# SP6 bước 4: tạm giấu bài học để đo lợi ích (holdout)

Ngày 2026-12-26. Trạng thái: **thiết kế, chưa có mã.** Đan đã chọn ngày 2026-12-26: làm đủ nhưng để tắt; khi bật thì mỗi việc giấu tối đa một bài, xác suất 10%; hạ một bài học luôn do Đan quyết. Đọc mã ở main `0a81edcb`; đường dẫn tính từ `src/superbrain/`. "Đặc tả" là `2026-10-30-super-brain2-system-design.md`, mục 8.4 và 12.2.

**Tóm tắt.** Khi bật, `prepare_task` chọn ngẫu nhiên một bài trong các bài sắp gửi, rồi với xác suất 10% thì không gửi bài đó. Mỗi việc được gán một lần và giữ nguyên. `brain report holdout` đếm kết quả hai nhóm. Mặc định tắt, và khi tắt thì `prepare_task` gửi bài học y như hiện nay.

**Đối thủ.** Không có. Rủi ro là lỗi của chính mình: giấu nhầm một bài cần thiết, hoặc nói quá điều số liệu cho phép.

## 1. Ba điều mã hiện tại làm ta phải quyết

1. **Bài học không có nhãn an toàn, bảo mật hay mất dữ liệu.** `LessonKind` chỉ có `bugfix`, `preference`, `world`, `strategy`. Đặc tả cấm giấu các bài đó, mà đoán theo từ ngữ thì sẽ sót. Vì vậy chỉ giấu bài **có tên trong danh sách Đan đã ký** (mục 2). Bài mới, bài đã sửa và bài không có trong danh sách luôn được gửi.
2. **Kết quả của việc chưa được lưu khi không có skill nào được dùng.** `tx_record_skill_outcome_usage` chỉ ghi `success`/`failure` vào sự kiện của skill; `skill_submission_outcomes` chỉ ghi `status: declared`. Cần ghi thêm `_outcome` và `_task_id` vào `payload_json` của dòng này, cho mọi việc, kể cả khi holdout tắt. Đây là JSON có sẵn, không đổi schema, và hai trường không được trả cho agent.
3. **Chưa có trạng thái `dormant` của bài học**, nhưng đã có `suspended`: chỉ chủ kho chuyển được, bài không còn được gửi, và muốn dùng lại phải qua kiểm mâu thuẫn. Vì việc hạ luôn do Đan quyết, `suspended` đã làm đúng việc này. Đề nghị **không thêm trạng thái mới**, và sửa đặc tả 8.3, 8.4: "hạ xuống `dormant`" thành "Đan tạm ngưng bằng `brain lesson suspend`".

## 2. Bật và tắt

- `brain holdout show`: đang bật hay tắt, xác suất, các bài trong danh sách, và các bài đang hoạt động nhưng không nằm trong danh sách.
- `brain holdout on --lesson <id> ...`: tạo một yêu cầu; trang duyệt hiện toàn văn từng bài, xác suất, và câu "các bài này có thể không được gửi trong một số việc". Phải ký như các quyết định khác về bài học. Bài loại `preference` bị từ chối ngay khi tạo yêu cầu.
- `brain holdout off`: chạy ngay, không cần ký, vì tắt chỉ làm agent nhận thêm bài.
- Chữ ký ghim: số thứ tự của chính sách, xác suất, và **đủ** `lesson_id`, epoch, revision, digest của từng bài. Mỗi lần bật là một chính sách mới, có seed mới.
- Lưu trong **policy store**: bảng `lesson_holdout_policies`, chỉ thêm dòng, không sửa. Dòng mới nhất có hiệu lực. Restore kho chính vì vậy không bật lại một holdout đã tắt.

## 3. Gán nhóm

Làm trong `offer_lessons`, cùng transaction với Delivery, sau khi `_select` đã chọn xong danh sách:

1. Holdout tắt, hoặc không đọc được chính sách: gửi hết. Không ghi gì.
2. Việc này đã có dòng gán: dùng lại, kể cả khi chính sách đã đổi. Nếu bài được gán nhóm "giấu" thì bỏ nó khỏi danh sách, **trừ khi** holdout đã tắt hoặc bài không còn trong danh sách hiện hành; khi đó gửi và đánh dấu việc là "nhiễm".
3. Chưa có dòng gán, việc **chưa từng nhận** bài nào trước đó: lấy giao của danh sách sắp gửi và danh sách đã ký, đúng cả revision. Rỗng thì gửi hết và không ghi. Không rỗng thì chọn đều một bài trọng tâm, rồi gán "gửi" (90%) hoặc "giấu" (10%).
4. Việc đã nhận bài học trước khi bật holdout: không gán.

Hai lần rút đều tính từ `sha256(seed, task_id, mục đích)`, nên tính lại được. Bài bị giấu không được thay bằng bài khác, để hai nhóm chỉ khác nhau đúng một bài.

Bảng mới `lesson_holdouts` trong kho chính, khóa chính `task_id`, ghi một lần: `delivery_id` đầu tiên, số chính sách, bài trọng tâm (đủ ref), các ref đủ điều kiện, xác suất được chọn (1/n), xác suất bị giấu, nhóm, thời gian. Kho lên v17; policy store lên v14 để bản cũ từ chối cả khi một kho được restore.

**Agent có được biết không?** Không. Câu trả lời của `prepare_task` không nói có bài bị giấu, vì biết thì agent sẽ đi tìm. `brain holdout show` và báo cáo thì nói rõ với Đan.

**Không chặn `search_knowledge` và `get_artifact`.** Agent chủ động tìm thì vẫn thấy bài. Hai lối này không gắn chắc với một việc, và chặn thì có thể giấu mất điều agent đang cần. `get_artifact` ghi `task_id`, nên việc có đọc bài trọng tâm qua lối này được đếm là "nhiễm". Bài thấy trong kết quả tìm kiếm thì **không** đếm được; báo cáo ghi rõ giới hạn đó.

## 4. Báo cáo

`brain report holdout [--since]`, chỉ đọc, mỗi bài một dòng cho mỗi revision và mỗi chính sách:

| Số | Cách tính |
|---|---|
| Số việc mỗi nhóm | theo nhóm được gán, kể cả việc bị nhiễm (intent-to-treat) |
| Kết quả | `success`, `failure`, `unknown` do agent khai cuối cùng trong 7 ngày từ Delivery đầu tiên; không có thì là "không khai", đếm riêng |
| Bằng chứng nhận | `read_ack`, `served_only`, `unknown`, không gộp |
| Nhiễm | việc nhóm giấu mà vẫn nhận bài trọng tâm |
| Đã thấy trước đó | việc nhóm giấu trong checkout đã từng được gửi bài này trước đó (carryover) |

- Tỷ lệ thành công và hiệu hai nhóm, kèm khoảng tin cậy 95% (Newcombe), chỉ hiện khi mỗi nhóm có **ít nhất 30** việc có `success` hoặc `failure`. Dưới mức đó chỉ hiện số đếm và câu "chưa đủ dữ liệu".
- Nhãn luôn là **tương quan**, theo Q7, kể cả khi đủ 30. Báo cáo nói lý do: một người dùng, kết quả do agent tự khai.
- Có từ hai bài đủ số trở lên, hoặc xem nhiều lần, thì khoảng tin cậy không còn đúng 95%. Báo cáo nói điều này, không tự hiệu chỉnh.
- Không có gợi ý hạ bài. Đan đọc số rồi tự quyết.
- Xác suất 10% thì cần khoảng 300 việc cho một bài mới đủ 30 việc bị giấu. Báo cáo hiện con số còn thiếu.

## 5. Khi có sự cố

| Tình huống | Kết quả |
|---|---|
| Mất phản hồi, gọi lại cùng khóa | cùng Delivery, cùng nhóm; `render_offered` dựng từ các dòng đã ghi, trong đó không có bài bị giấu |
| Dừng giữa chừng | dòng gán và Delivery cùng một transaction |
| Restore kho chính về trước lúc gán | việc được rút lại, cùng seed và `task_id`; nếu danh sách sắp gửi đã khác thì có thể ra bài khác. Dòng Delivery cũ cũng đã mất nên không đếm hai lần |
| Restore policy store về trước lúc tắt | holdout có thể bật lại. Sau mọi restore policy store thì coi là **tắt** cho tới khi Đan ký lại |
| Bài bị thu hồi hoặc sửa sau khi gán | bài không được gửi như hiện nay; việc vẫn ở nhóm cũ, và dòng đếm vẫn theo revision đã gán |
| Lỗi khi đọc chính sách | gửi hết bài học, không ghi gán |

## 6. Ngoài phạm vi

Giấu skill (đặc tả cấm ở rev 17), so sánh Jev, nhãn nhân quả, tự hạ bài học, và gói thống kê của nhánh `sp6_parallel_work`.

## 7. Kiểm tra khi viết mã

- Tắt: câu trả lời của `prepare_task` giống hệt từng byte so với trước, ngoài các mã sinh mới.
- Bật với xác suất 1 (chỉ trong test): bài trọng tâm không có trong câu trả lời, trong Delivery thứ hai của cùng việc, và khi gọi lại. Bài không có trong danh sách ký, bài `preference`, bài đã sửa revision vẫn được gửi.
- Phân bố trên 10.000 `task_id` giả: khoảng 10% bị giấu và các bài được chọn đều nhau.
- Kho và policy store: bản trước đó từ chối mở, mọi thứ tự restore.
- Báo cáo khớp phép đếm độc lập, và chạy qua `serve` thật với lệnh thật.

## 8. Chia PR

1. Ghi kết quả của mọi việc (mục 1.2), hai bảng, lệnh bật/tắt và phần gán nhóm.
2. `brain report holdout`, sửa đặc tả 8.3, 8.4, 12.2 và 19.
