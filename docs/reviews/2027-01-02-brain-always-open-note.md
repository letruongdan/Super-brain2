# Brain luôn mở, không có cửa sổ (F62, F200, C6)

**Yêu cầu của chủ dự án (2027-01-02):** cửa sổ của brain luôn ẩn để không ai tắt nhầm; brain tự chạy khi công cụ khởi động; lúc cài phải hỏi người dùng có đồng ý không.

## Thiết kế

Công cụ nào đã nối cũng khởi động chương trình MCP của brain (`shim_entry`). Chương trình đó mở `brain serve` ở chế độ nền khi:

1. công cụ vừa mở; hoặc
2. một lời gọi gặp `daemon_unavailable` (kể cả khi cổng đã đóng mà Windows chưa báo, xem "Thử trên Windows"). Mở xong thì gọi lại đúng lời gọi đó. Mã này nghĩa là yêu cầu chưa chạy; kết quả "không rõ đã chạy chưa" là một ngoại lệ khác và không được gọi lại.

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
| 9. Thế giới bên ngoài | holds một phần: công cụ có thể giết cả nhóm tiến trình khi đóng. Trên Windows brain xin rời nhóm; nhóm cấm rời (Codex) thì brain tắt theo công cụ và được mở lại ở lần gọi sau |
| 10. Bằng chứng | holds: test chạy tiến trình thật, giết brain thật. Phần không có cửa sổ phải nhìn trên Windows thật |
| 11. Tài liệu | fixed here: runbook cài đặt, `--help`, danh sách việc hoãn |

`brain autostart / design: round 0 (area total: 0)`

## Thử trên Windows (2027-01-02, kho tạm, `aa83e8c4`)

- Không có cửa sổ nào ở brain hay `conhost` của nó, dù do `brain start` hay Claude Code mở. Đóng cửa sổ đã gõ `brain start` thì brain vẫn chạy. `start` mất khoảng 1,4 giây, `stop` khoảng 0,6 giây.
- **Lỗi đã sửa:** brain bị giết thì lời gọi đầu của Claude Code nhận `deadline_exceeded` và không được gọi lại. Windows mất 2,04 giây mới báo cổng đã đóng, còn bước kết nối chỉ chờ 2,0 giây. Bất biến: *bước mở kết nối TCP không xong trong hạn riêng của nó nghĩa là không có brain, và yêu cầu chưa được gửi.* Nay trả `daemon_unavailable`. Chỗ đã soát: hết hạn riêng của người gọi vẫn là `deadline_exceeded`; bắt tay TLS và đọc danh tính quá hạn vẫn là `deadline_exceeded`, vì lúc đó có chương trình đang nghe. Mọi client (MCP, hook, lệnh của chủ, doctor) dùng chung đường này.
- **Giới hạn để lại:** brain do Codex mở sẽ tắt khi Codex thoát (2/2 lần). Codex đặt tiến trình con vào một nhóm bị tắt cùng nó và cấm rời nhóm. Lách bằng WMI hay tác vụ Windows thì thêm một cơ chế, và giống cách phần mềm độc hại làm nên dễ bị chương trình diệt virus chặn. Brain mở sẵn bằng `brain start` hoặc Claude Code không bị. Lần gọi sau của bất kỳ công cụ nào mở lại brain.

## Việc kèm theo

- **C6:** brain tự bắt tay TLS một lần trong bộ nhớ trước khi công bố địa chỉ. Đây là cách sửa cho nguyên nhân nghi ngờ, chưa chứng minh trên CI.
- **C5:** test macOS đỏ hai lượt liền trên `main`. Phần việc của `get_health` sâu đo được khoảng 5 ms trên Linux, không phải chậm do mã. Test nay hỏi lại cùng khóa khi gặp `deadline_exceeded`. Hạn 1,5 giây của sản phẩm giữ nguyên.
