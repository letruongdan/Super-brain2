# SP5 bước 2, duyệt bằng agy: ghi chú sửa

Người duyệt: `agy` 1.6.3 với model `gemini-4-neon-xhigh`, chế độ chỉ đọc, trên `1fbb5d55` (trước các bản sửa của vòng 1). Kết luận của lượt đó: từ chối, 2 lỗi chặn (F1, F2), 4 vừa, 2 thấp. Các ví dụ được chạy lại riêng, vì `agy` không tự chạy lệnh.

| Mã | Invariant | Kết quả trên mã hiện tại | Nơi cùng quy tắc đã xem |
|---|---|---|---|
| F1 | Kiểu dữ liệu phải nhận mọi giá trị mà kho thật ghi ra | Sửa ở đây: `Lesson` và `LessonRef` nhận `revision_epoch` từ 0, vì kho mới ghi `restore_epoch` 0 | `ObjectRef` đã nhận 0; `sequence` của sự kiện bắt đầu từ 1 theo ràng buộc của bảng; `revision` bắt đầu từ 1 trong `propose` |
| F2 | Ref của một revision mang restore epoch lúc revision đó được ghi | Đã sửa ở vòng 1 (M1) | |
| F3 | Giá trị đã nhận phải nạp lại được và không đổi | Đã sửa ở vòng 1 (M4): `python @ *` bị từ chối | |
| F4 | Công cụ đọc ra đúng một tên và một phiên bản | Đã sửa ở vòng 1 (L3): `python@@3.11` và `python@3.11@1` bị từ chối | |
| F5 | Tài liệu trả lời giống nhau cho một ca | Sơ đồ mục 8.3 đã sửa ở vòng 1. Sửa ở đây: bảng khái niệm (mục Lesson) còn ghi bộ `kind` cũ | Mục 8.2 dùng `claim_type`, bảng nay nêu cách ứng với `kind` |
| F6 | Mỗi phép chặn có một test trượt khi thiếu nó | Vòng 1 (M5) mới đóng một phần. Sửa ở đây: thêm test từ chối khi bài học liên quan trong phê duyệt đã đổi `revision`, `revision_epoch`, `digest` hoặc ID, cho cả `clear_overlap`, `declare_conflict`, `narrow`, `supersede` | 9 bản làm hỏng theo gợi ý của `agy`: trước khi thêm test có 4 bản lọt, sau đó cả 9 bị bắt |
| F7 | Xác nhận của chủ chỉ tính cho đúng câu chữ đã ký | Đã sửa ở vòng 1 (M2) | |
| F8 | | Không sửa: chỉ xảy ra khi code tự dựng một bài học sai trạng thái, nằm ngoài đối thủ đã định | |

**Sửa sau khi dừng ở vòng 3 (chủ dự án chọn sửa, 2026-12-23):** `python@3.11` và `python@03.11` từng được coi là hẹp hơn lẫn nhau.

- **Invariant:** "hẹp hơn" là quan hệ một chiều; hai bộ điều kiện cùng phạm vi thì không bộ nào hẹp hơn bộ nào.
- **Cách sửa:** không vá riêng số 0 ở đầu. `is_narrower` nay đòi bộ cũ phủ bộ mới và bộ mới không phủ bộ cũ, dùng chung một phép phủ. Không thêm trạng thái hay cờ. Không viết lại giá trị đã lưu, vì `ubuntu@24.04` phải giữ nguyên chữ.
- **Nơi cùng quy tắc đã xem:** bộ công cụ `python` cùng `python@3.11` so với chỉ `python` cũng mắc lỗi này và được đóng theo; repo, hệ điều hành, chủ đề, điều kiện khác là phép so tập hợp nên đã đúng; `conditions_may_overlap` đối xứng sẵn.

**Sửa sau lượt CI đầu tiên chạy đủ:** cổng kiểm chạy `mypy` cả trên `tests`, còn lượt tự kiểm trước chỉ chạy trên `src`, nên bỏ sót 14 lỗi kiểu trong file test mới. Đã sửa khai báo kiểu trong test, không đổi ca nào và không đổi `src`. Từ nay chạy `mypy` không tham số.

**Đếm vòng**
- Revision / lens 2: vòng 2 (tổng khu vực 2).
- Điều kiện áp dụng / lens 7: vòng 3 (tổng khu vực 3). Đã dừng và hỏi; chủ dự án chọn sửa. Lỗi kế tiếp ở đây cũng phải dừng và hỏi.
- Phê duyệt / lens 6 và xét mâu thuẫn / lens 4: vẫn vòng 1.

**Lens trên phần vừa thêm**

| Lens | Kết quả |
|---|---|
| 1, 3, 5, 6, 8, 9 | Không áp dụng: chỉ nới cận dưới của một số nguyên và siết một phép so, không thêm trạng thái, quyền, luồng, tiến trình hay thông báo |
| 2 | Sửa ở đây (F1) |
| 4 | Giữ nguyên: `narrow` là nơi duy nhất dùng `is_narrower` |
| 7 | Giữ nguyên: số âm và `bool` vẫn bị từ chối, có test; phép so mới chỉ từ chối thêm |
| 10 | Sửa ở đây (F6); test kho chưa từng khôi phục đã trượt trước khi sửa |
| 11 | Sửa ở đây (F5) |
