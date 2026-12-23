# Runbook · Đọc log để tìm nguyên nhân lỗi

Đặc tả §5.6, §13, §14.2. Log trả lời hai câu: lỗi gì, và ở dòng code nào. Log không chứa nội dung prompt, tham số, đường dẫn hay câu báo lỗi, vì các thứ đó có thể mang dữ liệu riêng.

## 1. Log nằm ở đâu

| Tiến trình | Nơi ghi |
|---|---|
| Daemon | `<data root>/logs/brain.log`, bản cũ là `brain.log.1`, `brain.log.2`… Lỗi và cảnh báo có thêm một bản trên stderr |
| Hook | `<data root>/capture-logs/<harness>-<tag>.log`, mỗi dòng có `phase`, `error.code`, `time` và `failure` (nếu có) |
| Shim MCP | stderr, do công cụ lập trình (Claude Code, Codex) giữ |
| Lệnh `brain …` | stderr: dòng đầu là mã lỗi, dòng `detail:` chỉ hiện khi chạy trong terminal |

Daemon tự xoay file ở 4 MiB và xoá bản cũ quá 30 ngày hoặc quá 20 bản. Việc xoá chạy lúc khởi động và sau mỗi lần xoay.

## 2. Đọc một dòng

`brain.log` có mỗi dòng một object JSON.

| Trường | Ý nghĩa |
|---|---|
| `time`, `level`, `message` | Giờ UTC, mức, câu cố định trong code |
| `tool`, `request`, `correlation` | Tool MCP, mã yêu cầu do daemon tạo, mã do client gửi (UUID giữ nguyên, chuỗi khác đổi thành `sha256:…`) |
| `job`, `job_kind` | Có khi lỗi xảy ra trong job nền |
| `failure.error` | Loại exception, kèm mã lỗi hoặc `errno` |
| `failure.frames` | Đường đi trong code; **phần tử cuối là dòng gây lỗi** |
| `failure.causes` | Lỗi gốc phía sau; phần tử cuối là nguyên nhân sâu nhất |
| `logged_from` | Chỗ trong code đã ghi dòng này |

Mức `ERROR` là lỗi không ai lường trước. `WARNING` là lỗi của brain hoặc của máy đã có mã. `INFO` gồm khởi động, dừng, và các yêu cầu bị từ chối đúng quy tắc.

## 3. Cách tìm

1. Lấy giờ gặp lỗi, đổi sang UTC, tìm dòng `ERROR` gần đó.
2. Xem `failure.causes` cuối cùng; nếu trống thì xem `failure.frames`. Phần tử cuối cho biết module, số dòng và hàm cần sửa.
3. Lấy `request` hoặc `job` của dòng đó, lọc các dòng cùng mã để thấy cả diễn biến.
4. Khi báo lỗi, gửi các dòng này kèm số commit đang chạy, vì số dòng code chỉ đúng với commit đó.

## 4. Đọc khoảng trống

| Dấu hiệu | Nghĩa |
|---|---|
| `log records lost`, `count: N` | Đĩa lỗi hoặc quá nhiều dòng cùng lúc; đã mất N dòng ở ngay trước đó |
| Có `daemon ready` mới mà trước đó không có `daemon stopped` | Tiến trình bị tắt đột ngột: mất điện, bị kill, hoặc trình thông dịch sập |
| Không có `daemon ready` | Daemon bị từ chối trước khi được giữ kho; lý do nằm trên stderr, không ghi vào kho |
