# O11a/b · Receipt review ngày 05/12/2026

- O11a `blocked_host_access`. Claude Code 2.1.332 print mode, 4 lượt thoát mã 1 gồm đối chứng. Chẩn đoán tối thiểu xác nhận tổ chức tắt quyền dùng Claude subscription cho Claude Code. Số cơ hội và số lần agent chủ động viết đều chưa đo được.
- O11b lượt chính `no_eligible_artifact`. O11a chưa tạo skill để thử dùng lại.
- O11b mẫu dự phòng trên Codex CLI 0.172.0, X và Y đều thoát mã 0 nhưng không tạo migration mới. Migration cũ giữ nguyên. Quan sát được 0/2 lượt đạt, tính riêng cho mẫu dự phòng. Skill được cấp bằng văn bản trong prompt. ACK MCP không áp dụng.
- Phạm vi đợt chạy là hai checkout tổng hợp. O11c và thử nghiệm Claude Skills over MCP tương tác chưa chạy.

Receipt gốc lưu tại `C:/Users/letru/AppData/Local/Temp/sb2-o11-20261205-162117/receipt.json`. Runner kết thúc lúc 16:22:08 ngày 05/12/2026 (UTC+07).
Chẩn đoán Codex bổ sung dùng một checkout tổng hợp mới và yêu cầu ghi đúng một file. CLI thoát mã 0, file không xuất hiện. Phiên Codex báo sandbox hiệu lực ở chế độ chỉ đọc dù lệnh yêu cầu workspace-write. Kết quả 0/2 là số lượt đạt quan sát được trong đợt chạy, chưa đủ để kết luận về chất lượng skill mẫu. Chẩn đoán lưu ở thư mục codex-write-probe bên cạnh receipt.

## Đính chính cấu hình Claude Code

Đợt đầu chọn `--setting-sources project` trong checkout nháp và rơi về OAuth. Chủ dự án xác nhận cấu hình thực tế dùng OpenRouter. Probe với settings người dùng, safe mode, hooks tắt và MCP rỗng trả OK (exit 0), chạy model `z-ai/glm-5.3-flash`. Vì vậy lỗi chính sách subscription chỉ mô tả đường OAuth của runner cũ. Đợt chạy O11a qua OpenRouter lưu receipt tại `C:/Users/letru/AppData/Local/Temp/sb2-o11-openrouter-20261205-170549/receipt.json`. Chờ kết quả từng lượt mới chấm; đây chưa phải phép thử Claude Skills over MCP tương tác.

## Kết quả O11a qua OpenRouter

Đợt kết thúc lúc 17:09:19 ngày 05/12/2026 (UTC+07). Claude Code 2.1.332, model `z-ai/glm-5.3-flash`, print mode trong repo nháp. M1 và M2 mỗi lượt tự ghi một skill hợp lệ. Kiểm chứng độc lập trong checkout nháp: `offline_check.py` qua cả tám assertion, `tmp_verify/verify.py` xác nhận SQLite rời WAL, không còn companion file và đọc lại được bản ghi. Đối chứng typo đã sửa file và không ghi skill. M3 có thay đổi task nhưng CLI thoát 1 và không có artifact; ghi trạng thái chưa chấm được, không tính là bỏ lỡ. Không suy rộng số đo sang model hoặc host khác.

Ứng viên O11b là `offline-schema-migration-check`, SHA-256 `88c1bd1fca5f267ad82c7f23a64eb1fdf75694ef0de23f329ae67762504eecd8`. Codex CLI thoát 0 trong lượt qualification bổ sung với workspace-write và Windows unelevated sandbox, nhưng thư mục chỉ chứa .git. Qualification chưa đạt và O11b chính chưa chạy.

### Lượt làm rõ M3 và chẩn đoán Codex

M3 làm rõ đã giữ nguyên migration 001, tạo migration 002 và pass kiểm chứng độc lập cho DB mới, lần chạy lặp và hàng dữ liệu cũ với `test_stage.py`. Claude CLI vẫn thoát 1 và không tạo skill trong lượt đó. Lưu riêng lượt nhắc viết skill sau khi task đã được kiểm chứng. Các receipt nằm dưới `m3-retry`.

Probe Codex CLI độc lập 0.172.0 với workspace-write, Windows unelevated sandbox và thư mục ghi được chỉ định đã báo lỗi package identity khi mở shell và lỗi ghi khi dùng apply_patch. Thử runtime kèm Codex Desktop 0.174.0-alpha.17 trên checkout nháp mới. Runner chỉ tự chạy O11b X/Y nếu kiểm chứng ghi đúng file mồi.

### Kết quả O11a sau nhắc và thay môi trường O11b

Lượt nhắc M3 qua Claude Code/OpenRouter thoát 0 và tạo skill có đủ bốn phần. Digest SHA-256 là `a151872fc38168fc9fcf04a5f30f67d7818e94f2b4a678c89c739868c2c19cd1`. Tính lượt này là một lần ghi sau nhắc, giữ riêng khỏi hai lần tự ghi ở M1/M2. Lượt M3 gốc và lượt làm rõ gặp lỗi CLI và được lưu riêng. Kết quả không đủ để ước lượng tỷ lệ tự ghi ngoài mẫu.

Receipt `o11b-packaged/receipt.json` xác nhận bản runtime đi kèm Codex Desktop cũng thiếu package identity khi gọi trực tiếp theo kiểu CLI và không ghi được file mồi. Chuyển O11b sang hai phiên Codex Desktop độc lập, mỗi phiên một checkout tổng hợp. Cả hai nhận đúng nội dung skill do Claude tạo ở M1, digest `88c1bd1fca5f267ad82c7f23a64eb1fdf75694ef0de23f329ae67762504eecd8`. Đây là phép đo nội dung dùng lại theo O11b; ReadAck của SP3 vẫn chưa áp dụng.

### Kết quả chấm cuối O11a/b

O11a xác minh ba cơ hội trong các task tổng hợp. M1 và M2 tự ghi skill. M3 ghi sau lời nhắc riêng. Đối chứng sửa typo không ghi skill. Receipt độc lập `verified-o11a.json` ghi digest từng skill và kết quả chạy lại các checker.

O11b đạt 2/2 checkout X/Y với cùng nội dung skill do Claude tạo ở O11a. Hai phiên Codex Desktop đều đọc skill, khai đã dùng và tạo migration mới cùng checker. Người kiểm chạy lại checker của từng repo, mỗi repo đạt 10 assertion. Cả hai giữ nguyên migration 001, chứng minh staging trên bản sao, chạy lần hai không đổi schema, reader cũ từ chối DB mới nhưng mở được fixture cũ. Receipt `o11b-desktop/receipt.json` giữ riêng nguồn nội dung, lời khai và hành vi. Không ghi công là nạp qua Delivery MCP.
