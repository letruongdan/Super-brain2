# Brain luôn mở, không có cửa sổ (F62, F200, C6)

**Yêu cầu của chủ dự án (2027-01-02):** cửa sổ của brain luôn ẩn để không ai tắt nhầm; brain tự chạy khi công cụ khởi động; lúc cài phải hỏi người dùng có đồng ý không.

## Thiết kế

Công cụ nào đã nối cũng khởi động chương trình MCP của brain (`shim_entry`). Chương trình đó mở `brain serve` ở chế độ nền khi:

1. công cụ vừa mở; hoặc
2. một lời gọi gặp `daemon_unavailable` (kể cả khi cổng đã đóng mà Windows chưa báo, xem "Thử trên Windows"). Mở xong thì gọi lại đúng lời gọi đó. Mã này nghĩa là yêu cầu chưa chạy; kết quả "không rõ đã chạy chưa" là một ngoại lệ khác và không được gọi lại.

Vì vậy không cần tác vụ của Windows, tiến trình canh gác hay cách làm riêng cho từng hệ điều hành. Brain chết vì bất cứ lý do gì thì lần gọi sau mở lại.

**Hai file, mỗi file một nghĩa, không file nào được đọc để ghi file kia:**

| File | Nghĩa |
|---|---|
| `autostart.json`, cạnh `daemon.json` | Câu trả lời của chủ: có hay không. Không có file (chưa ai được hỏi) hoặc file hỏng là không |
| `brain.stopped`, trong thư mục kho, cạnh `writer.lock` | Kho phải đóng và ở yên. Brain đang mở thấy file thì tự đóng; không brain nào mở được kho khi còn file, dù khởi động bằng cấu hình nào. `brain stop` tạo, `brain start` xóa |

`brain start`, `stop`, `autostart` nhận `--config` như `brain serve`. Chúng chỉ đọc và ghi file của chủ trên máy, không gửi yêu cầu nào cho brain nên không có profile hay khóa nào để kiểm. `brain start` chờ tới khi đúng brain của kho trả lời ở địa chỉ của nó (chứng chỉ và danh tính được kiểm, không gửi khóa).

**Vì sao cần `brain.stopped`:** brain không còn cửa sổ để bấm Ctrl+C, và cập nhật bản cài, `migrate`, `restore`, nối công cụ mới đều cần brain đóng. Không có nó thì công cụ đang mở sẽ mở lại brain ngay giữa chừng. Cơ chế có sẵn (khóa ghi của kho) chỉ ngăn hai brain cùng lúc, không giữ được brain đóng.

**Đối thủ:** không có. Phần này chống bấm nhầm và sự cố. Ai chạy được lệnh bằng tài khoản của chủ thì đã tắt hoặc mở được brain từ trước.

**Cách đã loại:** tác vụ lúc đăng nhập Windows (mỗi hệ điều hành một cách, chạy cả khi không dùng công cụ nào); tiến trình canh gác (thêm một thứ có thể chết).

## Bất biến và các chỗ đã soát

Bất biến: *brain chỉ tự mở khi chủ đã đồng ý rõ ràng và không đang giữ nó đóng; mọi trường hợp không rõ đều là không mở.*

- Lúc công cụ mở, lúc gọi lại sau lỗi: cùng đi qua `BrainKeeper._ensure`, đọc lại file mỗi lần.
- Nối công cụ: không có ai ở cửa sổ lệnh thì không ghi gì, lần sau hỏi lại. Câu trả lời cũ không bị hỏi lại. Trả lời lại `on` không bỏ lần dừng.
- `brain start` là lệnh của chủ nên chạy được cả khi không cho phép tự mở.
- Hook và bộ chuyển sự kiện: không mở brain.
- Hai phiên cùng mở: khóa ghi chỉ cho một brain vào, tiến trình kia tự kết thúc.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: `stop` tạo `brain.stopped` trước khi yêu cầu đóng; chết ở giữa thì brain còn chạy và `start` hay `stop` chạy lại được. File ghi bằng cách đổi tên nguyên tử |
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

`brain autostart / design: round 0 (area total: 0)`; sau Codex review lần 1: xem dưới

## Thử trên Windows (2027-01-02, kho tạm, `aa83e8c4`)

- Không có cửa sổ nào ở brain hay `conhost` của nó, dù do `brain start` hay Claude Code mở. Đóng cửa sổ đã gõ `brain start` thì brain vẫn chạy. `start` mất khoảng 1,4 giây, `stop` khoảng 0,6 giây.
- **Lỗi đã sửa:** brain bị giết thì lời gọi đầu của Claude Code nhận `deadline_exceeded` và không được gọi lại. Windows mất 2,04 giây mới báo cổng đã đóng, còn bước kết nối chỉ chờ 2,0 giây. Bất biến: *bước mở kết nối TCP không xong trong hạn riêng của nó nghĩa là không có brain, và yêu cầu chưa được gửi.* Nay trả `daemon_unavailable`. Chỗ đã soát: hết hạn riêng của người gọi vẫn là `deadline_exceeded`; bắt tay TLS và đọc danh tính quá hạn vẫn là `deadline_exceeded`, vì lúc đó có chương trình đang nghe. Mọi client (MCP, hook, lệnh của chủ, doctor) dùng chung đường này.
- **Giới hạn để lại:** brain do Codex mở sẽ tắt khi Codex thoát (2/2 lần). Codex đặt tiến trình con vào một nhóm bị tắt cùng nó và cấm rời nhóm. Lách bằng WMI hay tác vụ Windows thì thêm một cơ chế, và giống cách phần mềm độc hại làm nên dễ bị chương trình diệt virus chặn. Brain mở sẵn bằng `brain start` hoặc Claude Code không bị. Lần gọi sau của bất kỳ công cụ nào mở lại brain.

## Codex review lần 1 (bốn điểm, đều nhận)

`brain autostart / lens 5: round 1`, `lens 6: round 1`, `lens 4: round 1` (area total: 1)

1. **[P1] Lần mở đang dở vượt qua lệnh dừng.** Bất biến: *lệnh dừng đã báo xong thì không tiến trình nào mở kho, kể cả tiến trình đã được khởi động từ trước.* Sửa: brain đọc `stopped` khi đã giữ khóa ghi (`admit_unless_held`). `brain stop` ghi `stopped` trước rồi mới nhìn khóa, nên hoặc nó thấy brain và đóng, hoặc brain thấy `stopped` và thoát. Không thêm trạng thái hay khóa mới. Đã soát: công cụ mở, lời gọi lại, `brain start`, `brain serve` gõ tay đều đi qua `admit_unless_held`. `migrate` và `restore --offline` không đi qua vì đó là việc làm trong lúc đóng. Còn lại: khi chủ chưa từng được hỏi hoặc đã tắt tự chạy thì không ghi `stopped`, nên `brain start` và `brain stop` gõ cùng lúc ở hai cửa sổ vẫn có thể kết thúc với brain mở.
2. **[P1] Profile nằm cạnh cấu hình của brain khác.** Bất biến: *một lệnh chỉ đọc, ghi và đóng đúng một brain.* Sửa: `config_beside` so mã kho và địa chỉ của hai file trước mọi việc. Đã soát: tự mở, `start`, `stop`, xem và đặt `autostart`. `init --connect` dùng thẳng thư mục trong `init.json`, không qua profile.
3. **[P2] `autostart on` xóa `stopped`.** Bất biến: *chỉ `brain start` kết thúc một lần dừng.* Sửa ở `autostart on|off`. Đã soát: `init --connect --autostart` đã đúng khi câu trả lời không đổi; khi đổi thì nay cũng giữ `stopped`. File hỏng thì `autostart on|off` ghi lại được.
4. **[P2] Chờ quá hạn.** Bất biến: *mỗi lượt hỏi nằm trong hạn chung của lần chờ.* Sửa: truyền hạn chung vào `read_status` và yêu cầu dừng, giới hạn cả thời gian nghỉ. Đã soát: cả hai vòng chờ (`wait_until_answering`, `stop_brain`).

Bảng lens của phần sửa: 1 holds (không có bước ghi mới); 2 holds (`brain start` sau khôi phục mở lại như thường); 3 not applicable (không đổi định dạng file); 4, 5, 6 fixed here; 7 holds (file `autostart.json` hỏng thì brain không mở, chọn lại `on` hoặc `off` là xong); 8 not applicable (không gửi gì mới); 9 holds (không thêm gì về hệ điều hành); 10 holds (test chạy `serve` thật khi đang giữ đóng); 11 fixed here (runbook).

## Codex review lần 2 (bốn điểm, đều nhận)

`brain autostart / lens 4 và 5: round 2 (area total: 2)`

Cả ba điểm đầu có chung một gốc: lựa chọn tự chạy và lệnh dừng nằm chung một file, nên phải đọc rồi ghi lại cả hai. Thay vì vá từng chỗ hay thêm khóa giữa các tiến trình, tách lệnh dừng ra file `brain.stopped` mà sự tồn tại là toàn bộ nội dung. Số trạng thái không tăng: trường `stopped` cũ bị bỏ, nên đây vẫn là mốc duy nhất của khu vực này, không phải mốc thứ hai.

1. **[P1] Tắt tự chạy thì lệnh dừng không được ghi; 2. [P1] hai lệnh cùng lúc ghi đè nhau.** Bất biến: *một lần dừng có hiệu lực tới `brain start`, không phụ thuộc bất kỳ lựa chọn hay lệnh nào khác.* Nay tạo và xóa file là hai việc đơn, không có bước đọc, sửa, ghi. Đã soát: `start`, `stop`, `autostart on|off`, `init --connect --autostart`, tự mở.
3. **[P2] Lần mở bị từ chối vẫn sửa kho.** Bất biến: *bị từ chối thì kho không đổi một byte.* Sửa: kiểm ngay khi có khóa, trước lần ghi đầu (`admit_existing_pair(under_lock=…)`). Test so mọi file trong kho trước và sau.
4. **[P2] Lời nhắc sai nguyên nhân.** Bất biến: *lời nhắc chỉ nói nguyên nhân đã kiểm.* Sửa: chỉ in khi `brain.stopped` có thật.

Bảng lens của phần sửa: 1 holds (mỗi lệnh một thao tác trên một file); 2 holds (hai file nằm ngoài kho); 3 holds (`autostart.json` chưa từng được phát hành với trường `stopped`); 4, 5 fixed here; 6 holds (không đổi); 7 holds; 8 not applicable (không gửi gì); 9 holds (không thêm gì về hệ điều hành); 10 holds (test chạy `serve` thật); 11 fixed here (ghi chú này, runbook). Phần thiết kế ở lần 1 nói về `stopped` trong `autostart.json` được thay bằng phần này.

## Codex review lần 3 (một điểm, nhận)

`brain autostart / lens 7: round 3 (area total: 3)`

**[P2] Không xem được `brain.stopped` thì bị hiểu là không có.** Bất biến: *chỉ "không có file" mới là không bị giữ; không xem được là bị giữ.* `os.path.lexists` trả lời không cho cả hai trường hợp. Sửa: một hàm `_present` chỉ nhận `FileNotFoundError` là không có, lỗi khác thành `io_error`. Đã soát: `is_held` (tự mở, `serve`, `autostart`), `read_autostart` (trước đây lỗi đọc thành "chưa ai được hỏi": vẫn không mở, nhưng `init --connect` sẽ hỏi lại). `start` bỏ giữ bằng `unlink`, chỉ bỏ qua khi file không có. Dòng nhắc ở `serve` nay lấy từ chính lỗi, không đọc file lần hai.

Bảng lens của phần sửa: 7 fixed here; 4 holds (mọi chỗ dùng một hàm); 10 holds (test chèn lỗi vào lần xem, cho tự mở và `serve`); 1, 2, 3, 5, 6, 8, 9, 11 not applicable (không đổi file, thứ tự ghi, quyền hay lời gọi ra ngoài).

## Codex review lần 4, cả nhánh so với `main` (bốn điểm, đều nhận)

`brain autostart / lens 5, 6, 7 và 4: round 4 (area total: 4)`. Điểm mới trong khu vực này ở lần sau là mốc dừng: trình chủ dự án, không vá nữa. Lần này không thêm file, cờ hay trạng thái nào.

1. **[P1] Tắt tự chạy trong lúc đang dò brain thì brain vẫn mở.** Bất biến: *sự đồng ý được đọc ngay trước khi mở, không phải trước một việc mất vài giây.* Sửa: đọc lại sau khi dò. Đã soát: lúc chờ mở đã đọc lại mỗi vòng; lệnh dừng được kiểm thêm lần nữa khi brain giữ khóa. Lệnh `off` gõ sau khi tiến trình đã được tạo thì brain đó vẫn mở, như runbook ghi: brain đang chạy thì vẫn chạy.
2. **[P2] Profile của công cụ ghi được trạng thái dừng.** Bất biến: *lệnh của chủ bị từ chối thì không đổi gì.* Sửa: `config_beside(owners=True)` từ chối profile có gắn repo, trước lần ghi đầu. Đã soát: `start`, `stop`, xem và đặt `autostart`. Tự mở vẫn nhận profile của công cụ.
3. **[P2] Tạo tiến trình thất bại thì không nghỉ.** Bất biến: *mọi lần mở không thành đều nghỉ 60 giây.* Sửa: đặt hạn nghỉ trước khi mở, bỏ khi brain trả lời.
4. **[P2] Câu trả lời rõ ràng vướng file cũ bị hỏng.** Bất biến: *ghi một câu trả lời mới không cần đọc câu cũ.* Sửa: có `--autostart` thì ghi thẳng. Không có thì file hỏng được coi như chưa ai được hỏi: hỏi lại, không có ai ở cửa sổ lệnh thì là không. Đã soát: `brain autostart on|off` đã đúng.

Bảng lens của phần sửa: 4, 5, 6, 7 fixed here; 1 holds (từ chối xảy ra trước lần ghi đầu); 2, 3, 8 not applicable (không đổi file, định dạng hay lời gọi ra ngoài); 9 holds (hạn nghỉ gồm cả lỗi của hệ điều hành); 10 holds (test cho từng bất biến, có cặp thuận và nghịch); 11 fixed here.

## Codex review lần 5 và thiết kế lại

`brain autostart: round 5 (area total: 5)`: **mốc dừng**. Năm điểm, đều tái hiện được trên kho tạm. Chủ dự án được hỏi ngày 2027-01-02 và chọn "Làm lại đơn giản hơn". Các lần trên là lịch sử; phần Thiết kế ở đầu đã được viết lại theo bản mới.

**Nguyên nhân chung:** dấu dừng thuộc về một thư mục cấu hình, còn thứ cần giữ đóng là kho; và `brain stop` là một yêu cầu cần quyền, nhưng lại ghi file trước khi biết có quyền hay không. Hai việc đó cần thêm các phép kiểm, và mỗi lần review lại tìm ra một phép kiểm còn thiếu.

**Đã bỏ:** đường `/v2/operator/daemon/stop` và phần xử lý của nó ở ba tầng; việc gửi yêu cầu dừng và đoán xem brain đã nhận chưa; việc kiểm profile của chủ trong ba lệnh. Không thêm file hay cờ nào: `brain.stopped` chuyển chỗ.

| Điểm | Kết quả trong bản mới |
|---|---|
| [P1] Bản chép của `daemon.json` mở được kho đang giữ đóng | Hết: dấu dừng đi theo kho. Test dừng bằng bản chép và mở bằng cả hai cấu hình |
| [P2] Profile không đúng quyền vẫn đổi được trạng thái | Hết: không còn profile. Ai ghi được thư mục kho thì vốn đã tắt và xóa được kho |
| [P2] Chờ khóa không nằm trong hạn 15 giây | Hạn được tính trước khi chờ khóa và dùng chung |
| [P2] Test đồng ý dùng profile không tồn tại nên luôn đạt | Một bảng test trên một brain đã nối thật, trong đó có dòng đồng ý hợp lệ phải mở |
| [P3] Phiên bản `1.0` được nhận | Chỉ nhận số nguyên |

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: mỗi lệnh một thao tác trên một file. `stop` chết sau khi tạo file thì brain vẫn tự đóng |
| 2. Khôi phục | holds: `restore` và `migrate` chỉ thay thư mục `store` và `policy`; dấu dừng nằm ngoài nên còn nguyên |
| 3. Bản cũ | holds: bản cài cũ không đọc dấu này, runbook ghi cách dừng nó. `autostart.json` chưa từng được phát hành |
| 4. Mọi đường | holds: mọi lần phục vụ đi qua `admit_unless_held`. Việc lúc đóng (`migrate`, `restore`, `init --connect`) không bị chặn |
| 5. Đồng thời, tắt máy | holds: brain hoặc thấy dấu lúc vừa có khóa, hoặc đã có khóa và thấy dấu trong 0,25 giây sau khi mở xong. Đóng đi cùng đường với Ctrl+C |
| 6. Quyền | holds: không có yêu cầu nào để cấp quyền; xem dòng hai ở bảng trên |
| 7. Không rõ thì từ chối | holds: không xem được dấu thì không mở. Brain **đang mở** mà không xem được thì không tự tắt và xem lại sau; `stop` khi đó báo quá hạn |
| 8. Dữ liệu rời máy | holds: `start` chỉ kiểm danh tính, không gửi khóa |
| 9. Thế giới bên ngoài | holds: chép cả thư mục kho lúc đang dừng thì bản chép cũng đang dừng; `brain start` bỏ dấu |
| 10. Bằng chứng | fixed here: điểm P2 thứ ba |
| 11. Tài liệu | fixed here: runbook, `--help`, ghi chú này |

## Codex review lần 6 và lần sửa cuối

`brain autostart: round 6 (area total: 6)`. Bốn điểm, đều tái hiện được trên kho tạm và đều hiếm gặp. Vì đã qua mốc dừng, chủ dự án được hỏi ngày 2027-01-02 và chọn "Sửa một lần cuối rồi xin gộp": lỗi nhỏ tìm thấy sau lần này thì ghi lại, không sửa tiếp; lỗi nặng thì hỏi lại. Lần sửa không thêm file, cờ hay trạng thái nào.

**[P1] Kiểm mã kho trước khi đụng dấu dừng** (lens 4) và **[P1] Từ chối thư mục kho là đường nối** (lens 6)

- Bất biến: *một lệnh chỉ được đổi kho sau khi biết chắc đó là kho mà cấu hình nói tới.*
- Sửa: `require_store_id` từ chối đường nối và đọc mã kho (chỉ đọc), chạy trước khi `start` xóa dấu và trước khi `stop` tạo dấu. Kho hỏng đến mức không đọc được mã: `stop` vẫn giữ đóng, vì muốn khôi phục kho thì phải đóng được nó; `start` báo lỗi và để nguyên dấu.
- Đã soát: `autostart` chỉ ghi cạnh file cấu hình, với kho thì chỉ đọc; `BrainKeeper` chỉ đọc dấu, rồi `serve` tự kiểm kho; `serve`, `migrate`, `restore` đã kiểm mã và đường nối khi nhận kho; vòng chờ của brain đang mở chạy sau bước kiểm đó.

**[P2] `brain start` chờ hết 60 giây khi lệnh khác giữ kho trong chốc lát** (lens 5)

- Bất biến: *kho đang bị giữ không có nghĩa là có brain đang mở; điều đó phải được xem lại trong lúc chờ.*
- Sửa: mỗi lượt chờ xem lại khóa, mở brain khi khóa được nhả. Brain vừa mở mà thua lệnh kia thì được mở lại khi khóa được nhả.
- Đã soát: `stop` chờ khóa được nhả, ai giữ cũng đúng; `BrainKeeper` không dựa vào khóa, hỏng thì nghỉ 60 giây rồi thử lại ở lần gọi sau.

**[P2] Chứng chỉ hỏng làm `brain start` in traceback** (lens 7)

- Bất biến: *file hỏng của chủ luôn cho ra một mã lỗi.*
- Sửa: cả chứng chỉ của brain và `ca.pem` được giải mã trong cùng một chỗ, hỏng thì `invalid_input`.
- Đã soát: `serve` đã báo `invalid_input`; `BrainKeeper.ensure` bắt mọi lỗi; `daemon.json` và `endpoint.json` hỏng đã có mã lỗi.

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: phần kiểm không ghi gì; sau nó vẫn là một thao tác trên một file |
| 2. Khôi phục | fixed here: `stop` chạy được với kho hỏng, để khôi phục được |
| 3. Bản cũ | holds: mã kho nằm ở bảng `meta` của mọi phiên bản kho |
| 4. Mọi đường | fixed here |
| 5. Đồng thời, tắt máy | fixed here. Đọc mã khi brain đang mở dùng chế độ chỉ đọc, như `doctor` |
| 6. Quyền | fixed here |
| 7. Không rõ thì từ chối | fixed here; ngoại lệ có chủ ý là `stop` với kho hỏng |
| 8. Dữ liệu rời máy | not applicable: không có gì được gửi |
| 9. Thế giới bên ngoài | holds: có test đường nối (junction trên Windows) |
| 10. Bằng chứng | holds: mỗi điểm có test đỏ trước khi sửa; test so từng byte của kho trước và sau khi bị từ chối |
| 11. Tài liệu | holds: lệnh và cách dùng không đổi |

Giới hạn còn lại: gõ `brain start` ngay khi `brain stop` đang chờ thì lệnh `start` thắng, `stop` báo `deadline_exceeded` và brain vẫn mở.

## Codex review lần 7, riêng lần sửa cuối

`brain autostart: round 7 (area total: 7)`. Bốn điểm mức P2, đều tái hiện được, không điểm nào làm mất dữ liệu hay làm brain không dùng được. Theo lựa chọn của chủ dự án ở lần 6, chúng được ghi vào F219 (6) đến (9) và không sửa:

| Điểm | Mức độ đo được |
|---|---|
| Lệnh khác nhả khóa ngay trước lượt xem kế tiếp | Ép đúng thứ tự thì 4/4 lần báo lỗi, gõ lại thì mở. Chạy chồng với lệnh nối công cụ thật: 8/8 lần thành công |
| Kiểm mã kho có thể đổi `-shm` | Chỉ khi lần ghi cuối bị ngắt và chưa ai đọc lại. SQLite dựng lại được file này |
| Chứng chỉ đúng Base64, sai nội dung | Chỉ là lời báo kém rõ |
| Test mới có thể treo | Chỉ khi phần mở brain bị hỏng về sau |

Trên Windows thật, cả bốn điểm của lần 6 đã hết: 49 test đạt, `start` mở sau khi lệnh khác nhả khóa (4,34 giây thay vì 60).

## Việc kèm theo

- **C6:** brain tự bắt tay TLS một lần trong bộ nhớ trước khi công bố địa chỉ. Đây là cách sửa cho nguyên nhân nghi ngờ, chưa chứng minh trên CI.
- **C5:** test macOS đỏ hai lượt liền trên `main`. Phần việc của `get_health` sâu đo được khoảng 5 ms trên Linux, không phải chậm do mã. Test nay hỏi lại cùng khóa khi gặp `deadline_exceeded`. Hạn 1,5 giây của sản phẩm giữ nguyên.
