# SP5 bước 5: sự kiện hook vào được kho

Trên máy của chủ, hook chạy đúng nhưng kho không có sự kiện nào. Ba chỗ đứt, đều chưa từng được nối ngoài test:

| Chỗ đứt | Nguyên nhân đã xác minh | Cách sửa |
|---|---|---|
| 1. Không ai chuyển hàng đợi | `drain_outbox` chỉ được test gọi | MCP server của công cụ chuyển: lúc mở, mỗi 5 giây, và lúc đóng (`composition/_capture_drainer.py`) |
| 2. Không credential nào được phép chuyển | Quyền `capture_producer` chỉ có trong test: không lệnh nào cấp, policy store không có chỗ lưu | Credential MCP được chuyển dòng hook của chính công cụ đó, cho các repo mà công cụ đó được cấp trên máy này |
| 3. Doctor báo ổn | Doctor không biết thư mục hàng đợi; `brain serve` không truyền đường dẫn cấu hình cho doctor | Doctor đọc mọi hàng đợi cạnh cấu hình và WARN khi có sự kiện chờ quá 10 phút |

Chủ dự án chọn: "Có, làm ngay sau PR 27" (cách chuyển) và "Dùng khóa sẵn có" (quyền chuyển), sau khi được cho biết việc này bỏ một quy tắc của SP2.

**Đối thủ:** không có đối thủ mới. Tiến trình chạy bằng tài khoản của chủ vốn ghi được vào hàng đợi, nên credential riêng không chặn được nó. Quyền mới vẫn chặn việc gán sự kiện của công cụ này cho công cụ kia; nó không tách các checkout của cùng một công cụ (xem giới hạn). Không thêm marker, khóa, trạng thái hay file nào: ACK và chống trùng có sẵn của SP2 lo mọi lần gửi lại.

- **Bất biến 1:** sự kiện đã xếp hàng phải tới kho hoặc được báo là chưa tới. Đã rà: khoảng trống do hook ghi (đi cùng hàng đợi, cùng ACK); capture bị tắt cho repo (giữ nguyên, không gửi); hàng đợi của công cụ khác, checkout khác (không mở, không khóa, có test); profile đặt tên tay (không được chuyển, kể cả khi `brain bootstrap` đã cài hook cho nó; doctor vẫn đếm và cảnh báo); báo cáo doctor đã lưu trong 15 phút gần nhất (chạy lại khi tình trạng hàng đợi đã đổi).
- **Bất biến 2:** mỗi credential chỉ nói thay cho công cụ của nó, trên máy và các repo nó được cấp. Đã rà: công cụ khác, dòng tùy ý, repo không được cấp, checkout của repo khác, chủ khác, máy khác, `user:cli`, credential đã thu hồi (tất cả bị từ chối, có test).

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: gửi, commit, rồi mới xóa khỏi hàng đợi; chết giữa chừng thì gửi lại và được bỏ trùng |
| 2. Restore | holds: kho cũ hơn nhận lại phần còn trong hàng đợi; phần đã ACK trước đó hiện thành khoảng trống như thiết kế SP2 |
| 3. Bản cũ, dữ liệu cũ | holds: không đổi schema; tên dòng giữ nguyên nên hàng đợi có sẵn trên máy được chuyển. MCP server mới gặp daemon cũ thì bị từ chối, sự kiện nằm lại |
| 4. Mọi đường | fixed here: test đi từ lệnh hook đã cài, qua MCP server đã cài, tới kho, cho cả hai công cụ |
| 5. Tranh chấp | holds: hai cửa sổ cùng chuyển một hàng đợi thì mỗi sự kiện vào kho một lần (có test); mỗi lần đọc và mỗi lần dọn một lô đều giữ khóa trong lúc quét cả hàng đợi (5 lần quét cho 64 sự kiện), sau mỗi 64 sự kiện có 50 ms cho hook (xem giới hạn về hàng đợi rất dài) |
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

## Vòng review 3 (agy, `gemini-4-neon-xhigh`, ở `50f9dd1a`): REJECT, 5 Medium và 5 Low

Đã chạm mốc dừng, nên chủ dự án chọn "Sửa gọn một lượt cuối" (2026-12-24): không thêm marker, khóa, trạng thái hay cơ chế thử lại nào. Mức độ ghi dưới đây là của reviewer.

| Phát hiện | Bất biến | Xử lý |
|---|---|---|
| 1. Medium: credential gửi được cho checkout khác của cùng công cụ, trái với spec | Tài liệu về quyền phải nói đúng phạm vi mà mã cho phép | Sửa spec và ghi chú; giữ nguyên quyền theo lựa chọn của chủ dự án |
| 2. Medium: doctor bỏ qua hàng đợi là file hoặc liên kết, và báo nhầm khi thư mục tạm được đổi tên | Không nhìn được thì phải nói; biến mất bình thường thì không báo | Mọi mục mang tên hàng đợi đều được kiểm; thư mục vừa đổi tên coi như trống |
| 3. Medium: doctor lúc online chép kho đang ghi | Đọc kho đang ghi phải qua `mode=ro` | Có từ trước PR này, ghi vào giới hạn. Phép đọc của test giữ nguyên: daemon đang chạy có đủ `-wal` và `-shm` |
| 4. Medium: hạn thật là 1,5 giây, một lô có thể hết giờ mãi | Giới hạn ghi ra phải khớp hạn thật | Sửa câu chữ, ghi rõ trường hợp xấu nhất |
| 5. Medium: MCP server khóa và quét hàng đợi của checkout khác mỗi 5 giây | Việc của một checkout không đụng hàng đợi của checkout khác | Chỉ mở hàng đợi có dòng của chính mình |
| 6. Low: `get_health(deep=true)` giữ cảnh báo cũ tới 24 giờ | Tình trạng thay đổi liên tục phải được đọc lại, không lấy từ báo cáo cũ | Đọc lại hàng đợi ở mỗi lần gọi; 20.000 file mất khoảng 54 ms trên Linux |
| 7. Low: số lần quét tăng khi lô nhỏ đi | Số đo ghi ra phải khớp vòng lặp thật | Sửa câu chữ, đã đo lại trên Windows (xem giới hạn) |
| 8. Low: spec và ghi chú lệch với mã | Mọi tài liệu phải khớp nhau và khớp mã | Sửa: lô bị từ chối, 68 yêu cầu, profile đặt tên tay |
| 9. Low: doctor thoát sớm thì thiếu thời điểm quan sát | Thoát sớm không được làm mất kết quả đã có | Giữ thời điểm. Đường dẫn trong lỗi chỉ hiện cho chủ trên máy này, giữ nguyên |
| 10. Low: test dựa vào 2 giây chờ lúc đóng | Test chờ việc nền bằng điều kiện, không bằng thời gian | Hai test gọi thẳng một lượt chuyển; test đầu cuối cho phiên sau chuyển tiếp phần phiên trước để lại |

Rà cùng loại: mọi mã mà `get_health(deep=true)` đọc lại (khoảng trống, Layer 2, nay thêm hàng đợi); mọi tầng thư mục của doctor (thư mục gốc là liên kết, hàng đợi, thư mục dòng, file khung); đường chuyển gặp hàng đợi của chính mình không đọc được thì ghi log (trừ trường hợp hỏng trên Windows ở phần giới hạn).

| Lens (phần vừa thêm) | Kết quả |
|---|---|
| 1. Crash, 2. Restore | not applicable: chỉ thêm phép đọc, không thêm bước ghi |
| 3. Bản cũ | holds: tên thư mục và tên dòng không đổi |
| 4. Mọi đường | fixed here: phát hiện 6 |
| 5. Tranh chấp | fixed here: phát hiện 5 và phần đổi tên của phát hiện 2 |
| 6. Quyền | fixed here: tài liệu đúng phạm vi thật |
| 7. Không rõ | một phần: phát hiện 2 đã sửa ở tầng hàng đợi; hỏng ở các tầng bên trong là giới hạn được ghi bên dưới |
| 8. Dữ liệu gửi đi | holds: mã mới trong `get_health` chỉ là tên check |
| 9. Bên ngoài | not applicable: không đổi giao thức với công cụ |
| 10. Bằng chứng | fixed here: năm test đỏ trước khi sửa |
| 11. Tài liệu | fixed here: phát hiện 1, 4, 7, 8 |

Khu vực và số lượt: `capture delivery / lens 5, 7, 11`: round 2 (area total: 4), lượt này do chủ dự án cho phép.

## agy xem lại phần sửa (ở `1c08ddd4`): REJECT, 3 Medium và 1 Low

Bảy trong mười phát hiện cũ đã xử lý xong, ba phát hiện (2, 5, 7) xử lý một phần. Khu vực đã quá mốc dừng nên không sửa mã nữa; ba phát hiện Medium được ghi thành giới hạn để chủ dự án quyết định, phát hiện Low là các câu tài liệu và đã sửa. Mức reviewer xếp là Medium; kiểm lại trên Windows thì cả ba chỉ xảy ra khi thư mục hàng đợi bị hỏng, hoặc khi hàng đợi dài tới hàng chục nghìn sự kiện.

Giới hạn:

- Thư mục hàng đợi bị hỏng ở tầng bên trong: nếu `streams`, thư mục dòng hoặc file khung bị thay bằng thứ khác loại, doctor vẫn báo PASS. Trên Windows, bộ chuyển cũng không ghi log khi thư mục hàng đợi hoặc `streams` là file. Nếu `streams` là file thì hook không ghi được sự kiện mới, và chỉ log của hook cho biết. Không xảy ra khi dùng bình thường.
- `get_health(deep=true)` quét mọi hàng đợi trên luồng chính của daemon, không có hạn riêng. Đo trên Windows: 5.000 file khoảng 22 ms, 20.000 file khoảng 70 ms, 50.000 file khoảng 170 ms. Chưa đo khi ổ đĩa chậm.
- Codex không chờ lần chuyển cuối. Sự kiện phát sinh trong khoảng 5 giây trước khi đóng có thể nằm trong hàng đợi tới phiên sau; không mất.
- Sự kiện bị kho từ chối nằm lại một mình trong hàng đợi, doctor vẫn cảnh báo, và chưa có lệnh bỏ nó. Nếu quyền của cả công cụ bị thu hồi khi nó đang mở, mỗi lượt gửi lại từng sự kiện, tối đa 68 yêu cầu trên máy (4 lô rồi 64 sự kiện).
- Từ 64 sự kiện bị từ chối trở lên nằm liền ở đầu hàng đợi thì dòng đó vẫn bị chặn.
- Xóa thư mục hàng đợi, hoặc khôi phục bản cũ của nó, làm số thứ tự đếm lại. Sự kiện mới trùng số với sự kiện khác đã có trong kho bị từ chối, và được dọn khỏi hàng đợi khi kho xác nhận các số sau đó: có dòng log, không vào kho. Nếu kho đã có từ 64 sự kiện của dòng đó trở lên thì 64 sự kiện đầu đều trùng, và công cụ đó ngừng chuyển hẳn cho checkout này; doctor vẫn cảnh báo.
- File khung bị hỏng trên đĩa vẫn chặn dòng của nó. Doctor vẫn cảnh báo.
- Hàng đợi rất dài. Trên Windows với lô 16 và 5.000 sự kiện chờ: hook mất 0,46 giây ở mức giữa, cao nhất 1,51 giây trong 49 lần, tính cả khởi động Python (trần 2 giây), không có khoảng trống nào; 640 sự kiện được chuyển trong khoảng 30 giây. Số đo cũ khi lô còn 64: trên Linux, từ khoảng 60.000 sự kiện thì một số hook lỡ hạn trong lúc chuyển và ghi khoảng trống; 20.000 thì không. Trên Windows, với 5.000 sự kiện chờ, hook ghi mất khoảng 1 giây trong lúc chuyển (trần là 2 giây); với 60 sự kiện, khoảng 0,2 giây.
- Daemon cho mỗi yêu cầu 1,5 giây (client chờ 2 giây). Đo trên Windows: lô 16 sự kiện nhỏ mất 0,2 đến 0,46 giây, lô 16 sự kiện 55 KB mất 0,82 giây. Hết giờ trong lúc ghi thì sự kiện thường đã vào kho và lần sau được bỏ trùng. Hết giờ trước khi ghi thì cả lô nằm lại; một máy luôn chậm như vậy sẽ gửi lại đúng lô đó mãi, và dòng ấy đứng cho tới khi máy nhanh trở lại. Không mất sự kiện, doctor cảnh báo sau 10 phút. Chủ dự án chọn không thêm cơ chế cho trường hợp này.
- Credential của một công cụ gửi được sự kiện hook cho mọi checkout của các repo mà công cụ đó được cấp trên máy này, vì các lần nối dùng chung một danh tính. MCP server thật chỉ gửi cho checkout của nó. Tách theo checkout cần đổi cách cấp khóa; chủ dự án chưa chọn.
- `brain doctor` lúc daemon đang chạy vẫn chép kho để đọc số phiên và khoảng trống, nên các số đó có thể thiếu nhất thời. Có từ trước, để việc riêng.
- Tên dòng do host tự đặt (F38) không được chuyển. Claude Code và Codex không gửi trường này.
- `capture.probe` của doctor vẫn là `sp2_not_wired`; số liệu thật nằm ở `sp2`.
