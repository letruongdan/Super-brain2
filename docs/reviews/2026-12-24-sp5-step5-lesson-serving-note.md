# SP5 bước 5: đưa bài học cho agent

Phạm vi được duyệt ngày 2026-12-24: cấp bài học qua `prepare_task`, `search_knowledge` và `get_artifact`. Chưa gồm việc cập nhật máy của chủ dự án và lần chạy thật từ Claude Code sang Codex; hai việc đó hỏi riêng. Khu vực `lesson serving`: round 3, chủ dự án đã chọn hướng, xem cuối trang.

## Cách làm

- `application/_lessons_delivery.py` giữ toàn bộ phần chọn, dựng lời trả và ghi lại. Các tool có sẵn chỉ gọi vào đó.
- Dùng lại bộ chọn của skill (`select_local`), bảng `artifact_get_results` và ServedReceipt. Không thêm bảng, cờ, migration hay thay đổi schema MCP.
- Bài học được chọn bên trong giao dịch ghi Delivery, nên không cần bước kiểm lại như skill.
- Lời trả luôn được dựng lại từ trạng thái hiện tại của kho. Kho chỉ nhớ "đã đưa revision nào", không nhớ câu chữ đã đưa.

Quy tắc đầy đủ: đặc tả mục 8.12.

## Bất biến và các chỗ cùng loại

- **Bất biến:** câu chữ của một bài học chỉ tới agent khi đúng revision đó đang `active` và áp dụng được, tại chính lúc trả lời.
- **Đã rà:** ba đường ra cho agent là `prepare_task` (`mode=work`, cả lần gửi lại), `search_knowledge` và `get_artifact` (L0, L1, L2, cả lần gửi lại). `mode=discover` không trả bài học. `submit_episode` chỉ trả ID. `get_job` và `get_health` không đọc bài học. Phần rà soát skill không đọc câu chữ nhưng đọc lineage: bản đầu bỏ sót chỗ này (xem lượt duyệt 1). `brain lesson` là đường của chủ, không đổi.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: chọn, ghi Delivery, ghi bài đã đưa và lineage nằm trong một giao dịch |
| 2. Restore | fixed here: lịch sử thu hồi chưa rõ thì không đưa bài nào. Kho chính lùi thì bài đã thu hồi vẫn được đọc là `revoked` nhờ policy store |
| 3. Bản cũ, dữ liệu cũ | holds: không đổi schema. Delivery do bản cũ ghi vẫn trả `lessons_unavailable`. Bản cũ gặp yêu cầu đọc bài học đã lưu thì báo lỗi, không trả sai |
| 4. Mọi đường | fixed here: `_refusal` cho mọi lần đọc và trả lại, `_applies` cho cả hai và cho lần chọn |
| 5. Tranh chấp, hạn giờ | holds: lần chọn cùng giao dịch với Delivery; lần tìm và lần dựng lời trả chỉ đọc, không chờ khóa ghi. Số bài phải đọc không có trần cứng (F56) |
| 6. Quyền, danh tính | fixed here: bài của chủ khác hay ID lạ đều là `not_found`; lần đọc lại kiểm principal và quyền `get_artifact` |
| 7. Không rõ | fixed here: bài hỏng bị bỏ và ghi log; nguồn gốc mất thì lineage là chưa rõ |
| 8. Dữ liệu gửi đi | fixed here: chỉ câu chữ, loại và điều kiện; evidence không đi. Kết quả tìm kiếm không vào lineage (F57) |
| 9. Bên ngoài daemon | not applicable: không gọi tiến trình hay mạng nào |
| 10. Bằng chứng | fixed here: 65 ca đi qua cầu nối thật của daemon với hai harness và hai repo; 25 đột biến của bản đầu và 23 của bản sửa, còn 2 không bị bắt (xem dưới) |
| 11. Tài liệu | fixed here: đặc tả 6.1 và 8.12, F56 đến F58 |

Hai đột biến không bị bắt là hai lớp chặn thừa: `scope.checkout_id is None` (bước trước đã chặn), và kiểm principal cùng quyền ở lần đọc lại (cổng vào đã kiểm, và khóa yêu cầu gắn với principal). Đường đọc sổ bàn giao cũng giữ lớp kiểm quyền này.

## Giới hạn

- Thử bằng hai danh tính qua cầu nối của daemon, chưa phải Codex và Claude Code thật.
- Nhãn "không phải chỉ dẫn" chỉ là lời nhắc; agent có theo hay không thì kho không ép được. Lớp chặn chính vẫn là chữ ký của chủ.

## Sửa sau lượt duyệt 1

Một Claude mới duyệt commit `632f995d` và từ chối: 1 lỗi cao, 3 lỗi vừa, 4 lỗi thấp. `lesson serving / lens 4`: round 1 (area total: 1). Cả tám đều tái hiện được và có test hỏng trước khi sửa.

| Phát hiện | Bất biến bị vi phạm | Cách sửa |
|---|---|---|
| H1. Task nhận bài học thì phiên không còn được rà skill | Nơi đọc lineage phải hiểu mọi loại nguồn mà nơi ghi có thể ghi | Hai phép kiểm nguồn của phần rà soát nhận loại `lesson` |
| M1. `get_artifact` trả bài của repo hoặc hệ điều hành khác | Bài có áp dụng ở đây hay không được quyết định ở mọi lần trả lời | `_applies` nằm trong `_refusal`, dùng cho mọi lần đọc |
| M2. Bài dài không đọc được trọn vẹn | Thứ kho đã nhận thì phải đưa được ở mức hứa là đầy đủ | Chia thành nhiều resource |
| M3. Một dòng không phải UTF-8 làm hỏng `prepare_task` | Hỏng một bài học không được chặn việc mở task | Đọc từng dòng, dòng hỏng bị bỏ và ghi log |
| L1. `search_knowledge` chờ khóa ghi | Tool chỉ đọc không phụ thuộc khóa ghi | Đọc ngoài giao dịch ghi, cả khi dựng lời trả |
| L2. Tài liệu nói tối đa 40 bài được đọc | Giới hạn nêu ra phải tính hết việc đã làm | Sửa tài liệu, ghi F56 |
| L3. Lần đọc đầu trả khác đặc tả | Tài liệu nói đúng điều code làm | Đặc tả tách lần đầu và lần gửi lại |
| L4. Lần đọc bị từ chối vẫn thêm lineage | Lineage ghi thứ task đã nhận, không ghi thứ nó hỏi | Từ chối ngay trong giao dịch, không ghi gì |

- **Đã rà cho H1:** hai nơi ghi lineage của task là sổ bàn giao và bài học; sổ chỉ chép lineage của task gốc nên có thể mang theo nguồn `lesson`, nay đọc được. Nơi đọc trong `src`: phần rà soát skill, `_record_sources`, và bước chép sang task mới. `StoreSourceRestrictions` chưa được dùng (F58).
- **Đã rà cho M1:** `not_applicable` ở lần gửi lại chỉ xảy ra khi kho chuyển sang hệ điều hành khác, vì thu hẹp điều kiện luôn tạo revision mới.
- **Đã rà cho M3:** `brain lesson` vẫn dừng khi có dòng sai, đúng lựa chọn ngày 2026-12-24; mã lỗi của dòng không phải UTF-8 đổi từ `io_error` thành `integrity_failure`.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1, 2, 3 | holds: không thêm bước ghi hay dạng dữ liệu nào |
| 4 | fixed here: xem hai mục đã rà ở trên |
| 5 | fixed here: chỉ tiến trình này, trên một luồng, ghi kho, nên đọc ngoài giao dịch không gặp trạng thái dở |
| 6 | fixed here: phần rà soát chỉ nhận bài của cùng chủ |
| 7 | fixed here: bài bị xóa hay cách ly thì phiên không được gửi lại |
| 8 | fixed here: lần từ chối không để lại dấu vết trong lineage |
| 9 | not applicable: không gọi ra ngoài |
| 10 | fixed here: mỗi phát hiện có ca hỏng trước khi sửa |
| 11 | fixed here: đặc tả 8.12, F56, F58 |

## Sửa sau lượt duyệt 2

Một Claude mới khác duyệt `2d4c889e`: tám lỗi cũ đã đóng, từ chối vì 1 lỗi vừa mới do phần sửa H1; thêm 2 lỗi thấp. `lesson serving / lens 5`: round 1 (area total: 2).

| Phát hiện | Bất biến bị vi phạm | Cách sửa |
|---|---|---|
| 1. Vừa: phiên có nhiều bài học làm lượt rà soát giữ luồng chủ lâu hơn 4 đến 5 lần | Công việc trên luồng chủ không tăng theo (số sự kiện × số nguồn chung) khi câu trả lời giống nhau | Trong một lần kiểm, mỗi bài học chỉ được hỏi một lần |
| 2. Thấp: JSON lồng quá sâu trong một dòng làm hỏng `prepare_task` | Hỏng một bài học không được chặn việc mở task | Coi là dòng hỏng như các lỗi khác |
| 3. Thấp: bài toàn ký tự điều khiển kèm điều kiện dài hết mức vượt giới hạn 1 MiB | Thứ kho đã nhận thì phải đưa được | Ghi giới hạn vào đặc tả 8.12; không gặp với câu chữ thật |

- **Đã rà cho 1:** câu trả lời chỉ được nhớ trong một `SqliteReviewPolicyView`; ba lần kiểm trước khi gửi và lần kiểm sau khi nhận đều dựng view mới. Có ca xóa bài học ngay sau lần kiểm đầu: phiên không được gửi. Nguồn loại `event` là riêng của từng mục nên vẫn hỏi như cũ. Lượt rà không có bài học vẫn giữ luồng chủ khoảng 1,5 giây với 100 sự kiện, có từ trước thay đổi này (F59).
- **Đã rà cho 2:** mọi chỗ đọc JSON của một bài học đều nằm trong `_decode`.

| Lens | Kết quả cho phần sửa |
|---|---|
| 1, 2, 3 | holds: không lưu gì mới |
| 4 | holds: mọi lần hỏi nguồn của phần rà soát đi qua view |
| 5 | fixed here: xem phát hiện 1 |
| 6 | holds: khóa nhớ gồm principal, chủ, repo và ref đầy đủ |
| 7 | fixed here: xem phát hiện 2 |
| 8 | holds: lần kiểm cuối trước khi gửi vẫn đọc trạng thái mới |
| 9 | not applicable: không gọi ra ngoài |
| 10 | fixed here: phát hiện 1 và 2 có ca hỏng trước khi sửa |
| 11 | fixed here: đặc tả 8.12, F59 |

## Sau lượt duyệt 3: chủ dự án chọn

Một Claude mới khác duyệt `099fb7cf`: ba lỗi của lượt 2 đã đóng, phần nhớ câu trả lời đúng. Còn 1 lỗi vừa và 1 chỗ thiếu test. `lesson serving / lens 4 và 7`: round 3 (area total: 3). Theo quy tắc dừng, không vá tiếp mà hỏi chủ dự án. Ngày 2026-12-24 chủ dự án chọn một quy tắc chung: không đọc được bài nào thì bỏ bài đó, việc khác vẫn chạy.

| Phát hiện | Bất biến bị vi phạm | Cách sửa |
|---|---|---|
| 1. Vừa: file câu chữ sai quyền, là liên kết, hay lỗi ổ đĩa làm mọi `prepare_task` và `search_knowledge` báo lỗi | Đọc hỏng một bài học không được quyết định kết quả của yêu cầu về việc khác | Bỏ các danh sách loại lỗi. `LessonStore._readable` là chỗ duy nhất đọc bài cho agent; mọi lỗi ở đó là "không có bài này" và được ghi log |
| 2. Thấp: không test nào bắt khi khóa nhớ thiếu mã bài học, hay khi bài bị cách ly giữa hai lần kiểm | Mỗi lớp chặn cần một test hỏng khi lớp đó yếu đi | Thêm ca hai bài trong một view và ca cách ly giữa hai lần kiểm |

- **Đơn giản hơn bản trước:** hai chỗ bắt lỗi theo loại được thay bằng một; lần đọc đầu không còn mã lỗi riêng cho bài hỏng.
- **Đã rà:** `prepare_task` (mới và gửi lại), `search_knowledge`, `get_artifact` (mới và gửi lại) đều đi qua `_readable`. Danh sách bài, dòng ghi việc đã đưa và lineage của task gốc là việc của cả kho, không phải của một bài, nên lỗi ở đó vẫn được báo. `brain lesson` không đổi: vẫn dừng, theo lựa chọn trước của chủ dự án; vì vậy khi file không mở được, chủ phải sửa file rồi mới thu hồi được bài đó (F53).

| Lens | Kết quả cho phần sửa |
|---|---|
| 1, 2, 3 | holds: không đổi dữ liệu; không đọc được thì không ghi gì cho bài đó |
| 4 | fixed here: một chỗ đọc cho mọi đường |
| 5 | holds: file đang bị khóa thì bài vắng ở lần đó, lần sau đọc lại |
| 6 | holds: không phân biệt được với ID lạ ở lần đọc đầu |
| 7 | fixed here: mọi lỗi đều thành "không đưa" |
| 8 | holds: bài không đọc được thì không được gửi, không vào lineage |
| 9 | fixed here: lỗi hệ điều hành trên file |
| 10 | fixed here: bảy loại lỗi, năm đường, và hai ca của phát hiện 2 |
| 11 | fixed here: đặc tả 8.12 |

## Lượt duyệt cuối

Một Claude mới khác duyệt `40159861` và **chấp thuận**: không còn lỗi cao hay vừa. Ba điểm thấp: thêm phép kiểm dòng log vào ca có sẵn; sửa câu "kho hỏng thì báo lỗi" ở đặc tả 8.12 cho đúng; ghi vào F53 việc `submit_episode` báo lỗi khi gửi lại đúng câu chữ của một bài có file không mở được (có từ trước). Không đổi `src`.
