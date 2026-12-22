# Ghi chú sửa lỗi: bộ lọc bí mật loại skill chứa code thường

Thiết kế đã được chủ dự án duyệt: `docs/superpowers/specs/2026-12-22-skill-privacy-code-tokens-proposal.md`.
Trạng thái: chờ duyệt độc lập. Chưa chạy lại O9 và M2 thật.

**Lỗi.** Lượt M2 thật trên `4e7f6c85` trượt tiêu chí 5 với `discarded / privacy_filter_rejected`. Quy tắc entropy che code và đường dẫn thường, và chỉ một chỗ bị che là cả skill bị loại. Nội dung skill không được lưu, nên đây là nguyên nhân có khả năng nhất. Khi thêm một câu lệnh Python thường vào skill của host giả, M2 giả trượt với đúng thông báo đó trên bộ lọc cũ và đạt trên bộ lọc mới.

## 1. Invariant

Một phép kiểm chỉ được loại nội dung khi có dấu hiệu của bí mật, và mọi nơi kiểm cùng một nội dung phải cho cùng kết luận.

## 2. Sibling sweep

| Nơi | Kết quả |
|---|---|
| Lưu skill từ review (`prepare_candidate_commit_payload`) và do agent gửi (`SkillService._apply_privacy`) | Sửa ở hàm chung `apply_skill_privacy_op`: cả phần chữ và nội dung file kèm theo |
| Thăng hạng skill, gộp biến thể (`privacy_filter_check`, 3 nơi gọi) | Sửa ở hàm chung |
| Doctor quét blob và log (`KernelPrivacyScanner`) | Sửa. Blob không cho biết nó là skill hay không, nên phần báo cáo này nới cho mọi blob và log |
| Hai đường quét entropy (ASCII nhanh và đường dự phòng) | Cả hai dùng `is_code_token`; có test cho từng đường |
| Sự kiện phiên (`privacy_gate`), bàn giao (`_handoff_prepare`), lineage, tên trường, ID có cấu trúc | Không đổi: trường mới mặc định tắt, có test giữ hành vi cũ |
| Mẫu cố định, `key=value`, header đăng nhập, URL có mật khẩu, `<private>`, PEM, đường dẫn cấm | Không đổi: chạy trước quy tắc entropy; có test khi chúng nằm trong code |
| Kiểm "review nhận đủ sự kiện" của M2 khi sự kiện bị che một phần | Đã ổn: sự kiện giả nay có một lệnh `sed` bị bộ lọc phiên che, và vẫn được tính là đã gửi |

**Bảo vệ bị nới.** Mật khẩu ghép từ các từ thường, và khoảng 2 đến 3% mật khẩu 24 ký tự có ký hiệu, sẽ lọt khi nằm trong code. Chủ dự án đã chấp nhận trong thiết kế. Người cố tình giấu bí mật nằm ngoài phạm vi: chỉ cần thêm khoảng trắng là qua được quy tắc cũ.

## 3. Bảng 11 lens

| # | Lens | Kết quả |
|---|---|---|
| 1 | Crash giữa hai bước ghi | Không áp dụng: phép kiểm chạy trước mọi bước ghi, không thêm bước nào |
| 2 | Restore và migration | Không áp dụng: không có trạng thái lưu trữ mới |
| 3 | Bản cũ, dữ liệu cũ | Giữ: không đổi định dạng. Bản cũ vẫn đọc được skill mới; doctor của bản cũ có thể báo skill chứa code, chỉ là báo cáo |
| 4 | Mọi đường tới cùng quy tắc | Sửa ở đây: xem mục 2 |
| 5 | Đồng thời, tắt máy, hạn giờ | Giữ: quét tuyến tính. 0,9 MB code mất 22 ms, trước là 20 ms |
| 6 | Quyền và danh tính | Không áp dụng |
| 7 | Từ chối khi vượt giới hạn hoặc không rõ | Giữ: chỉ cần một mảnh không giống tên là token vẫn bị từ chối |
| 8 | Thứ gì đã rời máy | Giữ: log khi từ chối chỉ có tên trường cố định, không có nội dung hay tên file; có test |
| 9 | Thế giới ngoài daemon | Không áp dụng |
| 10 | Bằng chứng và oracle | Giữ: mỗi ca được qua có ca bị chặn đi kèm; tỉ lệ lọt được khoá bằng hạt giống cố định; 16 cách cố ý phá đều bị test bắt |
| 11 | Tài liệu nhất quán | Sửa ở đây: câu về entropy trong thiết kế hệ thống dẫn tới quy tắc mới |

Trường mới `allow_code_tokens` là một lựa chọn trong policy, không phải trạng thái lưu lại. Không dùng ngưỡng entropy có sẵn được vì tăng ngưỡng làm lọt 36% bí mật 32 ký tự.

Đếm vòng: `bộ lọc bí mật cho skill / lens 4 và 10: round 1 (area total: 1)`. Lỗi mới của chính quy tắc này thì dừng và hỏi chủ dự án.
