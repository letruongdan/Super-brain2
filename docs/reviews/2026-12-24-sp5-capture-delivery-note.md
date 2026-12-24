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
| 5. Tranh chấp | holds: hai cửa sổ cùng chuyển một hàng đợi thì mỗi sự kiện vào kho một lần (có test); mỗi lô giữ khóa hàng đợi trong lúc quét cả hàng đợi, giữa hai lô có 50 ms cho hook (xem giới hạn về hàng đợi rất dài) |
| 6. Quyền, danh tính | fixed here: bất biến 2 |
| 7. Không rõ | holds: không nhận được ACK thì không xóa |
| 8. Dữ liệu gửi đi | holds: chỉ qua loopback đã ghim chứng chỉ; daemon lọc riêng tư lần nữa trước khi lưu |
| 9. Bên ngoài daemon | holds: đã thử trên Windows với Claude Code 2.1.353 và Codex 0.180.0 thật, kho tạm. Claude Code đóng stdin rồi chờ, lần chuyển cuối chạy xong. Codex tắt server gần như ngay, xem giới hạn. Tắt đột ngột ở 6 thời điểm rồi mở hai server trong khi hook đang ghi: 26 sự kiện xếp hàng, 26 vào kho, không trùng. Với Codex, lệnh hook đã cài được gọi bằng tay vì repo tạm chưa được tin |
| 10. Bằng chứng | fixed here: test đầu cuối đỏ trước khi sửa, và chính nó bắt được chỗ `brain serve` quên truyền đường dẫn |
| 11. Tài liệu | fixed here: spec 7.1, kế hoạch SP2, hai runbook |

Tự rà lại sau lần thử trên Windows: một hàng đợi đọc lỗi chặn mọi hàng đợi xếp sau nó, và lượt sau vướng lại đúng chỗ đó. Nay mỗi hàng đợi được chuyển riêng, có test đỏ trước khi sửa. Đã rà cùng loại: doctor vốn đọc từng hàng đợi riêng, một sự kiện bị từ chối trong cùng dòng (vòng 1 bên dưới).

## Vòng review 1 (Claude độc lập, ở `f87e6f53`): REJECT

Codex không dùng được lúc đó, nên theo lựa chọn sẵn có của chủ dự án, một Claude mới duyệt thay.

| Phát hiện | Bất biến | Xử lý |
|---|---|---|
| 1. Medium: hook nhận sự kiện mà đường gửi từ chối (che mật khẩu làm chuỗi dài hơn 64 KiB; lồng sâu 29 tầng), và một sự kiện như vậy chặn cả dòng mãi mãi | Mọi sự kiện hook nhận phải gửi được hoặc thành khoảng trống, và một sự kiện không quyết định số phận của sự kiện khác | Hook và daemon kiểm sự kiện đã lọc theo đúng luật của đường gửi. Lô bị từ chối được gửi lại từng sự kiện |
| 2. Low: doctor báo ổn khi không đọc được hàng đợi; lời khuyên không hợp với sự kiện bị từ chối | "Không nhìn được" không được báo là "không có gì chờ" | WARN `capture_queue_unreadable`; lời khuyên chỉ tới dòng `capture_drain` |
| 3. Low: ghi chú nói sai về thời gian giữ khóa | Việc chạy nền không được làm hook lỡ hạn | Sửa ghi chú, nghỉ 50 ms giữa hai lô |
| 4. Low: không tạo được luồng thì MCP server không chạy | Việc phụ không được làm hỏng việc chính | Ghi log rồi chạy tiếp, không có luồng |
| 5. Low: ba phép chặn không có test đỏ khi bỏ đi | Mỗi phép chặn cần một test đỏ khi thiếu nó | Thêm test đếm số lần gửi khi capture tắt, một lượt lấy hết hàng đợi, credential thiếu quyền |

Rà cùng loại cho phát hiện 1: khóa JSON dài, mảng quá 1024 phần tử (cùng phép kiểm, nay chạy ở hook); kích thước cả sự kiện (`MAX_CAPTURE_ENTRY_BYTES` đã trừ phần bao của lô); phiên đã gắn với checkout khác (`identity_mismatch` theo từng sự kiện, nay chỉ chặn chính nó); lỗi nhất thời như daemon đóng, quá hạn, sai token (không gửi lại từng sự kiện, có test); file khung hỏng trên đĩa (giới hạn bên dưới).

## Vòng review 2 (Claude độc lập, ở `8fc373f4`): ACCEPT, ba phát hiện Low

| Phát hiện | Bất biến | Xử lý |
|---|---|---|
| 1. Giới hạn về xóa thư mục hàng đợi nói nhẹ hơn thực tế | Giới hạn phải mô tả kết quả ở kích thước thật | Sửa câu chữ ở đây và ở runbook |
| 2. Doctor có thể báo nhầm "không đọc được" khi một sự kiện vừa được chuyển đi trong lúc quét (thấy trên Linux) | Thứ biến mất bình thường không được báo là không đọc được | Bỏ qua file vừa biến mất |
| 3. Mã từ chối `identity_mismatch` không có test đỏ khi bỏ đi | Mỗi phép chặn cần một test đỏ khi thiếu nó | Thêm test với phiên đã gắn cho nơi khác |

Rà cùng loại cho phát hiện 2: file `.part` và file rào phiên bản được đổi tên trong lúc quét, ở cả ba tầng thư mục (test chạy khi máy bận đã bắt được tầng giữa, nay cả ba dùng chung một phép đọc). Thư mục dòng bị xóa giữa chừng: không ai xóa thư mục dòng khi chuyển.

Khu vực và số lượt: `capture delivery / lens 7`: round 2 (area total: 2). Lỗi thật tiếp theo ở khu vực này thì dừng và hỏi chủ dự án.

## Lần chạy trên Windows ở `6fb52f4b`: chạm mốc dừng, chủ dự án đã chọn

| Phát hiện | Xử lý |
|---|---|
| Khi máy bận, một lô 64 sự kiện đôi khi không xong trong 2 giây của client. Không mất gì, thử lại sau 5 giây, nhưng máy chậm kéo dài có thể hết giờ mãi | Chủ dự án chọn giảm lô xuống 16 (2026-12-24), không thêm cơ chế. Mỗi lần nhìn hàng đợi vẫn đọc 64 |
| Test đầu cuối một lần không thấy sự kiện đã rời hàng đợi | Test chép kho lúc daemon đang ghi. Dựng lại được: daemon gộp WAL giữa hai lần chép thì bản chép thiếu dòng đã commit, còn đọc `mode=ro` thì thấy. Test nay đọc `mode=ro`. Lần hỏng gốc không còn dữ liệu nên đây là nguyên nhân khả dĩ nhất, chưa chứng minh cho chính lần đó |

Khu vực và số lượt: `capture delivery / lens 5`: round 1 (area total: 3).

Giới hạn:

- Codex không chờ lần chuyển cuối. Sự kiện phát sinh trong khoảng 5 giây trước khi đóng có thể nằm trong hàng đợi tới phiên sau; không mất.
- Sự kiện bị kho từ chối nằm lại một mình trong hàng đợi, doctor vẫn cảnh báo, và chưa có lệnh bỏ nó. Nếu quyền của cả công cụ bị thu hồi khi nó đang mở, mỗi lượt gửi lại từng sự kiện, tối đa 64 yêu cầu trên máy.
- Từ 64 sự kiện bị từ chối trở lên nằm liền ở đầu hàng đợi thì dòng đó vẫn bị chặn.
- Xóa thư mục hàng đợi, hoặc khôi phục bản cũ của nó, làm số thứ tự đếm lại. Sự kiện mới trùng số với sự kiện khác đã có trong kho bị từ chối, và được dọn khỏi hàng đợi khi kho xác nhận các số sau đó: có dòng log, không vào kho. Nếu kho đã có từ 64 sự kiện của dòng đó trở lên thì 64 sự kiện đầu đều trùng, và công cụ đó ngừng chuyển hẳn cho checkout này; doctor vẫn cảnh báo.
- File khung bị hỏng trên đĩa vẫn chặn dòng của nó. Doctor vẫn cảnh báo.
- Hàng đợi rất dài: đo trên Linux, từ khoảng 60.000 sự kiện thì một số hook lỡ hạn trong lúc chuyển và ghi khoảng trống; 20.000 thì không. Trên Windows, với 5.000 sự kiện chờ, hook ghi mất khoảng 1 giây trong lúc chuyển (trần là 2 giây); với 60 sự kiện, khoảng 0,2 giây.
- Một lô 16 vẫn có thể hết giờ nếu ổ đĩa đứng hơn 2 giây. Sự kiện nằm lại và được thử lại; doctor cảnh báo sau 10 phút.
- Tên dòng do host tự đặt (F38) không được chuyển. Claude Code và Codex không gửi trường này.
- `capture.probe` của doctor vẫn là `sp2_not_wired`; số liệu thật nằm ở `sp2`.
