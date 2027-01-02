# Brain luôn mở, không có cửa sổ (F62, F200, C6)

**Yêu cầu của chủ dự án (2027-01-02):** cửa sổ của brain luôn ẩn để không ai tắt nhầm; brain tự chạy khi công cụ khởi động; lúc cài phải hỏi người dùng có đồng ý không.

## Thiết kế

Công cụ nào đã nối cũng khởi động chương trình MCP của brain (`shim_entry`). Chương trình đó mở `brain serve` ở chế độ nền khi:

1. công cụ vừa mở; hoặc
2. một lời gọi gặp `daemon_unavailable`. Mở xong thì gọi lại đúng lời gọi đó. Mã này nghĩa là yêu cầu chưa chạy; kết quả "không rõ đã chạy chưa" là một ngoại lệ khác và không được gọi lại.

Vì vậy không cần tác vụ của Windows, tiến trình canh gác hay cách làm riêng cho từng hệ điều hành. Brain chết vì bất cứ lý do gì thì lần gọi sau mở lại.

**Một file trạng thái:** `autostart.json` cạnh `daemon.json`.

| Trạng thái | Công cụ có được mở brain không |
|---|---|
| Không có file (chưa ai được hỏi), file hỏng | Không |
| `enabled: false` | Không |
| `enabled: true, stopped: true` (sau `brain stop`) | Không, tới khi `brain start` |
| `enabled: true, stopped: false` | Có |

**Vì sao cần `stopped`:** brain không còn cửa sổ để bấm Ctrl+C, và cập nhật bản cài, `migrate`, `restore`, nối công cụ mới đều cần brain đóng. Không có trạng thái này thì công cụ đang mở sẽ mở lại brain ngay giữa chừng. Cơ chế có sẵn (khóa ghi của kho) chỉ ngăn hai brain cùng lúc, không giữ được brain đóng.

**Đối thủ:** không có. Phần này chống bấm nhầm và sự cố. Ai chạy được lệnh bằng tài khoản của chủ thì đã tắt hoặc mở được brain từ trước.

**Cách đã loại:** tác vụ lúc đăng nhập Windows (mỗi hệ điều hành một cách, chạy cả khi không dùng công cụ nào); tiến trình canh gác (thêm một thứ có thể chết).

## Bất biến và các chỗ đã soát

Bất biến: *brain chỉ tự mở khi chủ đã đồng ý rõ ràng và không đang giữ nó đóng; mọi trường hợp không rõ đều là không mở.*

- Lúc công cụ mở, lúc gọi lại sau lỗi: cùng đi qua `BrainKeeper._ensure`, đọc lại file mỗi lần.
- Nối công cụ: không có ai ở cửa sổ lệnh thì không ghi gì, lần sau hỏi lại. Câu trả lời cũ không bị hỏi lại. Trả lời lại `on` không xóa `stopped`.
- `brain start` là lệnh của chủ nên chạy được cả khi không cho phép tự mở.
- Hook và bộ chuyển sự kiện: không mở brain.
- Hai phiên cùng mở: khóa ghi chỉ cho một brain vào, tiến trình kia tự kết thúc.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: `stop` ghi `stopped` trước khi yêu cầu đóng; chết ở giữa thì brain còn chạy và `start` hay `stop` chạy lại được. File ghi bằng cách đổi tên nguyên tử |
| 2. Khôi phục | not applicable: file nằm ngoài hai kho, khôi phục kho không đổi lựa chọn của chủ |
| 3. Bản cũ | holds: bản cũ không đọc file này. Bản brain cũ không biết đường `daemon/stop` và trả `not_found`; runbook ghi cách dừng bản cũ |
| 4. Mọi đường | holds: xem phần trên |
| 5. Đồng thời, tắt máy | holds: yêu cầu dừng chỉ đặt cùng sự kiện dừng như Ctrl+C, không thêm gì vào đường tắt. Chờ mở có hạn 15 giây, mở hỏng thì nghỉ 60 giây |
| 6. Quyền | holds: đường dừng chỉ nhận credential của chủ như mọi đường `/v2/operator` |
| 7. Không rõ thì từ chối | holds: có test cho file hỏng, phiên bản lạ, kiểu sai |
| 8. Dữ liệu rời máy | holds: brain nền chỉ nhận danh sách biến môi trường cho phép, không nhận khóa API của công cụ |
| 9. Thế giới bên ngoài | holds một phần: công cụ có thể giết cả nhóm tiến trình khi đóng. Trên Windows brain xin rời nhóm; nhóm cấm rời thì brain có thể tắt theo công cụ và được mở lại ở lần gọi sau |
| 10. Bằng chứng | holds: test chạy tiến trình thật, giết brain thật. Phần không có cửa sổ phải nhìn trên Windows thật |
| 11. Tài liệu | fixed here: runbook cài đặt, `--help`, danh sách việc hoãn |

`brain autostart / design: round 0 (area total: 0)`

## Việc kèm theo

- **C6:** brain tự bắt tay TLS một lần trong bộ nhớ trước khi công bố địa chỉ. Đây là cách sửa cho nguyên nhân nghi ngờ, chưa chứng minh trên CI.
- **C5:** test macOS đỏ hai lượt liền trên `main`. Phần việc của `get_health` sâu đo được khoảng 5 ms trên Linux, không phải chậm do mã. Test nay hỏi lại cùng khóa khi gặp `deadline_exceeded`. Hạn 1,5 giây của sản phẩm giữ nguyên.
