# SP5 bước 5: đưa bài học cho agent

Phạm vi được duyệt ngày 2026-12-24: cấp bài học qua `prepare_task`, `search_knowledge` và `get_artifact`. Chưa gồm việc cập nhật máy của chủ dự án và lần chạy thật từ Claude Code sang Codex; hai việc đó hỏi riêng. Khu vực `lesson serving`: round 0.

## Cách làm

- `application/_lessons_delivery.py` giữ toàn bộ phần chọn, dựng lời trả và ghi lại. Các tool có sẵn chỉ gọi vào đó.
- Dùng lại bộ chọn của skill (`select_local`), bảng `artifact_get_results` và ServedReceipt. Không thêm bảng, cờ, migration hay thay đổi schema MCP.
- Bài học được chọn bên trong giao dịch ghi Delivery, nên không cần bước kiểm lại như skill.
- Lời trả luôn được dựng lại từ trạng thái hiện tại của kho. Kho chỉ nhớ "đã đưa revision nào", không nhớ câu chữ đã đưa.

Quy tắc đầy đủ: đặc tả mục 8.12.

## Bất biến và các chỗ cùng loại

- **Bất biến:** câu chữ của một bài học chỉ tới agent khi đúng revision đó đang `active` và áp dụng được, tại chính lúc trả lời.
- **Đã rà:** ba đường ra cho agent là `prepare_task` (`mode=work`, cả lần gửi lại), `search_knowledge` và `get_artifact` (L0, L1, L2, cả lần gửi lại). `mode=discover` không trả bài học. `submit_episode` chỉ trả ID. `get_job`, `get_health` và phần rà soát skill không đọc bài học. `brain lesson` là đường của chủ, không đổi.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: chọn, ghi Delivery, ghi bài đã đưa và lineage nằm trong một giao dịch |
| 2. Restore | fixed here: lịch sử thu hồi chưa rõ thì không đưa bài nào. Kho chính lùi thì bài đã thu hồi vẫn được đọc là `revoked` nhờ policy store |
| 3. Bản cũ, dữ liệu cũ | holds: không đổi schema. Delivery do bản cũ ghi vẫn trả `lessons_unavailable`. Bản cũ gặp yêu cầu đọc bài học đã lưu thì báo lỗi, không trả sai |
| 4. Mọi đường | fixed here: một hàm `_servable` cho mọi lần trả lại, một hàm `_select` cho mọi lần chọn |
| 5. Tranh chấp, hạn giờ | holds: cùng giao dịch; mỗi lần đọc tối đa 40 bài |
| 6. Quyền, danh tính | fixed here: bài của chủ khác hay ID lạ đều là `not_found`; lần đọc lại kiểm principal và quyền `get_artifact` |
| 7. Không rõ | fixed here: bài hỏng bị bỏ và ghi log; nguồn gốc mất thì lineage là chưa rõ |
| 8. Dữ liệu gửi đi | fixed here: chỉ câu chữ, loại và điều kiện; evidence không đi. Kết quả tìm kiếm không vào lineage (F57) |
| 9. Bên ngoài daemon | not applicable: không gọi tiến trình hay mạng nào |
| 10. Bằng chứng | fixed here: 32 ca đi qua cầu nối thật của daemon với hai harness và hai repo; 25 đột biến, 23 bị bắt (xem dưới) |
| 11. Tài liệu | fixed here: đặc tả 6.1 và 8.12, F56, F57 |

Hai đột biến không bị bắt là hai lớp chặn thừa: `scope.checkout_id is None` (bước trước đã chặn), và kiểm principal cùng quyền ở lần đọc lại (cổng vào đã kiểm, và khóa yêu cầu gắn với principal). Đường đọc sổ bàn giao cũng giữ lớp kiểm quyền này.

## Giới hạn

- Thử bằng hai danh tính qua cầu nối của daemon, chưa phải Codex và Claude Code thật.
- Nhãn "không phải chỉ dẫn" chỉ là lời nhắc; agent có theo hay không thì kho không ép được. Lớp chặn chính vẫn là chữ ký của chủ.
