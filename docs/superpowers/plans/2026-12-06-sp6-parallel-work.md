# SP6 · Công việc có thể làm song song

Mục tiêu là chốt cách đo bằng dữ liệu tổng hợp và chuẩn bị oracle cho ChangeProposal và gói công khai. Bốn luồng có thể làm đồng thời trước khi có dữ liệu Usage và bài học thật.

**Nguồn và điểm xuất phát.** Chuẩn bị theo đặc tả mục 8.7, 11, 12, 14.2, 15 và §19. Ghim bản đặc tả cùng bộ fixture. Ghi các quyết định chính sách còn mở bên cạnh từng ca. Report và truy vấn trả dữ liệu có kiểu ở tầng application trước khi định dạng CLI. [Đặc tả](../specs/2026-10-30-super-brain2-system-design.md) · [Kế hoạch tổng](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md)

## A · Metric và oracle cho report

- [ ] Lập bảng metric có định nghĩa, tử số, mẫu số, phạm vi, khóa chống đếm trùng và điều kiện lọc. Tách các mức đã chọn, đã gửi, `ReadAck`, agent khai đã áp dụng và hành vi quan sát được. Phân tổ theo skill/revision/biến thể, repo và harness.
- [ ] Dựng dữ liệu có retry, ACK trùng, `served_only`, file local cùng digest, thay pin giữa hai Delivery và thiếu outcome. Ghi kết quả kỳ vọng từng nhóm. Với chi phí, tách giá trị đã biết, `unknown` và khoản giữ chỗ chưa đối soát.
- [ ] Soạn mẫu đầu ra JSON có kiểu. Kiểm số liệu thụ động mang nhãn `tương quan` và dữ liệu thiếu hiển thị đúng trạng thái. Thuộc tính dự kiến của dữ liệu thật được đối chiếu với DTO sau bàn giao SP3/SP4.

**Bàn giao.** Từ điển metric, bộ input/output tổng hợp và danh sách DTO cần từ SP3/SP4. M3 xác minh report bằng số liệu dùng skill thật.

## B · Thiết kế và mô phỏng holdout

- [ ] So sánh hai phương án ở §12.2 bằng fixture có nhiều bài học và nhiều Delivery cùng task. Ghi cách chọn đơn vị gán nhóm, estimand, cửa sổ outcome, xử lý carryover, dữ liệu thiếu và so sánh nhiều lần. Ghi quyết định cần chủ dự án chốt.
- [ ] Chuẩn bị dữ liệu có seed và policy version, revision, xác suất, assignment, `read_ack`, `served_only` và `unknown`. Kiểm retry cùng khóa giữ assignment. Kiểm bài học loại trừ và `prepare_task(mode=discover)` ở ngoài mẫu holdout.
- [ ] Lập oracle cho báo cáo chính theo nhóm được gán và phân tích theo exposure có độ phủ và giả định rõ. Có ca đủ bản ghi nhưng thiếu điều kiện chất lượng, để bộ đo chỉ đưa ra kết luận trong phạm vi dữ liệu cho phép.

**Bàn giao.** Bộ mô phỏng và hồ sơ phương án holdout. Khi nối SP5, chạy lại oracle qua Delivery và lifecycle bài học thật. Mốc số lượng mỗi nhóm trong spec là điều kiện cần, còn kết luận nhân quả cần đủ các cổng chất lượng.

## C · Gói công khai và quy trình thu hồi

- [ ] Lập manifest giả, ánh xạ định danh công khai và bộ resource tổng hợp. Ghi nguồn và quyền phân phối theo từng resource. Dùng inventory SP5 khi có, ca fixture có dữ liệu giấy phép riêng để công việc vẫn chạy độc lập.
- [ ] Viết ca từ chối nếu resource đổi sau ký, thiếu quyền phân phối hoặc nguồn bị quarantine. Ca dương kiểm byte gói và manifest, giữ ref nội bộ về evidence, task và checkout ngoài dữ liệu công khai.
- [ ] Dựng bảng trạng thái xuất và thu hồi qua các điểm crash. Có ca crash sau khi trả gói trước khi ghi kết quả, restore kho chính, restore policy mất hồ sơ xuất và thu hồi sau khi manifest mới đã ký. Oracle giữ intent có thể đã xuất, ánh xạ theo resource và danh sách thu hồi đúng định danh công khai, hoặc chặn lần xuất cho tới khi đối soát.

**Bàn giao.** Manifest mẫu, ma trận resource và oracle theo ca 104. API xuất thật cần ref và policy đã ghim, quyền phân phối đã xác minh, thiết kế intent/restore đã duyệt và quyết định giấy phép O1.

## D · Oracle tự sinh ChangeProposal

- [ ] Lập bảng tín hiệu và thành phần thuộc phạm vi tự sinh proposal. Mỗi ví dụ có bằng chứng, phạm vi, các resource bị ảnh hưởng, rủi ro và điều kiện duyệt dự kiến.
- [ ] Chuẩn bị ca proposal hợp lệ, bằng chứng thiếu, policy đổi và đích thay đổi giữa lúc tạo và lúc duyệt. Oracle phân biệt sinh proposal, approval và apply. Ca kết thúc ở bước tạo proposal kiểm checkout vẫn giữ nguyên.

**Bàn giao.** Bộ input/output và các quyết định §19 cần chốt trước khi ghép pipeline tạo proposal và cổng approval/apply.

## Bổ sung ngày 2026-12-19 · Chi phí và vòng lặp sau phiên

Áp dụng [đặc tả §12.4, §15 và §19](../specs/2026-10-30-super-brain2-system-design.md) và [đối chiếu TokenEconomizer](../../reviews/2026-12-19-tokeneconomizer-sp1-sp7.md). Trong khi SP4 còn mở, chỉ chuẩn bị dữ liệu tổng hợp độc lập cho phần này. Giữ nguyên candidate, seal và gate SP4. Đối chiếu bản ghim SP6 `1a05544c` với đặc tả bổ sung trước khi ghép. Lưu digest mới riêng, không thay bằng chứng cũ.

Đường dẫn mới dưới đây là vị trí dự kiến trên nhánh tích hợp. Với từng phần, ghi RED theo oracle trước khi triển khai, rồi lưu GREEN, đối chứng, mutation, hồi quy liên quan và review độc lập trên bản tích hợp. Chạy lệnh từ gốc repo. Kết quả fixture không thay native receipt hay full gate.

### A1 · Đối soát chi phí trên dữ liệu tổng hợp

- [ ] Đối chiếu `docs/design/sp6-metrics-report-oracle.md`. Lập ma trận trường có sẵn cho Claude Code và Codex theo phiên bản/OS, dùng dữ liệu được phép. Ghi trường thiếu, không mở lại SP2 hoặc SP4. Ghim bảng giá, đơn vị, độ phủ và quy tắc phân bổ §19. Mở rộng `session_turns_tokens_duration` bằng nhóm kết quả riêng, đối chiếu `jev_cost_split` và chi phí review đã có. Không thay định nghĩa metric cũ.
- [ ] Thêm `tests/fixtures/sp6/metrics/execution_cost.json` và RED trong `tests/domain/test_sp6_execution_cost.py`. Snapshot 100 → 150 → reset xác minh → 20 cho 170. Thử mất thứ tự, log lặp, crash trước ghi dấu, model đổi, cache ghi khác TTL, reasoning đã gộp, parent bao gồm child, retry thật, restore, capture tắt và giá thiếu. Không suy reset từ một lần giảm chưa giải thích.
- [ ] Viết `summarize_cost(rows: Sequence[UsageObservation], prices: PriceTable) -> CostReport` tại `src/superbrain/domain/measurement/execution_cost.py`. Gắn ID nguồn, binding và phạm vi tổng hợp theo §12.4. Qua DTO report chỉ đọc, kiểm baseline 100, host 78, review 6, Jev 4 cho chênh lệch 12 nếu cả hai phí ngoài host, 18 nếu review đã gộp. Jev thiếu phí thì không báo số ròng chính xác. Kiểm lại quota và reservation không đổi.

### A2 · Phân loại sau phiên

- [ ] Tạo `tests/fixtures/sp6/metrics/loop_cases.json` với nhãn độc lập và RED trong `tests/domain/test_sp6_loop_report.py`. Lặp cùng lỗi, cùng pha, cùng đầu vào không tiến triển là ca dương khi đủ lịch sử. Đối chứng gồm RED dự kiến, mutation bị bắt, reviewer có bằng chứng mới, retry đổi điều kiện, full gate sau đổi SHA và chờ job. Thiếu bằng chứng do CaptureGap hoặc chưa đủ lịch sử trả `unknown`.
- [ ] Tạo `classify_session(trace: SessionTrace, history: History) -> LoopAssessment` tại `src/superbrain/domain/measurement/loop_report.py`. Chỉ dùng lịch sử trước phiên và kết quả xác minh đã biết. Tách khỏi metric lỗi trước/sau skill. Đưa phân loại và lý do vào report sau phiên. Không gọi judge, gửi nhắc, polling, đổi gate hay mở ChangeProposal.
- [ ] Đo precision, recall, tỷ lệ báo nhầm trên lượt có tiến triển, số unknown và thời điểm đầu có tín hiệu trên trace. So tiêu chí đã chốt §19, công bố mẫu số. Chưa đủ bằng chứng thì chỉ báo giới hạn. Không tính cảnh báo là token đã tiết kiệm.

### A3 · Kiểm thử tích hợp và đánh giá đối chứng

- [ ] Chạy `uv run python -m pytest -q tests/domain/test_sp6_metrics_oracle.py tests/domain/test_sp6_execution_cost.py tests/domain/test_sp6_loop_report.py`. Sau khi nối report, thêm và chạy `uv run python -m pytest -q tests/integration/test_sp6_report_usage.py` qua DTO/CLI, kiểm dữ liệu thiếu, isolation, nhãn tương quan và không ghi ngược. Tất cả ca phải đạt.
- [ ] Ghim từ SP5 A1 bộ task, nhãn, thứ tự, nguồn, model, effort, tool, cache, grader và trạng thái học riêng từng nhóm. So bộ chọn hiện tại và bộ chọn thử nghiệm bằng replay. Ghi cả lần thất bại, tỷ lệ thành công lần đầu, thời gian tới GREEN, tổng phí và phí trên mỗi task thành công. Tách cold start và ghi độ bất định. Nếu thiếu dữ liệu hoặc không có lượt thành công thì không công bố tỷ số tương ứng.
- [ ] Tách báo cáo replay khỏi holdout B và khỏi chạy agent thật. Chỉ chạy đối chứng có phí khi đã được cấp quyền, nếu chưa thì ghi `not_run`. Không suy ra hiệu quả của can thiệp trực tiếp từ phân tích sau phiên. Bàn giao từ điển trường và ca thiếu dữ liệu cho SP7.

## Điểm ghép và nghiệm thu

Ghim dữ liệu Usage/provenance từ SP3/SP4, lifecycle bài học từ SP5 và kiểu dữ liệu application trước khi nối report và holdout. M3 kiểm cả dữ liệu dùng lại thật lẫn bài học đã xác minh, qua Conflict Review và được cấp cho harness khác. Ở cuối SP6, xét mở full gate macOS/Linux sau ít nhất 3 lần tái sử dụng thành công trên 3 task thật khác nhau của Super-brain2 với ít nhất 2 skill, đồng thời lưu mọi lượt thử theo kế hoạch tổng. [Điều kiện mốc nội bộ Windows](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md)
