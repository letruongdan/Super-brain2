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

`brain report / evidence`: vòng 0 (tổng khu vực: 0). Lỗi chi phí của lượt rà soát bị ghi nhầm là Jev được tự tìm ra khi viết test, trước khi gửi duyệt.

## Còn lại của bước 1

- agy duyệt độc lập trên máy chủ dự án, trước khi đổi biến CI.
- Chạy trên kho thật với `--since 2026-12-25T10:36:00+07:00`, vì bản ghi trước giờ đó lẫn với thử nghiệm, rồi so với số đếm độc lập. Việc này đóng phần còn thiếu của mốc M3.
