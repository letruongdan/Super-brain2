# Ghi chú sửa lỗi: bộ lọc bí mật loại skill chứa code thường

Thiết kế đã được chủ dự án duyệt: `docs/superpowers/specs/2026-12-22-skill-privacy-code-tokens-proposal.md`.
Trạng thái: đã ghép (`5f372f2e`); O9 đạt 7/7 và M2 đạt cả 5 tiêu chí trên commit đó. Lượt duyệt cuối tìm thấy một lỗi chặn; chủ dự án chọn cách sửa ở mục 5. O9 và M2 phải chạy lại trên commit có bản sửa.

**Lỗi.** Lượt M2 thật trên `4e7f6c85` trượt tiêu chí 5 với `discarded / privacy_filter_rejected`. Quy tắc entropy che code và đường dẫn thường, và chỉ một chỗ bị che là cả skill bị loại. Nội dung skill không được lưu, nên đây là nguyên nhân có khả năng nhất. Khi thêm một câu lệnh Python thường vào skill của host giả, M2 giả trượt với đúng thông báo đó trên bộ lọc cũ và đạt trên bộ lọc mới.

## 1. Invariant

Một phép kiểm chỉ được loại nội dung khi có dấu hiệu của bí mật, và mọi nơi kiểm cùng một nội dung phải cho cùng kết luận.

## 2. Sibling sweep

| Nơi | Kết quả |
|---|---|
| Lưu skill từ review (`prepare_candidate_commit_payload`) và do agent gửi (`SkillService._apply_privacy`) | Sửa ở hàm chung `apply_skill_privacy_op`: cả phần chữ và nội dung file kèm theo |
| Thăng hạng skill, gộp biến thể (`privacy_filter_check`, 3 nơi gọi) | Sửa ở hàm chung |
| Doctor quét blob và log (`scan_stored_bytes`) | Sửa. Blob không cho biết nó là skill hay không, nên phần báo cáo này nới cho mọi blob và log |
| Doctor lọc chữ sắp in ra (`sanitize_text`, `scan_bytes`) | Không đổi: không phải nội dung skill; có test |
| Hai đường quét entropy (ASCII nhanh và đường dự phòng) | Cả hai dùng `is_code_token`; có test cho từng đường |
| Sự kiện phiên (`privacy_gate`), bàn giao (`_handoff_prepare`), lineage, tên trường, ID có cấu trúc | Không đổi: trường mới mặc định tắt, có test giữ hành vi cũ |
| Mẫu cố định, `key=value`, header đăng nhập, URL có mật khẩu, `<private>`, PEM, đường dẫn cấm | Không đổi: chạy trước quy tắc entropy; có test khi chúng nằm trong code |
| Kiểm "review nhận đủ sự kiện" của M2 khi sự kiện bị che một phần | **Chưa được M2 kiểm.** Bản đầu của ghi chú này nói lệnh `sed` trong sự kiện giả bị bộ lọc phiên che; điều đó sai. Kịch bản M2 ghi sự kiện thẳng vào kho (`rehearse_m2.py`), không đi qua `CapturePrivacyGate`. Người duyệt cuối đã chạy thử M2 giả với bộ lọc này: sự kiện bị che vẫn tới review và vẫn được tính. Chú thích sai trong `_m2_killed_session.py` đã sửa; phần chưa kiểm là C8 |

**Bảo vệ bị nới.** Bí mật ngắn hoặc ghép từ các từ thường dễ lọt hơn khi nằm trong code; tỉ lệ từng loại nằm trong bảng của thiết kế. Chủ dự án đã chấp nhận trong thiết kế. Người cố tình giấu bí mật nằm ngoài phạm vi: chỉ cần thêm khoảng trắng là qua được quy tắc cũ.

## 3. Bảng 11 lens

| # | Lens | Kết quả |
|---|---|---|
| 1 | Crash giữa hai bước ghi | Không áp dụng: phép kiểm chạy trước mọi bước ghi, không thêm bước nào |
| 2 | Restore và migration | Không áp dụng: không có trạng thái lưu trữ mới |
| 3 | Bản cũ, dữ liệu cũ | Giữ: không đổi định dạng. Bản cũ vẫn đọc được skill mới; doctor của bản cũ có thể báo skill chứa code, chỉ là báo cáo |
| 4 | Mọi đường tới cùng quy tắc | Sửa ở đây: xem mục 2 |
| 5 | Đồng thời, tắt máy, hạn giờ | Giữ: quét tuyến tính. 0,9 MB code thường mất 22 ms, trước là 20 ms. Trường hợp xấu nhất (544 KB toàn mảnh một chữ cái): khoảng 0,5 giây, trước là 0,05 giây; nội dung như vậy vẫn bị loại |
| 6 | Quyền và danh tính | Không áp dụng |
| 7 | Từ chối khi vượt giới hạn hoặc không rõ | Giữ: chỉ cần một mảnh không giống tên là token vẫn bị từ chối |
| 8 | Thứ gì đã rời máy | Giữ: log khi từ chối chỉ có tên trường cố định, không có nội dung hay tên file; có test |
| 9 | Thế giới ngoài daemon | Không áp dụng |
| 10 | Bằng chứng và oracle | Giữ: mỗi ca được qua có ca bị chặn đi kèm; tỉ lệ lọt được khoá bằng hạt giống cố định; 31 cách cố ý phá đều bị test bắt, gồm lệch một đơn vị ở cả hai phía của mỗi giới hạn |
| 11 | Tài liệu nhất quán | Sửa ở đây: câu về entropy trong thiết kế hệ thống dẫn tới quy tắc mới |

Trường mới `allow_code_tokens` là một lựa chọn trong policy, không phải trạng thái lưu lại. Không dùng ngưỡng entropy có sẵn được vì tăng ngưỡng làm lọt 36% bí mật 32 ký tự.

## 4. Trả lời lượt duyệt độc lập (`2b14102`)

| Điểm | Xử lý |
|---|---|
| F1, chặn: bí mật ngắn theo nhóm lọt tới 100% mà chưa nêu | Dừng và hỏi chủ dự án. Chủ dự án chọn siết: từ dài từ 4 chữ cái phải có nguyên âm. Bảng rủi ro đã ghi đủ các loại; test khoá tỉ lệ của 4 loại theo nhóm và base32 |
| F2: `https` không được coi là tên | Sửa cùng lần siết: danh sách ngắn các từ không có nguyên âm |
| F3: chữ doctor in ra cũng bị nới | Sửa: chỉ `scan_stored_bytes` dùng quy tắc mới |
| F4: test chưa khoá giới hạn | Sửa: mỗi giới hạn có một ca ngay trong và một ca ngay ngoài |
| F5: doctor che đường dẫn trước nên kết luận khác lúc lưu | Sửa: nội dung phép kiểm skill cho qua thì doctor không báo; có test |
| F6: log đôi khi thiếu tên trường | Sửa: mỗi lần từ chối đều có tên trường; có test |
| F7: trường hợp xấu nhất chậm hơn đã ghi | Chấp nhận, ghi số đo xấu nhất ở lens 5. Token có mảnh không đạt nay dừng sớm hơn |

Đếm vòng: `bộ lọc bí mật cho skill / lens 4 và 10: round 2 (area total: 2)`. Lần tới có lỗi mới của chính quy tắc này thì dừng hẳn và hỏi chủ dự án.

## 5. Lượt duyệt cuối trên `5f372f2e`: bí mật đứng sau tên nhạy cảm

`bộ lọc bí mật cho skill / lens 4: round 3 (area total: 3)`. Đã dừng và đưa chủ dự án ba hướng: sửa theo tên biến, chấp nhận rủi ro, bỏ phần nới. Chủ dự án chọn **sửa theo tên biến** (thẻ trả lời 18:36 giờ Việt Nam).

`bộ lọc bí mật cho skill / lens 4: round 4 (area total: 4)`. Lượt duyệt bản sửa đầu (`f68511f`) thấy cơ chế đúng (29.247 ca ngẫu nhiên, không lệch), nhưng `API_KEYS=`, `ACCESS_KEY=`, `MYTOKEN=`, `DB_PASS_PROD=` và `token=limit-...` vẫn lọt. Đã dừng và hỏi lại; chủ dự án chọn **nhận tên rộng hơn** (18:50), thay vì giữ nguyên hoặc bỏ phần nới. Lượt duyệt độc lập trên `0f90f9d` chấp nhận: 125.138 dòng ngẫu nhiên không lệch, 30.000 văn bản khớp cách tính ranh giới dòng thô. Bốn góp ý nhỏ đều về tài liệu và đã sửa; tên viết bằng chữ toàn khổ được ghi vào rủi ro, không vá. Có lỗi mới nữa ở vùng này thì lại dừng và hỏi.

**Lỗi.** `DB_PASSWORD=RiverStone2026Garden` trước khi nới thì bị chặn, sau khi nới thì được lưu. Mẫu `key=value` cần ranh giới từ ngay trước tên, mà `_` được tính là chữ. Lỗ hổng của mẫu có từ trước, quy tắc entropy từng che nó.

**Sửa.** Phần nới không áp dụng cho dòng nhắc tới tên nhạy cảm. Tên được nhận bằng một mẫu tìm chuỗi con duy nhất (`_CREDENTIAL_NAME`), thay cho `_sensitive_key` cộng một mẫu riêng cho `pass` ở bản đầu. Không đọc cú pháp gán, không tách từ, không có ngoại lệ, nên số nhiều, tiền tố dính liền và hậu tố đều được phủ. Cái giá là chặn nhầm nhiều hơn, số đo ở thiết kế.

**Invariant.** Trên một dòng có mẩu tên của thông tin đăng nhập, bộ lọc skill không được cho qua thứ mà quy tắc cũ chặn.

**Sibling sweep.**

| Nơi | Kết quả |
|---|---|
| Bốn chỗ hỏi `is_code_token` (kết quả đã nhớ, đường tắt theo số ký tự, tính entropy đầy đủ, đường dự phòng) | Sửa cả bốn; phá từng chỗ thì test đỏ |
| Bộ nhớ kết quả theo token | Sửa: nay nhớ kết quả entropy, còn tên trên dòng được hỏi lại mỗi lần, vì cùng một token có thể nằm ở hai dòng khác loại |
| Lưu skill, file kèm theo, thăng hạng, doctor quét blob và log | Dùng chung một hàm; có test cho cả bốn. Riêng doctor tách JSON thành từng chuỗi và cắt khối 32 KiB, nên tên và giá trị có thể rời nhau và doctor báo thiếu: đã ghi vào rủi ro của thiết kế |
| Tên trong `sensitive_keys` mặc định | Có test: mọi tên, viết hoa và số nhiều, đều được mẫu mới nhận. `sensitive_keys` tuỳ chỉnh không được đọc ở đây; hiện không nơi nào trong `src` đặt giá trị khác mặc định |
| Dữ liệu ngoài skill | Không đổi: trường `allow_code_tokens` vẫn mặc định tắt |
| Xuống dòng kiểu `\n`, `\r\n`, `\r` | Có test |
| Mẫu `key=value` dùng chung cho mọi dữ liệu | Không đổi. Mẫu này vẫn không nhận `DB_PASSWORD=` ngắn; quy tắc cũ cũng vậy |
| Tên và giá trị khác dòng, tên lạ, số chia nhóm | Không sửa, đã ghi vào phần rủi ro của thiết kế |

**Lens table.**

| Lens | Kết quả |
|---|---|
| 1, 2, 3. Crash, restore, bản cũ | not applicable: không đổi dữ liệu lưu; skill đã lưu không bị kiểm lại khi đọc |
| 4. Mọi đường tới invariant | fixed here: xem bảng trên |
| 5. Đồng thời, thời gian | holds: mỗi dòng chỉ xét một lần, có test đếm số lần |
| 6. Quyền | not applicable |
| 7. Fail closed | holds: chỉ thu hẹp phần được cho qua |
| 8. Dữ liệu gửi ra | holds: không thêm log |
| 9. Thế giới bên ngoài | not applicable |
| 10. Bằng chứng | fixed here: 31 dạng dòng, 100 giá trị mỗi dạng, so từng dòng với quy tắc cũ; bỏ từng mẩu trong danh sách, bỏ so không phân biệt hoa thường hoặc bỏ xử lý `\r` thì test đều đỏ |
| 11. Tài liệu | fixed here: thiết kế, docstring và ghi chú này; đính chính câu về sự kiện `sed` ở mục 2 |

## 6. Bài 100 ms trên Ubuntu

`test_tap_write_json_…` trượt ở 2 trong 3 lượt CI đầy đủ trên Ubuntu 3.11. Lời gọi thật mất 29–43 ms khi máy rảnh, 46–72 ms khi máy bận, so với hạn 100 ms. Hạn và độ trễ giả của phép tra cứu tăng cùng nhau, từ 100/120 ms lên 1/1,2 giây, nên bài vẫn đòi lời gọi xong trước khi tra cứu xong. Lời gọi còn phải xong dưới 0,5 giây, bằng `collector_timeout_s` của bài, để bắt cả trường hợp đường phản hồi chờ tra cứu có giới hạn thời gian (lượt duyệt độc lập nêu).

## 7. File khoá biên dịch trên Windows

`test_probe_snapshot_rejects_a_late_cache_…` trượt hai lần liền ở Windows 3.11 phần 10 của PR #12, cùng một chỗ. Bài chép cả cây `src/superbrain`, trong đó có `__pycache__/.precompile.lock`. Mỗi tiến trình pytest khoá file này khi chuẩn bị bytecode, và hai tiến trình chạy song song trên cùng cây; trên Windows, đọc vùng đang khoá báo `Permission denied`. PR này không sửa hai file đó.

**Invariant.** Test chép cây mã nguồn đang dùng chung thì không được đọc file khoá của tiến trình khác. **Sửa:** bỏ `.precompile.lock` khỏi bản chép; tiến trình con tự tạo file khoá của nó. **Sibling sweep:** chỗ chép cây nguồn còn lại trong cùng file đã bỏ cả `__pycache__`; các `copytree` khác trong `tests` và `scripts` chép kho dữ liệu tạm, không chép cây nguồn. **Lens:** 5 và 9 fixed here; 10 holds (các khẳng định của bài không đổi); còn lại not applicable vì chỉ đổi test. `cây nguồn dùng chung của test / lens 5: round 1 (area total: 1)`.
