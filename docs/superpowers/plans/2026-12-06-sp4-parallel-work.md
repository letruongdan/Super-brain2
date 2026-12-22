# SP4 · Công việc có thể làm song song

Mục tiêu là hoàn thiện bằng chứng O9 và chuẩn bị test cho rà soát và thăng hạng skill trong lúc SP3 tiếp tục. Ba luồng dưới đây có thể bắt đầu cùng lúc.

**Nguồn và baseline.** Ghim SP4-0 tại `33f017f`, dựa trên SP2 tích hợp tại `bd4ef4b`. Phạm vi sản phẩm, thứ tự SP4-0 đến SP4-6 và các quyết định §19 nằm trong [kế hoạch SP4](2026-12-05-sp4-review-promotion.md) và [đặc tả](../specs/2026-10-30-super-brain2-system-design.md), mục 8.7, 8.10, 15, 17.3 và 19.

**Cách chia việc.** A sở hữu probe và test hồ sơ host. B sở hữu fixture đầu vào và fallback. C sở hữu bộ ca thăng hạng và biến thể. Mỗi luồng có worktree riêng. B dùng runner giả hoặc fixture của A để kiểm payload và số lần gọi. C dùng repo, skill và approval tổng hợp. Phần schema, migration, storage và daemon tích hợp do một đầu mối điều phối khi có baseline SP3 đã nghiệm thu.

## A · Củng cố O9 trên Windows

- [ ] Dùng cây tiến trình thử nghiệm có worker con. Ghi PID và thời điểm tạo trước deadline, quan sát trực tiếp trạng thái của cả cây sau timeout. Có ca dương cleanup hoàn tất và một ca đối chứng mà worker còn sống phải làm probe thất bại. Lưu RED nếu mã đang chấp nhận cleanup chỉ dựa trên trạng thái timeout.
- [ ] Sửa tiêu chí `deadline_cleanup` ở `scripts/probe_o9_hosts.py` và phần runner liên quan nếu cần. Chỉ ghi nhận cleanup đạt khi đã xác nhận cây tiến trình thoát. Kiểm cả khởi chạy hợp lệ và **0 spawn** khi receipt thiếu, hết hạn theo cấu hình hoặc fingerprint đổi.
- [ ] Chạy `python -m pytest -q tests/integration/test_sp4_review_host_profile.py` trên Windows với Python 3.11 và 3.14. Lưu GREEN và mutation ở checkout riêng, ví dụ bỏ xử lý tiến trình con. Reviewer kiểm mutation trượt đúng assertion.
- [ ] Đo lại hồ sơ native trong phạm vi host và tài khoản đã được duyệt. Ghi cùng SHA hoặc build artifact đã ghim, phiên bản host, OS, digest cấu hình, người nhận, kênh quan sát và kết quả từng probe. Lưu verdict riêng của từng hồ sơ và giữ biên bản fixture riêng.

**Bàn giao.** Test cleanup, RED/GREEN/mutation và bảng verdict. Native receipt chỉ dùng cho đúng build và hồ sơ đã đo. Những hồ sơ còn `unknown` hoặc `unsupported` vẫn cung cấp ca fallback.

## B · Fixture provenance và fallback

- [ ] Chuẩn bị ba bộ dữ liệu có byte kỳ vọng. Bộ thứ nhất gửi lại cho người nhận khớp đầy đủ. Bộ thứ hai có quyền gửi cho đích mới trên đúng repo, với một mục đủ quyền và một mục bị loại vì lineage. Bộ thứ ba có đích chưa xác minh hoặc không còn mục hợp lệ.
- [ ] Tạo các biến thể sai task/session/binding, đổi account trong cùng phiên, sai digest, Event đến sau lần gọi model cuối, lần gửi lỗi, và mục chỉ có trong kho local. Đo byte tại runner giả. Assertion giữ mục hợp lệ và kiểm rằng ref nội bộ, lineage, receipt và dữ liệu lọt qua trường dẫn xuất vắng khỏi payload và log.
- [ ] Thay lần lượt quyền đọc, quarantine, fingerprint, trạng thái phiên, skill do agent vừa ghi và cờ repo giữa lúc chuẩn bị và lúc gửi. Lặp ở retry. Ca bị chặn phải có **0 invocation**. Ca hợp lệ phải gửi đúng byte.
- [ ] Chuẩn bị oracle cho fallback. `skill_review_pending` trả ref đúng binding còn quyền đọc. Khi `manual_submission` tắt, `blocked_by_policy` thiếu trường `material_refs` và không hướng dẫn agent ghi skill.

**Bàn giao.** Fixture và bảng oracle có byte kỳ vọng, số invocation, mã fallback và đối chứng dương. Khi ghép, dùng lại ở `tests/integration/test_sp4_review_input.py` và các ca fallback của SP4-3. Lần chạy fixture ghi phạm vi fixture.

## C · Bộ ca thăng hạng và biến thể

- [ ] Dựng repo X/Y, hai skill trong một lô và một pin có sẵn ở X. Ghi trạng thái kỳ vọng cho scope, full ref, resource closure, owner head, pin và quyền đọc evidence trước và sau approval.
- [ ] Dựng ca đổi epoch, resource digest hoặc head sau ký, policy đổi, signer bị thu hồi, nội dung riêng và resource bị quarantine. Khi một mục sai, cả hai mục giữ nguyên. Ca dương kiểm Y bị từ chối trước duyệt và đọc được nội dung sau thăng hạng, evidence nguồn vẫn được kiểm quyền riêng và pin X giữ nguyên.
- [ ] Tách ca gộp biến thể khỏi duyệt lô. Oracle kiểm diff với cả hai nguồn và hợp lineage. Cả hai biến thể, pin và mặc định giữ nguyên trước duyệt. Dùng tham số cho các ca sát ngưỡng `default` và `dormant` đến khi giá trị được chốt theo §19.

**Bàn giao.** Bộ dữ liệu, bảng trạng thái trước/sau và assertion để nối vào `tests/integration/test_sp4_skill_promotion.py`. Approval và transaction thật được kiểm trong SP4-4.

## Điểm ghép và nghiệm thu

Mở SP4-1 sau khi có giao diện SP3 đã nghiệm thu và đã khóa các quyết định §19 liên quan. Ghim SHA tích hợp, schema digest, phiên bản hai kho, biên bản và seal. Sau SP4-1 đến SP4-4, M2 dùng harness thật và cần `ReadAck` khớp lần cấp theo `Delivery`. SP4-6 giữ yêu cầu reviewer độc lập, đủ inventory, JUnit và seal trên một SHA sạch. [Kế hoạch SP4](2026-12-05-sp4-review-promotion.md)
