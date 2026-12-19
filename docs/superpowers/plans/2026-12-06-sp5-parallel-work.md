# SP5 · Công việc có thể làm song song

Mục tiêu là chuẩn bị dữ liệu đánh giá, danh mục nguồn và oracle cho vòng đời bài học trong lúc SP3/SP4 hoàn tất. Ba luồng có thể chạy độc lập trên dữ liệu đã duyệt hoặc tổng hợp.

**Nguồn và điểm xuất phát.** Dùng đặc tả trong baseline SP2 `bd4ef4b` để lập ca. Mục 8.1–8.5 quy định bằng chứng và Conflict Review, mục 9 và 12.2 quy định Jev và đánh giá offline, mục 14.1 quy định nhập bên thứ ba. O5, O6 và các quyết định §19 đi kèm từng luồng. [Đặc tả](../specs/2026-10-30-super-brain2-system-design.md) · [Kế hoạch tổng](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md)

## A · Corpus và nhãn đánh giá offline

- [ ] Lập danh sách task và tập ứng viên có version. Đưa vào ca skill đúng chưa từng được bộ chọn cũ cấp, ca không có skill phù hợp và ca nhiều ứng viên cùng chủ đề. Ghi nguồn dữ liệu, tiêu chí đưa vào tập và bản nào dùng để thử bộ đo.
- [ ] Giao người gán nhãn độc lập với lịch sử phục vụ và kết quả của bộ chọn. Lưu nhãn cùng lý do và ghi rõ những ca bất đồng. Ghim snapshot tập task, ứng viên và nhãn trước lượt so sánh chính thức.
- [ ] Viết quy trình replay chạy hai bộ chọn với cùng giới hạn ứng viên trả về và ngân sách context. Đề xuất metric và ngưỡng tốt hơn theo §12.2, giữ trạng thái đề xuất đến khi được duyệt. Kiểm công cụ đo bằng một bộ kết quả tổng hợp có thứ hạng đã biết.
- [ ] Chuẩn bị ca Jev tắt có kết quả local và **0 ProviderInvocation** tới Jev. Nếu chuẩn bị nhánh Jev, dùng stub cho allowlist, lineage local-only, retry, policy đổi và quota chưa đối soát.

**Bàn giao.** Snapshot nguồn và nhãn, bảng metric và ngưỡng cần chốt, bộ replay và kết quả từ dữ liệu tổng hợp. Lượt gọi Jev thật cần quyền egress, ngân sách và phép đo đã được chủ dự án duyệt. Jev mặc định tắt.

## B · Kiểm kê giấy phép và tài nguyên khi nhập

- [ ] Lập inventory riêng cho agency-agents và danh mục skill local. Với mỗi mục ghi nguồn, phiên bản hoặc digest, giấy phép của skill, giấy phép tài nguyên kèm theo, và chỗ còn thiếu căn cứ.
- [ ] Phân loại quyền nhập nội bộ và quyền phân phối lại theo từng mục. Đưa các mục chưa rõ giấy phép hoặc có resource chưa xác minh vào danh sách cần quyết định. Ghi kết luận dưới dạng đề xuất khi bằng chứng chưa đủ.
- [ ] Chuẩn bị bộ ca nhập có thành công, giấy phép thiếu, resource thay đổi và skill kèm script. Oracle kiểm đủ provenance, resource closure và phạm vi approval. Fixture chỉ xử lý nội dung script như dữ liệu.

**Bàn giao.** Inventory O6, danh sách mục cần xác minh và fixture nhập. Chia sẻ inventory giấy phép với SP6. Approval nhập thật dùng policy và API skill đã ghim.

## C · Oracle vòng đời bài học và Conflict Review

- [ ] Lập bảng chuyển trạng thái theo actor, bằng chứng, điều kiện áp dụng và kết quả. Đánh dấu taxonomy hoặc quy tắc merge còn cần chốt theo §19.
- [ ] Viết ca đối chứng cho `agent_reported`, hai lời tự báo cáo và một proof `tool_observed` độc lập đủ điều kiện đi tiếp. Tách xác minh proof, kết quả Conflict Review và việc bài học được cấp ra thành các assertion riêng.
- [ ] Dựng cặp bài học mâu thuẫn trong cùng điều kiện và cặp khác điều kiện. Dựng ca gộp giữ lineage rồi thu hồi egress ở một nguồn. Ca egress dùng receiver giả để kiểm lần gửi kế tiếp chỉ chứa mục còn đủ quyền.

**Bàn giao.** Bảng quyết định §19 và fixture cho vòng đời, gộp và policy. Khi ghép runtime, nối oracle với entry point thật và bổ sung RED/GREEN, đối chứng, mutation và review độc lập.

## Bổ sung ngày 2026-12-19 · Đánh giá bài học tại máy

Áp dụng [đặc tả §12.4, §15 và §19](../specs/2026-10-30-super-brain2-system-design.md) và [đối chiếu TokenEconomizer](../../reviews/2026-12-19-tokeneconomizer-sp1-sp7.md). Trong khi SP4 còn mở, chỉ chuẩn bị dữ liệu tổng hợp độc lập cho phần này. Giữ nguyên candidate, seal và gate SP4. Đối chiếu bản ghim SP5 `28e101be` với đặc tả bổ sung trước khi ghép. Lưu digest mới riêng, không thay bằng chứng cũ.

Đường dẫn mới dưới đây là vị trí dự kiến trên nhánh tích hợp. Với từng phần, ghi RED theo oracle trước khi triển khai, rồi lưu GREEN, đối chứng, mutation, hồi quy liên quan và review độc lập trên bản tích hợp. Chạy lệnh từ gốc repo. Kết quả fixture không thay native receipt hay full gate.

### C1 · Từ tín hiệu môi trường tới ứng viên bài học

- [ ] Ghim thiết kế `docs/design/sp5-c-lesson-lifecycle-oracle.md` trên nhánh SP5. Tạo `tests/fixtures/sp5/environment_evidence.json` gồm task, nguồn đã xác minh, điều kiện, mục đích, loại lỗi, lần sửa, kết quả kiểm tra và lineage đã làm sạch. Dùng cặp runner sai → runner đúng và đối chứng test label sai → đổi label. Chỉ cặp đầu tạo ứng viên về runner. Không lưu chuỗi lệnh hay bí mật.
- [ ] Bổ sung RED vào `tests/domain/test_sp5_lesson_lifecycle.py` và `test_sp5_lesson_conflict_merge.py`. Kiểm retry, resume nhiều phiên cùng task chỉ tính một lần, đổi file không chứng minh độc lập, hai lời tự báo cáo không thành proof, khác OS hoặc phiên bản tách phạm vi, phản chứng cùng phạm vi quay lại review. Khi capture tắt hoặc nguồn bị thu hồi, không học thụ động.
- [ ] Tạo hàm thuần `derive_candidates(events: Sequence[LessonObservation]) -> tuple[LessonCandidate, ...]` trong `src/superbrain/domain/lessons/environment.py` với kiểu nội bộ ánh xạ từ fixture. Kiểm tra qua lifecycle thật khi tích hợp. Không sửa trạng thái từ điểm số. Overlap chưa giải quyết khi Jev tắt hoặc egress bị chặn phải giữ pending. Không phục hồi mục đã thu hồi khi replay.

### A1 · So lựa chọn hiện tại với điểm hữu ích

- [ ] Từ `docs/design/sp5-a-offline-eval-spec.md` tạo phiên bản corpus mới bên cạnh v1. Gán nhãn độc lập cho cơ hội, bằng chứng hữu ích và phản chứng. Tách task chưa từng được phục vụ, không có ứng viên đúng, repo mới và repo có lịch sử. Ghim trước thứ tự thời gian, cap, ngân sách, định nghĩa mẫu số và ngưỡng §19. Các hệ số của TokenEconomizer chỉ dùng để thử độ nhạy.
- [ ] Thêm RED trong `tests/domain/test_sp5_offline_eval.py`. Hai cơ hội hữu ích trong bốn cơ hội đánh giá được và một cơ hội thiếu dữ liệu cho tỷ lệ 2/4, thiếu 1. Khi không có cơ hội đánh giá được, trả `unknown`. Một ACK riêng lẻ không đổi tử số. Thêm dữ liệu tương lai không được thay thứ hạng quá khứ.
- [ ] Trong `src/superbrain/domain/selection/lesson_replay.py`, triển khai `compare_rankings(corpus: ReplayCorpus) -> ReplayReport` chỉ đọc. Ghi riêng xác nhận, độ cũ, phản chứng và tỷ lệ hữu ích theo revision. So baseline và phương án mới trên cùng tập đủ quyền, không thay Delivery, pin hay holdout. Tách lesson khỏi skill. Báo recall_at_cap, never_served_recall, gợi ý sai, chi phí context và số mục bắt buộc bị mất. Loại phương án mất mục bắt buộc hoặc vi phạm quyền.
- [ ] Chạy `uv run python -m pytest -q tests/domain/test_sp5_lesson_lifecycle.py tests/domain/test_sp5_lesson_conflict_merge.py tests/domain/test_sp5_offline_eval.py tests/domain/test_sp5_jev_policy.py`. Yêu cầu mọi ca đạt, không gọi Jev thật. Bàn giao corpus, nhãn, hai kết quả, digest và số thiếu cho SP6 A. Không bật xếp hạng mới sau replay.

## Điểm ghép và nghiệm thu

Ghim API selector/skill của SP3 và các seam bàn giao SP4 trước khi ghép provenance, lifecycle và accounting. Giữ nghiệm thu SP5 Windows theo thứ tự hiện hành. Nếu Jev tắt, báo `not_run` cho phép so sánh Jev ở M3. Khi MCP Windows được dùng để phát triển chính Super-brain2, ghi đủ mọi lượt thử tái sử dụng để SP6 xét mở nghiệm thu macOS/Linux. [Điều kiện mốc nội bộ Windows](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md)
