# Ghi chú sửa lỗi: bộ lọc bí mật loại skill chứa code thường

Thiết kế đã được chủ dự án duyệt: `docs/superpowers/specs/2026-12-22-skill-privacy-code-tokens-proposal.md`.
Trạng thái: đã qua một lượt duyệt độc lập (yêu cầu sửa, xem mục 4). Phần sửa sau lượt duyệt chưa được duyệt lại. Chưa chạy lại O9 và M2 thật.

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
| Kiểm "review nhận đủ sự kiện" của M2 khi sự kiện bị che một phần | Đã ổn: sự kiện giả nay có một lệnh `sed` bị bộ lọc phiên che, và vẫn được tính là đã gửi |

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
