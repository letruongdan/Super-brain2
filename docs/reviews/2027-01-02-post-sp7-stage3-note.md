# Đợt 3 sau SP7: F198, F101, F130, F138, F215

Chủ dự án chọn thứ tự ngày 2027-01-02, và cùng ngày chọn cho F101: "Thêm các lệnh skill, bài học còn thiếu". Kế hoạch: [mục 0](../superpowers/plans/2027-01-02-post-sp7.md). Năm mã gộp một PR để chủ ký lại cấu hình một lần.

**Đối thủ:** không có đối thủ mới. Ai sửa được file cấu hình hay gửi được sự kiện của hook thì đã chạy bằng tài khoản của chủ. Danh sách hỏi trước chỉ nhắc agent; thứ chặn thật là chữ ký.

Số lượt: `bootstrap spelling`: 0. `bootstrap drift report`: 0. `session end hooks`: 0. `authority command list`: khu vực lệnh cài đặt đã qua mốc dừng, chủ chọn đúng một thay đổi này.

## Từng mã

| Mã | Bất biến | Cách sửa |
|---|---|---|
| F198 | Phiên đã đóng thì nhả sổ ngay; phiên mở lại thì giữ tiếp | Claude Code và Codex thêm hook `SessionEnd` và `SessionStart`. `SessionStart` chỉ nghe `resume`, vì đặc tả 7.4 chỉ cho `session_resumed` đưa phiên đã đóng về đang làm, và phiên mới không có gì để khôi phục. Codex cho hook `SessionEnd` tối đa 3 giây |
| F101 | Mọi quyết định cần chữ ký về skill và bài học đều được nhắc trước | Thêm 7 quyết định bài học và 4 lệnh skill vào `AUTHORITY_ASK_COMMANDS`, một danh sách cho cả bốn công cụ |
| F130 | Một checkout của một công cụ có một hàng đợi, dù đường dẫn được gõ thế nào | `_first_spelling`: dùng lại cách viết của lần nối gần nhất đã áp dụng, chưa có thì dùng cách ổ đĩa viết |
| F138 | Báo lệch phải chỉ ra chỗ lệch | `drift_detail`: tên file và lý do, gom theo checkout |
| F215 | Hai báo cáo về cùng một file dùng cùng một định nghĩa "lệch" | Doctor hỏi chính bộ trộn cấu hình xem phần của brain còn nguyên không. File chỉ của brain vẫn so nguyên file |

**Cách đã loại.** F198: cho mọi sự kiện mới đưa phiên đã đóng về đang làm (trái đặc tả 7.4 và ca nghiệm thu 54; sự kiện tới muộn sẽ dựng dậy phiên đã đóng). F130: băm đường dẫn viết thường (đổi hàng đợi của mọi máy đã nối và gây đúng lỗi này). F215: lưu thêm mã băm phần của người dùng (thêm trạng thái).

## Các chỗ cùng loại đã soát

- **F198:** OpenCode và Antigravity không báo đóng phiên, xem F228. Transcript đọc nguyên vẫn hiểu `Stop` như cũ. Hook của người dùng ở cùng sự kiện được giữ.
- **F101:** Antigravity và OpenCode từ chối thay vì hỏi, như các lệnh cũ. `brain recover` cũng cần chữ ký mà chưa có trong danh sách: F229, chủ chưa được hỏi.
- **F130:** lần nối đã hoàn tác cũng tính, vì hàng đợi của nó còn đó. Mỗi công cụ xét riêng. Đường dẫn qua link vẫn bị từ chối như trước.
- **F138, F215:** bốn nơi đọc báo cáo (trực tiếp, `--config`, sau `--fix`, phép đo M1) dùng chung một hàm. Lựa chọn "luôn cho phép" của Codex không còn bị coi là lệch.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: không thêm bước ghi. Hook bị cắt ở 3 giây thì như mất một sự kiện: chờ 5 phút như trước (F228) |
| 2. Khôi phục | holds: cách viết đường dẫn đọc từ proposal trong kho; kho cũ không có thì dùng cách ổ đĩa viết |
| 3. Bản cũ | fixed here: checkout đã nối được báo "cũ" và nhận phần mới sau khi chủ ký; hàng đợi giữ nguyên |
| 4. Mọi đường | fixed here: xem phần trên |
| 5. Đồng thời, tắt máy | holds: file đổi giữa hai lần đọc thì báo lệch, lần sau đọc lại |
| 6. Quyền | holds: chỉ xét proposal của đúng chủ; không nới quyền nào |
| 7. Không rõ thì từ chối | holds: file không đọc được, quá lớn hay không phân tích được vẫn là lệch. Checkout khác không xem được thì không phải checkout này |
| 8. Giới hạn | holds: đọc tối đa 1 MiB mỗi file; dòng báo cáo bị cắt ở 512 ký tự, danh sách đủ nằm ở `bootstrap_drifts` |
| 9. Lời nói và việc làm | fixed here: doctor và `--outdated` nói khớp nhau |
| 10. Test | fixed here: 18 lần phá mã, 17 lần bị test bắt; lần sống là chỗ nối trong phép đo M1, chỉ dùng khi nghiệm thu. Ca chữ hoa thật chỉ chạy trên Windows |
| 11. Tài liệu | fixed here: đặc tả 7.1, 11.3, 13; runbook cài đặt và doctor; sổ việc hoãn |
