# Biên bản Nghiệm thu & Bàn giao SP3-6 (`execute_sprint_3_plan`)

- **Trạng thái SP3 (`SP3-1..SP3-6`):** **`CLOSED` (06/12/2026)** trên **sealed SHA `4f399307e099ecd7906bb7bfc094c5c22052c22b`** (`sp3-6: reseal task9-seal.json after Codex R7 approval`).
- **Tách trạng thái M1/M2 native:** Trạng thái **`CLOSED`** này áp dụng riêng cho toàn bộ phạm vi SP3 (`SP3-1..SP3-6` và các fixture bàn giao M2 trong phạm vi SP3). **M1** do SP2 sở hữu; **M2 native tiếp tục theo dõi cùng SP4** theo đường găng của plan SP3.
- **Worktree / Nhánh hợp nhất:** `execute_sprint_3_plan` (`C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan`, worktree `sp3_skill_loop` đã gỡ bỏ); nhánh remote `origin/thuc_hien_ke_hoach_sp3` (`letruongdan/Super-brain2`).

---

## 1. Bảng ghim SHA & Hồ sơ ký biên bản SP3-6

Mọi bằng chứng code, test, review, receipt và đo kiểm của biên bản SP3-6 được ghim cứng theo SHA commit code/test cuối `4f399307e099ecd7906bb7bfc094c5c22052c22b` (chỉ có các commit tài liệu/đóng sổ sau `4f39930`, không chạm bất kỳ file mã, schema hay file trong seal nào):

| Thành phần ghim | Đường dẫn / ID | SHA / Digest chính thức |
|---|---|---|
| **Commit code/test đã seal** | `execute_sprint_3_plan` (`4f39930`) | `4f399307e099ecd7906bb7bfc094c5c22052c22b` |
| **`tracked_digest` / `config_digest` / `lock_digest`** | Theo `.gate` receipt tại `4f39930` | `tracked`: `sha256:fa8491b9b72906f21b159f17fc9fde5396c5151633d1432edfc3a2ae39c837a4`<br>`config`: `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0`<br>`lock`: `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b` |
| **Schema v2** | [mcp-tools-v2.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/schemas/mcp-tools-v2.json) | `sha256:109906c1da27b9a35af6bd4a7ae374c83e769e81d30674d7baadcbe267db0b46` |
| **Manifest seal (`312` selectors)** | [task9-seal.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/.verification/task9-seal.json) (`T9_TEST_SEAL_R19_SHA256`) | `sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3`<br>(Giữ nguyên `SP2_M1_TEST_SEAL_SHA256 = sha256:aa40b155d0f41abbf825b7846a463b57ce7bd7ab5b6b9a562c0d8c584c61c5e7`) |
| **Receipt Windows local Py `3.11.9` gốc (đính kèm nguyên bản)** | [receipt-local-win-py311-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/receipt-local-win-py311-4f39930.json) | File SHA-256: `sha256:c0d46ed3356c9a1da9b2befb20835c99973e891d9cabc3d7e8900cfe5a292495`<br>`receipt_digest`: `sha256:15d1847da44f0848886acb46701a04c12b9dddac1f8cc329c87f2a92e12eeb4c` |
| **Receipt Windows local Py `3.14.3` gốc (đính kèm nguyên bản)** | [receipt-local-win-py314-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/receipt-local-win-py314-4f39930.json) | File SHA-256: `sha256:0148613f9ad51805098bd562c21a86105fefd9356fa7777e05e7c99c436d0971`<br>`receipt_digest`: `sha256:bb839d755b2069738a2a5871e51e010339224502dc0c465dca9ca80b7c0b6f85` |
| **Hosted CI Run `47640019630` (Attempt 2 · 6/6 Cells)** | `https://github.com/letruongdan/Super-brain2/actions/runs/47640019630` | `headSha = 4f399307e099ecd7906bb7bfc094c5c22052c22b` (`conclusion = success`, 22/22 jobs)<br>`win-3.11` `receipt_digest`: `sha256:6f656fde99a080c214d220fb6d8842c94ef67fe6bf1c844e5a1172fbf54c6ae1`<br>`win-3.14` `receipt_digest`: `sha256:03c0bcc539d0393e07b3c63720f70582a322d690ce814a8ad8671e1d39d638a5` |
| **Kết quả đo O5 (đính kèm nguyên bản)** | [o5-selector-report-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/o5-selector-report-4f39930.json) | File SHA-256: `sha256:9ab446a7b1f371d1439a331767d1839adac64a4d0a6b80103803275a06e9b692` |
| **Biên bản reviewer Codex R7 (`APPROVE`)** | [2026-12-06-sp3-6-codex-r7-approval.md](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/reviews/2026-12-06-sp3-6-codex-r7-approval.md) | File SHA-256: `sha256:36d3e3148588cb223301d1b6bffcc11014a6e200f0c511718cd330b6fb6ce20c` (`d1e39da`, `VERDICT: APPROVE`, `SEAL_HOLD_LIFT: YES`) |
| **Fix note sửa lỗi cổng & typing (11 lens)** | [2026-12-06-sp3-6-gate-typing-fix-note.md](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/reviews/2026-12-06-sp3-6-gate-typing-fix-note.md) | Khóa chứng cứ R1–R7 theo từng lớp defect |
| **Plan SP3 đã đóng checklist SP3-6** | [2026-11-26-sp3-skill-loop.md](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/superpowers/plans/2026-11-26-sp3-skill-loop.md#L91-L95) | Mục `SP3-6` (`[x]`) và trạng thái `CLOSED` trên `4f39930` |

---

## 2. Đối chiếu hai Receipt Windows Local gốc (`4f39930`)

Cả hai receipt Windows local đính kèm tại [receipt-local-win-py311-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/receipt-local-win-py311-4f39930.json) và [receipt-local-win-py314-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/receipt-local-win-py314-4f39930.json) đều được tạo bằng quy trình **chạy tuần tự 8 partition (`0/8..7/8`, `--shards 3`, ngân sách nghiêm ngặt `300.0s`/worker)** rồi gộp bằng `scripts/gate.py aggregate --partition-count 8 --expected-commit 4f399307e099ecd7906bb7bfc094c5c22052c22b`:

- **Đối chiếu danh tính & seal:** Cả hai lượt `start` và `end` ở mọi worker lẫn aggregate receipt đều ghi `commit = 4f399307e099ecd7906bb7bfc094c5c22052c22b`, `tree_clean = True`, cùng `config_digest` / `lock_digest` / `tracked_digest`, khớp manifest seal `.verification/task9-seal.json` (`312` files, `sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3`).
- **Đối chiếu inventory & kết quả:** `full_collected_count = 4511`, `test_count = 4511`, `test_inventory_digest = junit_inventory_digest = sha256:4c3b830bea1b3eae1b507f0f5c5ce3e3a33cb020de0ad331f26b8b50cbadca3a` (trùng khớp tuyệt đối với inventory của hai cell `windows-2022` trên CI `47640019630`); `accepted = True`, `passed = 4451`, `skipped = 60`, `failed = 0`, `error = 0`, `xfailed = 0`, `xpassed = 0`, `reasons = []`.
- **Làm rõ thời gian đo (`timing_contract = parallel_max_per_worker_bounded_300s`):**
  - Hai giá trị **`209.875s`** (Py `3.11.9`, worker `6/8`) và **`202.180s`** (`202.179937s`, Py `3.14.3`, worker `0/8`) là **thời gian của worker chậm nhất (`max worker test_job_seconds`)** trong số 8 partition (mỗi worker `< 300.0s` đúng hợp đồng `aggregate`).
  - **Tổng cộng thời gian chạy tuần tự 8 partition (`worker_sum_seconds`):**
    - Py `3.11.9`: `1329.781s` (`[182.563, 147.422, 175.766, 152.562, 149.687, 139.640, 209.875, 172.266]`).
    - Py `3.14.3`: `1328.515s` (`[202.180, 171.338, 162.286, 140.497, 147.155, 132.702, 183.837, 188.521]`).
- **Đối chiếu 5 ca skip chỉ có ở máy Windows local (`60` skip local vs `55` skip CI `windows-2022`):** Cả 5 ca chênh lệch đều do tài khoản người dùng Windows local không giữ `SeCreateSymbolicLinkPrivilege` (`WinError 1314`) và **cả 5 đều `passed` (không skip) trên `windows-2022` ở CI `47640019630`**:
  1. `tests/storage/test_remediation_c04_r8_backup_files.py::test_a_backup_file_that_is_a_symlink_is_refused[policy-manifest]`
  2. `tests/storage/test_remediation_c04_r8_backup_files.py::test_a_backup_file_that_is_a_symlink_is_refused[policy-snapshot]`
  3. `tests/storage/test_remediation_c04_r8_backup_files.py::test_a_backup_file_that_is_a_symlink_is_refused[store-manifest]`
  4. `tests/storage/test_remediation_c04_r8_backup_files.py::test_a_backup_file_that_is_a_symlink_is_refused[store-snapshot]`
  5. `tests/storage/test_sp3_skill_restore.py::test_snapshot_root_tree_real_broken_symlink`

---

## 3. Tóm tắt thay đổi khắc phục (so với mốc `e38e91d3`)

Trên chuỗi commit `e38e91d3..4f399307` (`7078be5` → `0b7296a` → `b918415` → `3089962` → `3182d54` → `9ed0015` → `0426ecc` → `d1e39da` → `4f39930`):

1. **Tương thích `mypy` đa nền tảng (`win32`, `linux`, `darwin`):** Hoàn thiện Protocol conformance `SkillRevisionView` / `SkillCandidateRow.sections` (`_skill_delivery_store.py`), gỡ thuộc tính chết ở `SkillActivationGrantView` (`_skill_ports.py`) và gỡ `cast(...)` ở `_daemon_handoff_factory.py`; thu hẹp scope `sys.platform == "win32"` cho `scripts/gate.py`, `test_gate_receipt.py`, `test_apply_backup_mode.py`; bổ sung annotation/narrowing strict cho các ca SP3/SP2 test.
2. **Tương thích Python 3.14 POSIX & Windows symlink oracle (`tests/storage/test_sp3_skill_restore.py`):** Thêm `st_mode = stat.S_IFDIR` vào `_FakeReparseStat` và `_NonMountReparseStat`; tách riêng `test_snapshot_root_tree_real_broken_symlink` (không skip khi `GITHUB_ACTIONS == "true"` và re-raise mọi `OSError` ngoài thiếu quyền/không hỗ trợ cục bộ) và chuẩn hóa so sánh `\\?\` trên Win32 qua `_matches_symlink_dst`.
3. **Đóng đủ các phát hiện R1–R7 của Codex:** Thay filtering list comprehension bằng assertion từng phần tử (`proposals_dan`, `receipt["phases"]`), kiểm tra đủ biên `16 KiB` chữ ký / `8 MiB` canonical bytes (gồm ca đa byte UTF-8) trong `_EdSshVerifier`, hoàn tất kiểm kê AST (`13` `os.symlink` / `8` file, `26` `.symlink_to` / `24` file) và đồng bộ trích dẫn `@HEAD` trong fix note trước khi reseal ở `4f39930`.

---

## 4. Lịch sử kiểm thử & Sổ cái toàn bộ các lần chạy (kể cả lượt thất bại)

### 4.1. Các lần review độc lập Codex (`execute_sprint_3_plan`)

| Vòng | Commit | Kết quả | `SEAL_HOLD_LIFT` | Ghi chú |
|---|---|---|---|---|
| R1 | `7078be5` | `REQUEST_CHANGES` | `NO` | Proposal filter comprehension, target symlink Win32, SSH verifier caps, fix note |
| R2 | `b918415` | `REQUEST_CHANGES` | `NO` | Symlink CI non-skippable, biên `16 KiB`/`8 MiB`, độ phủ fix note |
| R3 | `3089962` | `REQUEST_CHANGES` | `NO` | Yêu cầu test chính xác biên `8 MiB` UTF-8 và duplicate entries `_matches_symlink_dst` |
| R4 | `3182d54` | `REQUEST_CHANGES` | `NO` | 4 P3 độ chính xác tài liệu/AST count/line span trong fix note (0 lỗi code) |
| R5 | `9ed0015` | `REQUEST_CHANGES` | `NO` | 1 P3 wording tại dòng 111 về mọi 32-byte key payload vs khóa hợp lệ |
| R6 | `0426ecc` | `REQUEST_CHANGES` | `NO` | 1 P3 quy chủ ngữ `Ed25519PublicKey.verify` vs `_EdSshVerifier.verify` ở dòng 113 |
| **R7** | **`d1e39da`** | **`APPROVE`** | **`YES`** | Đóng sạch P3 cuối cùng; rà đủ 11 lens trên diff R6→R7 và `e38e91d3..d1e39da` |

### 4.2. Toàn bộ các lần chạy thất bại / đỏ (giữ nguyên trong lịch sử)

1. **`e38e91d3` — Local Windows Python 3.11 (`scripts/gate.py --python 3.11 --time-budget-s 600`):**
   - `accepted = False`, `test_job_seconds = 600.219s`, `passed = 3239`, `failed = 1`, `skipped = 45`, `error = 0` (`mypy` 103 lỗi / 6 file Windows, fail contention `test_sp2_4_wheel_crash_matrix[handoff-serve@handoff.after_commit_before_ack]`, `pytest-shard-1` timeout).
2. **`e38e91d3` — Hosted CI run `47624417505`:**
   - Thất bại `mypy` 138 lỗi / 9 file trên Linux/macOS; Py 3.14 Linux/macOS fail `test_snapshot_root_tree_junction_and_broken_symlink` và `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse`; `windows-2022` `part 2/6` fail `test_snapshot_root_tree_junction_and_broken_symlink` (`e38e91d3:2911`).
3. **`4f39930` — Hosted CI run `47640019630` (Attempt 1):**
   - 5/6 cell PASS và 0 fail/error test; riêng `gate-worker (windows-2022, python 3.14, part 4/6)` timeout pha `pytest-serial` ở `300.066s` (vượt `0.066s` trần `300.0s`, còn 14 test chưa chạy). Rerun ở Attempt 2 đạt toàn bộ 22/22 jobs.
4. **`4f39930` — Local Windows Python 3.11 chạy đồng thời 6 shard (`--shards 6 --time-budget-s 600`, attempt `b7e94856`):**
   - `accepted = False`, `test_job_seconds = 600.250s`, `passed = 4418`, `failed = 1`, `skipped = 60` (`test_t9_client_sighting.py::test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline` miss deadline `100ms` do CPU contention và `pytest-serial` timeout `600.250s`; fallback `--partition 0/3 --time-budget-s 600` bị `gate.py:3024` từ chối). Thay bằng chạy tuần tự 8 partition (`0/8..7/8`, `--shards 3`) + `aggregate` và **PASS cả Py 3.11 lẫn Py 3.14**.
5. **`39a5db3` (docs-only handover commit đầu tiên) — Hosted CI run `47647712841` (`https://github.com/letruongdan/Super-brain2/actions/runs/47647712841`):**
   - `17/22` jobs `success`, `5` jobs Windows thất bại:
     - `gate-worker (windows-2022, python 3.14, part 4/6)` (`146076391911`): `pytest-shard-3` timeout tại `300.126s` (`589 passed, 18 skipped`, thiếu 5+ test chưa chạy).
     - `gate-worker (windows-2022, python 3.11, part 4/6)` (`146076392060`): `pytest-serial` timeout tại `300.109s` (`687 passed, 18 skipped`, thiếu 5+ test `test_i4_a1_a2_job_lifecycle.py`).
     - `gate-worker (windows-2022, python 3.14, part 3/6)` (`146076392076`): `645 passed, 1 failed, 3 skipped` — `tests/integration/test_doctor_sp2_probes.py::test_m1_outbox_replay_gap_isolation_idempotency_quarantine_and_zero_secret_leak` fail với `KeyError: 'overall_status'`.
     - Kéo theo 2 job `aggregate` (`windows-2022` Py 3.11 & Py 3.14) đỏ.
   - Ghi nhận vào **backlog hậu SP3**: (a) cân bằng lại partition/thời gian `windows-2022 part 4/6` đang sát ngưỡng `290–300s`, và (b) điều tra ca intermittent `KeyError: 'overall_status'` ở `test_doctor_sp2_probes.py` trên runner Windows Py 3.14 (không ảnh hưởng nội dung đã nghiệm thu & khóa seal ở SHA `4f39930`).

---

## 5. Bằng chứng đạt chuẩn trên sealed SHA `4f399307e099ecd7906bb7bfc094c5c22052c22b`

### 5.1. Hosted CI 6/6 Cells — Run `47640019630` (Attempt 2)

- **URL:** `https://github.com/letruongdan/Super-brain2/actions/runs/47640019630` (`conclusion = success`, `22/22` jobs `success`, mọi worker `< 300.0s`, `0` fail/error/XPASS).
- **`test_snapshot_root_tree_real_broken_symlink`:** `status = passed` (không skip) trong JUnit XML của **cả 6 cell**.

| Cell | `accepted` | `test_job_s` (max worker) | Passed | Skipped | Failed / Error / XPASS | Perf (`perf-4f399307*`) |
|---|---:|---:|---:|---:|---:|---|
| `ubuntu-latest`, Py `3.11` | `True` | `272.749s` | 4185 | 320 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=25.19ms, p95=29.97ms` |
| `ubuntu-latest`, Py `3.14` | `True` | `295.184s` | 4185 | 320 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=18.40ms, p95=78.33ms` |
| `macos-latest`, Py `3.11` | `True` | `203.523s` | 4178 | 327 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=20.17ms, p95=28.83ms` |
| `macos-latest`, Py `3.14` | `True` | `260.565s` | 4178 | 327 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=17.60ms, p95=27.38ms` |
| `windows-2022`, Py `3.11` | `True` | `297.734s` | 4456 | 55 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=58.51ms, p95=172.73ms` |
| `windows-2022`, Py `3.14` | `True` | `289.819s` (`part-4`: `289.774s`) | 4456 | 55 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=43.99ms, p95=150.90ms` |

### 5.2. Local Windows Gates (8 Sequential Partitions + Aggregate)

| Cấu hình | Receipt đính kèm | `accepted` | Slowest Worker `test_job_s` | Tổng 8 worker | Passed | Skipped | Failed / Error / XPASS |
|---|---|---|---|---:|---:|---:|---:|
| Local Windows Py `3.11.9` | [receipt-local-win-py311-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/receipt-local-win-py311-4f39930.json) | `True` | `209.875s` (worker `6/8`) | `1329.781s` | 4451 | 60 | 0 / 0 / 0 |
| Local Windows Py `3.14.3` | [receipt-local-win-py314-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/receipt-local-win-py314-4f39930.json) | `True` | `202.180s` (worker `0/8`) | `1328.515s` | 4451 | 60 | 0 / 0 / 0 |

### 5.3. Kernel Benchmark & O5 Selector Corpus (Py `3.14.3` trên `4f39930`)

- **Kernel Performance (`tests/integration/test_kernel_performance.py`):** `72 passed in 4.96s` (`exit 0`).
- **O5 Selector Corpus ([o5-selector-corpus.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-0-fixtures/o5-selector-corpus.json) · [o5-selector-report-4f39930.json](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/notes/sp3-6-receipts/o5-selector-report-4f39930.json)):**
  - `test_o5_local_selector_corpus_accuracy_budget_and_latency`: `1 passed, 4 deselected in 0.23s`.
  - `62` skills, `50` lessons, `14` queries (`q01..q12b`): `passed_count = 14 / 14` (`100%`, `accuracy_rate = 1.0`), `jev_enabled = false`, `total_provider_invocations = 0`, latency `min = 0.4643 ms`, `mean = 0.7359 ms`, `median = 0.7342 ms`, `max = 0.863 ms` (mục tiêu `< 50.0 ms`), `max_wire_utf8_bytes = 7753`.

---

## 6. Đầu mối bàn giao cho SP4–SP6 & M2 native

| Bên nhận bàn giao | Nhánh / Worktree hiện hành | Bề mặt & Fixture SP3 đã bàn giao | Ghi chú phụ thuộc & tiếp nối |
|---|---|---|---|
| **SP4** (`review_promotion`) | `sp4_review_promotion` (`C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion`) | Đường đọc theo scope (`prepare_task`, `search_knowledge`, `get_artifact`), `SkillRef` bất biến `(skill_id, revision_epoch, revision, digest)`, `skill_activate`, hợp đồng đầu mối approval lô & trường handoff `skill_review_pending` / `skill_promote`, DTO `SkillUsage` có kiểu ở `application`, bộ fixture chứng minh đường nạp MCP trong phạm vi SP3 cho diễn tập M2 | Job rà soát hậu phiên, receipt sự kiện rà và thực thi `skill_promote` do SP4 sở hữu. **M2 native (diễn tập Claude Code & Codex trên host thật được duyệt) tiếp tục theo dõi cùng SP4.** |
| **SP5** (`lessons_jev`) | `sp5_parallel_work` (`C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp5_parallel_work`) | Seam selector thuần `src/superbrain/domain/selection/local.py`, điều kiện tích hợp corpus/lessons theo mốc O5 (`40/40` ứng viên trước chấm điểm, tối đa `10/10` đề cử, `4.000` token mặc định, `< 50 ms`, `jev_enabled = false` mặc định) | SP5 ghép bài học đứng riêng, nhập danh mục và bật Jev theo đúng ranh giới phạm vi roadmap. |
| **SP6** (`public_reporting`) | `sp6_parallel_work` (`C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp6_parallel_work`) | Dữ liệu có cấu trúc ở tầng `application/` trước format CLI, kiểu/ranh giới phạm vi `public` đang giữ chỗ (`reserved`, chưa mở đường serve công khai), seam holdout đã pin và lineage `ServedReceipt` / `ReadAck` | SP6 dựng gói xuất công khai, báo cáo và vận hành holdout dựa trên provenance và policy đã pin. |

---

## 7. Ràng buộc kiến trúc, Vệ sinh repo & Chốt ký

- **`src/**/*.py`:** `300` file, lớn nhất `600` dòng ([store.py](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/src/superbrain/storage/store.py)), `0` file vượt `600` dòng.
- **Ranh giới OS:** `0` tham chiếu `sys.platform` / `os.name` / `platform.system` ngoài `src/superbrain/adapters/os/`.
- **Kiểm tra tĩnh:** `ruff check src/ tests/ scripts/` passed; `lint-imports` đạt `2 kept, 0 broken`; `mypy` (`strict = true`) đạt `0` lỗi trên `595` file ở cả `win32`, `linux`, `darwin`.
- **Chốt ký đóng SP3-6:** Ký đóng mục **SP3-6** (`SP3-1..SP3-6` **`CLOSED`**) trên **sealed SHA `4f399307e099ecd7906bb7bfc094c5c22052c22b`**, manifest seal **`sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3`**, dựa trên phê duyệt Codex R7 (`VERDICT: APPROVE`, `SEAL_HOLD_LIFT: YES`), hosted CI `47640019630` Attempt 2 (`6/6` cell + unskipped native symlink `passed`), hai receipt Windows local Py `3.11.9` & Py `3.14.3` đính kèm, benchmark kernel và báo cáo O5. **M2 native tiếp tục theo dõi cùng SP4.**
