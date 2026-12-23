# SP5 bước 2: quy tắc vòng đời bài học, ghi chú tự kiểm

- **Phạm vi:** `src/superbrain/ports/lessons.py` (kiểu dữ liệu), `src/superbrain/domain/lessons/` (quy tắc), `tests/domain/test_lesson_lifecycle.py`, đặc tả mục 8.2, 8.3, 8.5 và 19.
- **Chưa nối vào đâu:** không có kho, lệnh, tool MCP hay provider. Chưa có hành vi nào của brain thay đổi.
- **Không chép code từ nhánh `sp5_parallel_work`.** Bỏ: Jev và egress, gộp bài gần giống, digest mã nguồn, `dormant`.

## Đối thủ và điều được tin

Quy tắc chống việc **agent** tự đẩy bài học của mình lên `active`. Agent chỉ đưa được câu chữ, điều kiện và lời báo cáo. Code trong daemon, kho dữ liệu và cổng duyệt được tin; vì vậy không có lớp nào chống việc tự dựng đối tượng Python. Evidence vẫn được xét lại mỗi lần, nên không có cờ "đã xác minh" nào có thể lệch với evidence.

## Chọn thiết kế

- `source` là kiểu dữ liệu, không phải một trường. Payload không có chỗ để khai nguồn mạnh hơn.
- Mọi đường tới `active` đi qua một hàm `_activate`.
- Mỗi quyết định của chủ mang đúng một loại và ref đầy đủ (`lesson_id`, `revision_epoch`, `revision`, `digest`), kèm các bài học khác mà quyết định nói tới. Bài học chồng xuất hiện sau khi duyệt thì chưa được duyệt. Nội dung đã bị rút cũng phải chờ chủ, dù kèm điều kiện mới.
- Proof gắn với câu khẳng định, không gắn với điều kiện. Nhờ vậy, thu hẹp điều kiện không làm mất proof, trừ khi proof nằm ngoài điều kiện mới.

## Khác với bảng đã duyệt ở bước 0

Thêm `conflicted` → `pending_conflict_check` do chủ quyết định. Thiếu nó thì bài học mới đã bị đánh dấu mâu thuẫn không thể thay bài học cũ, và đề xuất lại cũng chỉ được gộp vào bản đang kẹt.

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | Không áp dụng cho code thuần. `verify` trả cả hai bước `candidate` → `verified` → `pending_conflict_check` trong một kết quả để kho ghi một lần |
| 2. Restore | Không áp dụng: chưa có kho. `revision_epoch` nằm trong ref; ghi thu hồi vào policy store là việc bước 3 (F22) |
| 3. Binary và dữ liệu cũ | Không áp dụng: chưa có định dạng lưu |
| 4. Mọi đường tới cùng quy tắc | Đạt. Tới `active` có `review` và `clear_overlap`, đều qua `_activate`. Test chạy mọi thao tác từ mọi trạng thái tới được |
| 5. Đồng thời | Không có khóa hay luồng. Đọc danh sách `active` và ghi trong một giao dịch là việc của nơi gọi (F22) |
| 6. Quyền và danh tính | Đạt. Sai loại quyết định, revision, epoch, digest hoặc danh sách bài học đi kèm đều bị từ chối |
| 7. Đóng khi không rõ | Đạt. `RunOutcome.UNKNOWN` không được tính; điều kiện thiếu hoặc không so được coi là chồng; tên công cụ theo một mẫu duy nhất `tên` hoặc `tên@phiên-bản`; giá trị không giữ nguyên khi chuẩn hóa lại bị từ chối; ký tự định dạng Unicode (nhóm Cf, như U+200B) bị bỏ trước khi so |
| 8. Dữ liệu đi ra | Không gửi gì. Thông báo lỗi là chuỗi tĩnh; proof chỉ giữ digest của lệnh và thư mục |
| 9. Thế giới bên ngoài | Không áp dụng: không đọc file hay tiến trình |
| 10. Evidence và test | Đạt. Cố ý làm hỏng 230 điều kiện, 5 bản còn sống ở lượt cuối: 3 đã thêm test, 2 là phép kiểm thừa đã bỏ. Lượt đó không phủ hết: người duyệt tìm thêm 4 lỗ hổng, xem ghi chú sửa vòng 1 |
| 11. Tài liệu thống nhất | Đã sửa ở đây: mục 8.2, 8.3, 8.5, 19 và F22 trong `docs/deferred-work.md` |

## Giới hạn

- Cặp đỏ → xanh cho biết thứ tự, không chứng minh nguyên nhân.
- So chủ đề và công cụ theo chữ. Hai tên gọi khác nhau cho cùng một thứ sẽ lọt qua phép so chồng.
- Phép so chỉ bỏ nhóm Cf. Ký tự khó thấy khác (U+FE0F, U+3164) hay chữ trông giống nhau vẫn làm hai chủ đề khác nhau, như khi dùng hai từ khác nhau.
- Proof không kiểm được công cụ, chủ đề hay điều kiện viết tự do mà agent khai.
- Hai bài chỉ khác thụt đầu dòng được coi là y hệt, theo định nghĩa đã duyệt; với đoạn Python hay YAML, thụt dòng có thể đổi nghĩa.
- Khi chủ thay bài học cũ bằng một bài học còn đang chờ, có thể không bài nào được đưa ra, và có thể kéo dài nếu bài thay thế bị thu hồi. Đề xuất lại đúng câu cũ sẽ được gộp vào bài đã thay thế; muốn dùng lại phải đổi điều kiện rồi để chủ duyệt.
- Agent chọn loại bài học, nên một sở thích gắn nhãn sửa lỗi vẫn đi đường proof, nếu có cặp đỏ → xanh trong đúng task đó.
