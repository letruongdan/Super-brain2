# Báo cáo review độc lập SP3-0

**Ngày review** · 27/11/2026  
**Kết luận** · Yêu cầu sửa trước khi duyệt thiết kế hoặc mở SP3-1. Có **3 phát hiện P1** và **3 phát hiện P2**.

## Phạm vi và mốc tham chiếu

Review tĩnh plan SP3, hồ sơ O11 và §19, ma trận restore/crash, hai fixture JSON và các điểm nối SP2. Tài liệu được lấy từ worktree `sp3_skill_loop` tại `5f73a0a1922eca8eefa4b2b8544dd554a0327984`, gồm các bản nháp chưa commit. Đối chiếu theo system design rev 22 và chính sách full gate của plan tổng. SP3 chưa có thay đổi triển khai trong `src/`, `tests/`, `schemas/` hoặc `scripts/` của worktree được review. [Plan SP3](../superpowers/plans/2026-11-26-sp3-skill-loop.md) · [System design](../superpowers/specs/2026-10-30-super-brain2-system-design.md) · [Hồ sơ O11](../notes/2026-11-26-sp3-o11.md) · [Ghi chú tự rà](2026-11-26-sp3-0-pre-review-note.md)

## Phát hiện

### F1 · P1 · Hiệu lực quarantine sau restore policy mâu thuẫn với §5.7

R6 giữ toàn bộ quarantine phát sinh sau thời điểm backup. §5.7 cho phép một lần restore policy đã duyệt gỡ quarantine được nêu trong preview. Việc tăng `trust_generation` vô hiệu hóa approval cũ. Quy tắc đó không quyết định quarantine nào còn hiệu lực. [Ma trận R6](../design/sp3-restore-and-crash-matrix.md#1-ma-trận-restore-đa-kho--epoch-sp3-2-ca-20-số-83-84-96) · [System design §5.7](../superpowers/specs/2026-10-30-super-brain2-system-design.md#57-backup-và-restore)

- **Bất biến · Lens 2, 6, 11.** Lần đọc đầu tiên và replay phải áp đúng policy hiện hành sau restore, kể cả khi chưa chạy job đối soát.
- **Sửa và kiểm lại.** Tách quarantine có thể được gỡ qua restore đã duyệt khỏi tombstone phải được giữ. Kiểm restore riêng từng kho, cả hai thứ tự khi restore hai kho, rồi kiểm đọc tường minh và nạp theo Delivery với trạng thái policy sau restore.

### F2 · P1 · Pin cũ có thể có hiệu lực trở lại khi mất kho sống

R5 chỉ mô tả trạng thái chưa ghim nếu snapshot thiếu pin hợp lệ. Snapshot chứa cả pin và revision vẫn thỏa điều kiện giữ pin theo câu chữ hiện tại. §8.8 quy định repo ở trạng thái chưa ghim khi không còn kho sống để đối chiếu. [Ma trận R5](../design/sp3-restore-and-crash-matrix.md#1-ma-trận-restore-đa-kho--epoch-sp3-2-ca-20-số-83-84-96) · [System design §8.8](../superpowers/specs/2026-10-30-super-brain2-system-design.md#88-nhóm-skill-phiên-bản-biến-thể-và-ghim)

- **Bất biến · Lens 2, 11.** Restore thiếu kho sống đưa repo về trạng thái chưa ghim.
- **Sửa và kiểm lại.** Đồng bộ ma trận và quy tắc pin trong hồ sơ O11. Thêm ca snapshot có pin hợp lệ, có dấu mất pin cũ, và restore lặp. Kiểm `prepare_task` và nạp theo Delivery sau khi công bố snapshot.

### F3 · P1 · Giao thức O11 phụ thuộc tính năng sẽ triển khai sau O11

O11a đếm lần gọi `submit_episode` có `skill_draft` hoặc `skill_patch`, trong khi schema SP2 chưa nhận chúng. O11b dùng skill viết sẵn và đặt trường `read_ack` cho Delivery skill, vốn thuộc SP3-4/5. Ngay cả khi có quyền chạy host, giao thức chưa có đường tạo các quan sát đó trước khi mở SP3-1. [Giao thức O11](../notes/2026-11-26-sp3-o11.md#2-giao-thức-thực-nghiệm-o11-và-trạng-thái-hiện-tại-sp3-0-mục-14) · [Fixture O11](../notes/sp3-0-fixtures/o11-protocol-fixtures.json) · [Schema MCP v2](../../schemas/mcp-tools-v2.json)

- **Bất biến · Lens 10.** Phép đo tiền triển khai phải chạy được trên baseline đã ghim và mỗi kết luận phải dựa trên tín hiệu đã quan sát.
- **Sửa và kiểm lại.** Chốt đường thử chạy được trước SP3-1, phân biệt lần thử ghi và ghi thành công. Dùng nội dung do harness thứ nhất tạo cho lượt thử với harness thứ hai ở X và Y. Ghi riêng việc nhận nội dung, khai áp dụng và hành vi quan sát. Chỉ ghi `ReadAck` khi có đúng giao thức xác nhận. Giữ lượt không có cơ hội và lượt có cơ hội nhưng bỏ lỡ.

### F4 · P2 · Hình dạng wire khi tắt manual_submission chưa thống nhất

Nhánh `not_stored_policy` trong schema đề xuất và fixture dương mang `episode_id`, `evidence_ids` và `candidate_lesson_id`. §8.11 và plan SP3-3 quy định nhánh này chỉ có `skill_status`. [Đề xuất schema SP3-0](../notes/2026-11-26-sp3-o11.md#36-đặc-tả-schema-wire-canonical-mcp-tools-v2json-cho-sp3-1-proposed_pending_review) · [Fixture wire](../notes/sp3-0-fixtures/o11-protocol-fixtures.json) · [System design §8.11](../superpowers/specs/2026-10-30-super-brain2-system-design.md#811-phân-phối-skill)

- **Bất biến · Lens 7, 11.** Nhánh bị chặn theo policy có đúng một hình dạng wire và replay giữ kết quả đã cam kết.
- **Sửa và kiểm lại.** Đồng bộ schema, fixture và oracle theo §8.11. Kiểm draft, patch và pin, kể cả retry cùng khóa sau khi đổi cờ và ca từ chối payload chứa trường thừa.

### F5 · P2 · Trạng thái và binding chưa quyết định duy nhất kết quả đọc

Bảng vẫn để ngỏ đọc tường minh revision `dormant`. Với Delivery hợp lệ và revision `revoked`, bảng cho phép `not_found` dù ca 86 yêu cầu `redacted`. Các lựa chọn này ảnh hưởng khả năng khóa schema và assertion cho fresh path lẫn replay. [Bảng trạng thái](../notes/2026-11-26-sp3-o11.md#32-bảng-trạng-thái-đầy-đủ-của-một-skill-revision-spec_locked--proposed_pending_review) · [Các ca nghiệm thu](../superpowers/specs/2026-10-30-super-brain2-system-design.md#20-tình-huống-nghiệm-thu-bắt-buộc-cho-sp1)

- **Bất biến · Lens 4, 6, 11.** Cùng binding và cùng trạng thái hiện hành cho cùng kết quả ở lần đọc đầu và replay.
- **Sửa và kiểm lại.** Chốt bảng cho sai binding hoặc ref ngoài Delivery, pin đã đổi, revocation, quarantine và `dormant`. Kiểm đọc tường minh, Delivery hợp lệ và replay. Với kết quả từ chối, xác nhận nội dung CAS chưa được đọc.

### F6 · P2 · Oracle O5 cho phép kết quả rỗng qua các ca giới hạn

`q09-o5-top10-cap` chỉ kiểm trần 10. `q10-tight-budget` kiểm mục không bị cắt đôi. Cả hai để `must_include` rỗng, nên kết quả rỗng vượt qua các assertion này. Corpus chỉ chứa skill dù tham số mô tả ngân sách chung có lesson. [Corpus O5](../notes/sp3-0-fixtures/o5-selector-corpus.json)

- **Bất biến · Lens 10.** Oracle phải chứng minh selector vừa giữ ứng viên hợp lệ, vừa loại ứng viên vượt giới hạn.
- **Sửa và kiểm lại.** Ghim kết quả dương cho trần 10 với hơn 10 ứng viên đủ điều kiện. Thêm ca ngân sách vừa đủ và thiếu một đơn vị, gồm skill và lesson dùng chung ngân sách. Kiểm cả trần ứng viên trước khi chấm điểm.

## Trạng thái bằng chứng

- O11a, O11b và O11c vẫn là `not_run`. Quyền chạy host và phạm vi mẫu công việc vẫn là điều kiện mở lượt đo theo hồ sơ.
- Hồ sơ ghi `6cba78a95c3a22cbdec5997e479f4cdbf659fb08` cho SP2-5. Tại lượt review, đầu nhánh quan sát được là `ab2c488307d5397e752a01c14e6da9abedfbc94c`. Baseline tích hợp cuối của SP2, reseal và tình trạng M1 cần được xác nhận bằng receipt đúng SHA trước khi khóa plan SP3.
- Bằng chứng của lượt này gồm đối chiếu tài liệu, đọc schema và mã ở mốc tham chiếu, kiểm cấu trúc fixture JSON và trạng thái Git. Chưa chạy host, test sản phẩm hoặc full gate.
