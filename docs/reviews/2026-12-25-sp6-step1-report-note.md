# SP6 bước 1: `brain report`

Chủ dự án chọn làm SP6 đủ như đặc tả ngày 2026-12-25. Bước này làm phần báo cáo chỉ đọc của mục 12.3.

## Phạm vi

- Lệnh `brain report`, một đường mới `/v2/operator/report`. Không thêm tool MCP, không đổi schema, không thêm bản ghi hay trạng thái nào.
- `storage/usage_report.py` đọc bản ghi thô trong một giao dịch đọc. `domain/usage_report.py` đếm. `application/usage_report.py` kiểm yêu cầu. `composition/report_entry.py` in ra.
- Không dùng nhánh `sp6_parallel_work`.

**Đối thủ.** Không có cơ chế bảo vệ mới. Rủi ro của phần này là báo cáo nói quá những gì kho biết: coi "đã gửi" là "đã dùng", coi thiếu dữ liệu là 0, hoặc cộng trùng.

**Bất biến.** Mỗi con số chỉ nói đúng điều mà bản ghi của nó chứng minh, và điều không biết thì được nêu tên, không hiện là 0.

**Rà cùng loại.**

| Nơi có thể nói quá | Cách xử lý |
|---|---|
| Một task đọc nhiều lần, hoặc làm ở hai công cụ | Đếm task khác nhau; tổng được đếm lại, không cộng các dòng |
| Câu trả lời chưa gửi xong | `send_unknown`, riêng với `sent` |
| Chỉ đọc bản tóm tắt | Không tính là đã gửi |
| Đọc không nêu lần gợi ý (F106) | `sent_without_offer_id` |
| Agent tự khai đã áp dụng (F105) | `declared`, ghi rõ không phải bằng chứng |
| Hành vi dùng quan sát được | Không nguồn nào ghi, nên nằm ở `not_measured` |
| Skill đã đưa ra dùng chung mất repo gốc trong dòng của nó | Lấy từ bản ghi lúc agent nộp skill |
| Skill nhập, hoặc không rõ công cụ | Dùng lại là `null`; công cụ không rõ không bị coi là "công cụ khác" |
| Chi phí của Jev | Lượt rà soát cũng ghi sổ ở cùng bảng, nên bị loại khỏi mục Jev. Chi phí không rõ được đếm, không cộng |
| Không có sự kiện thu được | In "missing data, not the absence of errors" |
| Tuần bị cắt | Đánh dấu; dưới hai tuần trọn thì `insufficient_data` |
| Danh sách dài | Cắt có đếm phần bỏ; tổng vẫn tính trên toàn bộ |

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không ghi gì; có test so mọi file trước và sau |
| 2. Restore | holds: dịch vụ được gắn lại sau khôi phục trực tuyến, có test. Khôi phục kho làm mất bản ghi sau bản sao lưu, nên số giảm theo kho. Policy bị mất danh tính thì công cụ là `unknown`. Thu hồi đọc từ policy store |
| 3. Dữ liệu cũ | holds: kho cũ hơn bản 16 hoặc policy cũ hơn bản 13 báo không hỗ trợ; không đổi schema |
| 4. Mọi đường | holds: đường mới có trong `OPERATOR_PATHS`, có test chạy lệnh cài đặt với daemon thật. Bài học tìm bằng `search_knowledge` không được kho ghi lại: F139 |
| 5. Tranh chấp | holds: chạy trên luồng chủ, một giao dịch đọc. 5.000 task và 200.000 sự kiện mất khoảng 0,5 giây trên Linux: F140 |
| 6. Quyền | holds: chỉ credential của chủ; mọi truy vấn lọc theo chủ hoặc repo của chủ. Khoảng trống không rõ repo hiện là không rõ. Có test agent bị từ chối và repo của người khác không lọt vào |
| 7. Không rõ | holds: thừa trường, sai kiểu, giờ thiếu múi giờ, giờ ở tương lai đều bị từ chối. Bản ghi hỏng làm lệnh dừng với lỗi, không bỏ qua im lặng: F140 |
| 8. Dữ liệu gửi đi | holds: kết quả chỉ về máy của chủ. Không có câu hỏi, nội dung skill hay nội dung bài học; có tên skill, tên repo và mã approval |
| 9. Bên ngoài daemon | not applicable: không đọc log hay file của công cụ khác |
| 10. Bằng chứng | holds: cố ý làm hỏng 25 chỗ, test bắt cả 25. Số liệu đi từ lời gọi MCP thật tới báo cáo, trừ sự kiện thu thập, chi phí và một dòng thu hồi được chèn thẳng vào kho. Chưa chạy trên kho thật và trên Windows |
| 11. Tài liệu | fixed here: đặc tả 12.3, `docs/runbooks/install.md`, `docs/deferred-work.md` |

## Đếm vòng

Trước khi gửi duyệt: `brain report / evidence`: vòng 0 (tổng khu vực: 0). Sau lượt duyệt 1: xem cuối ghi chú. Lỗi chi phí của lượt rà soát bị ghi nhầm là Jev được tự tìm ra khi viết test, trước khi gửi duyệt.

## Còn lại của bước 1

- agy duyệt lại bản sửa trên máy chủ dự án, trước khi đổi biến CI.
- Chạy trên kho thật với `--since 2026-12-25T10:36:00+07:00`, vì bản ghi trước giờ đó lẫn với thử nghiệm, rồi so với số đếm độc lập. Việc này đóng phần còn thiếu của mốc M3.

## Lượt duyệt 1 của agy (trên `d2abc5c1`): chưa đạt, 10 điểm

Trên Windows, 53/53 test của bước này đạt (Python 3.14.3). Từng điểm đã được đối chiếu với mã và chạy bản tái hiện trước khi sửa. Chín điểm có lỗi thật, F10 thì không. Mã số F1 đến F10 dưới đây là của lượt duyệt, không phải của `docs/deferred-work.md`.

| Điểm | Bất biến | Rà cùng loại và cách sửa |
|---|---|---|
| F1. Trả lời quá lớn (lens 7) | Trả lời luôn vừa giới hạn, và phần bị cắt được đếm | Mọi danh sách có thể dài đều qua một hàm `_cut`: skill, dòng của skill, bài học, nhóm approval, approval, sự kiện, khoảng trống, repo, tên repo. Nếu tên quá dài khiến vẫn vượt 900.000 byte thì mọi mức cắt giảm một nửa. `by_tool` và `by_state` có ít giá trị cố định; tuần đã có mức cắt. Đường khác của daemon: F141 trong danh sách hoãn |
| F2. Lượt rà soát bị bỏ sót sau khôi phục (lens 2, 4) | Mỗi loại chi phí được đọc từ mọi bảng chứa nó | Đọc cả `skill_review_restore_conflicts`, và loại các việc ở cả hai bảng khỏi mục Jev. Không đếm trùng: khôi phục đã gộp các dòng tương đương, và phần kiểm hạn mức mỗi ngày cũng cộng hai bảng. Lượt có chi phí mà ghi "chưa chạy" cũng được đếm |
| F3. ID có dấu chấm bị cắt (lens 4) | Ký tự hợp lệ trong ID không làm hỏng ID | Một hàm `_split` cho cả ba nơi tách. `base` chỉ được so nguyên chuỗi. ID lần đọc là UUID do kho tạo |
| F4. Bản mới nhất che bản đang dùng (lens 10, 4) | Phần tóm tắt nói về bản đang dùng; bản chưa được duyệt không thay nó | `_current` chọn bản đại diện (cách chọn đã đổi ở lượt 2). `versions_by_state` hiện mọi bản. Bản chờ duyệt hoặc bị từ chối không tính là đã vá. Hai bản trùng giờ xếp theo số bản. Đã thử `dormant`, thu hồi, cách ly, và bản riêng của một repo |
| F5. Độ bền báo cao hơn thật (lens 7) | Mức bền báo ra không cao hơn điều đã kiểm | Dùng biến môi trường thật. `brain doctor` có cùng lỗi, đã sửa cùng. Báo cáo ghi rõ là chỉ đọc cài đặt, không ghi thử |
| F6. Bản chữ và phần bị cắt (lens 11, 4) | Phần không hiện được đếm hoặc được nêu trong tài liệu | Approval có `omitted` và được in từng cái kèm mức bảo đảm; lời khai theo tuần được in; mã approval bị cắt có dấu `...`. Bản chữ không in ID và nơi viết skill, đã ghi trong đặc tả |
| F7. Tuần trống bị bỏ (lens 10) | Chuỗi tuần gồm mọi tuần đã qua của kỳ | Từ đầu kỳ tới hôm nay. Không tính trước task đầu tiên của kho, vì lúc đó chưa có gì để đếm |
| F8. Bản ghi hỏng (lens 7) | Trường đọc từ kho được kiểm dạng trước khi dùng | Chi phí dùng đúng luật của đường ghi (`require_decimal`); danh sách file của skill được kiểm. Giờ và JSON đã kiểm từ trước. Sai thì dừng với `integrity_failure` |
| F9. Khoảng trống không rõ repo (lens 6) | Báo cáo của một chủ không chứa bản ghi của chủ khác | Giữ như đặc tả 12.3 đã công bố: bỏ dòng đó đi sẽ giấu dữ liệu bị thiếu. Ghi F142 để xử lý trước khi có nhiều chủ |
| F10. Mở kho chỉ đọc (lens 1, 5) | Đọc không tạo file trong kho | Không sửa. Thời gian chờ khoá đo được là 5.000 ms. Khi daemon chạy, `-wal` và `-shm` đều có; nếu thiếu `-shm` thì có một thư mục tạm cạnh kho được tạo rồi xoá, còn các file của kho vẫn nguyên. Khi có lỗi giữa chừng, `finally` đóng kết nối nên giao dịch đọc kết thúc |

| Lens, cho phần mới thêm | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: vẫn không ghi gì |
| 2. Restore | fixed here: F2. Task đầu tiên và `skill_heads` đọc từ kho đang mở |
| 3. Dữ liệu cũ | holds: không đổi schema. Bảng xung đột có thể chưa có ở kho cũ nên được hỏi trước khi đọc |
| 4. Mọi đường | fixed here: F3, F4, F6. JSON và bản chữ dùng cùng dữ liệu |
| 5. Tranh chấp | holds: vẫn một giao dịch đọc. Thêm một truy vấn nhỏ và một phép tra theo khoá cho mỗi bản skill |
| 6. Quyền | holds: truy vấn mới lọc theo chủ. F9 đã công bố |
| 7. Không rõ | fixed here: F1, F5, F8 |
| 8. Dữ liệu gửi đi | holds: bản chữ nay in mã approval, vốn đã có trong JSON |
| 9. Bên ngoài daemon | holds: biến môi trường được đọc lúc hỏi, là của tiến trình daemon |
| 10. Bằng chứng | fixed here: F4, F7. Cố ý làm hỏng 27 chỗ trong phần sửa: 21 chỗ bị bắt ngay, 6 chỗ lọt; đã thêm test và cả 6 đều bị bắt |
| 11. Tài liệu | fixed here: đặc tả 12.3, danh sách hoãn, ghi chú này |

Đếm vòng sau lượt này: `brain report / evidence`: vòng 1; `brain report / limits`: vòng 1; `brain report / every path`: vòng 1; tổng khu vực: 1. `storage durability / limits`: vòng 1 (tổng: 1), cho `brain doctor`.

## Lượt duyệt 2 (trên `65dac6c5`): agy đồng ý, còn 3 điểm nhỏ

Trên Windows, 102/102 test đạt. agy coi F1 đến F8 đã đóng và rút ý về thời gian chờ khoá ở F10, nêu thêm N1 và N2 ở mức thấp. N3 được tìm ra khi tự kiểm lại lượt duyệt.

| Điểm | Bất biến | Rà cùng loại và cách sửa |
|---|---|---|
| N1. Lượt chưa chạy có chi phí "0" vẫn bị đếm (lens 4) | Một lượt được đếm theo đúng một luật ở mọi nơi | Thay điều kiện tự đặt bằng `counted = 1`, là luật của hạn mức mỗi ngày, cho cả hai bảng. Kho đặt `counted` cho lượt đã chạy, lượt không rõ kết quả, và lượt có chi phí khác 0. Mục Jev không dùng luật này vì bảng của nó không có cột đó |
| N2. Bản bị chặn che bản `dormant` (lens 10) | Bản dùng được ít hơn không đại diện thay bản dùng được hơn | Một thứ tự cố định cho cả bảy trạng thái thay cho ba điều kiện cũ; test thử mười cặp, mỗi cặp ở cả hai thứ tự thời gian |
| N3. Biến thể song song đổi tên skill và bị coi là bản vá (lens 10, 4) | Biến thể song song không thay bản gốc; bản vá là bản mới của cùng biến thể | Cùng mức dùng được thì biến thể gốc đại diện. `_patched` so biến thể. Áp dụng như nhau cho biến thể do agent, lượt rà soát hoặc việc gộp tạo ra. Mỗi repo ghim gì thì đã có ở dòng chi tiết. Biến thể mặc định do chủ chọn không đổi tên trong báo cáo, và đặc tả nói rõ luật chọn |

Bản sửa bớt một trường (`head`) và hai điều kiện, không thêm trạng thái hay dữ liệu lưu.

| Lens, cho phần sửa | Kết quả |
|---|---|
| 1, 9 | not applicable: không ghi gì, không đọc gì ngoài kho |
| 2. Restore | holds: `counted` được khôi phục cùng dòng; cả hai bảng dùng một luật |
| 3. Dữ liệu cũ | holds: không đổi schema; cột `counted` có từ khi có bảng |
| 4. Mọi đường | fixed here: N1, N3 |
| 5, 6, 8 | holds: cùng các truy vấn, cùng quyền, không thêm dữ liệu gửi đi |
| 7. Không rõ | holds: lượt không rõ kết quả vẫn được đếm, chi phí là không rõ. Trạng thái ngoài bảy giá trị không thể có vì kho ràng buộc cột này |
| 10. Bằng chứng | fixed here: N2, N3, có test qua lời gọi MCP thật cho N3. Cố ý làm hỏng 8 chỗ: 7 chỗ bị bắt ngay, 1 chỗ lọt đã có thêm test |
| 11. Tài liệu | fixed here: đặc tả 12.3, F142, câu về F10 |

Đếm vòng sau lượt này: `brain report / evidence`: vòng 2; `brain report / every path`: vòng 2; `brain report / limits`: vòng 1; tổng khu vực: 2. **Thêm một lỗi thật nữa ở khu vực này là chạm mốc dừng, phải hỏi chủ dự án trước khi sửa.**

## Lượt duyệt 3 (trên `ba5798fc`): agy đồng ý, còn một điểm rất hiếm

Trên Windows, 101/101 test đạt và niêm phong khớp. N1, N2 và N3 đã đóng, không phần nào đã duyệt trước đó bị hỏng.

Điểm còn lại (R1, lens 11): mã xếp bản bị cách ly trước bản bị thu hồi, còn đặc tả xếp hai loại ngang nhau. Bất biến: hai trạng thái mà đặc tả xếp cùng bậc thì mã cũng xếp cùng bậc. Rà cùng loại: năm trạng thái kia có cùng thứ tự ở mã và đặc tả. Chỉ ảnh hưởng tên hiển thị của skill không còn bản nào dùng được, không ảnh hưởng con số nào.

Đếm vòng: `brain report / document`: vòng 1; tổng khu vực: 3. **Đã chạm mốc dừng nên không sửa mã.** Chủ dự án chấp nhận F143 ngày 2026-12-25.

## Chạy trên kho thật (2026-12-25, bản `4ac5a800`)

Bản cài trên máy của chủ dự án đã cập nhật, `brain doctor` không có lỗi hay cảnh báo mới. Mỗi lần chạy `brain report` mất khoảng 1 giây. Một script SQL viết riêng, không dùng mã của báo cáo, đếm lại trên bản sao chỉ đọc của hai cơ sở dữ liệu: 432 số được so, không số nào lệch. Làm sai 6 chỗ trong JSON thì phép so bắt được cả 6.

Kho thật chưa có dữ liệu để thử các mục sau: dùng lại ở repo khác, skill do agent viết, bản vá, biến thể, skill bị thu hồi, chi phí. Mốc M3 còn thiếu số liệu dùng thật: từ 10:36 ngày 2026-12-25 mới có 4 task, đều là phép thử sau lần cập nhật.
