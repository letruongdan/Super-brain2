# Plan triển khai SP3 · Vòng skill

> **Cho agent triển khai:** Thực hiện theo từng task với `superpowers:subagent-driven-development` hoặc `superpowers:executing-plans`, cùng `bug-proof-testing` và `review-lens` theo `AGENTS.md`. Mỗi task có một implementer, oracle độc lập và reviewer độc lập. Mọi bước dưới đây có trạng thái riêng.

**Trạng thái** · **`CLOSED` cho `SP3-1..SP3-6` (06/12/2026) trên sealed SHA `4f399307e099ecd7906bb7bfc094c5c22052c22b`** (worktree hợp nhất `execute_sprint_3_plan`, manifest [task9-seal.json](../../../.verification/task9-seal.json) `sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3`, Codex R7 `APPROVE` [2026-12-06-sp3-6-codex-r7-approval.md](../../reviews/2026-12-06-sp3-6-codex-r7-approval.md), hosted CI `47640019630` 6/6 cells, hai receipt Windows local [Py 3.11.9](../../notes/sp3-6-receipts/receipt-local-win-py311-4f39930.json) & [Py 3.14.3](../../notes/sp3-6-receipts/receipt-local-win-py314-4f39930.json) và biên bản ký nghiệm thu [2026-12-06-sp3-6-acceptance-handover.md](../../notes/2026-12-06-sp3-6-acceptance-handover.md)). Trạng thái **SP3** được tách riêng khỏi M1/M2 native (**M1** thuộc SP2; **M2 native tiếp tục theo dõi cùng SP4**). *(Mốc khởi tạo ngày 04/12/2026 đã chốt baseline SP2 `bd4ef4b` `store=11, policy=8`, bảng §19 [2026-11-26-sp3-o11.md](../../notes/2026-11-26-sp3-o11.md), `deferred_by_owner` cho O11a/b/c sang sau, migration SP3-2 bắt đầu `store v12` / `policy v9`, cùng hồ sơ SP3-0 [ma trận restore/crash](../../design/sp3-restore-and-crash-matrix.md), [o11-protocol-fixtures.json](../../notes/sp3-0-fixtures/o11-protocol-fixtures.json), [re-review R8](../../reviews/2026-11-27-sp3-0-rereview-r8.md) và [fix note R7-01..R7-02](../../reviews/2026-11-27-sp3-0-rereview-r7-fix-note.md).)*

**Mục tiêu** · Agent ghi hoặc vá skill qua `submit_episode`. Harness có quyền ở cùng repo nhận đề cử qua `prepare_task`, nạp đúng revision qua `get_artifact`, và tạo bằng chứng sử dụng phân biệt lần gửi, nhận và áp dụng.

**Kiến trúc** · `domain.skills` giữ invariant của ref, head, biến thể, pin và eligibility. Tầng `application` trả DTO có kiểu, tái sử dụng privacy, lineage, receipts, approval và transaction của kernel. `domain.selection` lọc và xếp hạng offline từ dữ liệu đã được giới hạn theo scope. Storage dùng SQLite, CAS và cơ chế restore hiện có. MCP giữ contract v2 với phân nhánh tương thích cho đường sổ bàn giao SP2.

**Đặc tả** · [System design §8.6–8.11, §9, §15, §17–19 và các ca §20](../specs/2026-10-30-super-brain2-system-design.md#8-skill-bài-học-và-thư-viện-kinh-nghiệm) · [Plan tổng](2026-11-10-super-brain2-parallel-development.md) · [Plan SP2](2026-11-18-sp2-capture-continuity.md).

## Phạm vi, lựa chọn và đường găng

SP3 hiện thực `project`, head và quyền đọc `owner` đã được cấp, kiểu dữ liệu `public` để dành cho gói xuất, revision/variant/pin, `skill_activate` với resource có script, selector local và SkillUsage. SP4 sở hữu workflow `skill_promote`, rà soát hậu phiên và duyệt lô. SP5 sở hữu bài học đứng riêng, nhập danh mục và Jev. SP6 sở hữu gói `public`, report, holdout vận hành và xuất công khai. Khoản `public` của SP3 chỉ định nghĩa ranh giới kiểu/phạm vi, chưa mở đường serve hay publish cho người ngoài. SP3 khóa hình dạng contract cho các trường handoff với SP4, còn job rà soát, receipt sự kiện rà và kết quả thật thuộc SP4. `skill_review_pending` chỉ đi kèm dữ liệu khi có trạng thái nguồn hợp lệ theo contract, bao gồm quy tắc không có `material_refs` khi `blocked_by_policy`.

- **Cách triển khai đề xuất** · Chuẩn bị O11 và fixture độc lập ngay, rồi thực hiện một luồng xuyên tầng tối thiểu trên baseline tích hợp SP2 trước khi mở dần từng đường đi. Cách này sớm kiểm được contract và giữ một đầu mối cho những file chung.
- **Phương án theo tầng** · Triển khai kho và selector độc lập trước khi nối MCP. Có thể dùng với logic thuần và fixture, nhưng hoãn xác minh idempotency, scope và receipt qua điểm vào thật. Dùng logic theo tầng để chuẩn bị, giữ tiêu chí bàn giao theo luồng người dùng.
- **Đường găng** · `SP3-0 → SP3-1 → SP3-2 → SP3-3 → SP3-4 → SP3-5 → SP3-6`. Có thể chuẩn bị bộ hồ sơ O11, schema fixture, ma trận kiểm thử restore và corpus selector đồng thời trong SP3-0. Mọi thay đổi schema, migration, receipt và API chung đi qua một đầu mối tích hợp sau khi ghim baseline SP2. M1 tiếp tục do SP2 sở hữu. M2 cần cả SP3 và SP4.

## Ràng buộc chung

- Python từ 3.11. Windows/Linux/macOS × Python 3.11/3.14. Giữ kiến trúc import, `ruff`, `mypy --strict`, import-linter, AST và harness gate hiện có. Dùng SQLite thật, daemon subprocess thật và wheel ở các ca qua MCP.
- Skill đi qua MCP. Không cài skill vào thư mục harness, không chạy script hoặc mở thêm quyền cho harness. Bootstrap chỉ ghi hướng dẫn nhắc ba thời điểm qua quy trình SP1 đã duyệt. Server gán `source=agent_reported` cho revision do agent viết.
- `SkillRef` bất biến gồm `(skill_id, revision_epoch, revision, digest)`. `revision_epoch` lấy từ `restore_epoch` lúc commit và digest phủ toàn bộ resource. Ref này đi qua DB, schema, fixture, Delivery, patch, pin, approval, ServedReceipt, ReadAck, usage và lineage. Kiểm lại authority ở lần ghi/cấp/replay. Policy egress kế thừa từ mọi parent, kể cả khi task chưa nhận parent qua MCP.
- Lọc privacy trước ghi bền. Kiểm scope trước tìm tương tự, gộp trùng, resolve `variant_of`, kiểm `base_ref` và đọc CAS. Validation dùng luật và dữ liệu hiện hành của kernel. Approval theo ref đầy đủ và closure, và `skill_activate` còn ghim scope sẽ kích hoạt. Khi cần dùng một projection mới, thêm migration sau migration đã phát hành.
- Jev mặc định tắt. Mốc O5 để đo là 40 ứng viên skill/40 lesson, đề cử tối đa 10/10 và ngân sách mặc định 4.000 token. Phần 20 ứng viên file đang hoãn theo §10. Mục tiêu lọc local dưới 50 ms. Pin là bộ lọc cứng, ưu tiên head `project` của repo rồi mới dùng mặc định `owner` khi không có pin. Kiểm lại eligibility ngay trước khi ghi Delivery.
- Hợp đồng mặc định full gate hosted và local dưới 300 giây mỗi ô. Ngưỡng tạm local của SP1-I4 thuộc riêng I4. Nếu SP3 cần ngoại lệ, ghi căn cứ đo đầy đủ, hai ô áp dụng, ngưỡng và mục tiêu tối ưu vào plan trước lượt nghiệm thu. Giữ deadline hành vi, inventory, seal và sáu ô hosted. [Chính sách full gate](2026-11-10-super-brain2-parallel-development.md#ngân-sách-full-gate)

## Bản đồ module

| Trách nhiệm | File hoặc điểm vào |
| --- | --- |
| DTO, ref, scope và quy tắc thuần | Đề xuất `src/superbrain/domain/skills/{model,eligibility}.py` và `src/superbrain/ports/skills.py`. Các kiểu nội bộ của kernel đặt theo ranh giới import hiện hành. |
| Lưu revision, head, pin, usage, restore | Đề xuất `src/superbrain/storage/skills.py`; phối hợp `storage/kernel_schema.py`, `storage/schema.py`, `storage/restore.py`, `storage/_restore_epoch.py` và CAS hiện có. Xác định vị trí chính thức theo baseline SP2. |
| Privacy, lineage, submission và approval | Đề xuất `src/superbrain/application/skills.py`; tái sử dụng `application/privacy.py`, `application/lineage.py`, `application/idempotency.py`, `application/approvals.py`. |
| Selector, Delivery, đọc và receipt | Đề xuất `src/superbrain/domain/selection/local.py`; nối `application/_lineage_delivery.py`, `application/send_attempts.py`, `core/_kernel_workspace.py`, `composition/kernel_bridge.py` và các handler/ACK đã ghim từ SP2. |
| Contract và gate | `schemas/mcp-tools-v2.json`, fixture contract hiện có, `scripts/gate.py`, `.verification/task9-seal.json` dưới quyền reviewer. Dùng một owner cho contract, migration và thay đổi liên task. |

## SP3-0 · O11 và khóa quyết định thiết kế

**Trạng thái hiện tại (04/12/2026):** Đã hoàn tất hồ sơ SP3-0 (re-review R8 đóng R7-01..R7-02), chốt baseline SP2 tích hợp cuối (`bd4ef4b`, `store=11`, `policy=8`), chốt bảng §19 theo quyết định chủ dự án ngày 04/12/2026 và hoãn thực nghiệm host thật O11a/b/c sang sau.

- [x] Ghim bản đặc tả đã duyệt và SHA tham chiếu (`46dc446fc0...` / `99af025b51...`, baseline SP2 `bd4ef4b`).
- [~] **O11a** · *Hoãn theo quyết định chủ dự án ngày 04/12/2026 (`deferred_by_owner`); giữ bộ fixture tiền SP3-1 trong [o11-protocol-fixtures.json](../../notes/sp3-0-fixtures/o11-protocol-fixtures.json).*
- [~] **O11b** · *Hoãn theo quyết định chủ dự án ngày 04/12/2026 (`deferred_by_owner`).*
- [~] **O11c** · *Hoãn theo quyết định chủ dự án ngày 04/12/2026 (`deferred_by_owner`).*
- [x] Chốt bảng quyết định §19 làm baseline triển khai SP3-1..SP3-5 ([2026-11-26-sp3-o11.md §3](../../notes/2026-11-26-sp3-o11.md#3-đề-xuất-khóa-quyết-định-19-sp3-0-mục-5)).
- [x] Ghim baseline SP2 tích hợp cuối (`origin/main` `bd4ef4b`, tag `sp2-windows-m1-r64` `6a84d4a`, schema `(store=11, policy=8)`).

## SP3-1 · Khóa wire v2 và mô hình miền

**Sở hữu** `schemas/mcp-tools-v2.json`, `domain/skills/model.py` và đề xuất `tests/architecture/test_sp3_skill_contract.py`. **Đầu ra** là định nghĩa `SkillRef`, các DTO `SkillDraft`, `SkillPatch`, `SkillPinChange`, `SkillSubmissionResult` và phần mở rộng schema dùng xuyên SP3. Các tên định nghĩa JSON canonical khóa ở SP3-0. Các mutation của skill đi qua tool hiện có.

- [ ] RED `test_sp3_skill_contract_requires_full_ref_and_disjoint_results`. Chứng minh bị từ chối khi thiếu `revision_epoch`, trộn nhánh result hoặc nạp skill thiếu ref. Kiểm ba result theo §8.11 gồm revision mới (`stored`/`pending_approval`), đổi pin, `not_stored_policy`. Với `pending_approval` bắt buộc `proposal_ref`. Request không có mutation skill giữ response cũ.
- [ ] Chốt union wire cho `prepare_task`, `search_knowledge`, `get_artifact`, `submit_episode`, `ReadAckInput` (`HandoffReadAckInput` / `SkillReadAckInput`), mã `degraded_codes` (gồm `skill_pin_lost`, `skill_review_pending`, `skill_revocation_history_unknown`) và các trường handoff SP4. Khóa `get_artifact` skill nhánh có/không có `delivery_id` với hợp đồng SP2 v2 còn hiệu lực. Chứng minh schema digest mới được phát hiện qua handshake, caller cũ bị từ chối đúng hợp đồng khi digest lệch, và đường handoff tiếp tục chạy khi caller dùng schema mới.
- [ ] GREEN trên fixture contract + tests handshake/migration wire của baseline SP2. Bắt mutant bỏ epoch và mutant chấp nhận result lẫn nhánh. Bàn giao bảng định nghĩa, diff schema và digest.

## SP3-2 · Lưu revision, head, pin và restore

**Sở hữu** `storage/skills.py`, migration mới, nối restore và đề xuất `tests/storage/test_sp3_skill_restore.py`. **Tiêu thụ** `SkillRef` SP3-1. **Đầu ra** là thao tác đọc/ghi trong transaction cho revision, head theo scope, pin và dấu mất pin. Tầng storage dùng đường writer/transaction hiện có.

- [ ] RED §20 ca 83, 84, 96 và ca khi ký approval lô cùng số revision/cùng digest nhưng epoch khác. Chứng minh hai repo fork cùng owner head độc lập, ref cũ còn trong snapshot đọc được và ref mất không trỏ sang bytes mới. Giữ variant tách riêng. Kiểm approve, replay, CAS holders và lineage bằng full ref.
- [ ] Dựng migration xuôi từ baseline SP2 (`store v12`, `policy v9`, nối sau `store v11`, `policy v8` của `bd4ef4b`) và kiểm binary cũ từ chối store/policy mới trước lần ghi ở normal startup và maintenance. Dựng dấu mất pin trên staged snapshot từ dấu chưa xử lý ở kho sống và pin hiện hành bị mất, xử lý cả không còn kho sống, main/policy restore riêng hoặc phối hợp, restore lặp và dấu đã xác nhận. Công bố dấu cùng snapshot. Dựng và kiểm cổng đối soát DR `skill_block_reconcile_locks` + `reconcile_skill_blocks` + predicate thống nhất `is_skill_serving_blocked_by_dr_lock(policy, live_restore_epoch)` (khóa khi mất/hỏng `policy.db` sống, mở nguyên tử bằng `POLICY_CHANGE` gắn `policy_revision`/`trust_generation`/`restore_epoch`/`approved_restore_epoch`/`snapshot_coverage_digest` phủ 100% ref snapshot, giữ khóa nếu thiếu chứng cứ hoặc `approved_restore_epoch != live_restore_epoch` khi đổi sang snapshot B kể cả khi snapshot A có 0 skill hay đã mở trước đó rồi restore lặp, bảo toàn cả dòng `'locked'` và `'reconciled'` qua `_carry_forward_from_live`, kiểm quarantine + thu hồi sau ngày backup, crash giữa đối soát và ca mở hợp lệ).
- [ ] GREEN với SQLite và CAS thật. Bắt mutant collapse ref về revision, đổi head owner khi repo fork và hồi sinh dấu đã xử lý. Bàn giao migration ledger, rollback/restore matrix và fixture pin loss.

## SP3-3 · `submit_episode`, privacy và `skill_activate`

**Sở hữu** `application/skills.py`, nối entry point `submit_episode` và approval hiện có. **Tiêu thụ** transaction và ref từ SP3-1/2. **Đầu ra** là ba nhánh result chuẩn và entry point kích hoạt revision chờ duyệt qua cổng hiện hành. Oracle đề xuất `tests/integration/test_sp3_skill_submission.py`.

- [ ] RED ca 79–84, 87 và 97. Dùng secret mồi, ngắt privacy filter, `manual_submission` tắt và retry, hai writer cạnh tranh cùng base, project draft cùng/khác repo, script trực tiếp/gián tiếp dù nhãn thấp, `adopt` trên draft chờ duyệt và parent tắt `provider_egress`. Chứng minh lỗi privacy không ghi bền, kể cả raw bytes vào CAS/log/trace. Với nhánh tắt policy chỉ trả `not_stored_policy` và replay cùng kết quả.
- [ ] Tái sử dụng privacy và lineage trước khi staging; ghi Episode, revision hoặc pin, proposal và idempotency trong transaction thích hợp. Chứng minh lost ACK/rollback/retry không tạo revision hoặc proposal thứ hai. Kiểm base trong scope hiện hành. Khi activated, kiểm lại scope, full ref, digest mọi resource, base, revocation và quarantine ngay trước commit. Từ chối revision giữ nguyên head và pin. Chặn ChangeProposal nhắm thư mục skill của harness trước cổng duyệt.
- [ ] GREEN qua MCP và approval với authenticator fixture theo quy trình SP1. Kiểm đôi với bản thuần văn bản có hiệu lực ngay và revision có script chỉ có metadata trong ACK. Bắt mutant bỏ privacy, nới scope, cho pending đi vào head hoặc bỏ pin/bộ ghim approval. Handoff `skill_promote` lô cho SP4 theo full ref đã khóa, phần thực thi thăng hạng do SP4 sở hữu.

## SP3-4 · Selector offline và hai cách đọc `get_artifact`

**Sở hữu** `domain/selection/local.py`, nối `prepare_task`, `search_knowledge`, Delivery và `get_artifact`; đề xuất `tests/integration/test_sp3_skill_delivery.py`. **Tiêu thụ** các revision đủ điều kiện và validation từ SP3-2/3. **Đầu ra** là DTO đề cử L0, cùng hai lối đọc skill L0/L1/L2 theo §8.6 và §8.11.

- [ ] RED ca 79, 84, 86, 91, 99 và 100. Có ca repo X/Y trên hai harness, hai repo ghim hai ref trên cùng harness, Delivery nhiều mục có B được yêu cầu tường minh, ref ngoài danh sách, sai principal/task/scope, quarantine ở cấp resource và retry sau đổi pin. Đặt spy CAS để xác nhận request bị từ chối trước khi đọc nội dung.
- [ ] Áp scope, khả năng, trạng thái, pin và quarantine trước scoring. Dùng BM25 trên L0 và tie-break ổn định, đo O5 trên corpus đã ghim và ghi môi trường, số lượng, latency và token. Giữ backlog lessons/files ở phạm vi roadmap, xác minh qua dữ liệu hiện có và fixture cho phần selector cần kiểm. Giữ handoff L0 nguyên mục hoặc bỏ nguyên theo §7.4 khi thiếu ngân sách. Ghi Delivery sau khi kiểm lại quyền. Kết nối seam holdout đã được pin nếu baseline cung cấp, phần đo và vận hành thuộc SP6.
- [ ] GREEN qua `prepare_task(mode=work)`, `search_knowledge` và `get_artifact`. Nạp theo Delivery trả đúng ref của mục, `no_longer_eligible` sau đổi pin với cùng Delivery ID. Đọc tường minh kiểm scope/trạng thái/quarantine và có receipt riêng. Đếm đúng `ProviderInvocation=0` tới Jev. Bắt mutant chấm điểm trước lọc scope, bỏ pin ở replay và cấp mục đầu tiên khi request chọn B.

## SP3-5 · SkillUsage, bootstrap và fixture bàn giao M2

**Sở hữu** DTO usage ở `application`, nối ServedReceipt/ReadAck của SP2, đường hướng dẫn bootstrap đã có và đề xuất `tests/integration/test_sp3_skill_usage.py`. **Tiêu thụ** Delivery/receipt từ SP3-4. **Đầu ra** là dữ liệu có kiểu cho SP4/SP6 và fixture chứng minh đường nạp MCP trong phạm vi SP3.

- [ ] RED với task, principal, ref và digest resource cố định. Tách năm mức đề cử, đã gửi, client nhận đủ, agent khai áp dụng, quan sát được. Có ca ACK thiếu resource, ACK sai ref/task/epoch, retry cùng khóa, đọc tường minh, host tự nạp file cùng digest và mất kết nối sau gửi. Chỉ đường Delivery có ReadAck hợp lệ được tính đã nạp. `served_only` giữ rõ khi chưa có ACK.
- [ ] Gắn usage theo full ref/biến thể và harness/OS/repo, lưu kết quả task và lần người dùng sửa theo nguồn chứng cứ hiện hành. Đảm bảo replay và restore không gán usage cũ sang ref mới. Nối hướng dẫn bootstrap nhắc ba thời điểm, tìm trước khi tạo và ưu tiên vá qua cơ chế áp dụng có duyệt.
- [ ] GREEN bằng daemon thật, có ca hai harness trên cùng repo và ca từ chối repo khác. Bàn giao fixture, schema usage và các thao tác framework để SP4 chạy phần thăng hạng và diễn tập M2 trên host thật được duyệt. Bắt mutant gộp `served_only` thành nhận đủ hoặc tính file local là lần nạp MCP.

## SP3-6 · Nghiệm thu và bàn giao (`CLOSED` trên SHA `4f399307e099ecd7906bb7bfc094c5c22052c22b`)

- [x] Với từng task, reviewer độc lập kiểm requirement-backed RED, GREEN ở entry point thật, đối chứng dương, mutation và fix note theo 11 lens. Lưu logs, JUnit, hash test và trạng thái bỏ qua với lý do. Chỉ reviewer có quyền duyệt reseal. Lưu toàn bộ lượt fail/timeout và phạm vi môi trường đã kiểm.
- [x] Trên một SHA sạch đã cài seal, chạy gate Windows local lần lượt cho Python 3.11 và 3.14 với ngân sách đã ghi trước khi chạy. Thu đủ 6 ô hosted trên cùng SHA, mỗi ô dưới 300 giây và đúng topology của workflow. Xác nhận source, config, lock, schema, inventory JUnit và digest seal trước/sau. Yêu cầu 0 fail, error và XPASS. Giữ benchmark hiện hành và báo riêng phép đo selector O5.
- [x] Bàn giao SP4 khả năng đọc theo scope, ref bất biến, activation, đầu mối approval lô, DTO usage và fixture M2. Bàn giao SP5 seam selector và điều kiện tích hợp corpus/lessons, SP6 đường đọc dữ liệu có cấu trúc và receipt provenance. Trạng thái SP3 được ghi riêng với M1/M2 native. Ký nghiệm thu sau khi hết finding chặn và có đủ receipt trên SHA cuối.

> **Hồ sơ đóng SP3-6 (06/12/2026):** Đã ký đóng trên sealed SHA `4f399307e099ecd7906bb7bfc094c5c22052c22b` (manifest seal `sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3`, Codex R7 `APPROVE` [2026-12-06-sp3-6-codex-r7-approval.md](../../reviews/2026-12-06-sp3-6-codex-r7-approval.md)); hosted CI `47640019630` Attempt 2 đạt `6/6` cell kèm `test_snapshot_root_tree_real_broken_symlink` `passed` unskipped; hai receipt Windows local chạy tuần tự 8 partition rồi `aggregate` đạt ở [Py 3.11.9](../../notes/sp3-6-receipts/receipt-local-win-py311-4f39930.json) (max worker `209.875s`) & [Py 3.14.3](../../notes/sp3-6-receipts/receipt-local-win-py314-4f39930.json) (max worker `202.180s`); đo O5 đạt `14/14` ([o5-selector-report-4f39930.json](../../notes/sp3-6-receipts/o5-selector-report-4f39930.json)). Đầu mối bàn giao: **SP4** (`sp4_review_promotion`), **SP5** (`sp5_parallel_work`), **SP6** (`sp6_parallel_work`); **M2 native tiếp tục theo dõi cùng SP4**. Chi tiết và sổ cái đầy đủ tại [2026-12-06-sp3-6-acceptance-handover.md](../../notes/2026-12-06-sp3-6-acceptance-handover.md).

## Trọng tâm cho reviewer

1. **Restore và authority.** Ca cùng số revision và digest nhưng khác epoch, dấu pin đã xử lý, approval lô, phép đọc và retry sau quarantine. Đối chiếu SP3-1/2/3/4.
2. **Crash và tương thích.** Staging CAS, lỗi trước/sau commit, mất ACK và binary cũ vào maintenance. Đối chiếu SP3-2/3/6.
3. **Scope và egress.** Hai repo cùng harness, fork owner, `variant_of` ẩn, parent không có ServedReceipt, secret trước staging và ref trong log. Đối chiếu SP3-2/3/4.
4. **Deadline và giới hạn.** Cộng UTF-8/token đúng đơn vị, eligibility đổi giữa scoring và commit, ACK thiếu/tới muộn và không để provider phát sinh khi lọc local. Đối chiếu SP3-0/4/5.
5. **Bằng chứng và tài liệu.** Positive twin cho ca từ chối, runbook CLI/MCP khớp với hành vi, M1/M2 phân biệt fixture và native, handoff SP4 giữ nguyên phần việc phụ thuộc. Đối chiếu SP3-1/5/6.

Khi chốt plan, reviewer đối chiếu crash và restore ở SP3-2/3, tương thích ở SP3-1/2, mọi entry point và quyền ở SP3-3/4/5, deadline và giới hạn ở SP3-0/4/6, disclosure ở SP3-3/4/5, ranh giới file/resource ở SP3-2/3, oracle và sự nhất quán tài liệu ở SP3-6. Ghi riêng điều kiện chưa thể xác minh trước khi chuyển task sang triển khai.
