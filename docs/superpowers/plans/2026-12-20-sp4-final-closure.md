# SP4 · Kế hoạch hoàn tất nghiệm thu và đóng task

> Ngày lập 20/12/2026. Khi thực hiện, dùng Superpowers executing-plans hoặc subagent-driven-development theo phân công. Đánh dấu từng ô sau khi có bằng chứng và người xác nhận. Tất cả ô ban đầu đang chờ.

**Mục tiêu.** Chứng minh F16 và M2 trên hai checkout thật, hoàn thành gate Windows local và hosted, thu hai kết luận độc lập, ký SP4-6 và tích hợp [PR #4](https://github.com/letruongdan/Super-brain2/pull/4). Sau merge, xác nhận CI main và bàn giao SP5/SP6.

**Cách tổ chức.** Một đầu mối giữ candidate và ledger. Các nhóm dùng checkout và thư mục bằng chứng riêng. Chỉ các bước có quan hệ phụ thuộc mới phải đợi nhau. Công cụ chính gồm Python 3.11/3.14, uv, Git, GitHub Actions, daemon MCP v2, Claude Code và Codex trên Windows.

**Căn cứ.** [Review 20/12](../../reviews/2026-12-20-sp4-closure-review.md) · [Kế hoạch khắc phục F01–F19](2026-12-10-sp4-whole-review-remediation.md) · [SP4-5 và SP4-6](2026-12-05-sp4-review-promotion.md) · [Đặc tả §8.10–11, §15, §17.3](../specs/2026-10-30-super-brain2-system-design.md) · [Quy tắc Windows-first](2026-11-10-super-brain2-parallel-development.md).

## 1. Điểm xuất phát và việc cần xác nhận

| Bằng chứng ngày lập | Hệ quả khi triển khai |
|---|---|
| Local SP4 ở `70096f018351f2ff2672e62724868ad68274e3db`. PR #4 dạng draft ở `2609932c850c0510464216a5e2eed758a519e24a`, chậm 279 commit. Main ở `25d22f233655f173960c1012e63fb85e7a3f446e`. | Đối chiếu lại ba SHA trước khi bắt đầu. Main có một commit riêng. Chỉ ghép lại baseline nếu có thay đổi cần thiết hoặc quy tắc nhánh yêu cầu. |
| Ledger ghi đóng 19 finding. Stream D đã sửa F16, native nhận task thật. Receipt trong repo và hai aggregate từng đạt vẫn ở `149250e7`. | Giữ lịch sử 19 finding. Ưu tiên bằng chứng mới cho F16 và các đường đã thay đổi. Tái mở đúng finding khi có sai lệch. |
| O9 config store R7 và swarm-9 R8 có APPROVE trong phạm vi của hai review. Seal Task9 335 tệp khớp biến CI lúc lập kế hoạch. | Dùng các review này làm đầu vào vòng ký tổng thể. Xác nhận digest sau mọi lần đổi candidate. |
| [CI cũ thất bại](https://github.com/letruongdan/Super-brain2/actions/runs/49292823871) trên `2609932c`. Receipt local Python 3.11 của SHA đó ghi timeout 300,391 giây và thiếu JUnit. | Đọc từng job lỗi để phân loại. Không suy kết quả tip mới từ lần chạy cũ. |

## 2. Lịch làm việc song song

| Bước | Người phụ trách | Phụ thuộc | Có thể chạy đồng thời | Điều kiện ra |
|---|---|---|---|---|
| 0 · Chọn candidate | Điều phối tích hợp | Bắt đầu ngay | Chuẩn bị X/Y, đọc log CI cũ, gom bằng chứng cũ | Một SHA dự kiến, phạm vi diff, người giữ seal và thư mục lưu |
| 1A · O9 và đầu vào M2 | Chủ luồng A/D | 0 để đo chính thức | 1B, 1C với tài nguyên riêng | O9 đúng build và hồ sơ X/Y qua kiểm tra |
| 1B · Seal và hồi quy | Test author và reviewer | 0 | 1A, 1C | Seal và tập kiểm tập trung đạt trên candidate |
| 1C · Phân loại lỗi CI | Chủ luồng E | Bắt đầu ngay | 0, 1A, 1B | Mỗi lỗi cũ có phân loại và phép kiểm lại |
| 2 · Khóa bản chạy | Điều phối và reviewer | 1A, 1B, 1C | Chuẩn bị hồ sơ reviewer | Chốt SHA C, digest, đầu vào O9 và cấu hình kiểm |
| 3A · M2 thật | Chủ luồng D | 2 và quyền dùng task/host | 3B nếu tách máy, 3C nếu đã được phép | Mọi tiêu chí M2 có bằng chứng |
| 3B · Gate Windows local | Chủ luồng E | 2 | 3C và rà hồ sơ. Chạy 3.11 rồi 3.14 | Hai aggregate, benchmark và seal đạt |
| 3C · PR và hosted | Điều phối CI | 2 và quyền push | 3A, 3B | CI trên đúng PR head và bản ghép đạt yêu cầu |
| 4 · Review và ký | Hai reviewer độc lập | Có thể đọc diff từ 2. Ký sau 3A–3C | Hai reviewer làm riêng | Đủ hai verdict, khép mọi điểm chặn |
| 5 · Merge và bàn giao | Điều phối tích hợp | 4 và quyền merge | Soạn hồ sơ bàn giao từ bước 3 | Main chứa bản đã ký, CI sau merge được kiểm và hồ sơ hoàn chỉnh |

**Nếu dùng một máy Windows**, thứ tự đề xuất là 0 → 1B → 1A → 2 → 3A → 3B → 4 → 5. Làm 1C trong lúc chuẩn bị và mở 3C ngay khi đủ điều kiện. Tách các phép đo CPU, đĩa, tiến trình và tài khoản host. Hai phiên bản Python chạy lần lượt, mỗi phiên bản có thư mục riêng. Nếu quyền dùng host hoặc push còn chờ, tiếp tục mọi bước độc lập đã đủ đầu vào.

## 3. Bước 0 · Ghim nguồn và quản lý bằng chứng

- [ ] Chạy tại worktree `sp4_review_promotion`. Đọc `AGENTS.md`, dùng Graphify theo quy tắc repo, kiểm `git status --short --branch`, `git rev-parse HEAD`, `git ls-remote --heads origin`, `git rev-list --left-right --count origin/main...HEAD` sau khi làm mới refs và `gh pr view 4 --json headRefOid,baseRefOid,isDraft,mergeable,mergeStateStatus`.
- [ ] Xem diff hai phía, kiểm các thay đổi trong src, scripts, tests, CI, schema, cấu hình và lock. Ghi phạm vi các thay đổi sau review vào ledger. Tạo checkout sạch riêng để nghiệm thu. Giữ dữ liệu và cache Graphify đang có ở worktree của người khác.
- [ ] Xác định người chịu trách nhiệm A/B/C/D/E và hai reviewer. Dùng lại `docs/notes/2026-12-10-sp4-remediation-ledger.md` ở nhánh SP4. Đặt index bằng chứng ngoài source theo quy ước `<evidence>/<SHA>/<attempt>/` gồm `identity.json`, `o9/`, `m2/`, `py311/`, `py314/`, `hosted/`, `reviews/`. Đây là bố cục đề xuất cho lượt mới.
- [ ] Tìm receipt đã có ở nơi lưu của nhóm. Chấp nhận lại một lượt đã hoàn tất khi đúng phiên bản, đủ log terminal, digest, inventory và bằng chứng reviewer. Nếu job còn chạy, đọc log và receipt trước khi quyết định khởi chạy thêm.

**Nghiệm thu 0.** Index ghi SHA, tree, base, PR head, trạng thái checkout, OS/Python, digest schema, lock, cấu hình và người phụ trách. Các bản khác SHA có nhãn lịch sử rõ ràng.

## 4. Bước 1 · Ba việc chuẩn bị độc lập

### 1A · Chuẩn bị task thật và O9

- [ ] Chọn hai checkout Git X/Y đã được chủ dự án duyệt và hai task tương tự có kết quả kiểm độc lập. Kiểm repo, commit, phạm vi file được ghi, artifact đích và trạng thái ban đầu. Bảo toàn thay đổi có sẵn. Ghi hai đường dẫn và mô tả task theo `NativeRealTaskSpec` trong `scripts/_m2_helpers.py`. Giữ task spec ở vùng riêng ngoài Git.
- [ ] Kiểm hai thư mục vật lý khác nhau, quyền ACL, các file nguồn và đích mà validator thực sự dùng. Ghi hash của task spec và nguồn làm mốc đối chiếu. Kiểm trước account, cấu hình, quyền gọi provider, giới hạn chi phí và vị trí executable thực tế. Chỉ chạy host thật trong phạm vi đã duyệt.
- [ ] Dùng checkout O9 sạch, lệnh sau cho các profile đã được duyệt. Biến PowerShell `$o9Dir` là thư mục tuyệt đối an toàn dành riêng cho lần chạy. Lưu stdout, stderr, exit và JSON từng target.

```powershell
uv run --locked --python 3.14 python scripts/probe_o9_hosts.py --targets fixture claude-openrouter codex --out-dir $o9Dir
```

- [ ] So receipt với build được xác minh độc lập, argv, config, OS, version, account, observer, TTL và bảy phép kiểm. Phân loại từng target. Hồ sơ chưa đạt phải bị chặn ở vai trò runner. Codex có thể làm client MCP khi có đủ bằng chứng theo vai trò đó.
- [ ] Kiểm đường dẫn cố định `docs/notes/sp4-0-receipts/claude-code-openrouter-o9-receipt.json` mà M2 đọc. Chuẩn bị đúng receipt trong checkout M2 riêng, lưu hash trước/sau và so diff với C. Nếu phải commit receipt để giữ checkout sạch, làm trước bước 2, rồi kiểm lại build và seal. Lấy danh sách build được phép từ nguồn đã duyệt độc lập với receipt.

**Nghiệm thu 1A.** X/Y và bài toán có người duyệt, có tiêu chí kiểm artifact, profile và đường dẫn O9 đúng, kiểm soát được mọi chênh lệch giữa dữ liệu đo và bản chạy. Thiếu quyền hay hết hạn profile được ghi thành blocker cụ thể.

### 1B · Khóa oracle và chạy hồi quy tập trung

- [ ] Reviewer cung cấp digest độc lập cho seal Task9 và seal test hiện hành. Digest Task9 đã đối chiếu ngày lập là `sha256:f51d2e68fd6a90ff85a607146b9ea636fb02dc8e82c73a79d4ef7d2ec26b13c2`. So với `gh variable get T9_TEST_SEAL_R19_SHA256`. Giữ nguyên biến khi đã khớp.
- [ ] Trong các lệnh sau, `$approvedSeal` lấy từ hồ sơ reviewer. Chạy kiểm seal trước và sau từng lượt nghiệm thu. Kiểm exit ngay sau từng lệnh, lưu cả lần lỗi. Dùng đường dẫn thật của manifest và digest do reviewer giữ để kiểm riêng seal test bằng công cụ Bug-proof Testing.
- [ ] Kiểm thay đổi từ các vòng O9, M2, promotion và gate trong môi trường khóa. Dùng test tập trung trên Windows, kiểm thêm từng ca liên quan do test author xác định theo diff.

```powershell
python .verification/test_lock.py check --root . --manifest .verification/task9-seal.json --expected-digest $approvedSeal
uv run --locked --python 3.14 ruff check src tests scripts
uv run --locked --python 3.14 mypy --strict src tests scripts
uv run --locked --python 3.14 lint-imports
uv run --locked --python 3.14 python -m pytest -q tests/integration/test_sp4_remed_a_o9_daemon.py tests/integration/test_sp4_remed_b_review_flow.py tests/integration/test_sp4_remed_c_promotion.py tests/integration/test_sp4_remed_d_m2.py tests/architecture/test_sp4_remed_e_gate_f19.py
```

**Nghiệm thu 1B.** Kiểm seal thành công, đủ test đã chọn, 0 fail/error/XPASS, skip có căn cứ. Kiểm F01–F10 qua daemon và quyền gửi, F11–F15 qua operator và Delivery, F16–F18 qua oracle M2, F19 qua runner 3.11 ở bước 3B. Mọi lỗi mới đi theo mục 8.

### 1C · Phân loại CI cũ

- [ ] Đọc [run 49292823871](https://github.com/letruongdan/Super-brain2/actions/runs/49292823871), lưu job ID, OS/Python, partition, bước hỏng đầu tiên, dấu thời gian, log và receipt. Đánh dấu lỗi aggregate phát sinh do worker thiếu dữ liệu. Ghi rõ nếu artifact hết hạn.
- [ ] Đối chiếu từng nhóm với commit sửa sau `2609932c`. Kiểm riêng timeout ở serial, lỗi thiếu JUnit, inventory và khác biệt hệ điều hành. Xác nhận các ca chung cần kiểm trên macOS/Linux. Chọn cách đo hiện hành của `.github/workflows/ci.yml` và `scripts/gate.py`.

**Nghiệm thu 1C.** Mỗi nhóm lỗi có người phụ trách và phép kiểm lại. Trường hợp thiếu log cũ ghi rõ chưa rõ nguyên nhân và chỉ chốt bằng kết quả trên bản mới.

## 5. Bước 2 · Khóa candidate C

- [ ] Hội tụ thay đổi cần thiết từ bước 1, review diff lần cuối. Thực hiện `graphify update .` nếu đã sửa code. Nếu test, helper hay runner thay đổi, reviewer rà phạm vi và duyệt seal mới theo quy trình. Lưu manifest cũ.
- [ ] Chốt `$candidate = git rev-parse HEAD` trên checkout sạch. Ghi digest của wheel/shim, schema, lock, config và seal. Cấp cùng SHA cho các luồng 3A–3C. Tách receipt ngoài source cho tới khi kết thúc lượt đo.
- [ ] Nếu mã hoặc build đã thay đổi sau khi thu O9, quay lại 1A để xác minh lại hồ sơ tương ứng. Bản ghi phải chỉ rõ mã đã chạy và digest độc lập của mọi dữ liệu đầu vào ngoài source.

**Nghiệm thu 2.** Người tích hợp và reviewer thống nhất C và danh sách đầu vào. Có thể tái dựng checkout từ Git, không cần lấy file sản phẩm chưa commit ở worktree khác.

## 6. Bước 3 · Thu bằng chứng nghiệm thu

### 3A · M2 trên hai checkout thật

Dùng Windows, daemon cấu hình mặc định và profile đã duyệt. Các biến `$fixtureWork`, `$nativeWork` là hai thư mục mới, có ACL phù hợp. `$fixtureReceipt`, `$nativeReceipt` là hai file đầu ra riêng. `$taskSpec` là file đã duyệt ở 1A. Chỉ dùng cờ xác nhận chủ dự án khi đã có quyền cho ca đó.

```powershell
uv run --locked --python 3.14 python -m scripts.rehearse_m2 --mode fixture --work-dir $fixtureWork --output $fixtureReceipt
uv run --locked --python 3.14 python -m scripts.rehearse_m2 --mode native --owner-approved --task-spec $taskSpec --work-dir $nativeWork --output $nativeReceipt
```

| Ca | Điều kiện nghiệm thu | Bằng chứng reviewer kiểm |
|---|---|---|
| Nguồn và cấu hình | Native có `code_sha=C`, `repo_origin_kind=real_git_checkout`, `synthetic_repos_seeded=false` cho X/Y, lớp 2 đã quan sát, daemon mặc định | Task spec, HEAD X/Y, artifact và kết quả kiểm độc lập, version, config, observer |
| 1 · X trước promotion | A làm xong task thật và ghi skill. B nạp đúng revision tại X. | Chuỗi Delivery → ServedReceipt → ReadAck cùng task, principal, ref đầy đủ và digest tài nguyên |
| 1 · Y trước và sau | Y không được đề cử và đọc trực tiếp trả not_found trước duyệt. Approval thật gắn đúng manifest. B nạp qua MCP và làm đúng task ở Y. | Grant, transaction, ACK tại Y. Ghi riêng đã chọn, đã gửi, nhận đủ, agent khai áp dụng, hành vi quan sát |
| 2 · Mất kết nối | Gửi xong nhưng chưa ACK chỉ tính served_only | So số ACK và Usage trước/sau, không tăng lượt nạp |
| 3 · File local | File cùng digest được dùng ngoài MCP không tăng lượt nạp | Digest và số Delivery, ServedReceipt, ACK trước/sau |
| 4 · Hai biến thể | Hai biến thể tồn tại, pin X giữ đúng ref, số liệu tách riêng | Pin, revision epoch, digest, usage theo biến thể |
| 5 · Dừng phiên | Xác nhận host còn sống, đã có kết quả prepare_task và chưa tự ghi skill khi bị dừng. Review ghi draft/patch gắn đúng task hoặc phiên kế nhận pending đúng binding. | Session ID, task, thời điểm dừng, job và kết quả hoặc seam với lý do. Chỉ có succeeded_no_candidate chưa đạt ca này. |

- [ ] Đối chiếu JSON và quan sát gốc đã lọc. Kiểm `passed=true`, `live_layer2_verified=true`, `used_default_daemon_config=true`, `read_ack_verified.repo_x=true`, `read_ack_verified.repo_y=true` và `criterion5_verified=true`. So kết quả với từng dòng trong bảng.
- [ ] Ghi nhánh thực tế cho ca 5. Nếu native chỉ chứng minh fallback, giữ kết luận trong phạm vi đó. Lưu riêng bằng chứng ca dương O9 của A. Kiểm diff X/Y sau chạy, tách artifact dự kiến khỏi thay đổi ngoài dự kiến và bảo toàn dữ liệu người dùng.

**Nghiệm thu 3A.** Reviewer ký F16–F18 khi tất cả dòng đạt, receipt đúng C, không có dữ liệu nhạy cảm trong hồ sơ chia sẻ. Nếu thiếu checkout thật hoặc phải dùng fixture, để M2 ở trạng thái chờ.

### 3B · Full gate local Windows

- [ ] Đối chiếu topology với workflow tại C. Chạy lần lượt 3.11 và 3.14. Bố cục bảy partition theo Windows CI (quyết định chủ dự án 2026-12-20, G1) dùng kết quả tổng hợp chính thức. Trước khi chạy ghi cách đo và ngân sách mặc định dưới 300 giây cho mỗi worker và giá trị aggregate do gate tính. Nếu có quyết định riêng yêu cầu chạy nguyên suite một lệnh, lưu kết quả đó riêng và xử lý theo quyết định đã duyệt.
- [ ] Với mỗi phiên bản đặt `$pyVersion` thành `3.11` rồi `3.14`. Đặt `$runDir` là đường dẫn tuyệt đối riêng cho phiên bản và lần thử. Tạo cây thư mục mới cho mỗi attempt. Chạy check seal của 1B trước và sau cả khi có lỗi. Dùng launcher có log bền và receipt terminal khi chạy dài.

```powershell
$workers = Join-Path $runDir 'workers'
foreach ($part in 0..6) {
    $partitionEvidence = Join-Path $workers "part-$part"
    uv run --locked --python $pyVersion python scripts/gate.py --python $pyVersion --partition "$part/7" --evidence-dir $partitionEvidence
    if ($LASTEXITCODE -ne 0) { throw "Worker $part failed" }
}
uv run --locked --python $pyVersion python scripts/gate.py aggregate --python $pyVersion --partition-count 7 --workers-dir $workers --expected-commit $candidate --evidence-dir (Join-Path $runDir 'aggregate')
if ($LASTEXITCODE -ne 0) { throw "Aggregate failed" }
uv run --locked --python $pyVersion python -m tests.integration.test_kernel_performance --evidence-dir (Join-Path $runDir 'bench')
if ($LASTEXITCODE -ne 0) { throw "Benchmark failed" }
```

- [ ] Đối chiếu 7/7 worker riêng biệt cho mỗi Python. Chỉ đặt receipt của một lần thử dưới `workers`. Ghi `resolved_commit`, inventory digest, JUnit, counts, thời gian và lý do mọi skip. Đối chiếu biến động số ca với diff test và seed thu thập thực tế. Số 5.311 của phiên bản cũ chỉ làm mốc lịch sử.
- [ ] Kiểm cả hai aggregate đều `accepted=true`, lý do trống, đủ JUnit, 0 fail, 0 error, 0 XPASS. Cả hai benchmark đạt. Đối chiếu kết quả lint, mypy strict, import-linter, AST, giới hạn tệp và deadline sản phẩm, gồm `prepare_task` 1,5 giây.

**Nghiệm thu 3B.** Có hai bộ receipt hoàn chỉnh, cùng C và seal trước/sau đúng. Thiếu partition, JUnit hoặc terminal receipt giữ trạng thái chưa đạt. Không cộng các lượt pytest rời hoặc ghép worker khác SHA để ký.

### 3C · Đưa candidate lên PR và chạy hosted

- [ ] Khi có quyền push, kiểm tra lại remote tip và lịch sử. Nếu remote có thay đổi mới, đối chiếu và ghép có kiểm soát trước khi quay lại bước 2. Đẩy đúng candidate bằng fast-forward, xác nhận PR head bằng C. Giữ PR draft trong lúc xác minh.
- [ ] Theo workflow hiện hành, nhánh SP4 dùng sự kiện pull_request vào main. Tìm run đúng PR và head sau khi cập nhật. Đối chiếu cả SHA merge thử của GitHub, base và head C. Nếu GitHub dùng merge ref, so thay đổi so với C ở src, scripts, tests, schema, lock, CI và seal. Ghi rõ SHA thực tế của từng job.
- [ ] Thu worker Windows 0–6 cho mỗi Python, aggregate, benchmark, JUnit và kết quả seal. Kiểm trạng thái required checks của PR. Thu các ca macOS/Linux liên quan tới mã dùng chung, đặc biệt phần filesystem, định danh tiến trình và đường dẫn. Chỉ đưa lỗi riêng của adapter ngoài Windows vào backlog khi phù hợp quyết định dự án và quy tắc merge.
- [ ] Với job lỗi, lưu run ID, attempt, job, bước lỗi đầu tiên, receipt và nguyên nhân. Sửa theo mục 8 nếu có lỗi code. Rerun cùng SHA khi có lý do hạ tầng xác định. Kiểm lại các job aggregate phụ thuộc. Run skipped hoặc cancelled không chứng minh pass.

```powershell
gh pr view 4 --json headRefOid,baseRefOid,isDraft,mergeStateStatus,reviewDecision,statusCheckRollup
gh run list --branch sp4_review_promotion --event pull_request --limit 10 --json databaseId,headSha,status,conclusion,url
gh pr checks 4
```

**Nghiệm thu 3C.** Reviewer truy được từ PR → head/base → SHA chạy → từng receipt. Hai gate Windows và các kiểm tra bắt buộc đạt. Mọi thay đổi hành vi dùng chung theo OS có bằng chứng tương ứng. Việc xét full gate đa nền tảng cuối SP6 giữ theo quyết định dự án.

## 7. Bước 4 và 5 · Ký, tích hợp và bàn giao

### 4 · Review độc lập và ký SP4-6

- [ ] Đầu mối lập bảng cho F01–F19 trong ledger hiện có, ghi nguồn yêu cầu, người sửa, test author, RED/GREEN, mutation, reviewer, SHA cũ và bằng chứng còn hiệu lực trên C. Kèm các finding phát sinh sau 14/12. Với mỗi điểm còn mở, ghi rõ tác động và hành động đóng.
- [ ] Reviewer giai đoạn 1 kiểm oracle, seal, inventory, nguồn gốc task M2 và receipt thật. Reviewer giai đoạn 2 rà mã, đường vào sản phẩm, 11 lens, quyền gửi, restore, quota, activation và các biến thể lân cận. Hai bên có thể rà đồng thời. Yêu cầu ghi invariant, lens và biến thể cần kiểm cho từng finding mới.
- [ ] Lưu hai kết luận kèm SHA, thời gian, phạm vi và giới hạn. Cập nhật hồ sơ ký theo ngày thực tế ở `docs/notes/`, dẫn tới biên bản mới và giữ bản ngày 14/12 theo phạm vi lịch sử. Ghi digest và vị trí bền vững của receipt. Nếu thêm commit bằng chứng, ghi cả SHA C và HEAD tài liệu, kiểm diff, rà lại mọi file có thể tác động runner/host. Thu CI cho PR head cuối theo quy tắc nhánh.

**Nghiệm thu 4.** Đủ kết luận độc lập chấp thuận trong phạm vi ký, không còn finding chặn, F16 có task thật, đủ 3A–3C, README/hồ sơ bàn giao khớp với mã và các trường hợp hoãn có lý do, người phụ trách. Xác nhận chấp thuận của chủ dự án theo quy trình trước khi merge.

### 5 · Merge và xác nhận sau merge

- [ ] Kiểm lại HEAD, base, approvals, required checks và trạng thái merge của PR #4. Nếu base thay đổi, đối chiếu phần ảnh hưởng và chạy lại các ca cần thiết. Khi được phép, chuyển PR sang ready và merge theo quy tắc repo.
- [ ] Ghi merge SHA và tree main. So sánh các đầu vào đã nghiệm thu với bản trên main, kiểm CI sau merge và lưu URL cuối. Nếu phát sinh lỗi, giữ mục tích hợp mở và đưa về đúng luồng xử lý.
- [ ] Bàn giao SP5/SP6 các phiên bản kho thực tế, schema digest, API đọc/ghi skill, review, approval, Usage, accounting, provenance, trạng thái host, giới hạn vận hành và backlog còn hợp lệ. Rà lại hai mục cũ về tốc độ gate một lệnh và PATH qua junction trước khi chuyển tiếp.
- [ ] Lưu báo cáo đóng chi tiết tại `docs/reviews/YYYY-MM-DD-sp4-final-closure.md` với ngày ký thật, kết quả từng bước, link M2, CI, SHA, seal, finding và hai verdict. Chỉ xác nhận hoàn tất tích hợp khi main có bản đã duyệt và CI sau merge đạt theo phạm vi bắt buộc.

**Nghiệm thu 5.** Có đủ dấu vết từ C đến PR và main, hồ sơ ký SP4-6, CI cuối và báo cáo chuyển giao. Từ đó dùng SHA tích hợp làm baseline cho các việc SP5 phụ thuộc SP4.

## 8. Khi có lỗi hoặc gián đoạn

| Tình huống | Xử lý và điểm quay lại |
|---|---|
| Lỗi sản phẩm, test hoặc công cụ | Giữ một owner và ledger. Test author độc lập tạo RED đúng yêu cầu trên source trước sửa, giữ seal. Owner sửa nguyên nhân chung, chạy GREEN, ca đối chứng, mutation ở checkout riêng và hồi quy liên quan. Lập fix note đủ invariant, sibling sweep và 11 lens. Reviewer duyệt trước khi reseal. Quay lại 2 khi thay đầu vào candidate. |
| Chỉ thay hồ sơ hay bằng chứng | Đối chiếu từng tệp và digest. Receipt O9 được M2 đọc là đầu vào thực thi. Nếu ảnh hưởng hành vi, chạy lại phần liên quan. Ghi rõ lý do dùng lại bằng chứng còn hợp lệ. |
| Thiếu quyền, kinh phí hoặc host | Ghi chính xác bước bị chặn và đầu vào cần cung cấp. Tiếp tục các bước độc lập, giữ biên bản lần gọi đã có. |
| Chỉ còn job dài | Theo AGENTS.md, dùng cơ chế nền đã xác minh, lưu PID và thời điểm tạo thật của launcher/worker, command, cwd, SHA, log, terminal receipt và bước tiếp theo. Nếu thiếu PID ghi handle và lý do. Gửi checkpoint rồi kết thúc lượt. Khi tiếp tục, đọc receipt trước, chỉ kiểm tiến trình gốc một lần nếu còn thiếu. |

**Mẫu một dòng theo dõi** — `Bước | Owner | SHA chạy và SHA đối chiếu | Lệnh hoặc run ID | Bằng chứng và digest | Kết quả | Reviewer | Việc tiếp theo`. Chỉ ghi đạt khi đã kiểm đủ đầu ra của bước đó.
