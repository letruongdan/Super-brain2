# Runbook · Đọc log để tìm nguyên nhân lỗi

Đặc tả §5.6, §13, §14.2. Log trả lời hai câu: lỗi gì, và ở dòng code nào. Log không chứa nội dung prompt, tham số, đường dẫn hay câu báo lỗi, vì các thứ đó có thể mang dữ liệu riêng.

## 1. Log nằm ở đâu

| Tiến trình | Nơi ghi |
|---|---|
| Daemon | `<data root>/logs/brain.log`, bản cũ là `brain.log.1`, `brain.log.2`… Lỗi và cảnh báo có thêm một bản trên stderr |
| Hook | `capture-logs/<harness>-<tag>.<ngày UTC>.log` trong thư mục chứa operator profile, mỗi ngày một file, khoảng 1 MiB là thôi ghi (nhiều hook ghi cùng lúc có thể vượt vài dòng); mỗi dòng có `phase`, `error.code`, `time` và `failure` (nếu có) |
| Shim MCP | stderr, do công cụ lập trình (Claude Code, Codex) giữ |
| Lệnh `brain …` | stderr: dòng đầu là mã lỗi, dòng `detail:` chỉ hiện khi chạy trong terminal |

Daemon tự xoay file ở 4 MiB hoặc khi dòng đầu đã được 5 ngày, và xoá bản cũ sau 25 ngày nữa hoặc khi quá 20 bản. Vì vậy không dòng nào nằm lại quá 30 ngày khi daemon đang chạy. Việc này được xét lúc khởi động, khi ghi, và mỗi giờ lúc rảnh.

Log của hook được daemon xoá khi file đã 28 ngày không ghi thêm, lúc khởi động và mỗi ngày một lần. `brain doctor` và `get_health(deep=true)` báo `sp2.capture_hook_errors` khi hook có lỗi trong 24 giờ qua. Dòng `phase=hook_adapter` không phải lỗi: công cụ gửi một loại thông báo mà brain không thu.

Trong lúc daemon chạy, bản trên stderr không có câu báo lỗi. Nếu chính tiến trình chết vì một lỗi không ai bắt, Python tự in câu báo lỗi ra stderr; file log thì không có.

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
| `log records lost`, `count: N` | Đĩa lỗi, quá nhiều dòng cùng lúc, hoặc file đã đầy 8 MiB mà không xoay được; đã mất N dòng ở ngay trước đó |
| `phase=log_rotation` | Không xoay được file, thường vì có link lạ hoặc file xoay dở trong `logs/`. Sửa xong thì daemon tự thử lại sau tối đa một phút |
| Có `daemon ready` mới mà trước đó không có `daemon stopped` | Tiến trình bị tắt đột ngột: mất điện, bị kill, hoặc trình thông dịch sập |
| Không có `daemon ready` | Daemon bị từ chối trước khi được giữ kho; lý do nằm trên stderr, không ghi vào kho |
