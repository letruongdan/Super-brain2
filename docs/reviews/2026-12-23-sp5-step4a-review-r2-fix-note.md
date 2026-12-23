# SP5 bước 4 phần 1: ghi chú sửa sau vòng duyệt 2

- **Người duyệt:** một Claude mới, trên `48f72f9d`: chưa đồng ý ghép, 4 medium, 4 low, không có high. Mọi phát hiện đều có script chạy được.
- **Đếm vòng:** quyết định về bài học / lens 6, 7: vòng 2 (tổng vùng: 2). Trường agent khai (F23) / lens 4, 6: vòng 1 (tổng vùng: 1). Kho bài học / lens 1, 2, 7: vòng 4 (tổng vùng: 4), nên không tự sửa mà hỏi chủ dự án.
- Mỗi lỗi được sửa có ca test đã thấy trượt trước khi sửa, trừ lỗi 6: bỏ trần `MAX_ANSWER_BYTES` thì ca test của nó trượt.

## Vùng quyết định về bài học

**Lỗi 1 (medium).** Chữ ký vẫn dùng được khi trạng thái của bài liên quan đã đổi.
- **Invariant:** chữ ký chỉ có hiệu lực khi mọi điều chủ đã thấy về mọi bài liên quan, gồm cả trạng thái, còn nguyên.
- **Sửa:** digest gồm trạng thái hiện tại của bài được quyết định và của mọi bài liên quan.
- **Quét:** bài đang chặn, bài thay thế, bài được nêu là mâu thuẫn, trạng thái ban đầu của chính bài đó: đều đi qua một chỗ.

**Lỗi 5 (low).** Ký tự ẩn của agent tới terminal và trang duyệt của chủ.
- **Invariant:** chữ chủ đọc khi duyệt là chữ được ký, không có gì ẩn hay đảo được nó.
- **Sửa:** ký tự điều khiển, ẩn, đổi chiều được hiện thành mã JSON ở lệnh `brain lesson` và trang duyệt.
- **Quét:** tiêu đề ở dòng `Reason` của trang (sửa ở đây); các lệnh khác in JSON thuần ASCII (đạt).

**Lỗi 6 (low).** Câu trả lời vẫn có thể vượt 1 MiB.
- **Invariant:** toàn bộ câu trả lời đã mã hóa nằm dưới trần đường truyền.
- **Sửa:** một trần chung tính cả bài được quyết định và mọi mục liên quan; `not-conflicting`, `conflicting` bị từ chối nếu có bài không hiện được.

**Lỗi 7 (low).** Không tới được bài ngoài 200 bài mới nhất.
- **Invariant:** chủ tới được mọi bài mà chủ có quyền quyết định.
- **Sửa:** `brain lesson list --after <mã bài>` đi tiếp từ một bài.

## Vùng trường agent khai

**Lỗi 3 (medium).** Đổi loại bài học thì hệ thống không nhận ra câu chữ đã bị thu hồi.
- **Invariant:** lời khai chưa xác minh không được quyết định việc nhận ra một câu chữ đã bị rút.
- **Sửa:** bài đã bị rút được nhận ra theo câu chữ (`text_key`), không theo loại hay điều kiện.
- **Quét:** cả bốn trạng thái đã rút, và bản ghi chỉ còn ở policy store (đều sửa ở đây). Gộp bài y hệt vẫn cần cùng loại, đúng đặc tả 8.5.

**Lỗi 8 (low).** Tên công cụ có dấu cách làm mất cả bài mà không báo.
- **Invariant:** schema phải nói trước điều gì không dùng được.
- **Sửa:** mô tả trong schema nói rõ dạng tên. Hành vi bỏ riêng bài học giữ nguyên theo lựa chọn của chủ dự án ở bước 3.

## Vùng kho bài học: ghi lại, làm trước bước 5 (chủ dự án chọn ngày 2026-12-23)

- **Lỗi 2 (medium, F28).** Tiến trình chết đúng lúc thu hồi thì dòng ở main store không bao giờ được cập nhật, và làm lại lệnh thì bị từ chối. Bài vẫn bị coi là đã thu hồi, trừ khi sau đó policy store hỏng hoặc mất. Ghi chú vòng 1 nói "cho tới khi làm lại quyết định" là sai.
- **Lỗi 4 (medium, F29).** Câu chữ của một bài bị hỏng trên đĩa thì mọi lệnh `brain lesson` đều báo `integrity_failure`, kể cả thu hồi bài khác.

## Ba phát hiện của `agy` vòng 2 (cùng bản `48f72f9d`)

- **High: policy store bị mất hẳn, restore không ở chế độ khẩn cấp thì không lấy lại bản ghi thu hồi.** Đây là phần sót của lỗi 4 vòng 1, thuộc lựa chọn "sửa cả 4 lỗi" của chủ dự án. Các lệnh thật hiện không đi vào đường này. **Invariant:** không mang theo được từ policy store đang có thì phải lấy từ main store. **Sửa:** hai nhánh nay là `if/else` nên không còn trường hợp thứ ba; ca test cũ che lỗi vì luôn bật chế độ khẩn cấp, nay chạy cả hai.
- **Medium: vượt 1 MiB.** Trùng lỗi 6 ở trên. Trần hạ còn 850.000 byte để chừa chỗ cho mã yêu cầu `narrow` dài.
- **Low: `narrow` đặt blob trước khi so thông điệp.** **Sửa:** so thông điệp trước. Chữ ký hết hạn hoặc đã dùng vẫn có thể để lại một blob không ai giữ, bộ dọn rác xóa; giống đường gửi bài ở bước 3.

## 11 lens cho phần sửa

| Lens | Kết quả |
|---|---|
| 1, 2. Crash, restore | Không đổi đường ghi; lỗi 2 hoãn (F28) |
| 3. Dữ liệu cũ | Đạt. Store v16 và policy v13 chưa phát hành, nên đổi tên cột không cần bước nâng cấp |
| 4. Mọi đường | Sửa ở đây (lỗi 3) |
| 5. Đồng thời | Đạt |
| 6. Quyền | Sửa ở đây (lỗi 1, 3, 5) |
| 7. Giới hạn | Sửa ở đây (lỗi 6, 7); lỗi 4 hoãn (F29) |
| 8. Điều đã ra ngoài | Đạt |
| 9. Bên ngoài daemon | Không áp dụng |
| 10. Bằng chứng | Ca mới trong `test_lesson_approvals.py`; hàm trên trang duyệt đã chạy thử bằng Node, chưa chạy trên trình duyệt thật |
| 11. Tài liệu | Đặc tả 8.3 |

## Kiểm lại trên `9fdab30f`: lỗi 5 mới đóng một phần

- **Người duyệt:** một Claude mới, đồng ý ghép, còn một phát hiện low: 267 ký tự ẩn thuộc nhóm chữ, dấu (ví dụ U+3164, U+FE00 tới U+FE0F) và ô trống Braille U+2800 vẫn được in thô.
- **Đếm vòng:** quyết định về bài học / lens 6: vòng 3 (tổng vùng: 3), dừng cứng. Chủ dự án chọn "Bổ sung vào danh sách, sửa ngay" ngày 2026-12-23.
- **Đối thủ:** agent viết bài học để chủ ký một câu chữ không nhìn thấy hết.
- **Invariant:** mọi ký tự không vẽ ra gì đều phải hiện thành mã trước khi chủ ký.
- **Sửa:** thêm toàn bộ `Default_Ignorable_Code_Point` của Unicode nằm ngoài các nhóm đã lọc, và năm ký hiệu trống. Trang duyệt lấy cùng một danh sách, nên hai bên không lệch nhau. Không thêm trạng thái nào.
- **Quét:** lệnh `brain lesson`, dòng `Reason` và phần chi tiết của trang duyệt (sửa ở đây, cùng một danh sách). Dấu cách rộng, hẹp (nhóm Zs) vẫn in thô vì hiện ra như khoảng trắng. Chữ trông giống nhau giữa các bảng chữ không nằm trong phạm vi này.
- **Tác dụng phụ:** emoji có ký tự chọn kiểu U+FE0F hiện kèm `\ufe0f`.

| Lens | Kết quả |
|---|---|
| 1, 2, 3, 5, 8, 9 | Không áp dụng: chỉ đổi cách hiện chữ, không đổi dữ liệu lưu, chữ ký hay đường ghi |
| 4. Mọi đường | Đạt: ba chỗ hiện chữ dùng chung danh sách |
| 6. Quyền | Sửa ở đây |
| 7. Giới hạn | Đạt: chỉ đổi ở phía hiện chữ, sau khi câu trả lời đã qua đường truyền |
| 10. Bằng chứng | Ca mới thấy trượt trước khi sửa; hàm trên trang chạy bằng Node và Chromium với mọi điểm mã Unicode |
| 11. Tài liệu | Ghi chú này |

`agy` kiểm lại cùng bản: đồng ý ghép. Còn giới hạn low đã nêu ở trên: `narrow` với chữ ký hết hạn hoặc đã dùng để lại một blob không ai giữ, bộ dọn rác xóa sau.
