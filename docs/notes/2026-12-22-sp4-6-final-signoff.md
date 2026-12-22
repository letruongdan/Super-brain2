# SP4-6 · Hồ sơ ký cuối (2026-12-22)

Hồ sơ này thay phần kết luận của [bản ngày 14/12](2026-12-14-sp4-6-reacceptance-signoff.md). Bản cũ giữ nguyên làm lịch sử cho `149250e7`.

## 1. Bản được nghiệm thu

| | |
|---|---|
| Commit trên `main` (C) | `dff0b8cdfad2fd58a01653f93ace15fa22f901d5` (ghép PR #12), tree `b9863cee4411bec26a62d7dc742c778619a4eb86` |
| Niêm phong test | `.verification/task9-seal.json`, `sha256:8c15fc547d416ee420629201bcb4c0db424ae911c59982dc8109ebad56fdfc91`, khớp biến CI |
| `schemas/mcp-tools-v2.json` | `sha256:109906c1da27b9a35af6bd4a7ae374c83e769e81d30674d7baadcbe267db0b46`, không đổi từ 14/12 |
| `uv.lock` | `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b`, không đổi từ 14/12 |
| Commit sau C | Chỉ có tài liệu trong `docs/` |

## 2. Bằng chứng

### CI trên cùng cây mã

PR #12, [lượt 51058295643](https://github.com/letruongdan/Super-brain2/actions/runs/51058295643), lần chạy 2. GitHub chạy trên merge ref `d2a22e7f`, cùng tree với C. Cả 30 job đạt, seal được kiểm trước và sau.

| Hệ điều hành | Python | Đạt | Bỏ qua | Benchmark |
|---|---|---|---|---|
| Windows | 3.11 và 3.14 | 5.650 mỗi bản | 55 | đạt |
| Ubuntu | 3.11 và 3.14 | 5.331 mỗi bản | 368 | đạt |
| macOS | | không chạy trên PR | | |

CI sau khi ghép: [lượt 51060255845](https://github.com/letruongdan/Super-brain2/actions/runs/51060255845). Đến 20:01 (giờ Việt Nam): 11/11 phần test Windows đạt trên mỗi bản Python; Ubuntu trượt đúng 1 bài đo thời gian (181 ms so với mốc 100 ms, Python 3.14, mục B7), cùng cây mã đã đạt trong CI của PR #12; macOS mới xong 1/6 phần (đạt), 3 phần bị hủy vì GitHub không cấp được máy.

### O9 và M2 thật trên Windows

Chạy từ worktree sạch tại C, mỗi thứ đúng một lần.

| | O9 | M2 |
|---|---|---|
| Kết quả | 7/7 phép thử đạt | đạt cả 5 tiêu chí |
| Thời gian (UTC) | 12:43:16 đến 12:43:37, exit 0 | 12:44:39 đến 12:48:45, exit 0 |
| Host | Claude Code 2.1.353 | Claude Code 2.1.353, Codex 0.174.0 |
| SHA-256 file gốc | `1d9e4aafb3d0a439de5bd26ad209f852eaf4a0fc93a3ed17db3ddb43ba2954e3` | `6647adba11487d76e844872bbd67588e9437272c980fd1a5172336d52edad8c8` |
| Bản lưu trong repo | [đã che digest tài khoản](2026-12-22-sp4-final-receipts/claude-code-o9-receipt.redacted.json), nên không ra SHA-256 gốc | [đúng từng byte](2026-12-22-sp4-final-receipts/native-m2-receipt.json) |

O9 có build digest `sha256:fc09ae66cbb1835ded48449c2d7a2ef3c74fc89aec56bc0bf84df60c1aa37982`, hiệu lực tới 2026-12-29 19:43 giờ Việt Nam. M2 dùng hai checkout thật: Super-brain2 `405ebc93` và shared-agent-brain `6d2d364c`; `git status` trống trước và sau.

| Tiêu chí M2 | Bằng chứng trong biên nhận |
|---|---|
| 1. Tạo, dùng lại, cách ly, thăng hạng | Codex nạp đúng revision Claude viết. Repo Y nhận `not_found` trước khi duyệt, và đủ 5 mức bằng chứng sau khi duyệt |
| 2. Mất kết nối sau khi gửi | `served_only`; `read_acks` giữ ở 2 |
| 3. File local cùng nội dung | `counted_as_brain_loaded=false`, các số đếm không đổi |
| 4. Hai biến thể | `pin_preserved=true`, số liệu tách theo biến thể |
| 5. Phiên bị ngắt | Phiên bị ngắt khi còn sống, sau `prepare_task` và 4 lệnh Bash. Review ra `succeeded_draft`, cả 4 sự kiện được gửi đầy đủ cho bộ review |

M2 chạy qua một wrapper ngoài repo chỉ ghi giờ và tên công cụ (`sha256:e8cc709d…43f2`). Biên nhận không ghi việc này, nên ghi ở đây.

Các thông tin sau chỉ dựa vào báo cáo từ máy của chủ dự án, không kiểm lại được từ repo: giờ chạy và exit code, worktree sạch, số lần chạy, SHA-256 của file O9 gốc, wrapper, lượt M2 đạt trên `5f372f2e` và lượt M2 đầu tiên.

## 3. F01 đến F19 trên C

Mọi oracle của 19 mục vẫn nằm trong phần niêm phong và đạt trên Windows trong lượt CI ở trên. Trên Ubuntu, các ca cần Win32 bị bỏ qua (17 trong 69 ca, phần lớn thuộc F01 đến F03). RED, mutation và người duyệt từng mục ở [ledger](2026-12-10-sp4-remediation-ledger.md).

| Mục | Thay đổi sau 14/12 | Bằng chứng trên C |
|---|---|---|
| F01 đến F03 | Kho cấu hình O9 theo nội dung thay cho dọn thư mục tạm; chuyển sang tài khoản Claude Code mặc định; kiểm hồ sơ review ngoài luồng chính (PR #7) | `test_sp4_remed_a_o9_daemon.py`, `test_sp4_o9_config_store.py`, `test_sp4_review_profile_off_owner.py`, O9 thật 7/7 |
| F04, F08, F09 | Thiết kế lại lúc mở tiến trình review ([thiết kế lại](../reviews/2026-12-21-sp4-review-launch-redesign-fix-note.md), [bản đơn giản hóa thay một phần](../reviews/2026-12-21-sp4-launch-and-account-simplification-fix-note.md)) | `test_sp4_review_launch_owner_gate.py`, `test_sp4_remed_b_review_flow.py`, tiêu chí 5 của M2 |
| F05 đến F07, F10 | Không đổi thiết kế | `test_sp4_remed_b_review_flow.py` |
| F11 đến F15 | Kiểm bí mật khi thăng hạng dùng quy tắc nới cho code (PR #11, #12) | `test_sp4_remed_c_promotion.py`, `test_skill_code_tokens.py`, tiêu chí 1 và 4 của M2 |
| F16 đến F18 | F16 mở lại để đòi hai checkout thật thay cho repo dựng sẵn (`7e1ceaf`); kịch bản phiên bị ngắt có lỗi thật cần sửa (PR #9) | `test_sp4_remed_d_m2.py`, M2 thật |
| F19 | Chia lại phần test | `test_sp4_remed_e_gate_f19.py`, gate Windows hai bản Python |

## 4. Lượt duyệt độc lập

Tóm tắt từng lượt, phạm vi và giới hạn: [biên bản duyệt](../reviews/2026-12-22-sp4-final-independent-reviews.md).

| Lượt | Phạm vi | Kết luận |
|---|---|---|
| Giai đoạn 1, bằng chứng | `5f372f2e` | Chấp nhận, có góp ý. Các góp ý đã đưa vào hồ sơ này |
| Giai đoạn 2, mã | `5f372f2e` | Yêu cầu sửa: bộ lọc skill lưu bí mật đứng sau tên như `DB_PASSWORD=`. Phần còn lại chấp nhận |
| Bản sửa lần 1 | `f68511f` | Cơ chế đúng, danh sách tên còn sót |
| Bản sửa lần 2 | `0f90f9d` | Chấp nhận, không có lỗi chặn |
| Hồ sơ này | C và bản nháp hồ sơ | Chấp nhận, có góp ý. Các góp ý đã sửa trong bản này; hai điểm lệch kế hoạch nằm ở mục 6 |

Sau `0f90f9d` chỉ có câu chữ tài liệu (`a0c2fc0`) và một dòng trong test (`e9d63fe`, bỏ file khóa khỏi bản chép). Chi tiết: [ghi chú sửa lỗi, mục 5 đến 7](../reviews/2026-12-22-skill-privacy-code-tokens-fix-note.md).

## 5. Những gì bằng chứng không chứng minh

- **Đường thu sự kiện thật.** M2 ghi sự kiện thẳng vào kho, không qua hook và bộ lọc phiên (C8).
- **Bí mật thật trong skill.** M2 không thử; phần này dựa vào test. Bí mật ghép từ các từ thường vẫn có thể lọt nếu dòng không có tên nhạy cảm ([rủi ro đã chấp nhận](../superpowers/specs/2026-12-22-skill-privacy-code-tokens-proposal.md)).
- **Độ lặp lại.** Hai lượt M2 đạt liền nhau, trên `5f372f2e` và C. Đó là hai mẫu, chưa phải tỉ lệ.
- **macOS và Linux làm máy chạy review.** Chưa hỗ trợ; để cuối SP6 (E1, E2, E5).
- **CI trên macOS.** Lượt `main` gần nhất xanh trọn trên cả hai bản Python là [`5a340d53`](https://github.com/letruongdan/Super-brain2/actions/runs/50965842835). Trên [`616d085a`](https://github.com/letruongdan/Super-brain2/actions/runs/51016717315), sau PR #7, cả 6 phần test macOS đạt nhưng job tổng hợp bị hủy vì không có máy. Các thay đổi sau đó (PR #8 đến #12) chưa có lượt macOS đủ.
- **`served_events` trong biên nhận** luôn bằng 0. Không dùng trường này làm bằng chứng.
- **Nội dung gửi cho bộ review** không được lưu lại.

## 6. Quyết định của chủ dự án

**Chủ dự án đã ký ngày 2026-12-22, 20:13 (giờ Việt Nam)**, qua thẻ quyết định trong thread dự án, và chấp nhận hai điểm lệch so với kế hoạch đóng:

1. Gate Windows ở bước 3B chạy trên máy CI thay cho máy local.
2. Ký khi chưa có lượt macOS xanh trên C. Phần macOS của A1 chuyển sang E5, làm ở cuối SP6.
