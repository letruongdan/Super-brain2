# TokenEconomizer · Đối chiếu và Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans task-by-task. Claude Code thực hiện theo từng ô, đọc AGENTS.md và CLAUDE.md trước. Tài liệu này là đề xuất giao việc, không cấp quyền ký, thay đổi máy thật hay tự nghiệm thu.

**Tech Stack** — Python >=3.11, uv.lock, pytest, SQLite, MCP. Đối chiếu Python 3.11 và 3.14 như CI.

**Spec** — [Đặc tả hệ thống](../specs/2026-10-30-super-brain2-system-design.md), [sổ gốc](../../deferred-work.md), mốc cf98d0f32a15fbced573ad98bdfafb6147d50c9f ngày 02/01/2027. Khi nguồn thay đổi, ghi chênh lệch, giữ nguyên quyết định của chủ dự án.

**Goal** — Xác định chính xác những ý tưởng đã tiếp nhận từ [microsoft/TokenEconomizer](https://github.com/microsoft/TokenEconomizer/tree/7cdeb264383e9600445b1d86a6d5a4304a540ead), hoàn thiện bằng chứng về chi phí và chất lượng trước khi kết luận có tiết kiệm.

**Architecture** — Dùng các bộ đọc và bộ tổng hợp hiện tại của Super-brain2. Xem [§12.4](../specs/2026-10-30-super-brain2-system-design.md#L1396), [đối chiếu gốc](../../reviews/2026-12-19-tokeneconomizer-sp1-sp7.md) và [gói chung](2027-01-02-post-sp7.md). Không thêm dependency TokenEconomizer, kho transcript, model call, hook hay quyền ghi cấu hình. Giữ các ngoại lệ đã phê duyệt đúng checkout. Không mở rộng thu chỉ để lấp bảng số liệu.

## 1. Đã đưa vào đến đâu?

**Đã chọn lọc ý tưởng và triển khai một phần bằng mã của dự án.** `git show --stat 25d22f23` xác nhận đợt đầu chỉ đổi 5 tài liệu gồm báo cáo, đặc tả và ba kế hoạch SP5–SP7. Sau đó main có các chức năng dưới đây. Tìm tên tokeneconomizer và token-economizer trong src, tests, pyproject.toml và uv.lock không thấy tham chiếu trực tiếp. Không có căn cứ nói đã cài plugin hoặc nhập toàn bộ repo. Đánh giá dựa trên SHA TE đã ghim và mã đích hiện tại, không so bản upstream mới nhất hay khẳng định nguồn gốc từng dòng.

| Hạng mục | Bằng chứng tại Super-brain2 | Giới hạn và bước tiếp |
|---|---|---|
| Chọn skill và học từ sửa lỗi | [Đo offline](../../reviews/2026-12-24-sp5-step6-selection-note.md), [eval_selection.py](../../../scripts/eval_selection.py), [observed_fixes.py](../../../src/superbrain/domain/lessons/observed_fixes.py). 159 skill, 40 yêu cầu song ngữ, 20 chuỗi lệnh. | Đánh giá skill khác với hiệu quả bài học. Mẫu cũ có 10/10 câu không có skill phù hợp vẫn nhận gợi ý. Bộ nhận dạng môi trường ở thời điểm đo còn là thí nghiệm. W18, W24. |
| Các mức dùng lại | [UsageReport](../../../src/superbrain/application/usage_report.py), [test tích hợp](../../../tests/integration/test_usage_report.py) và M2. | Không suy ra chất lượng từ ACK hay tự khai. Đối chiếu trường nào có thật trong JSON, F105/F139, W10. |
| Nhận diện lệnh lặp | [session_report](../../../src/superbrain/domain/session_report.py), [PR #38 và #41](../../reviews/2027-01-01-sp6-closure.md). | Chỉ báo dữ kiện sau phiên. Không nhập LoopGuard tự dừng agent hoặc chấm stuck. Có khoảng trống mã lệnh Codex F145. W11. |
| Tính token và khử trùng | [cost_report](../../../src/superbrain/domain/cost_report.py), [Codex](../../reviews/2026-12-25-sp6-step3-codex-cost-note.md), [Claude](../../reviews/2026-12-26-sp6-step3-claude-cost-note.md). Có UniqueRequests, tách cache, reasoning và số thiếu. | Không suy giá từ số token. Chưa xác nhận tính đủ giá theo phiên bản, hóa đơn, chi phí trên mỗi nhiệm vụ thành công, thời gian tới GREEN và phân bổ mọi lần thử. TE2–3. |
| Độ phủ host | [SP7](../../reviews/2027-01-01-sp7-closure.md) bổ sung OpenCode và Antigravity. Có đối chiếu từng bước và các ca thiếu. | Chưa chứng minh đủ mọi phiên bản, OS, cache, reset, model và chế độ chạy. F13 là điều kiện mở rộng thu, F217–218 chờ bằng chứng. |
| Thử nghiệm hiệu quả | Có số liệu tương quan và kịch bản đánh giá. | Holdout bài học chủ động hoãn, Jev chưa chạy. Chưa chứng minh giảm chi phí thực. Không nhập cơ chế tắt tool, tự ghi cấu hình, nạp bản đồ repo thứ hai hoặc đoán giá thuê bao. |

Kiểm tra lại ngày 02/01 bằng `.venv/Scripts/python.exe -m pytest -q tests/domain/test_eval_selection.py tests/domain/test_usage_report.py` đạt 100 ca. Đây là test Super-brain2 cho hai mô-đun. 125 ca lõi và 3 ca hook mô phỏng trong báo cáo tháng 12 thuộc repo TE. Hai tập này không thay cho nghiệm thu mới.

## 2. Global Constraints và các bước

### TE1 · Nguồn số liệu, thuộc W12

- [ ] Tạo docs/reviews/post-sp7/host-evidence.md theo từng host × phiên bản × OS × chế độ. Cột gồm nguồn, danh tính đã ẩn, loại bộ đếm, đơn vị, reset, retry, resume, cha/con, phiên cuối, model, cache, reasoning, tool khai báo/nạp/dùng, số thiếu và khoảng trống.
- [ ] Mỗi trường ghi observed, unknown hoặc unavailable, có đường dẫn tới fixture hoặc biên nhận đã lọc. Tách parser, hook, native và nguồn đối soát. Chỉ lấy số liệu được phép.
- [ ] **Đạt** khi có dòng cho cả bốn host kể cả khi thiếu, không điền 0 giả, nêu rõ thiếu trường nào làm hỏng chỉ số nào. Mọi đề xuất mở rộng capture theo F13 phải có bằng chứng thiếu, phân tích quyền riêng tư và quyết định riêng.

### TE2 · Test kế toán, thuộc W12

- [ ] Khảo sát test hiện có trước khi thêm. Dùng tests/integration/test_cost_report.py, test_claude_cost_report.py, test_model_request_capture.py và test_claude_usage_capture.py. Mỗi hàng có test và kết quả được ghim.
- [ ] Kiểm độc lập các giá trị sau bằng fixture đúng schema thực. Ca chưa hỗ trợ phải báo thiếu dữ liệu. Không ép host báo counter lũy kế khi chỉ có request rời.

| Ca | Kết quả kỳ vọng |
|---|---|
| Codex input 100 gồm cache 40, output 20 gồm reasoning 5 | 60 input mới, 40 đọc cache, 20 output, 5 chỉ là phần trong output |
| Claude input mới 100, cache đọc 40, ghi 5 phút 7 và 1 giờ 3 | Giữ 100, 40, 7, 3 riêng. Không trừ cache khỏi 100 hoặc cộng lại tổng ghi |
| ID nguồn trùng cùng phạm vi sau resume | Chỉ tính một request. Hai ID thật cùng số đo vẫn tính hai. ID khác phạm vi không gộp |
| Bộ đếm lũy kế đã xác minh 100 → 150 → reset → 20 | 170 cho bộ chuyển đổi có chứng cứ reset. Nếu reset không rõ thì báo chưa đối soát |
| Thiếu lượt cuối, cache lớn hơn input gộp, child trùng, dữ liệu mâu thuẫn | Nêu số thiếu hoặc bất hợp lệ, không âm, không tính hai lần, không tổng hợp chéo host |

- [ ] Chạy `uv run --locked pytest -q tests/integration/test_cost_report.py tests/integration/test_claude_cost_report.py tests/integration/test_model_request_capture.py tests/integration/test_claude_usage_capture.py`. Ghi RED nếu lệch, sửa tại domain/cost_report.py hoặc adapter sở hữu dữ liệu sau khi qua cổng, chạy lại GREEN và kiểm đột biến.
- [ ] **Đạt** khi số biết khớp tuyệt đối từng trường nguồn, mọi chênh lệch được phân loại, có mẫu bị từ chối và giới hạn theo host. Không suy ra độ phủ 100% nếu nguồn không độc lập.

### TE3 · Kết quả và chi phí, sau W10–12

- [ ] Tạo docs/reviews/post-sp7/economics.md với từ điển đơn vị. Tách ngân sách byte, token, giá ước tính theo model và phiên bản tại thời điểm dùng, chi phí có chứng từ, chưa đối soát. Không thu thêm hóa đơn hoặc giá qua mạng. Thiếu bảng giá được phép thì chỉ báo token.
- [ ] Ghép nhiệm vụ và lần thử khi có liên kết hợp lệ. Tách giá trị không phân bổ được. Báo số task đủ dữ liệu trên tổng, tỷ lệ thành công lần đầu, thời gian từ bắt đầu đến test đạt độc lập, tổng chi phí mọi lần thử kể cả thất bại chia số task thành công khi mẫu số dương. Không có bằng chứng GREEN thì ghi thiếu.
- [ ] Nếu cần mã sau đối chiếu, đề xuất hàm thuần `summarize_attempts(rows: Sequence[Attempt]) -> AttemptSummary` ở src/superbrain/domain/attempt_cost.py. Chốt dataclass gồm task_ref giả danh, attempt_ref, started_at, verified_green_at tùy chọn, outcome, amount tùy chọn, currency, basis và coverage trước khi nối báo cáo. Không ghi lại accounting.
- [ ] Kiểm bằng tests/domain/test_attempt_cost.py nếu mở gói mã. Ví dụ hai task, một thất bại giá 2, một thử lại giá 1 rồi thành công giá 3, cùng đơn vị và cơ sở. Tổng 6, một thành công, chi phí mỗi thành công 6, thành công lần đầu 0/2. Đổi mẫu số thành 0 phải cho unknown. Đơn vị khác nhau phải tách.
- [ ] **Đạt** khi bảng chỉ số có phạm vi, nguồn, mẫu số, độ phủ và lý do thiếu. Kết quả chỉ có token được ghi partial cho phần tiền. Không nhân đơn giá vào số token không phân loại được.

### TE4 · Chứng minh lợi ích, phụ thuộc W25

- [ ] Trước mọi thử nghiệm có phí hoặc tạm ẩn bài học cần chủ duyệt riêng. Đăng ký trước tiêu chí chất lượng, cách phân nhóm theo task, cỡ mẫu, thời hạn, điều kiện dừng và chi phí tối đa. Không tự bật Jev hoặc holdout.
- [ ] So nhóm cùng phạm vi, host, model, loại công việc, chất lượng và đơn vị. Giữ task retry hoặc resume trong cùng nhóm. Báo số thất bại, dữ liệu thiếu và độ bất định. Replay chỉ đánh giá bộ tính.
- [ ] **Đạt** khi có biên bản độc lập kiểm được từ dữ liệu cho phép. Chỉ kết luận giảm khi chênh lệch vượt tiêu chí đã chốt và chất lượng không giảm theo ngưỡng. Nếu chưa đủ thì ghi chưa kết luận. Khi chưa mở TE4, ghi not_run.

**Review Focus** — Bộ đếm reset không có dấu hiệu, ID trùng khác phạm vi, cache đã nằm trong tổng, nhiệm vụ không có kết quả và lựa chọn chỉ giữ task thành công. Đối chiếu TE1–4 trước đóng. Đưa chỉ số đã kiểm sang WEB-1, không tính lại trong UI.
