# 27 gói thực hiện và nghiệm thu sau SP7

[Kế hoạch chính và quy tắc](2027-01-02-post-sp7.md) · [Tra từng mã](2027-01-02-post-sp7-register.md)

Mỗi gói là một nhóm kiểm tra. Chia PR theo từng bất biến độc lập. Đường dẫn là điểm bắt đầu truy vết, không phải lệnh thay toàn bộ file. Lệnh pytest là tập hồi quy tối thiểu ban đầu, phải bổ sung ca trực tiếp cho mỗi mã và từng ý đánh số ở sổ. Một dòng trong gói chưa được xử lý thì ghi rõ lý do và trạng thái riêng. Không sửa khi điều kiện mở lại chưa xảy ra.

**Mẫu ca bắt buộc cho mỗi mã** — Trong biên bản ghi test_post7_<mã>_<biến_thể>, đầu vào gốc, thao tác, đầu ra quan sát, điều cấm, ca hợp lệ sát biên và nguồn yêu cầu. Đối với tài liệu hoặc quyết định, thay test bằng lệnh đối chiếu, nguồn và quyết định. Mỗi bước theo quy trình độc lập ở kế hoạch chính.

## W00 · P0 · Chốt số liệu, sửa hướng dẫn report

**Phạm vi** — G6.

**Truy vết** — [docs/runbooks/install.md](../../../docs/runbooks/install.md).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W00.md.
- [ ] Đối chiếu brain report --help với docs/runbooks/install.md dòng 192–211. Kiểm report, report sessions và report cost bằng profile operator giả lập. Giữ nguyên ranh giới quyền CLI. Đếm lại 283 dòng A–G và 69 ghi chú H trên mốc gốc.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Đối chiếu ba help và sáu ví dụ, thử trên kho tạm đúng vai trò. Sai profile phải bị từ chối, JSON phải đọc được. Bảng tổng hợp được tính từ dòng nguồn, có ngày và SHA.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_usage_report.py tests/integration/test_session_report.py tests/integration/test_cost_report.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W01 · P0 · Quyền riêng tư khi tắt thu

**Phạm vi** — F169, F174, F76.

**Truy vết** — [src/superbrain/composition/hook_entry.py](../../../src/superbrain/composition/hook_entry.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W01.md.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Gửi mốc A trước khi tắt, B khi tắt, C sau bật, kiểm cả hàng đợi và báo cáo. B không được nhập muộn theo hợp đồng đã duyệt. Tách dữ liệu tồn từ trước, không xóa hàng đợi để đạt test. Kiểm checkout khác.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_agent_capture.py tests/integration/test_capture_drain.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W02 · P0 · Bảo vệ dữ liệu và nguồn gốc

**Phạm vi** — F184, F189, F182.

**Truy vết** — [src/superbrain/application/_skill_promotion_eval.py](../../../src/superbrain/application/_skill_promotion_eval.py) · [src/superbrain/composition/init_entry.py](../../../src/superbrain/composition/init_entry.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W02.md.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Kiểm quyền ngay từ lúc tạo file trên Windows bằng dữ liệu giả, kiểm thư mục cha không tin cậy. Thiếu hoặc hỏng lineage không được coi là nguồn sạch. Nguồn hợp lệ vẫn qua đúng kênh duyệt.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_sp4_skill_promotion.py tests/integration/test_connect_harness.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W03 · P0 · Độ phủ quét riêng tư

**Phạm vi** — F96, F117, F118, F71, F72.

**Truy vết** — [src/superbrain/composition/doctor_entry.py](../../../src/superbrain/composition/doctor_entry.py) · [src/superbrain/application/privacy.py](../../../src/superbrain/application/privacy.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W03.md.
- [ ] Đọc các quyết định dừng của vùng trước. Chỗ đã chạm giới hạn chỉ lập phương án và biên bản BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Dựng 129 mục, đặt dấu kiểm giả ở mục cuối, log xoay và file không đọc được. Báo đủ phạm vi đã quét, bị bỏ qua, lỗi đọc. Không báo sạch nếu thiếu, không lộ nội dung. Dừng ở thiết kế khi chưa có quyết định.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_doctor_cli.py tests/integration/test_doctor_fix.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W04 · P0 · Đối soát sự kiện bị mất

**Phạm vi** — F30, F34, F40, F45, F73, F74, F129, F178, F185.

**Truy vết** — [src/superbrain/composition/hook_entry.py](../../../src/superbrain/composition/hook_entry.py) · [src/superbrain/application/capture_ingest.py](../../../src/superbrain/application/capture_ingest.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W04.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F129. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Đánh số sự kiện giả theo luồng. Thử tải thường, 32 hook đồng thời, quá hạn, hàng đợi hỏng, restart và gửi lại. Mỗi ID kết thúc ở đúng một nhóm nhận, từ chối có lý do, chờ hoặc mất đã báo. Chênh không giải thích bằng 0 trong tập kiểm soát.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_hook_deadline_gap.py tests/integration/test_capture_ack_and_crash_matrix.py tests/integration/test_capture_drain.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W05 · P0 · Khôi phục dữ liệu từ bản sao độc lập

**Phạm vi** — F220, F46, F196, F197.

**Truy vết** — [src/superbrain/composition/_backup.py](../../../src/superbrain/composition/_backup.py) · [src/superbrain/storage/_backup_verify.py](../../../src/superbrain/storage/_backup_verify.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W05.md.
- [ ] Đọc các quyết định dừng của vùng trước. Chỗ đã chạm giới hạn chỉ lập phương án và biên bản BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Kiểm cặp store và policy trên bản sao cô lập, thiếu một vế, manifest hỏng, hàng đợi cũ, thu hồi và cảnh báo bài hoạt động lại. Đo tuổi bản sao và thời gian phục hồi. Cần chủ chọn đích độc lập, mã hóa và lưu giữ trước khi áp dụng. Không sao chép dữ liệu thật.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_brain_backup.py tests/integration/test_recover.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W06 · P0 · Gián đoạn thay cấu hình và hoàn tác

**Phạm vi** — F175, F177, F183, F186, F188.

**Truy vết** — [src/superbrain/application/_review_apply_rollback.py](../../../src/superbrain/application/_review_apply_rollback.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W06.md.
- [ ] Đọc các quyết định dừng của vùng trước. Chỗ đã chạm giới hạn chỉ lập phương án và biên bản BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Tạo bảng cho từng biến thể gốc. Ngắt tại ranh giới thay file rồi khởi động lại trên fixture. So hash, quyền và file người dùng trước sau. Trạng thái chưa rõ phải có đường xử lý xác định và không ghi đè. Chỉ diễn tập giả lập khi chưa được duyệt.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_rollback_edges.py tests/integration/test_rollback_undoes_an_update.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W07 · P1 · Tính sống của daemon

**Phạm vi** — F200, F208, F209, F210, F211, F219, C6, C11.

**Truy vết** — [src/superbrain/core/_kernel_daemon.py](../../../src/superbrain/core/_kernel_daemon.py) · [src/superbrain/application/_owner_loop_queue.py](../../../src/superbrain/application/_owner_loop_queue.py) · [src/superbrain/composition/_autostart.py](../../../src/superbrain/composition/_autostart.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W07.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F219. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Mô phỏng thiếu tài nguyên, dừng trong lúc có yêu cầu, callback và doctor đang chạy. Mỗi yêu cầu có đúng một kết quả hoặc lỗi xác định trong hạn hiện hành, không bỏ luồng. Phân biệt stop chủ động với lỗi.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_kernel_daemon.py tests/integration/test_brain_autostart.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W08 · P1 · Độ tin cậy của luồng thu

**Phạm vi** — F38, F39, F41, F42, F44, F47, F48, F49, F50, F51, F52, F54, F132, F135, F142, C8.

**Truy vết** — [src/superbrain/application/capture_ingest.py](../../../src/superbrain/application/capture_ingest.py) · [src/superbrain/composition/capture_drain_entry.py](../../../src/superbrain/composition/capture_drain_entry.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W08.md.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Thử adapter thật trong fixture với cwd thiếu, phiên muộn, replay cũ, trùng ID, timestamp biên, stdout không đọc. Không nhận nhầm repo hoặc cộng hai lần. Đo riêng đường hook thật thay vì chỉ gọi ingest.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_capture_drain.py tests/integration/test_capture_mcp_coexistence.py tests/integration/test_failed_command_capture.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W09 · P1 · Doctor và nhật ký

**Phạm vi** — F9, F31, F32, F68, F75, F77, F78, F79, F80, F83, F84, F89, F94, F120, F121, F138, F215.

**Truy vết** — [src/superbrain/composition/doctor_entry.py](../../../src/superbrain/composition/doctor_entry.py) · [src/superbrain/composition/_doctor_sp2_eval.py](../../../src/superbrain/composition/_doctor_sp2_eval.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W09.md.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — So báo cáo online, offline, cache và quét mới. Ghi tuổi dữ liệu, trạng thái reused, thời gian, lý do thiếu và phân biệt lệch cấu hình người dùng. Kiểm mất kết nối giữa lúc ghi. Không suy diễn PASS khi thiếu phép đo.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_doctor_cli.py tests/integration/test_doctor_jobs.py tests/integration/test_doctor_sp2_probes.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W10 · P1 · Báo cáo sử dụng và kết quả

**Phạm vi** — F43, F105, F139, F140, F141, F148, F149, F164, F201.

**Truy vết** — [src/superbrain/application/usage_report.py](../../../src/superbrain/application/usage_report.py) · [src/superbrain/domain/usage_report.py](../../../src/superbrain/domain/usage_report.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W10.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F105, F149. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Một task có retry và hai session chỉ đếm một lần theo đúng mẫu số. Tách gợi ý, gửi, ACK, khai dùng, quan sát và kết quả. Kiểm thời gian biên, cắt trang, dữ liệu hỏng, task open có outcome. Không tự đóng handoff.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_usage_report.py tests/integration/test_sp3_skill_usage.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W11 · P1 · Đo lệnh lỗi và độ phủ

**Phạm vi** — F144, F145, F146, F147, F153, F154, F155, F156, F157, F158, F159, F160, F161.

**Truy vết** — [src/superbrain/application/session_report.py](../../../src/superbrain/application/session_report.py) · [src/superbrain/domain/session_report.py](../../../src/superbrain/domain/session_report.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W11.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F154. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — So fixture lỗi lặp, sửa file, exit 0, kết quả quá dài và thiếu call_ref. Tách phiên, nêu số bị cắt và dữ liệu thiếu, giữ nguyên lỗi do test chủ ý. Không suy ra test xanh từ exit 0.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_session_report.py tests/integration/test_failed_command_capture.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W12 · P1 · Đối soát token theo host

**Phạm vi** — F13, F166, F170, F176, F217.

**Truy vết** — [src/superbrain/application/cost_report.py](../../../src/superbrain/application/cost_report.py) · [src/superbrain/domain/cost_report.py](../../../src/superbrain/domain/cost_report.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W12.md.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Áp ma trận TE1 và TE2. Kiểm request trùng, hai lần thật, cache theo TTL, resume, subagent, từ chối và thiếu lượt cuối. Khớp từng trường đã có nguồn. Không cộng chéo host.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_cost_report.py tests/integration/test_claude_cost_report.py tests/integration/test_model_request_capture.py tests/integration/test_claude_usage_capture.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W13 · P1 · Chứng minh M3

**Phạm vi** — F213, F203, F87.

**Truy vết** — [src/superbrain/application/_lessons_feedback.py](../../../src/superbrain/application/_lessons_feedback.py) · [src/superbrain/application/_lessons_delivery.py](../../../src/superbrain/application/_lessons_delivery.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W13.md.
- [ ] Tách phép đo có thể chạy ngay khỏi phần cần host, quyết định hoặc quyền. Đánh dấu từng tiêu chí chưa chạy và dữ liệu cần có.
- [ ] **Tiêu chí riêng** — Ghi riêng ba bằng chứng thật còn thiếu theo phần M3. Không tạo thất bại giả. Mỗi kết luận phải trỏ tới lần cấp, kết quả và người kiểm độc lập.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_lesson_delivery.py tests/integration/test_lesson_feedback.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W14 · P1 · Dùng thật bốn host

**Phạm vi** — F218, F216, F151, F11.

**Truy vết** — [src/superbrain/composition/connect_entry.py](../../../src/superbrain/composition/connect_entry.py) · [src/superbrain/adapters/harness_config/opencode_plugin.py](../../../src/superbrain/adapters/harness_config/opencode_plugin.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W14.md.
- [ ] Tách phép đo có thể chạy ngay khỏi phần cần host, quyết định hoặc quyền. Đánh dấu từng tiêu chí chưa chạy và dữ liệu cần có.
- [ ] **Tiêu chí riêng** — Lập ma trận phiên bản, OS và chế độ. Chạy hai chiều trên checkout được phép, thử checkout âm, phiên bỏ dở và đóng bình thường. Ghi ACK, thời gian, dữ liệu thiếu và bước không được cấp quyền.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_opencode_and_antigravity_settings.py tests/integration/test_connect_harness.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W15 · P1 · Phạm vi, phục hồi và chia sẻ tri thức

**Phạm vi** — F53, F55, F58, F98, F103, F110, F111, F116, F122, F163, F187, F192, F193, F205, F206, F207.

**Truy vết** — [src/superbrain/composition/skill_entry.py](../../../src/superbrain/composition/skill_entry.py) · [src/superbrain/application/lessons.py](../../../src/superbrain/application/lessons.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W15.md.
- [ ] Đọc các quyết định dừng của vùng trước. Chỗ đã chạm giới hạn chỉ lập phương án và biên bản BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Đối chiếu từng biến thể gộp, gỡ, thu hồi, xuất và khôi phục theo phạm vi, revision và nguồn. Bản không đủ quyền không được cấp. Kiểm đủ tám điểm F207. Không xuất gói thật.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_skill_sharing.py tests/integration/test_lesson_store.py tests/integration/test_lesson_approvals.py tests/integration/test_public_bundle.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W16 · P1 · Nối host và quyền file

**Phạm vi** — F14, F64, F65, F67, F86, F101, F130, F131, F133, F134, F173, F179, F180, F181, F198.

**Truy vết** — [src/superbrain/composition/bootstrap_entry.py](../../../src/superbrain/composition/bootstrap_entry.py) · [src/superbrain/composition/connect_entry.py](../../../src/superbrain/composition/connect_entry.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W16.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F101. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Thử cài mới, chạy lại và bị ngắt trên fixture gồm hai checkout, khác ổ và chữ hoa. Giữ nguyên hook riêng, từ chối nơi không hỗ trợ trước khi ghi. Chỉ ra mục đã được SP7 xử lý bằng test hiện còn.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_connect_harness.py tests/integration/test_opencode_and_antigravity_settings.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W17 · P1 · Tiếp tục việc dở và ràng buộc

**Phạm vi** — F195, F199, F125.

**Truy vết** — [src/superbrain/application/_handoff_continue.py](../../../src/superbrain/application/_handoff_continue.py) · [src/superbrain/application/_handoff_prepare.py](../../../src/superbrain/application/_handoff_prepare.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W17.md.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Ngắt sau ACK, tiếp tục đúng task và revision, so ràng buộc, quyết định bị loại, lệnh thực tế. Checkout khác bị từ chối. Cùng khóa không tạo thêm hiệu ứng.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_resume_open_work.py tests/integration/test_handoff_lifecycle_and_takeover.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W18 · P2 · Chất lượng gợi ý

**Phạm vi** — F4, F10, F56, F57, F92, F93, F95, F97, F104, F112, F113, F114, F124.

**Truy vết** — [scripts/eval_selection.py](../../../scripts/eval_selection.py) · [src/superbrain/application/_lessons_delivery.py](../../../src/superbrain/application/_lessons_delivery.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W18.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F97. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Đo riêng skill và bài học với nhãn độc lập, tiếng Việt, tiếng Anh, truy vấn trống và không có đáp án. So sai phạm vi, độ phủ, top-k, byte và độ trễ với cùng dữ liệu trước sau. Không thay mặc định từ dữ liệu thử.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_lesson_delivery.py tests/integration/test_sp3_skill_delivery.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W19 · P2 · Tính nhất quán CLI và lọc

**Phạm vi** — F12, F70, F100, F102, F115, F126, F127, F162.

**Truy vết** — [src/superbrain/application/privacy.py](../../../src/superbrain/application/privacy.py) · [src/superbrain/composition/lesson_entry.py](../../../src/superbrain/composition/lesson_entry.py) · [src/superbrain/composition/skill_entry.py](../../../src/superbrain/composition/skill_entry.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W19.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F100, F162. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Kiểm CRLF, Unicode, dữ liệu dài, mẫu bí mật giả và ca sạch tương tự. Help và parser thống nhất, lỗi dễ hiểu, không đưa nội dung nhạy cảm ra terminal.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_lesson_approvals.py tests/integration/test_skill_catalog.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W20 · P2 · Kho và vòng đời tiến trình

**Phạm vi** — F25, F26, F59, F66, F119, F204.

**Truy vết** — [src/superbrain/storage/backup.py](../../../src/superbrain/storage/backup.py) · [src/superbrain/core/_kernel_daemon.py](../../../src/superbrain/core/_kernel_daemon.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W20.md.
- [ ] Vùng của các mã sau đã qua mốc dừng hoặc sổ gốc yêu cầu hỏi trước: F119. Với chúng chỉ trình phương án và ghi BLOCKED_OWNER cho tới khi chủ quyết định.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Đối chiếu từng ranh giới phiên bản, dọn tài nguyên, thư mục bị giữ và deadline trên kho giả. Có số đo trước sau và kết luận riêng cho từng dòng. Không tăng phiên bản chỉ để tạo test.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_recover.py tests/integration/test_kernel_daemon.py tests/integration/test_brain_backup.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W21 · P2 · Hiệu năng và CI

**Phạm vi** — B2, B3, B4, B5, B6, B7, C1, C2, C3, C4, C5, C7, C9, C13, F212, G2, G3, G4.

**Truy vết** — [scripts/gate.py](../../../scripts/gate.py) · [.github/workflows/ci.yml](../../../.github/workflows/ci.yml).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W21.md.
- [ ] Chốt ca đối chứng độc lập trước thay đổi. Lưu kết quả gốc. Với lỗi đã xác nhận thực hiện RED → GREEN → mutation trên kho thử, không sửa dựa vào tóm tắt.
- [ ] **Tiêu chí riêng** — Đối chiếu log gốc và đúng test từng mã với OS, phiên bản, shard, tải và thời gian. Chạy lại xanh không đóng lỗi ngẫu nhiên. B4 báo riêng mục tiêu dưới 300 giây, B6 cần số đo trước quyết định đổi ngôn ngữ.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_sp4_remed_d_m2.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W22 · P2 · Đối soát lịch sử và tài liệu

**Phạm vi** — A6, A7, G1, G5.

**Truy vết** — [docs/deferred-work.md](../../../docs/deferred-work.md).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W22.md.
- [ ] Tách phép đo có thể chạy ngay khỏi phần cần host, quyết định hoặc quyền. Đánh dấu từng tiêu chí chưa chạy và dữ liệu cần có.
- [ ] **Tiêu chí riêng** — Kiểm Git và nguồn cũ trước khi xếp lại 69 mã H. A7 chỉ kiểm kê, không dọn. G1 cần cặp mẫu khớp toàn từ và chuỗi con. Mỗi dòng có kết luận, link và người phụ trách.
- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W23 · P2 · Nghiệm thu ngoài Windows

**Phạm vi** — E1, E2, E3, E4, E5, E6, E9, F27, F37, F61, F99.

**Truy vết** — [src/superbrain/composition/review_web_entry.py](../../../src/superbrain/composition/review_web_entry.py) · [src/superbrain/adapters/harness/host_version.py](../../../src/superbrain/adapters/harness/host_version.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W23.md.
- [ ] Tách phép đo có thể chạy ngay khỏi phần cần host, quyết định hoặc quyền. Đánh dấu từng tiêu chí chưa chạy và dữ liệu cần có.
- [ ] **Tiêu chí riêng** — Chia O9, O12, tìm host, liên kết và thời gian thành ca riêng. Có bằng chứng máy thật theo nền tảng, ca từ chối an toàn và quyền phù hợp. Không nới chốt để đạt.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_sp4_remed_a_o9_daemon.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W24 · P3 · Tự xác minh bài học

**Phạm vi** — F15, F22.

**Truy vết** — [src/superbrain/application/capture_ingest.py](../../../src/superbrain/application/capture_ingest.py) · [src/superbrain/domain/lessons/observed_fixes.py](../../../src/superbrain/domain/lessons/observed_fixes.py).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W24.md.
- [ ] Tách phép đo có thể chạy ngay khỏi phần cần host, quyết định hoặc quyền. Đánh dấu từng tiêu chí chưa chạy và dữ liệu cần có.
- [ ] **Tiêu chí riêng** — Chỉ mở khi chủ thay quyết định. Cần đúng host và cấu hình, lệnh đơn, kết quả cuối, cùng điều kiện, không gap và không tái đếm replay. Thiếu bất kỳ điều kiện nào không được nâng mức xác minh.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_lesson_evidence.py tests/integration/test_lesson_approvals.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W25 · P3 · Đo lợi ích có đối chứng

**Phạm vi** — F3, F7.

**Truy vết** — [docs/superpowers/specs/2026-10-30-super-brain2-system-design.md](../../../docs/superpowers/specs/2026-10-30-super-brain2-system-design.md).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W25.md.
- [ ] Tách phép đo có thể chạy ngay khỏi phần cần host, quyết định hoặc quyền. Đánh dấu từng tiêu chí chưa chạy và dữ liệu cần có.
- [ ] **Tiêu chí riêng** — Jev và holdout bài học cần quyết định riêng. Chốt trước nhóm, chỉ tiêu, chi phí và ngưỡng. Chưa bật ghi not_run. Không áp holdout cho skill.
- [ ] Chạy hồi quy sau cùng và lưu kết quả từng ca. Yêu cầu exit 0, không bỏ qua ca áp dụng.

~~~powershell
uv run --locked pytest -q tests/integration/test_usage_report.py
~~~

- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.

## W26 · P3 · Phạm vi phát hành và mở rộng

**Phạm vi** — F2, F5, F6, F8, E8.

**Truy vết** — [docs/runbooks/install.md](../../../docs/runbooks/install.md) · [docs/runbooks/publish-skills.md](../../../docs/runbooks/publish-skills.md).

- [ ] Đọc từng dòng nguồn, phân rã các biến thể, ghi điều kiện mở lại và số vòng cũ vào docs/reviews/post-sp7/W26.md.
- [ ] Tách phép đo có thể chạy ngay khỏi phần cần host, quyết định hoặc quyền. Đánh dấu từng tiêu chí chưa chạy và dữ liệu cần có.
- [ ] **Tiêu chí riêng** — Mỗi lựa chọn có quyết định riêng về giấy phép, nhiều người dùng, index, kênh phát hành hoặc Cursor. Nếu mở, lập đặc tả và thử cài sạch, gỡ và giới hạn quyền trước phát hành.
- [ ] Đối chiếu từng mã với bằng chứng, biên bản review độc lập và cổng chung. Ghi SHA, kết luận và việc còn mở. Tách commit khi có thay đổi được phép.
