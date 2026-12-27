# Làm tiếp việc dở bằng một lời gọi (F167, F168)

Trạng thái: chủ dự án chọn "Viết lại cả chuỗi" ngày 2026-12-26 20:15 (+07). Khu vực `tool contract shown to agents` đã tới mốc dừng (vòng 5), nên chỉ được viết lại, không vá từng câu.

## 1. Điều đang xảy ra

Phiên thật làm tiếp việc dở mở được sổ bàn giao, nhưng 5 trên 6 phiên ghi kết quả vào một việc mới thay vì việc của sổ. Đọc mã và chạy thử trên kho thử ngày 2026-12-26 thấy bốn nguyên nhân:

1. Câu chỉ dẫn sau khi xem sổ (`next_step` của `mode=discover`) bảo agent gọi lại `prepare_task` và **không nhắc `task_id`**. Làm đúng câu đó là tạo việc mới.
2. Gọi `prepare_task` để bắt đầu việc mới, khi đang có sổ mở, chỉ trả mã `open_handoffs_present`, không nói sổ nào và làm gì tiếp.
3. Đường đúng đã có sẵn: `prepare_task` kèm `task_id` của sổ. Nhưng nó chỉ trả một dòng tóm tắt, nên agent phải gọi thêm `get_artifact` để đọc sổ.
4. Lần ghi sổ đầu tiên của phiên sau bị từ chối `revision_conflict` nếu thiếu `takeover`. Lỗi không nói thiếu gì.

## 2. Thiết kế

Chỉ có **một** cách làm tiếp: gọi `prepare_task` với `task_id` của sổ. Mỗi câu trả lời đưa sẵn lời gọi kế tiếp, agent chỉ chép lại.

| Bước | Hôm nay | Sau khi sửa |
|---|---|---|
| Bắt đầu, có sổ mở | Một mã `open_handoffs_present` | Tối đa ba sổ, mỗi sổ có tóm tắt và lời gọi `prepare_task` điền sẵn để làm tiếp |
| Xem sổ (`discover`) | Câu chỉ dẫn dẫn tới việc mới | Cùng danh sách và cùng lời gọi điền sẵn như trên |
| Làm tiếp | Tóm tắt một dòng | Lời gọi điền sẵn để đọc sổ; nội dung sổ (mức L1) đi cùng khối `continue_with` |
| Ghi kết quả | Agent tự ghép `base_revision`, `fence`, `takeover` | Chép nguyên khối `continue_with` vào `submit_episode` |
| Dùng lại skill | `id` hoặc `artifact_id`, phải tự đổi thành `skill_id` | Mỗi skill có sẵn `skill_ref` đúng dạng phải gửi |

- `continue_with` chỉ có `takeover` khi người giữ sổ là phiên khác. Nếu phiên đó còn hoạt động, khối nói phải hỏi người dùng trước và không điền sẵn sự đồng ý.
- Sau khi khôi phục kho, `fence` trong khối luôn là bản hiện hành, nên agent không phải chọn.
- Đoạn quy tắc về sổ trong `CLAUDE.md` và `AGENTS.md` được rút còn ba câu. Repo đã nối sẽ được báo cấu hình cũ, và chủ cập nhật bằng `brain bootstrap --outdated`.
- Tóm tắt nằm trong ngân sách token; lời gọi để đọc sổ thì luôn có. Bản đầu (2026-12-26) trả thẳng nội dung sổ khi vừa nửa ngân sách. Tám phiên thật không lần nào nhận được nó, và review chỉ ra nó tách quyền ghi khỏi lời đã đọc, nên đã bỏ ngày 2026-12-27.

## 3. Không làm

- Không tự chuyển kết quả đã ghi nhầm sang việc của sổ: brain không biết chắc agent làm tiếp hay làm việc khác.
- Không từ chối việc mới khi có sổ mở: nhiều việc mới là việc mới thật.
- Không thêm bảng, trạng thái hay lần nâng cấp kho. Quyền đọc và mọi lần từ chối giữ nguyên.

## 4. Cách biết là xong

1. Một test đóng vai agent, chỉ dùng những gì các câu trả lời đưa ra, đi hết chuỗi: thấy sổ, đọc, tiếp quản, ghi kết quả vào đúng việc. Test chạy cho cả hai điểm bắt đầu, và cho trường hợp phiên trước còn hoạt động.
2. Sáu phiên thật nhận một câu thường "làm tiếp việc dở" (ba Claude Code, ba Codex). Cả sáu phải ghi vào đúng việc của sổ. Hôm nay là 1 trên 6.
3. Cặp ngược: hai phiên thật nhận việc không liên quan thì vẫn có việc mới của riêng mình.

Mô tả tool phải ở dưới mức Codex đọc được (850 ký tự), nên phần dẫn đường nằm trong câu trả lời, không nằm trong mô tả.
