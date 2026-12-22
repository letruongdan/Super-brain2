# M2 tiêu chí 5: phiên bị ngắt phải thật sự sửa một lỗi (thiết kế ngắn và ghi chú sửa lỗi)

Trạng thái: đã qua hai lượt review độc lập (đều yêu cầu sửa, xem mục 4 và 5), chưa chạy với Claude và Codex thật. Chủ dự án đã chọn "sửa kịch bản M2, giữ tiêu chí" ngày 2026-12-22. Khu vực M2 đã quá mốc dừng ba vòng, nên bản này đổi cách dựng cảnh thay vì thêm một lớp chặn.

## Lỗi

Lần chạy M2 native thứ ba (`bcf46bce`) qua tiêu chí 1 đến 4 và dừng ở tiêu chí 5: lượt review phiên bị ngắt kết thúc `succeeded_no_candidate`. Script ngắt Claude ngay sau `prepare_task`, rồi tự viết một sự kiện mang nhãn `error_fixed`. Phiên đó chưa sửa lỗi nào, nên người review không có gì để rút thành skill. Sự kiện cũng được ghi là "đã gửi cho model" trong khi script tự soạn nó sau khi phiên đã chết.

## Các hướng đã xét

| Hướng | Kết luận |
| --- | --- |
| Chấp nhận `no_candidate` | Loại: chủ dự án giữ tiêu chí; M2 sẽ không còn chứng minh review soạn được skill |
| Viết nội dung sự kiện "hay hơn" cho script | Loại: bằng chứng vẫn là do script bịa |
| Nhắc người review phải soạn skill | Loại: làm lệch đúng thứ cần đo |
| **Để phiên thật sửa một lỗi thật rồi mới ngắt** | Chọn |

## Thiết kế

- Script đặt vào bản sao repo X một báo cáo sai đúng một chỗ: mã băm `uv.lock` tính từ văn bản đã cắt khoảng trắng thay vì từ byte gốc. File nằm ở đường dẫn báo cáo mà chủ dự án đã duyệt.
- Claude gọi `prepare_task`, chạy một script kiểm tra (thấy lỗi), tự tìm nguyên nhân, sửa, rồi chạy lại cho đạt. Lời nhắc chỉ nêu triệu chứng. Script kiểm tra thì có in nguyên nhân (giá trị được tính từ văn bản đã cắt), nên Claude không phải tự đoán ra nó, và người review cũng đọc được dòng đó.
- Script ngắt Claude khi đã thấy kiểm tra **trượt rồi đạt**, và một tin nhắn sau đó của model cho thấy nó đã nhận kết quả đạt. Nếu Claude ghi skill hay gọi lệnh ghi nào của brain trước đó thì không ngắt theo kế hoạch và lượt chạy hỏng.
- Sau khi ngắt, script tự đối chiếu báo cáo với git, rồi mới coi là đã sửa. Nó gỡ báo cáo khỏi bản sao như các bước khác.
- Review nhận đúng các lệnh Bash và sửa file mà model đã nhận kết quả, theo thứ tự, đã bỏ đường dẫn máy. Nhãn `error_fixed` chỉ gắn vào lần kiểm tra đạt sau một lần trượt. Mỗi sự kiện gắn với tin nhắn thật của model đã nhận nó.
- Cả phiên có tối đa 240 giây, kể cả khi Claude vẫn đang làm việc. Hết giờ thì cả cây tiến trình bị dừng và lượt chạy hỏng. Trước đây việc đọc luồng không có hạn.

**Không đổi:** tiêu chí 5, mã sản phẩm trong `src/`, lời nhắc cho người review, phạm vi quyền và nơi nhận dữ liệu.

## 1. Invariant

Bằng chứng mà M2 đưa vào review chỉ chứa việc host đã thật sự làm và model đã thật sự nhận.

## 2. Sibling sweep

| Nơi | Kết quả |
| --- | --- |
| Nhánh native của tiêu chí 5 | Sửa ở đây |
| Nhánh fixture của tiêu chí 5 | Vẫn do script dựng và vẫn ghi `fixture_driver_seeded_session`; đổi sang cùng dạng ba sự kiện, đi qua cùng một hàm ghi |
| Đường dự phòng khi bộ chuyển đổi sự kiện từ chối (tự dựng bản ghi thay thế) | Bỏ: nó đi vòng qua lọc khoá cấm. Giờ bị từ chối thì dừng |
| Cảnh `skill_review_pending` của fixture | Giữ: chỉ kiểm lời nhắc, không đưa cho người review |
| Tiêu chí 1 đến 4 | Dùng lệnh gọi và biên nhận thật của host; không tự soạn sự kiện |
| Đọc đầu ra của Claude và Codex ở ba chỗ khởi chạy | Đặt UTF-8 rõ ràng; trước đây theo bảng mã của Windows |
| `pre_kill_tool_uses` trong biên nhận | Thay bằng tên công cụ, vì giờ đầu vào có đường dẫn máy |

## 3. Lens

| Lens | Kết quả |
| --- | --- |
| 1. Crash giữa hai bước | holds: quyền sở hữu file được ghi trước khi ghi nội dung. Nếu Claude chết sau khi sửa dở, bước dọn không nhận ra file và để lại, có báo lỗi; đây là cách sẵn có của các bước khác |
| 2. Restore | not applicable: không thêm trạng thái bền |
| 3. Bản cũ | not applicable: không đổi định dạng lưu; biên nhận M2 chỉ thêm và đổi trường mô tả |
| 4. Mọi đường tới invariant | fixed here: native và fixture dùng chung hàm ghi; phán quyết native đòi thêm việc sửa đã được đối chiếu |
| 5. Đồng thời, dừng, hạn giờ | fixed here: đọc luồng có hạn. Bị ngắt do hết giờ không được tính là ngắt theo kế hoạch |
| 6. Quyền | holds: cùng tài khoản, cùng quyền, cùng bản sao đã duyệt |
| 7. Giới hạn | fixed here: quá 12 sự kiện thì hỏng; văn bản dài bị cắt có đánh dấu |
| 8. Thứ đã rời máy | fixed here: chỉ kết quả có tin nhắn sau đó mới tính là đã gửi; đường dẫn máy bị bỏ |
| 9. Thế giới bên ngoài | holds: file được mở ở chế độ chỉ tạo mới, và chỉ bị gỡ khi mã băm đúng như đã ghi |
| 10. Bằng chứng | fixed here: xem dưới |
| 11. Tài liệu khớp nhau | holds: đặc tả mục 19 không đổi |

## 4. Trả lời review độc lập (`cb4ca084`)

| Điểm | Invariant | Đã sửa và đã rà chỗ tương tự |
| --- | --- | --- |
| 1 (chặn). Bản nháp soạn từ một phần sự kiện vẫn đạt | Bằng chứng được tính vào phán quyết phải là bằng chứng người review đã nhận | Script đọc lại bằng chứng mà sản phẩm lưu cùng bản nháp và đòi đủ **mọi** sự kiện; phán quyết đòi `verified_events_reviewed`. Mã chủ sở hữu `dan` trùng với từ thường ("guidance") nên đổi thành `m2-rehearsal-owner` ở mọi chỗ. Vượt 32 KiB thì sản phẩm không gửi và không có bản nháp. Nhánh `skill_review_pending` không gửi gì nên không đòi |
| 2 (chặn). Dòng do client tự in được tính là model đã nhận | Chỉ tin nhắn của chính cuộc hội thoại model đó mới chứng minh đã nhận | Bỏ qua model `<synthetic>`, trường `error`, dòng của subagent và tin nhắn thiếu tên model. Riêng lệnh ghi brain vẫn tính từ mọi nguồn |
| 3. Hạn giờ không chặn được việc đọc | Mọi lối ra đều kết thúc cả cây tiến trình trong hạn | Luồng riêng đọc ống, nên không cần bộ đếm giờ. Host chạy trong Job Object (Windows) hoặc phiên riêng (POSIX), và luôn bị kết thúc trong `finally`, kể cả khi có lỗi hay Ctrl-C. Trên POSIX, tiến trình con tự chuyển sang phiên khác thì không bị với tới; M2 thật chạy trên Windows. `stderr` không ai đọc nên bỏ, tránh treo khi đầy ống |
| 4. Dữ liệu riêng lọt vào sự kiện | Mọi bản gửi ra dùng cùng một bộ che | Thêm UNC, `/c/...`, chữ thường, đường dẫn có dấu cách trong ngoặc, tên tài khoản, email, token đang dùng, `ghp_`, `TÊN_TOKEN=...`. **Còn lại:** đường dẫn có dấu cách không nằm trong ngoặc chỉ bị che tới dấu cách, trừ khi dấu cách nằm trong tên tài khoản |
| 5. Che làm hỏng bằng chứng | Che phải giữ lại sự kiện mà nhãn dựa vào | Chữ cái ổ đĩa phải đứng riêng; văn bản dài giữ cả đầu lẫn cuối; nếu kết quả kiểm tra bị mất sau khi che thì dừng |
| 6. Tài liệu lệch mã | Tài liệu mô tả đúng mã | Sửa ở trên: hạn 240 giây, và chỗ script in nguyên nhân |
| 7 (ghi chú). Thứ tự theo lời gọi | Đạt phải đến sau khi model đã thấy trượt | Lần kiểm tra đạt phải được gọi sau khi model nhận kết quả trượt; một lệnh in cả hai kết quả không được tính |
| 8 (ghi chú). Báo cáo có thể bị để lại khi tiêu chí 5 hỏng | Không xoá file không chắc là của mình | Giữ nguyên, đã nêu ở lens 1 |

Lens cho phần thêm vào: 1, 2, 3, 6, 9 không đổi. 4: hai chế độ dùng chung bước đối chiếu bằng chứng. 5: có test cho tiến trình con giữ ống, cho cả cây bị dừng và cho Ctrl-C. 7: thiếu bằng chứng thì hỏng. 8: xem điểm 4. 10: xem dưới. 11: xem điểm 6.

## 5. Trả lời lượt review thứ hai (`5ca42fa7`)

| Điểm | Invariant | Đã sửa và đã rà chỗ tương tự |
| --- | --- | --- |
| 1 (chặn). Bản rút gọn được tính như sự kiện đầy đủ | Chỉ đúng nội dung đã ghi, được gửi nguyên vẹn, mới là bằng chứng | Khi đầu ra chứa mã nội bộ, sản phẩm có thể gửi bản thay thế chỉ có lệnh và mã thoát, mang cùng id. Script giờ so cả id, mã băm nội dung và loại `filtered_turn`. Test làm bẩn cả ba vị trí, với mã chủ sở hữu và mã máy. Bản nháp và bản vá dùng chung bước này |
| N1. Tiến trình con tách phiên trên POSIX | Như điểm 3 ở mục 4 | Thu hẹp lời khẳng định |
| N2. Lộ một nửa tên tài khoản có dấu cách | Che đủ trước khi gửi | Che tên trước khi che đường dẫn; thêm `/cygdrive`, `/Volumes`, `"token": "..."` |
| N3. Regex chậm trên văn bản dài | Mọi bước có hạn | Giới hạn độ dài lặp; có test với 200.000 ký tự |
| N4. Che thừa | Che không làm hỏng bằng chứng | `src/var/x.py` giữ nguyên; `awk /x/` vẫn bị che, vô hại |

Đây là lượt thứ hai có điểm chặn ở lens 10. Bản sửa không thêm lớp chặn mới mà thay phép so id bằng phép so đúng nội dung. Reviewer đã tự thử điều kiện `filtered_turn`; phần còn lại của lượt sửa này chưa được review lại.

Đếm vòng theo `.agents/rules/stop-patching-redesign.md`: `M2 tiêu chí 5 / lens 10: round 2 (area total: 2)`, tính từ thiết kế mới mà chủ dự án chọn ngày 2026-12-22. Nếu lượt review hay lượt chạy M2 tới lại tìm ra lỗi ở khu vực này thì dừng và hỏi chủ dự án, không vá tiếp.

## Kiểm tra

- Host giả thật sự chạy script kiểm tra và sửa file, trên một git checkout thật. Bảy biến thể xấu đều bị từ chối: không thấy trượt trước, kiểm tra trước `prepare_task`, chỉ in mã nguồn script, không sửa, không chạy lại, ghi skill trước, thoát trước khi nhận kết quả.
- Sau hai lượt review: 37 cách cố ý phá đã được thử; kết quả chỉ nói về 37 chỗ đó. Test bắt được 36; chỗ còn lại (bỏ riêng điều kiện `filtered_turn`) không đổi kết quả vì phép so mã băm đã loại cùng trường hợp, và bỏ cả hai thì test bắt được. Bản đối chứng xanh.
- Phán quyết native vẫn từ chối `succeeded_no_candidate`.
- Lượt đầu trên Windows (`2e2266dc`) trượt một test: đường dẫn chỉ được che phần thư mục người dùng, phần còn lại vẫn mang tên tài khoản, nên bộ lọc riêng tư của sản phẩm bỏ mất sự kiện sửa file. Sản phẩm làm đúng; script giờ thay cả đường dẫn trước khi che. Test đã được sửa để tái hiện lỗi này trên mọi hệ điều hành.
- Lượt hai trên Windows (`cdea7f45`): 21/21 ca đạt trên Python 3.11 và 3.14, mỗi bản hai lượt; lâu nhất 19454 ms.
- Sau hai lượt review, trên Windows (`79a16ac7`): 30/30 ca đạt trên Python 3.11 và 3.14, mỗi bản hai lượt; lâu nhất 50263 ms, đo lúc máy chạy chậm hơn bình thường.

## Giới hạn

- Kết quả vẫn tuỳ Claude: người review vẫn có thể kết luận không có skill, và khi đó M2 hỏng đúng như tiêu chí đòi.
- Lỗi trong báo cáo do script cố ý đặt. Bản sửa chứng minh phiên thật sửa được nó, không chứng minh lỗi tự nhiên xảy ra.
- Dạng luồng của Claude thật mới được mô phỏng, chưa chạy thật sau thay đổi này.
