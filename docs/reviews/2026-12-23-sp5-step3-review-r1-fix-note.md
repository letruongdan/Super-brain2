# SP5 bước 3, duyệt vòng 1: ghi chú sửa

Người duyệt: một Claude mới, không biết quá trình viết, trên `c3c79b0f`. Kết luận: đồng ý, không có lỗi chặn; 2 mức vừa (M), 2 mức thấp (L). `agy` (Gemini Neon XHigh) duyệt cùng commit, kết luận yêu cầu sửa: 1 chặn, 2 vừa, 1 thấp (A1 đến A4), đã tái hiện đủ.

| Mã | Invariant | Cách xử lý | Nơi cùng quy tắc đã xem |
|---|---|---|---|
| M1 | "Đã xóa" hoặc "đã cách ly" chỉ được kết luận khi có bản ghi xóa hoặc cách ly | Câu chữ còn được giữ, chưa bị xóa hay cách ly mà không đọc được là `integrity_failure`. Khi chỉ policy store bị restore về trước lệnh xóa, main store vẫn nhớ là đã thả câu chữ, nên không báo nhầm là hỏng | `read` và `tx_find_identical` dùng chung một hàm. Blob mất, blob bị đổi và restore riêng policy store đều có test. `_check_blob_status` của bàn giao trả "expired" cho blob mất: code cũ, ngoài phạm vi |
| M2 | Đầu vào đúng hợp đồng không bị từ chối vì giới hạn mà bên gửi không thấy | Chủ dự án chọn: bỏ riêng bài học, vẫn lưu bàn giao. Một quy tắc cho mọi giới hạn, không thêm phép kiểm nào | Tiêu đề, nội dung và điều kiện của bài học đều chịu cùng quy tắc |
| A1 | Câu chữ đã bị cách ly hay xóa không quay lại qua một cách viết tương đương | Bài y hệt đang bị cách ly hay xóa thì bài mới bị bỏ, không trả ID; bàn giao vẫn lưu theo lựa chọn của chủ dự án | Khác khoảng trắng ở tiêu đề và nội dung; ba nhánh dùng chung một hàm; restore về trước khi có bài học thì chỉ chặn được đúng câu chữ cũ, vì policy store chỉ nhớ mã băm chính xác (F22) |
| A2 | Như M1 | Đã đóng cùng M1 | Gửi lại đúng từng byte không còn tự lấp blob đã mất |
| A3 | Lần gửi bị từ chối vì đầu vào thì không để lại gì | Hết điều kiện xảy ra: bài học không dùng được không còn làm lần gửi bị từ chối (M2) | Ký tự vô hình, `*`, thẻ `<private>` không đóng, tiêu đề dài ra sau khi lọc |
| A4 | Không ghi xuống đĩa câu chữ sẽ không được giữ | Tìm bài y hệt trước khi đặt blob; phép kiểm trong giao dịch vẫn giữ nguyên | Bài đang có, đã xóa, bị cách ly, mỗi loại hai cách viết |
| L1 | Mỗi phép chặn có một test trượt khi thiếu nó | Thêm test cho epoch trong ref đã lưu, khóa trùng sai, và gộp làm đổi bài | 23 bản làm hỏng của người duyệt: 17 bị bắt, 3 đã có test mới, 3 tương đương hoặc chỉ ảnh hưởng tốc độ |
| L2 | Tài liệu và báo cáo nói đúng hiện trạng | Doctor và sổ tay ghi hoãn tới SP5; việc đếm trạng thái ghi vào F22 | `index.status`, `skill.status` giữ nguyên |

**Đếm vòng**
- Kho bài học: cả hai người duyệt xem cùng commit nên đây là vòng 1 cho mọi lens 4, 7, 10, 11 (tổng khu vực 1).
- Điều kiện áp dụng / lens 7: đã ở vòng 3 từ bước 2, M2 là lần nữa nên đã dừng và hỏi; chủ dự án chọn ngày 2026-12-23.

**Lens trên phần vừa thêm**

| Lens | Kết quả |
|---|---|
| 1, 5 | Giữ: tìm trước chỉ để tránh ghi thừa; quyết định vẫn nằm trong giao dịch. Hai lần gửi chen nhau chỉ có thể để lại một blob chờ dọn |
| 9 | Không áp dụng |
| 2 | Giữ: bản ghi xóa và cách ly nằm ở policy store, không bị restore của main store kéo lùi |
| 3 | Giữ: không đổi định dạng lưu |
| 4 | Sửa ở đây (M1, A1, A4), một hàm cho mọi đường đọc |
| 6 | Giữ: không đổi quyền |
| 8 | Sửa ở đây (A4); thông báo lỗi chỉ có mã bài học |
| 7 | Sửa ở đây (M1, M2) |
| 10 | Sửa ở đây (L1); ca hỏng dữ liệu đã thấy trượt trước khi sửa |
| 11 | Sửa ở đây (L2) |

## Vòng 2: `agy` duyệt lại bản sửa trên `742badb9`

A1, A3, A4 đã đóng. A2 đã đóng trừ một trường hợp, nên kết luận vẫn là yêu cầu sửa với một phát hiện mức vừa (B1).

- **B1. Invariant:** mọi lần thả câu chữ đều phải có trong sổ cái. Khi restore main store, `_restore_epoch.py` xóa thẳng dòng giữ của dữ liệu đã xóa mà không ghi `cas.release`; nhánh hết hạn ngay bên dưới thì có ghi. Sau đó restore policy store về trước lệnh xóa rồi dựng lại projection thì dữ liệu đã xóa bị coi là hỏng, hoặc đọc lại được nếu chưa dọn rác.
- **Phạm vi:** lỗi có sẵn trên `main`, áp dụng cho mọi loại dữ liệu bị xóa, file đó không nằm trong thay đổi này. Ghi thành F24, không vá ở kho bài học.
- **Test thêm:** khác khoảng trắng ở tiêu đề.
- **Đếm vòng:** kho bài học / lens 2: vòng 2 (tổng khu vực 2). Phát hiện thứ ba ở khu vực này thì dừng và hỏi chủ dự án.
