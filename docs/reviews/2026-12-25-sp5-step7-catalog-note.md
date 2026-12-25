# SP5 bước 7: nhập và gỡ skill bên thứ ba

Chủ dự án chọn "Làm bản đơn giản" (2026-12-24) rồi duyệt 8 skill và cách làm (2026-12-25). Tên skill và file danh sách nằm trên máy chủ dự án, vì repo công khai.

## Phạm vi

- `brain skill list | import | remove`, bốn đường `/v2/operator/skill/*`. Không thêm tool MCP, không đổi schema kho, không thêm trạng thái mới.
- Nhập: xem trước, hiện toàn văn, ký một lần cho mã băm của mọi mục mới. Kho lưu đúng các byte đã hiện. Tất cả hoặc không.
- Gỡ: ký, rồi một dòng thu hồi trong policy store.

**Đối thủ.** Agent chạy cùng tài khoản và muốn đưa chữ của nó vào skill dùng chung. Nó gọi được lệnh, nhưng không có passphrase để ký. Không chống người đã có khóa. Nội dung độc trong skill bên thứ ba: chủ đọc toàn văn trước khi ký; hệ thống chỉ nêu tên lệnh rủi ro.

**Bất biến.** (1) Skill nhập chỉ hoạt động khi chủ ký đúng các byte của nó, kèm giấy phép và nguồn. (2) Skill đã gỡ không hoạt động lại nếu chủ không ký một nội dung khác.

**Rà cùng loại.**

- Đường tạo skill `owner`: thăng hạng từ dự án (SP4-4) có grant và đối soát riêng, không đổi. Skill do agent tạo không hiện trong `brain skill list` và không gỡ được bằng lệnh này; có test.
- Đường đọc skill (`prepare_task`, `search_knowledge`, `get_artifact`) đã hỏi thu hồi, cách ly và khóa khôi phục trong policy store; test đi qua cả ba.
- Kho dựng lại sau khôi phục trực tuyến nhận dịch vụ mới (`_daemon_restore.py`), như với bài học.
- Bản agent sửa từ skill đã nhập là skill riêng của dự án, không bị gỡ theo: F98.
- Rule `ask` của harness: F101.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: policy store ghi trước và tiêu approval; kho chính lỗi thì chưa nhập gì, chủ xin lại. Gỡ chỉ có một giao dịch |
| 2. Restore | holds: thu hồi khớp theo mã băm và nằm trong policy store. Khôi phục bản sao lưu cũ có thể làm mất skill nhập sau đó; nhập lại được. Có khóa khôi phục thì không nhập được |
| 3. Dữ liệu cũ | holds: không đổi schema; kho cũ hơn bản 14 hoặc policy cũ hơn bản 11 báo không hỗ trợ |
| 4. Mọi đường | holds: xem rà cùng loại |
| 5. Tranh chấp | holds: mọi việc trên luồng chủ; danh sách được kiểm lại khi nhận chữ ký, nên đổi giữa chừng thì bị từ chối |
| 6. Quyền | holds: chữ ký ràng buộc kho, chủ, action, chủ đề, mã băm, rủi ro; terminal bị từ chối; challenge chỉ dùng một lần |
| 7. Không rõ | holds: thiếu trường, thừa trường, sai kiểu, quá dài, giấy phép lạ hoặc thiếu văn bản đều bị từ chối. Skill không đọc được vẫn hiện ra để gỡ |
| 8. Dữ liệu gửi đi | holds: file chỉ gửi tới daemon trên máy. Bộ lọc bí mật quét mọi trường; báo nhầm ở F100 |
| 9. Bên ngoài daemon | giới hạn: giấy phép và nguồn do người xác nhận, code không tải trang nguồn để đối chiếu |
| 10. Bằng chứng | holds: làm hỏng có chủ ý 31 chỗ, 28 làm test đỏ. Ba chỗ còn lại là phép kiểm trùng: sai chủ, sai action và thiếu người ký đều bị lớp khác chặn |
| 11. Tài liệu | fixed here: đặc tả 8.7, 11.3, 14.1 và Q6, `docs/runbooks/install.md`, `docs/deferred-work.md` |

Số lượt: `skill import / mọi lens`: round 0 (area total: 0).
