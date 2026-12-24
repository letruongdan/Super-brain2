# SP5 bước 6: đo bộ chọn skill, sửa F90 và F91

Chủ dự án duyệt bộ ca, người gán nhãn và ngưỡng, rồi chọn "Sửa cả hai rồi đo lại" ngày 2026-12-24.

## Cách đo

- Công cụ: `scripts/eval_selection.py`. Nó chạy đúng bộ chọn của daemon trên file, không đọc kho và không đổi mặc định.
- 159 skill có trên máy chủ dự án; 40 yêu cầu, mỗi yêu cầu có câu tiếng Anh và tiếng Việt (30 có skill phù hợp, 10 không); 20 chuỗi lệnh. agy và một Claude khác gán nhãn riêng, trùng 38/40; chủ dự án quyết định hai ca còn lại.
- Tên và mô tả skill, câu hỏi và nhãn nằm trên máy chủ dự án, vì repo công khai. Ở đây chỉ có số đếm và mã băm:
  - kho `6973410bfa8836ee6fbdb2d46ae5c5738fa2144df9be66e87cee3d02e04a2e72`
  - ca `624f5c79590efb74ac269c6ef4f57c530574532799362cf78ec681bedc903bba`
  - nhãn `30681ce8cc7fdaf7b493c1e1ed3cba6d1ac1e19a0cfe4ba1abfdbb5893c4eab8`

## Kết quả trước khi sửa

Trên 30 yêu cầu có skill phù hợp, thứ tự xấu nhất trong 20 thứ tự ngẫu nhiên:

| Skill trong kho | Giới hạn | Mất trước khi chấm | Tìm được trong 10 gợi ý, tiếng Anh | Tiếng Việt |
|---|---|---|---|---|
| 40 | 40 | 0 | 20 | 10 |
| 70 | 40 | 18 | 9 | 4 |
| 70 | 70 | 0 | 18 | 10 |
| 159 | 40 | 25 | 2 | 0 |
| 159 | 100 | 17 | 7 | 4 |
| 159 | 159 | 0 | 18 | 9 |

- Chấm cả 159 skill: p95 2,9 ms (ngưỡng 50 ms).
- Số gợi ý theo quy tắc đã duyệt: 20 (tiếng Anh: 10 gợi ý được 18, 15 được 19, 20 được 21). Mặc định vẫn là 10.
- Ngân sách 4.000 token: không danh sách nào bị cắt, kể cả với 20 gợi ý.
- Yêu cầu không có skill phù hợp: 10/10 vẫn nhận gợi ý (F93).
- Nhận ra bài học môi trường từ chuỗi lệnh: đúng 8/10, nhầm 0/10. Quy tắc chưa được nối vào hệ thống.
- Bài học có ích hay không: chưa biết, mới có một bài đã ký.

## Đã sửa

- **F90.** Bỏ hai hằng số giới hạn 40. Mọi skill và bài học hợp lệ đều được chấm. `candidate_cap_*` chỉ còn để đo và để chạy bộ mẫu O5 đã ghim.
- **F91.** Mô tả của `prepare_task` và `search_knowledge` nhắc agent ghi lại nội dung bằng tiếng Anh khi câu gốc không phải tiếng Anh. Không thêm cơ chế dịch.

## Đo lại sau khi sửa

Cùng kho, ca và nhãn, chấm cả 159 skill, trên 30 yêu cầu:

| Câu hỏi | Trong 5 gợi ý | Trong 10 | Trong 20 | Đứng đầu |
|---|---|---|---|---|
| Tiếng Anh | 17 | 18 | 21 | 10 |
| Tiếng Việt | 8 | 9 | 10 | 4 |
| Tiếng Việt kèm tiếng Anh | 18 | 21 | 22 | 8 |

- Với câu có cả hai thứ tiếng, quy tắc đã duyệt cho ra 10 gợi ý, đúng mặc định hiện nay. Chỉ riêng câu tiếng Anh mới cần 20.
- p95 2,9 ms. Ngân sách 4.000 token không cắt danh sách nào.
- Trong 9 yêu cầu còn sót, 5 yêu cầu không trùng chữ nào với skill đúng; 4 yêu cầu có skill đúng ở hạng 20 đến 27.
- Phép đo lại giả định agent làm theo lời nhắc. Chưa kiểm với agent thật.

**Bất biến.** (1) Không mục hợp lệ nào bị loại vì một lý do không liên quan tới nội dung việc. (2) Điều kiện để tìm được phải được nói ở nơi agent đọc trước khi gọi.

**Rà cùng loại.** `prepare_task`, `search_knowledge` và luồng chọn ở `skill_promotion.py` đều đi qua `select_local`; truy vấn ứng viên trong kho không có `LIMIT`. Vòng đọc bài học cũng dừng ở 40, đã bỏ. Số mục trả về và ngân sách vẫn cắt, nhưng sau khi chấm. `submit_episode` không cần nhắc: bài học được tìm bằng câu có cả hai thứ tiếng.

**Đối thủ.** Không có đối thủ mới.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không thêm bước ghi |
| 2. Restore | not applicable: không thêm trạng thái |
| 3. Dữ liệu cũ | holds: không đổi schema kho |
| 4. Mọi đường | fixed here: cả skill và bài học, cả hai công cụ |
| 5. Tranh chấp | giới hạn: đọc mọi bài học `active` trong giao dịch ghi (F56) |
| 6. Quyền | holds: phạm vi, trạng thái, khả năng và pin vẫn lọc trước khi chấm |
| 7. Không rõ | holds: bài không đọc được vẫn bị bỏ và ghi log |
| 8. Dữ liệu gửi đi | holds: cùng loại mục, cùng giới hạn trả về và ngân sách |
| 9. Bên ngoài daemon | giới hạn: agent có thể không làm theo lời nhắc tiếng Anh |
| 10. Bằng chứng | fixed here: test mục cũ thứ 41 và 500, và 42 bài học qua daemon; đều đỏ trước khi sửa |
| 11. Tài liệu | fixed here: đặc tả mục 9 và O5, `docs/deferred-work.md` |

**Giới hạn của phép đo.** Claude soạn các ca, không lấy từ việc thật. Người viết quy tắc bài học môi trường cũng là người soạn chuỗi lệnh, nên 8/10 có thể cao hơn thực tế. Phép đo chỉ cho biết skill đúng có trong danh sách, chưa cho biết agent có dùng.

Khu vực và số lượt: `skill selection / lens 4`: round 0. `lesson serving / lens 4` và `tool contract shown to agents / lens 9`: đã qua mốc dừng, chủ dự án chọn sửa.
