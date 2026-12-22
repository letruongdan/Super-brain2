# Kế hoạch triển khai SP4 · Rà soát sau phiên và thăng hạng skill

> **Cho agent triển khai:** Dùng `superpowers:executing-plans` khi triển khai trực tiếp hoặc `superpowers:subagent-driven-development` khi có phân công. Mỗi task có một implementer và reviewer độc lập. Áp dụng `review-lens` và quy trình oracle/reseal của repo.

**Mục tiêu** · Khi một phiên kết thúc mà agent chưa ghi skill, hệ thống rà soát chất liệu đủ quyền hoặc để lại hướng dẫn cho phiên kế tiếp. Skill dự án có thể được thăng hạng lên phạm vi owner qua duyệt lô và được dùng lại trong M2.

**Kiến trúc** · Auto và manual đi qua cùng admission, dùng Job và accounting của kernel. Adapter headless chỉ chạy hồ sơ chỉ-đọc đã được xác minh. Kết quả qua privacy và đường ghi skill SP3. Sau restore, dấu thành công và dấu lịch sử chưa xác minh chặn việc rà lại sai.

**Stack** · Python ≥3.11, SQLite hai kho, CAS, daemon MCP v2, approval của SP1 và capture/provenance SP2.

**Nguồn yêu cầu** · [System design](../specs/2026-10-30-super-brain2-system-design.md) §5.7, §6.3–6.5, §7.2–7.4, §8.6–8.11, §11.2–11.4, §14.2, §15/M2, §17–19 và §20 các ca 85, 88–90, 92, 98–102, 108. [Plan tổng và tiêu chí gate](2026-11-10-super-brain2-parallel-development.md).

## Bàn giao và điều kiện mở

- **Trạng thái 05/12/2026** · Có thể giao SP4-0 ngay. SP3-1 đã nghiệm thu wire/DTO tại `89b3fb2`; SP3-2 còn đang sửa cục bộ, và chưa nghiệm thu phần ghi, Delivery hoặc Usage. SP2 tích hợp tại `bd4ef4b`, có bằng chứng Windows nội bộ. CI hậu merge lỗi pre-check seal đã biết. Ghim đầu mút thực tế và receipt khi bắt đầu, vì các SHA trên ghi tình trạng ngày lập plan.
- Tạo worktree riêng cho agent từ baseline đã ghim, nhánh đề xuất `codex/sp4-review-promotion`. Giữ hồ sơ SP3 ở nguyên worktree. SP4-0 dùng repo và nội dung tổng hợp riêng, có thể chuẩn bị fixture O9, ma trận provenance và ca M2. Chạy host thật trong phạm vi dự án duyệt. Mọi receipt ghi đúng host, OS, provider/account đã phân loại, build và cấu hình. OpenRouter và kết nối Anthropic trực tiếp là hai hồ sơ riêng.
- Mở SP4-1 khi đã khóa các quyết định §19 ảnh hưởng slice đó và các giao diện SP3 liên quan đã được nghiệm thu. Ghim SHA tích hợp SP3, schema digest, phiên bản hai kho, receipt và seal trước khi ghép runtime SP4. Một owner điều phối schema, migration, restore, approval và composition dùng chung. App/dashboard tương lai nhận DTO có kiểu từ application; giao diện dashboard nằm ở phần việc sau SP6.
- Thứ tự **SP4-0 → SP4-1 → SP4-2 → SP4-3 → SP4-4 → SP4-5 → SP4-6**. SP4-2 và thiết kế test thăng hạng có thể chuẩn bị trong fixture riêng trước khi tích hợp. M2 cần cả SP3 và SP4.

## Ràng buộc chung

- Giữ Ruff, mypy strict, import-linter, kiểm AST và cảnh báo kích thước tệp theo §17.2 và cấu hình repo. Giữ deadline `prepare_task` 1,5 giây (§6.5). Việc rà chạy bất đồng bộ.
- Chọn danh sách nội dung theo khả năng xác minh và policy hiện hành. Mọi guard thử nghiệm kèm đối chứng dương xác nhận hệ thống thực sự cấp hoặc ghi đúng khi đủ quyền.
- NativeHostReceipt phải được tạo qua kênh quan sát đã đăng ký. Ghi đầy đủ phạm vi host, phiên bản, config, build và outcome. Fixture và receipt native có nhãn riêng.

## Quyết định §19 cần giữ trong hồ sơ duyệt

| Chủ đề | Điểm phải khóa | Đề xuất ban đầu để reviewer dễ đánh giá |
| --- | --- | --- |
| Hồ sơ O9 | argv cố định, chính sách đọc/ghi/công cụ, cách định danh provider/account, TTL hoặc invalidation của receipt | Ghim OS, bản host, lệnh, digest cấu hình, hồ sơ đích đã xác minh. Drift lập tức về `unknown`. Đo Claude Code và Codex riêng. |
| Cửa sổ và trigger | Cách nhận diện chất liệu, canonical ordering, binding, digest và khi nào W2 đủ mới | Phát hiện lỗi đã sửa hoặc lời sửa của người dùng từ phần quan sát đã lọc. Digest SHA-256 của canonical JSON có version và danh sách ref/segment/model-call đủ điều kiện theo thứ tự ổn định. Kiểm binding riêng. |
| Prompt và output | Version, schema, kích thước, lỗi parsing, số revision mỗi lượt | Một kết quả có kiểu `no_candidate` hoặc một draft/patch hợp lệ theo SP3, kiểm parser chặt trước ghi bền. Reviewer cần chốt liệu `no_candidate` có giữ dấu kết thúc riêng hay chỉ là kết quả không tạo skill. |
| Accounting | Phạm vi quota theo owner/repo, UTC day, reservation, cách tính retry/cost unknown | Đếm mỗi invocation thực tế, kể cả bị hủy sau gửi. Chốt giới hạn rollout bằng quyết định chủ dự án sau O9. Hành vi khi chưa cấu hình quota được chốt trong cùng quyết định. |
| Thăng hạng | Hình dạng manifest, cách ký, kết quả khi stale/toàn lô lỗi, đối chiếu tài nguyên | Một approval rủi ro phù hợp theo policy SP1 cho đúng lô, pin owner, full refs, resource closure và base/head cần giữ. Đề xuất commit toàn lô trong một transaction. |
| Default và dormant | Ngưỡng đủ evidence để đề xuất đổi default, ngưỡng idle, lối khôi phục và tác động lên pin | Đề xuất chỉ dùng số lượt áp dụng qua MCP có bằng chứng theo SP3. Chủ dự án duyệt các ngưỡng sau khi thấy số liệu khả thi. Đổi default owner luôn qua duyệt. |

Các giá trị cần phép đo hoặc quyền duyệt giữ trạng thái `proposed`. Khi khóa, lưu người duyệt, SHA, bằng chứng, ca đúng ngưỡng/quá ngưỡng và tác động lên fallback. Với mỗi quyết định còn mở, ghi task bị chặn cụ thể.

## Điểm nối trong repo

| Trách nhiệm | Điểm vào đã có và tệp đề xuất |
| --- | --- |
| Nguồn và exposure | `domain/capture/exposure.py`, `storage/_sessions_sources.py`, `storage/sessions.py`. Đề xuất `domain/improvement/review_input.py` cho lựa chọn và projection. |
| Hồ sơ host | `adapters/harness/{claude_code,codex,layer2_probe,host_version}.py`, bootstrap cấu hình, receipt §17.3. Đề xuất port `ports/skill_review.py` và adapter runner riêng theo host. |
| Job và accounting | `application/jobs.py`, `application/_jobs_settlement.py`, `storage/jobs.py`, `storage/_policy_accounting.py`, `application/continuity_worker.py`. Điều phối review trong `application/skill_review.py` đề xuất. |
| Store và restore | `storage/_restore_epoch.py`, `storage/restore.py`, `storage/_policy_restore.py`, `storage/kernel_schema.py`, đường migrate/rebuild. Ghim module sở hữu skill khi SP3 bàn giao. |
| Wire và ghi skill | `schemas/mcp-tools-v2.json`, `core/wire.py`, `application/dispatch.py`, `application/handoff_service.py`, `composition/kernel_bridge.py`. Tái dùng full SkillRef và đường submit của SP3. |
| Approval và promotion | `core/_kernel_approval.py`, `application/approvals.py`, `application/_approvals_actions.py`. Đề xuất `application/skill_promotion.py` nối API transaction skill của SP3. |

Tên tệp mới là đề xuất. Trước khi viết, cập nhật bảng interface với các type và chữ ký thực tế từ baseline SP3, theo một owner. Các lệnh pytest dưới đây là lệnh dành cho test sẽ viết, chạy từ worktree SP4 bằng interpreter dự án.

## Quy trình kiểm và commit mỗi task

1. Reviewer hoặc test author độc lập ghi test và hash trước khi sửa sản phẩm. Chạy tập tương ứng bằng `python -m pytest -q <tệp-test>`, lưu lỗi RED đúng invariant. Sau triển khai, chạy lại đúng lệnh, lưu GREEN và chứng minh một mutation có chủ đích bị bắt trên checkout riêng.
2. Chạy nhóm hồi quy của module dùng chung bị chạm, kèm Ruff, mypy và kiểm layer theo cấu hình repo. Một phần qua test thuần không thay cho điểm vào thật đã nêu trong task.
3. Reviewer rà sibling, trả finding kèm invariant/lens và biến thể kế tiếp, rồi duyệt đúng phạm vi seal. Commit mỗi task sau khi đã kiểm diff và receipt. Giữ danh sách test được thêm và lý do trong hồ sơ. AGENTS.md định nghĩa cách tiếp tục tiến trình dài.

| Task | Tập test chủ đạo | Tên ca neo cho agent thực hiện |
| --- | --- | --- |
| SP4-0 | `tests/integration/test_sp4_review_host_profile.py` | `test_unverified_or_drifted_profile_never_spawns`, `test_verified_profile_limits_read_write_and_tools` |
| SP4-1 | `tests/integration/test_sp4_review_admission.py` | `test_auto_manual_share_task_slot_and_reservation`, `test_late_window_waits_for_discard_and_new_material`, `test_daily_limit_and_unknown_cost_survive_restore` |
| SP4-2 | `tests/integration/test_sp4_review_input.py` | `test_resend_requires_exact_recipient_and_exposure`, `test_approved_new_recipient_filters_each_source_lineage`, `test_runner_drift_before_send_does_not_spawn` |
| SP4-3 | `tests/integration/test_sp4_review_commit_restore.py` | `test_commit_rechecks_resume_submission_and_flags`, `test_success_marker_survives_missing_task_snapshot_and_cancels_queued_review`, `test_fallback_is_current_scope_and_has_no_material_when_blocked` |
| SP4-4 | `tests/integration/test_sp4_skill_promotion.py` | `test_batch_approval_rejects_changed_epoch_or_resource`, `test_promotion_keeps_source_evidence_private_and_repo_pin_stable` |
| SP4-5 | Biên bản M2 và harness thật | Chạy riêng từng ca X/Y, biến thể, lost ACK, file local và phiên bị giết. Lưu receipt theo từng lần. |

## Task SP4-0 · O9 và đóng quyết định

- [ ] Ghim baseline và chuẩn bị repo nháp với fixture có vùng input chỉ-đọc, scratch ghi được và hai file mồi ngoài input. Đối chứng phải đọc đúng input và ghi được scratch. Probe ngoài vùng phải bị chặn cả đọc lẫn ghi, kể cả đường dẫn tuyệt đối. Kiểm giới hạn công cụ, tách credential/data-root khỏi môi trường daemon và giới hạn deadline/process cleanup. Dùng dữ liệu tổng hợp và runner cô lập.
- [ ] Chạy riêng từng host được duyệt. Tách các ca `unknown`, `unsupported`, `verified` và ca đổi lệnh, version hoặc cấu hình. Chứng minh trạng thái chưa xác minh hay drift làm **0 spawn** ở đường sản phẩm. Smoke CLI hoặc fixture chỉ chứng minh phạm vi tương ứng.
- [ ] Thu NativeHostReceipt của O9 theo §17.3 và biên bản quyết định cho quota, prompt/output, nhóm nguồn và promotion. Hồ sơ chưa đạt vẫn có thể triển khai nhánh fallback bằng fixture. Lưu test ma trận dự kiến tại `tests/integration/test_sp4_review_host_profile.py`. Mốc đóng gồm receipt hoặc trạng thái chưa hỗ trợ có lý do cho từng hồ sơ đã khảo sát.

## Task SP4-1 · Admission, một slot và accounting

- [ ] RED trong `tests/integration/test_sp4_review_admission.py`. Chạy auto/manual cạnh tranh ở W1, rồi cùng task với W2 đến muộn. Chỉ một Job/slot/reservation. Retry W1 trả đúng Job cũ, cùng khóa khác payload giữ semantics §6.3. Có đối chứng W2 sau khi W1 `discarded` và W2 thật sự có chất liệu mới. Thành công một lần chặn mọi cửa sổ sau.
- [ ] Nối `request_improvement(job_kind=skill_review)` và trigger phiên với một admission. Kiểm scope và dấu history trước slot. Dùng Job lease gắn writer epoch và quy tắc retry/backoff §6.4. Ghim source binding/digest. Lưu reservation bền trước gửi và nối settlement vào ProviderInvocation. Quota phải chịu được cạnh tranh, restore hai kho, lần gọi dở `outcome_unknown` và usage đến muộn.
- [ ] GREEN qua điểm vào daemon và auto trigger, có đồng hồ đồng bộ và positive twins. Bắt mutant bỏ unique slot hoặc reservation. Kiểm ca 98, 102. Ghim receipt và commit phần admission sau review.

## Task SP4-2 · Provenance, hai nhánh gửi và runner

- [ ] RED trong `tests/integration/test_sp4_review_input.py`. Tái hiện ca 89 ở mức byte. A→B khác phiên và đổi người nhận cùng session; source/target unknown; Event đến sau lần gọi model cuối; patch chỉ có trong brain; lỗi gửi; trường derived chứa ref. Có đối chứng cùng người nhận và đích mới đã duyệt, giữ đúng mục hợp lệ khi loại mục khác.
- [ ] Chọn đầu vào bằng đối chiếu task/session/segment, đúng ref và digest, model call xác minh và `sent_to_recipient`. Nhánh gửi lại khớp đủ hồ sơ nguồn/đích. Nhánh đích mới cần authority đúng repo/đích và egress hiện hành của toàn bộ lineage. Kiểm quyền đọc, tombstone, quarantine và policy từng nguồn trước từng lần gửi. Đích thiếu trường thì 0 spawn. Ref, lineage, receipt nội bộ giữ ở metadata nội bộ.
- [ ] Ngay trước mỗi invocation, kể cả retry, kiểm lại phiên còn đủ điều kiện, material còn hợp lệ, task chưa có skill do agent ghi hoặc dấu thành công, hai cờ còn bật, và fingerprint hồ sơ vẫn `verified`. Oracle thay từng điều kiện giữa admission và chuẩn bị spawn rồi xác nhận 0 spawn, giữ ca dương đủ điều kiện.
- [ ] Chạy adapter bằng argv đã duyệt, giới hạn input/output và thời gian, hủy tiến trình con theo cơ chế hiện có. Dùng fixture runner để đo payload và O9 receipt để kiểm host thật. Không xuất raw prompt/exception ra log. Bắt mutant bỏ session, bỏ identity account, bỏ lineage check, hoặc cho hồ sơ drift chạy. Ca 88–89.

## Task SP4-3 · Ghi kết quả, fallback và restore

- [ ] RED trong `tests/integration/test_sp4_review_commit_restore.py`. Dẫn yêu cầu ca 90, 98, 108 vào oracle. Chặn khi phiên hoạt động lại, agent tự ghi hoặc cờ tắt trong lúc chạy. Kill trước/sau commit, sau publish snapshot trước mở queue, restore A thiếu task rồi B có task. Positive twin với job hợp lệ, task mới sau restore và cùng cửa sổ replay.
- [ ] Parse output chặt, đưa qua privacy và đường ghi SP3 với actor `system:worker:skill-review`, nhãn server `agent_reported`. Đầu ra Worker không thể xác minh bài học độc lập. Tái dùng phân loại của SP3 để revision script vào `pending_approval`, chỉ trả metadata và giữ head/pin. Kiểm lại binding/session/skill do agent/flags/dấu thành công trong transaction với Episode, revision, Job result và dấu thành công. Nếu điều kiện đổi, `cancelled/discarded`, trả slot, giữ accounting thực tế. Privacy lỗi không ghi payload gốc.
- [ ] Nối stage restore, migration và rebuild. Dấu thành công được ưu tiên khi hợp từ live/snapshot. Giữ dấu ngay cả khi task tạm vắng. Dấu history unknown chặn admission/gọi/commit. Khi thiếu Job hoặc ref khớp, trả `skill_review_result_lost` kèm Job ID đã ghi dấu. Hủy queued/running không hợp lệ trước mở queue, replay giữ ID theo §6.3 và kiểm quyền hiện hành.
- [ ] Nối fallback vào `prepare_task`. `skill_review_pending` đi cùng metadata theo §8.11. `blocked_by_policy` thiếu `material_refs` theo contract và không yêu cầu ghi. Dùng mã đầy đủ `skill_review_result_lost` và `skill_review_history_unknown` cho đúng task, giữ riêng với pending. Ghim lý do `flag_disabled`, `profile_unverified`, `no_valid_recipient`, `quota_exhausted`, `accounting_locked` hoặc `blocked_by_policy` theo schema bàn giao, và kiểm quyền đọc hiện hành của từng `material_ref` trước khi trả. GREEN bằng daemon/restore thật; bắt mutant bỏ điều kiện commit, bỏ carry marker, mở queue sớm hoặc làm rơi accounting.

## Task SP4-4 · Hàng đợi duyệt lô, thăng hạng và biến thể

- [ ] RED trong `tests/integration/test_sp4_skill_promotion.py`. Lô hai skill có một item đổi bytes, full ref hoặc epoch sau ký; từ chối lô với dữ liệu nguyên vẹn. Thử scope sai, signer bị thu hồi, policy đổi, nội dung riêng, quarantine ở resource, cách làm khác cùng nhóm và pin của repo nguồn. Có positive twin với lô đủ quyền.
- [ ] Dùng một projection danh sách/chi tiết có kiểu từ application cho queue; ưu tiên skill có evidence dùng lại ở repo gốc. Canonical manifest gắn owner, từng full ref, từng resource digest và điều kiện head. Kiểm lại approval, policy, privacy/project-content, lineage và closure ngay trước commit. Promotion chia sẻ nội dung skill theo phạm vi owner. Evidence gốc vẫn phải qua quyền truy cập riêng. Thăng hạng dùng transaction theo quyết định đã duyệt.
- [ ] Với đề xuất gộp hai biến thể, dựng bản đề xuất cùng diff đối chiếu với cả hai nguồn và hợp lineage của chúng. Kiểm giữ nguyên hai biến thể, pin và mặc định cho tới khi có thao tác đã duyệt. Tách ca gộp khỏi duyệt lô promotion.
- [ ] Triển khai các quyết định khóa về đủ dữ liệu đổi default, thao tác dormant và hồi phục. Không để pin đi sang biến thể khác do thay default. Cấm ChangeProposal đụng thư mục skill harness trước duyệt. GREEN, mutation và receipts cho ca 83–86, 92, 96, 99–100 ở phần SP4 sở hữu.

## Task SP4-5 · M2 native

- [ ] Ghim wheel/shim, schema digest, hai hồ sơ host thật, cấu hình, task và checkout. Hàm kiểm fixture từ SP3 và ca thật được lưu riêng. Chuẩn bị ca trái chiều có payload tương đương cho mỗi giới hạn quyền.
- [ ] Harness A ghi skill sau một task thật trong repo X đã được duyệt. Harness B dùng được tại X. Fixture X/Y tổng hợp chỉ phục vụ preflight và ca đối chứng. Y bị từ chối trước promotion. Duyệt promotion thật, rồi B ở Y nạp trong task tương tự. Lưu đúng Delivery, ServedReceipt, ReadAck theo task/principal/full ref và digest resource. Ghi riêng agent khai đã áp dụng và hành vi do oracle quan sát.
- [ ] Chạy ca hai biến thể/pin, lost connection sau gửi, và host có file local cùng digest. Chạy ca giết phiên trước lúc ghi với kết quả đúng là review hoặc fallback. M2 yêu cầu phép nạp MCP có ACK thực và chỉ kết luận trong phạm vi đã chạy. Lưu ledger theo repo/harness và NativeHostReceipt theo §17.3 qua kênh quan sát đã đăng ký.

## Task SP4-6 · Nghiệm thu và bàn giao

- [ ] Rà đủ 11 lens. Reviewer giữ oracle độc lập, quan sát RED, GREEN qua entry point thật, positive twin và mutation. Ghi các lượt fail/timeout, inventory, JUnit, source SHA, schema/config/lock digest và seal trước/sau. Chỉ reseal theo reviewer.
- [ ] Chạy gate Windows local 3.11/3.14 theo baseline tích hợp và ngân sách trong plan tổng. Thu hosted Windows theo phạm vi mốc nội bộ đã duyệt, cùng các ca liên quan macOS/Linux khi thay phần dùng chung có hành vi theo OS. Mốc đa nền tảng giữ sáu ô và ngưỡng của plan tổng. Giữ 0 fail/error/XPASS và toàn bộ assertion. Tách kết quả M2 host thật, suite và phép đo offline.
- [ ] Ký trên một SHA sạch. Bàn giao SP5 taxonomy/evidence và họ API đọc, SP6 DTO về review, usage, accounting, provenance và scope. Lưu backlog các hồ sơ O9 `unknown` hoặc `unsupported` cùng điều kiện kiểm lại.

## Trọng tâm review và lời bàn giao

| Bẫy | Ca kiểm sở hữu |
| --- | --- |
| Đổi provider/account giữa các segment cùng phiên hoặc sau khi Job được ghi | SP4-2, recheck trước từng send. |
| Quota ở ranh giới UTC và lượt đã gửi sau khi Job bị hủy | SP4-1, SP4-3, ca 102. |
| Lịch sử task bị che qua snapshot trung gian chứa queued Job | SP4-3, ca 108 và kill trước mở queue. |
| Dấu thành công còn nhưng result đã mất khi manual dùng khóa mới | SP4-3, trả Job ID đã ghim và 0 invocation mới. |
| Approval lô còn nguyên số revision nhưng epoch/closure hoặc signer đổi | SP4-4, refusal và đối chứng lô hợp lệ. |
| Thấy ServedReceipt hoặc có local file cùng digest | SP4-5, không cộng số lần nạp đã ACK. |

**Prompt bàn giao** · Đọc plan này, spec §8.10/§19/M2 và AGENTS.md. Ghim worktree và baseline. Bắt đầu SP4-0 trong phạm vi được duyệt, lưu receipt từng host và đề xuất quyết định §19. Báo ma trận theo host, việc có thể triển khai với fallback, các điểm chờ SP3 và phạm vi còn thiếu bằng chứng. Làm và nghiệm thu từng task theo thứ tự trên. Khi chỉ còn job dài, lưu PID/start time, log, receipt và bước kế tiếp theo AGENTS.md rồi trả quyền điều khiển.
