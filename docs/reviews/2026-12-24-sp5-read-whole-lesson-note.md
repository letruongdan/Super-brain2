# SP5 bước 5: agent đọc được toàn văn bài học

Ngày 2026-12-24, sau khi cập nhật bản cài lên `8222e753`, Codex thật nhận đúng bài học do Claude Code viết và chủ ký, rồi dùng nó. Lần chạy đó lộ ba lỗi. Khu vực giao bài học đã qua mốc dừng, nên chủ dự án được hỏi và chọn: "Sửa rồi mới đóng bước 5".

| Lỗi | Nguyên nhân đã xác minh | Cách sửa |
|---|---|---|
| 1. `get_artifact` với `kind: lesson` luôn trả `capability_unavailable` | Dịch vụ nền chọn nơi dựng câu trả lời theo bảng `_STORED_REF_TOOL`. Bảng thiếu `lesson_artifact_result`. Các test cũ gọi thẳng domain nên không đi qua bảng | Thêm một dòng vào bảng |
| 2. `uv sync` báo thành công nhưng giữ code cũ | Số phiên bản luôn là 0.1.0 nên `uv` coi gói đã có | Hướng dẫn cài có mục cập nhật với `--reinstall-package super-brain2` |
| 3. Codex chọn `mode: discover` cho việc chỉ đọc nên không nhận bài học | Mô tả `prepare_task` đưa sẵn một lời gọi `discover` rất ngắn. Đây là suy đoán hợp lý, chưa chứng minh | Bỏ lời gọi mẫu đó, nói rõ việc chỉ đọc cũng là một task và `discover` không bao giờ trả bài học |

Khu vực và số lượt: `lesson serving / lens 4`: vẫn ở trên mốc dừng, chủ dự án đã chọn sửa. `tool contract shown to agents / lens 9`: round 2, chỉ đổi câu chữ. Không thêm cơ chế, cờ hay trạng thái nào.

- **Bất biến 1:** mọi loại kết quả mà kho ghi được thì dịch vụ nền phải dựng lại được câu trả lời. Đã rà: cả 8 loại domain xử lý (một test so bảng với mọi tên dạng `…_result` có trong tầng application, dù code so sánh nó theo cách nào; tên đặt kiểu khác thì test không thấy); `describe_artifact_send` dùng cùng bảng, nên biên nhận đọc bài học cũng hỏng và nay được ghi; ba loại của kiểm tra sâu đi đường riêng, không đổi.
- **Bất biến 2:** làm đúng hướng dẫn thì phải được đúng code mới. Đã rà: lệnh cài lần đầu (đúng, vì chưa có gói cũ).
- **Bất biến 3:** agent phải biết lời gọi nào không trả tri thức trước khi chọn nó. Đã rà: `search_knowledge` và `get_artifact` (không có chế độ như vậy).

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: không đổi thứ tự ghi |
| 2. Restore | not applicable: không thêm trạng thái |
| 3. Bản cũ, dữ liệu cũ | holds: digest schema đổi vì câu mô tả, bản cũ và bản mới từ chối nhau trước khi ghi |
| 4. Mọi đường | fixed here: test đi qua dịch vụ nền thật, gọi hai lần cùng key |
| 5. Tranh chấp | not applicable: không khóa, không luồng mới |
| 6. Quyền, danh tính | holds: domain vẫn tự kiểm chủ, repo và trạng thái bài học như cũ |
| 7. Không rõ | holds: loại không có trong bảng vẫn bị từ chối |
| 8. Dữ liệu gửi đi | holds: chỉ bài học đang hoạt động, đúng nội dung đã ký |
| 9. Bên ngoài daemon | fixed here: lỗi 2 và 3 là cách `uv` và Codex thật cư xử |
| 10. Bằng chứng | fixed here: test qua dịch vụ nền đỏ với đúng mã lỗi gặp trên máy; test so bảng đỏ vì thiếu dòng của bài học |
| 11. Tài liệu | fixed here: runbook và ghi chú này |

Giới hạn: phải thử lại với Codex thật trên máy mới biết câu mô tả mới có đổi cách nó chọn chế độ không. Bài học đã ký trước PR 26 vẫn còn `[redacted]` ở tên hàm; muốn có tên hàm thì phải ghi và ký bài mới.

## Vòng review 1 (Codex, ở `f1d400c3`): REJECT, đã sửa

| Phát hiện | Cách xử lý |
|---|---|
| 1. Test so bảng chỉ thấy cách viết `if kind == …` | Sửa. Test nay quét mọi tên loại kết quả trong tầng application, đã thử bỏ dòng của bài học thì test đỏ |
| 2. Khối lệnh cập nhật chạy tiếp khi `git pull` hỏng, nên cài lại code cũ | Sửa. Mỗi lệnh chỉ chạy khi lệnh trước thành công; dùng `git fetch` và `checkout --detach` nên chạy được cả khi không ở trên nhánh nào; dòng cuối in commit, hoặc `CHUA CAP NHAT` |

Khu vực `lesson serving`: chỉ sửa test. `owner setup commands`: chỉ sửa hướng dẫn, không đổi lệnh nào.

## Codex vẫn chọn `discover` khi việc chỉ là đọc

Codex thật đọc trọn câu mô tả mới rồi vẫn gọi `discover`, 2/2 lượt có câu "chỉ đọc"; bỏ câu đó thì 2/2 lượt nhận bài học. Khu vực `tool contract shown to agents / lens 9`: round 3 (area total: 3), chạm mốc dừng. Chủ dự án được hỏi và chọn: "Nhắc ngay trong kết quả tìm sổ".

Kết quả `discover` có thêm trường `next_step` với một câu cố định: chưa tra bài học hay skill, và lời gọi tiếp theo để lấy chúng. Không đổi việc ghi, không đổi số liệu: `discover` vẫn chỉ đọc và không tạo task.

- **Bất biến:** một câu trả lời thiếu tri thức vì chưa tra thì phải nói là chưa tra. Đã rà: `prepare_task` chế độ làm việc (có tra, nêu mã thiếu theo từng phần), `search_knowledge` (chính là phép tra), `get_health` (không phải lời gọi mở đầu).
- **Lens:** 3 holds (digest schema đổi, bản cũ và bản mới từ chối nhau); 8 holds (câu cố định, không giá trị nào); 9 fixed here; 10 holds (test làm đúng theo câu đó thì nhận được bài học); các lens khác not applicable, vì đây chỉ là một hằng số trong câu trả lời chỉ đọc.
- **Codex thật, `75f2c2a3`:** đề có câu "chỉ đọc", 2/2 lượt gọi chế độ làm việc ngay từ đầu, nhận bài học và đọc toàn văn (trước đó 0/2). Câu nhắc nằm trong khai báo kết quả của tool nên Codex thấy nó trước khi chọn. Chưa thấy lượt nào gọi `discover` rồi làm theo câu nhắc.

## Vòng review 2 (Codex, ở `75f2c2a3`): REJECT

| Phát hiện | Cách xử lý |
|---|---|
| 1. Medium. Máy không tìm thấy `uv` thì khối lệnh vẫn in commit như đã xong | Sửa. Cả khối là một lệnh dừng ở lỗi đầu tiên, và chỉ dòng `DA CAP NHAT` mới báo xong |
| 2. Low. Câu nhắc nói lời gọi sau sẽ trả bài học, nhưng ngân sách context quá nhỏ thì không | Ghi lại, không sửa. Agent phải tự đặt một ngân sách rất nhỏ mới gặp; với mức mặc định thì bài học có mặt. Khu vực đã chạm mốc dừng |
| 3. Low. Ghi chú nói quá so với test | Sửa. Phép quét nhận tên có chữ số và cả thư mục con; test gọi đúng như câu nhắc, không kèm `mode`; sửa câu ở lens 10 |

- **Bất biến:** chỉ được báo xong khi mọi bước bắt buộc đã chạy và thành công. Đã rà: các khối lệnh khác trong `install.md` in lỗi của chính lệnh và không có dòng báo xong.
- **Lens:** 4 fixed here (lỗi của lệnh và lệnh không khởi động được đi cùng một đường); 7 fixed here (không rõ thì không báo xong); 9 fixed here (phải thử trên PowerShell 5.1); 10, 11 fixed here; các lens khác not applicable, vì chỉ đổi hướng dẫn và test.
- Khu vực `owner setup commands`, phần hướng dẫn cập nhật: lỗi thứ hai của cùng khối lệnh, nên viết lại khối thay vì thêm điều kiện.

## Vòng review 3 (Codex, ở `2f0d8fd8`): REJECT, chạm mốc dừng

Khối cập nhật đã bị từ chối ba vòng, nên chủ dự án được hỏi thay vì sửa thêm. Thử trên PowerShell 5.1: cập nhật được từ HEAD tách rời; `fetch` hỏng, `checkout` bị từ chối, thiếu `uv`, thiếu `git`, `uv` trả lỗi và file đang bị giữ đều dừng và không báo xong.

| Phát hiện | Chủ dự án chọn ghi giới hạn và ghép (2026-12-24) |
|---|---|
| 1. `git rev-parse` cuối hỏng thì vẫn in `DA CAP NHAT:` nhưng không có mã commit | Lúc đó mọi bước cài đã xong. Hướng dẫn đòi phải thấy mã commit |
| 2. File sửa tay chưa commit đi vào bản cài mà vẫn báo commit mới | Hướng dẫn nói chỉ dùng khi không có file sửa tay |
| 3. Docstring của test so bảng nói rộng hơn phép quét | Ghi chú này đã nêu: tên không có dạng `…_result` thì test không thấy |
