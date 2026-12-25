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
- Ngân sách 4.000 token, khi chấm cả 159 skill: không danh sách nào bị cắt, kể cả với 20 gợi ý. Ở bốn cấu hình khác, 1 đến 2 danh sách 20 gợi ý bị cắt.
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

**Rà cùng loại.** `prepare_task`, `search_knowledge` và luồng chọn ở `skill_promotion.py` đều đi qua `select_local`. Ngoại lệ: skill đã ghim nhưng đang ngủ được `augment_nomination_with_pinned_dormant` thêm vào sau, không qua điểm số và không tính vào mức tối đa 10; đó là chủ ý từ SP4-4. Truy vấn ứng viên trong kho không có `LIMIT`. Vòng đọc bài học cũng dừng ở 40, đã bỏ. Số mục trả về và ngân sách vẫn cắt, nhưng sau khi chấm. `submit_episode` chưa nhắc: bài học chỉ viết bằng tiếng Việt sẽ sót nếu agent chỉ tìm bằng tiếng Anh (F97).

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
| 10. Bằng chứng | fixed here: test mục cũ thứ 41 và 500, 42 bài học và 42 skill qua daemon; đều đỏ trước khi sửa |
| 11. Tài liệu | fixed here: đặc tả mục 9 và O5, `docs/deferred-work.md` |

**Giới hạn của phép đo.** Claude soạn các ca, không lấy từ việc thật. Người viết quy tắc bài học môi trường cũng là người soạn chuỗi lệnh, nên 8/10 có thể cao hơn thực tế. Phép đo chỉ cho biết skill đúng có trong danh sách, chưa cho biết agent có dùng.

Khu vực và số lượt: `skill selection / lens 4`: round 0. `lesson serving / lens 4` và `tool contract shown to agents / lens 9`: đã qua mốc dừng, chủ dự án chọn sửa.

## Vòng duyệt 1 (agy, từ chối: 5 vừa, 2 nhẹ)

| Lỗi | Bất biến | Xử lý |
|---|---|---|
| 1. Đặc tả 8.12 còn nói mức 40 bài | Tài liệu chuẩn phải tả đúng hành vi đang chạy | Sửa 8.12 và câu O5 ở mục 9. Dòng O5 trong bảng cuối đã đúng |
| 2. Đọc mọi bài học trong giao dịch ghi, không xem hạn chót | Việc trong giao dịch ghi phải có chi phí biết trước | Đã đo và ghi số thật vào F56. Khu vực đã qua mốc dừng nên chủ dự án chọn; code giữ nguyên |
| 3. Công cụ đo nói khác với cách nó đếm | Báo cáo phải nói đúng thứ nó đếm và từ chối đầu vào mơ hồ | Mô tả ghi rõ `ok` không được đếm và số nào bỏ qua ngân sách; từ chối mã trùng ở kho, yêu cầu và chuỗi; `pool_size` là số skill thật; p95 theo hạng nhỏ nhất phủ 95 % |
| 4. Quy tắc bài học môi trường còn nhầm và sót | Hai lệnh chỉ là cùng một việc khi khác đúng cách chạy | Chưa nối vào hệ thống. Ghi F95, phải sửa trước khi nối |
| 5. Không có test nhiều skill qua daemon | Mỗi đường phục vụ phải có test ở nơi agent gọi | Thêm test 42 skill qua `prepare_task` và `search_knowledge`. Đặt lại mức 40 ở cả hai hàm, hoặc chỉ ở hàm tìm kiếm, thì test đỏ |
| 6. Vài số đo và lời nhắc thiếu test phân biệt | Test phải đỏ khi điều nó nêu sai | Thêm test cho `first`, `offered`, `pool_size`, p95, mã trùng; test lời nhắc kiểm cả câu điều kiện |
| 7. Ba câu chưa đúng trong mô tả và ghi chú này | Như lỗi 1 | Sửa cả ba |

**Rà cùng loại.** Đã tìm "40 bài", "O5" và "1.600" trong `docs/`: ngoài các chỗ trên chỉ còn ghi chú lịch sử. Truy vấn skill đọc metadata từ cơ sở dữ liệu, không đọc file, nên không có chi phí như lỗi 2. Số đo đã báo không đổi vì phép đếm không đổi; p95 theo công thức mới lệch tối đa một mẫu.

| Lens | Phần vừa sửa |
|---|---|
| 1, 2, 3 | not applicable: không đổi code ghi, khôi phục hay dữ liệu |
| 4. Mọi đường | fixed here: test cho cả hai công cụ, với skill và bài học |
| 5. Tranh chấp | giới hạn: F56, chờ chủ dự án |
| 6, 8. Quyền, dữ liệu gửi đi | holds: `src` chỉ đổi một chú thích |
| 7. Không rõ | fixed here: công cụ từ chối mã trùng thay vì đếm sai |
| 9. Bên ngoài daemon | giới hạn: như trên, thêm F97 |
| 10. Bằng chứng | fixed here: test cho mã trùng và `pool_size` đỏ trước khi sửa công cụ (test p95 thì chưa phân biệt được công thức cũ, xem vòng 2); test `first`, `offered` và lời nhắc đỏ khi cố ý làm sai; test 42 skill đỏ khi đặt lại mức 40 |
| 11. Tài liệu | fixed here: đặc tả, sổ việc, ghi chú này |

Số lượt: `skill selection / lens 10`: round 1 (area total: 1). `offline evaluation tool / lens 7`: round 1 (area total: 1). `lesson serving / lens 5`: đã qua mốc dừng, không vá thêm.

## Vòng duyệt 2 (agy, từ chối: 1 vừa, 3 nhẹ)

Không có lỗi trong `src` hay lược đồ. Chạy lại phép đo bằng công cụ đã sửa: mọi số đếm giữ nguyên.

| Lỗi | Bất biến | Xử lý |
|---|---|---|
| R2-1. Test p95 vẫn đạt với công thức cũ | Test cho lỗi tính toán phải có đầu vào mà cách tính cũ cho kết quả khác | Thêm cỡ mẫu 2, 10, 19, 22 và test rằng số được báo đi qua `p95()` |
| R2-2. Danh sách yêu cầu rỗng làm công cụ văng lỗi | Đầu vào không đo được phải bị từ chối rõ ràng | Từ chối kho rỗng và danh sách yêu cầu rỗng |
| R2-3. F56 thiếu thông tin cho người quyết định | Bản ghi rủi ro phải nêu cách hỏng, ngưỡng, đường bị ảnh hưởng và nguồn | Viết lại F56, nâng lên mức vừa; sửa F97 và câu về skill đã ghim |
| R2-4. Vài số được báo và phép kiểm chưa có test | Mỗi số được báo phải có test đỏ khi nó sai | Bỏ ba số trung bình không ai dùng; test so nguyên cả báo cáo; test từng phép từ chối theo thông báo của nó |

**Rà cùng loại.** Thay vì chỉ vá các số được nêu, đã làm hỏng có chủ ý 33 chỗ trong `measure`, `p95`, `_environment` và `main`: cả 33 đều làm test đỏ. Vòng 3 tìm thêm ba kiểu sai chưa bị bắt (ghi ở F95). Phép kiểm mã trùng và `smallest_return_count` đã có test riêng. `usefulness` có test riêng và chưa nối vào báo cáo. `_same_job` vẫn là F95.

| Lens | Phần vừa sửa |
|---|---|
| 1, 2, 3, 4, 6, 8, 9 | not applicable: chỉ đổi công cụ đo, test và câu chữ |
| 5. Tranh chấp | giới hạn: F56, chờ chủ dự án |
| 7. Không rõ | fixed here: đầu vào rỗng bị từ chối |
| 10. Bằng chứng | fixed here: 33 chỗ làm hỏng đều bị bắt |
| 11. Tài liệu | fixed here: F56, F97, ghi chú này |

Số lượt: `offline evaluation tool / lens 10`: round 2 (area total: 2). Còn lỗi trong khu vực này thì dừng và hỏi chủ dự án. `skill selection`: không có lỗi mới, area total 1.

## Vòng duyệt 3 (agy: APPROVE)

Không có lỗi mới; R2-1 đến R2-4 đã đóng. Windows: 113 test đạt, 252 số đếm ở 21 cấu hình giống lần đo trước. Các ghi chú không chặn đã đưa vào F56 và F95.

Về F56, chủ dự án chọn ngày 2026-12-25: đọc hết bài học, xem lại khi có 100 bài `active`.
