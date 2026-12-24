# SP5 bước 5: sự kiện hook vào được kho

Trên máy của chủ, hook chạy đúng nhưng kho không có sự kiện nào. Ba chỗ đứt, đều chưa từng được nối ngoài test:

| Chỗ đứt | Nguyên nhân đã xác minh | Cách sửa |
|---|---|---|
| 1. Không ai chuyển hàng đợi | `drain_outbox` chỉ được test gọi | MCP server của công cụ chuyển: lúc mở, mỗi 5 giây, và lúc đóng (`composition/_capture_drainer.py`) |
| 2. Không credential nào được phép chuyển | Quyền `capture_producer` chỉ có trong test: không lệnh nào cấp, policy store không có chỗ lưu | Credential MCP được chuyển dòng hook của chính nó, đúng checkout được cấp |
| 3. Doctor báo ổn | Doctor không biết thư mục hàng đợi; `brain serve` không truyền đường dẫn cấu hình cho doctor | Doctor đọc mọi hàng đợi cạnh cấu hình và WARN khi có sự kiện chờ quá 10 phút |

Chủ dự án chọn: "Có, làm ngay sau PR 27" (cách chuyển) và "Dùng khóa sẵn có" (quyền chuyển), sau khi được cho biết việc này bỏ một quy tắc của SP2.

**Đối thủ:** không có đối thủ mới. Tiến trình chạy bằng tài khoản của chủ vốn ghi được vào hàng đợi, nên credential riêng không chặn được nó. Quyền mới vẫn hẹp để lỗi cấu hình không gán việc của công cụ này cho công cụ kia. Không thêm marker, khóa, trạng thái hay file nào: ACK và chống trùng có sẵn của SP2 lo mọi lần gửi lại.

- **Bất biến 1:** sự kiện đã xếp hàng phải tới kho hoặc được báo là chưa tới. Đã rà: khoảng trống do hook ghi (đi cùng hàng đợi, cùng ACK); capture bị tắt cho repo (giữ nguyên, không gửi); hàng đợi của công cụ khác, checkout khác (không đụng); profile viết tay (không có hook do `connect` cài nên không chuyển, doctor vẫn đếm); báo cáo doctor đã lưu trong 15 phút gần nhất (chạy lại khi tình trạng hàng đợi đã đổi).
- **Bất biến 2:** mỗi credential chỉ nói thay cho chính nó. Đã rà: công cụ khác, dòng tùy ý, repo không được cấp, checkout của repo khác, chủ khác, máy khác, `user:cli`, credential đã thu hồi (tất cả bị từ chối, có test).

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: gửi, commit, rồi mới xóa khỏi hàng đợi; chết giữa chừng thì gửi lại và được bỏ trùng |
| 2. Restore | holds: kho cũ hơn nhận lại phần còn trong hàng đợi; phần đã ACK trước đó hiện thành khoảng trống như thiết kế SP2 |
| 3. Bản cũ, dữ liệu cũ | holds: không đổi schema; tên dòng giữ nguyên nên hàng đợi có sẵn trên máy được chuyển. MCP server mới gặp daemon cũ thì bị từ chối, sự kiện nằm lại |
| 4. Mọi đường | fixed here: test đi từ lệnh hook đã cài, qua MCP server đã cài, tới kho, cho cả hai công cụ |
| 5. Tranh chấp | holds: hai cửa sổ cùng chuyển một hàng đợi thì mỗi sự kiện vào kho một lần (có test); hook chỉ chờ khóa trong lúc đọc và xóa một lô tối đa 64 sự kiện |
| 6. Quyền, danh tính | fixed here: bất biến 2 |
| 7. Không rõ | holds: không nhận được ACK thì không xóa |
| 8. Dữ liệu gửi đi | holds: chỉ qua loopback đã ghim chứng chỉ; daemon lọc riêng tư lần nữa trước khi lưu |
| 9. Bên ngoài daemon | cần thử trên máy: Claude Code và Codex đóng MCP server ra sao, và khóa file trên Windows |
| 10. Bằng chứng | fixed here: test đầu cuối đỏ trước khi sửa, và chính nó bắt được chỗ `brain serve` quên truyền đường dẫn |
| 11. Tài liệu | fixed here: spec 7.1, kế hoạch SP2, hai runbook |

Khu vực và số lượt: `capture delivery`: round 0.

Giới hạn:

- Một lô bị daemon từ chối vĩnh viễn thì chặn các sự kiện sau nó trong cùng dòng. Doctor báo, không mất gì, nhưng chưa có cách bỏ qua riêng sự kiện đó.
- Tên dòng do host tự đặt (F38) không được chuyển. Claude Code và Codex không gửi trường này.
- `capture.probe` của doctor vẫn là `sp2_not_wired`; số liệu thật nằm ở `sp2`.
