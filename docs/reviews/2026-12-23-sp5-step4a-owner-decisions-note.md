# SP5 bước 4 phần 1: chủ dự án quyết định về bài học, ghi chú tự kiểm

- **Phạm vi:** lệnh `brain lesson`, ba đường `/v2/operator/lesson/*`, `application/lesson_decisions.py`, bản ghi thu hồi ở policy store (policy v13), store v16, mục `lessons.status` của doctor, trường tùy chọn của `candidate_lesson` (F23).
- **Không gồm:** tự xác minh từ cặp đỏ → xanh (phần 2), đưa bài học tới agent (bước 5), xóa câu chữ bài học.
- **Vòng:** vùng "quyết định về bài học" / vòng 0, chưa có phát hiện độc lập. Vùng "kho bài học" / lens 2 đang ở vòng 2, "điều kiện áp dụng" / lens 7 ở vòng 3.

## Đối thủ và điều được tin

- Chống: agent hoặc client MCP tự duyệt bài học; chữ ký cũ dùng cho bài đã đổi; tiến trình chết giữa hai kho; restore làm sống lại bài đã thu hồi.
- Không chống người đã ghi được vào file database, hoặc người giữ passkey hay khóa SSH của chủ.

## Chọn thiết kế

- **Một chuỗi yêu cầu** `lesson.<quyết định>.<mã bài>[.<tham số>]` vừa là mã đề xuất vừa là `subject_id` được ký. Không có bảng đề xuất mới, không có đề xuất cũ cần dọn.
- **Policy store ghi trước, main store ghi sau.** Chết ở giữa: thu hồi đã có hiệu lực vì chỉ bản ghi ở policy store là đủ; quyết định khác chưa có hiệu lực, chữ ký đã dùng, chủ xin lại. Không có grant, reconcile hay trạng thái dở dang.
- **Kế hoạch được tính và áp dụng trong một giao dịch của main store.** Thông điệp phải khớp kế hoạch tính lại từ dữ liệu hiện tại, nếu không thì `revision_conflict` và chữ ký chưa bị tiêu.
- **Sau mỗi quyết định, mọi bài đang chờ được xét lại**, nên bài bị giữ bởi một bài vừa bị rút không chờ mãi.
- **Kênh terminal bị từ chối** cho mọi quyết định về bài học, vì quy tắc `ask` phía agent chỉ chặn `brain lesson confirm`.
- **Thu hồi không xóa câu chữ**, nên F25 không bị kích hoạt.

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | Đạt. Có ca lỗi ngay sau khi policy store ghi: bài học vẫn là `revoked` |
| 2. Restore | Đạt. Restore main store, policy store hoặc cả hai về trước lúc thu hồi: bài học vẫn bị thu hồi; restore policy store mang theo các bản ghi thu hồi đang có. Quyết định khác cũ theo kho chính, như mọi dữ liệu khác |
| 3. Binary và dữ liệu cũ | Đạt. Binary cũ bị từ chối; v15 lên v16 giữ nguyên bài học và chạy lại được; restore chéo phiên bản có hàng rào |
| 4. Mọi đường tới cùng quy tắc | Đạt. Trang passkey và file chữ ký dùng chung một đường ghi; quy tắc chuyển trạng thái chỉ nằm ở `domain/lessons` |
| 5. Đồng thời | Đạt. Mọi thứ chạy trên luồng chủ; bài đổi sau khi xin thông điệp thì chữ ký bị từ chối; phép ghi so lại toàn bộ dòng cũ |
| 6. Quyền và danh tính | Đạt. Chỉ credential của CLI chủ gọi được; danh sách, xem và quyết định đều lọc theo chủ; bài của người khác là `not_found` |
| 7. Giới hạn và điều chưa biết | Sửa ở đây. Tự kiểm thấy nhiều bài dài cùng chồng điều kiện làm câu trả lời vượt 1 MiB, khi đó chủ không quyết định được. Nay phần chữ của bài liên quan có trần 256 KiB, quá trần thì chỉ còn tiêu đề và mã, kèm `related_total`; chữ ký vẫn gắn đủ mọi bài. Mỗi quyết định đọc mọi bài của chủ, chưa đo với hàng nghìn bài |
| 8. Điều gì đã ra ngoài | Đạt. Không có đường MCP nào trả bài học; doctor chỉ có số đếm; sổ cái chỉ có mã và digest |
| 9. Bên ngoài daemon | Đạt. Chỉ đọc file chữ ký do chủ chỉ định, qua cùng phép kiểm quyền file như `brain review` |
| 10. Bằng chứng | `tests/integration/test_lesson_approvals.py` và phần thêm ở `test_lesson_store.py`, đi qua `OperatorService` thật, hai kho thật và trang duyệt thật. Bộ kiểm chữ ký SSH và WebAuthn được thay bằng bản giả trong test; bản thật có test riêng |
| 11. Tài liệu | Đặc tả 8.1 và 8.3, runbook doctor, F9, F22, F23, F25, F27 |

## Giới hạn

- Bài học khai điều kiện khác chữ với bài cũ ("git" và "Git CLI") bị coi là khác nhau, như đã ghi ở đặc tả 8.3.
- Trong lúc chờ xét, số bài liên quan có thể lớn khi bài học không nêu điều kiện. Dùng `narrow` để thu hẹp.
