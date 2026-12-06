# Bàn giao SP3-6 · Nghiệm thu & Chốt cổng (`execute_sprint_3_plan`)

- **Ngày:** 2026-12-06
- **Nhánh / Worktree hợp nhất:** `execute_sprint_3_plan` (tại `C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan`; worktree `sp3_skill_loop` đã gỡ bỏ).
- **Nhánh remote:** `origin/thuc_hien_ke_hoach_sp3` (`letruongdan/Super-brain2`).
- **Commit code/test đã seal:** `4f399307e099ecd7906bb7bfc094c5c22052c22b` (`sp3-6: reseal task9-seal.json after Codex R7 approval`).
- **Manifest seal (`.verification/task9-seal.json`):** 312 selector, SHA-256 `sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3` (`.verification/test_lock.py check` exit `0`).
- **GitHub Actions Repository Variable:**
  - Đã cập nhật `T9_TEST_SEAL_R19_SHA256 = sha256:9b8f110b3cc8ed5c9c2a42878ab770de033d8ba5cff29b483ca76ad1b6855bf3` (`2026-12-06T10:43:45Z`).
  - Giữ nguyên `SP2_M1_TEST_SEAL_SHA256 = sha256:aa40b155d0f41abbf825b7846a463b57ce7bd7ab5b6b9a562c0d8c584c61c5e7` (`2026-12-04T08:31:32Z`).
- **Fix note sửa lỗi cổng & typing:** [2026-12-06-sp3-6-gate-typing-fix-note.md](file:///C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/execute_sprint_3_plan/docs/reviews/2026-12-06-sp3-6-gate-typing-fix-note.md).

---

## 1. Tóm tắt thay đổi khắc phục (so với mốc `e38e91d3`)

Trên chuỗi commit `e38e91d3..4f399307` (`7078be5` → `0b7296a` → `b918415` → `3089962` → `3182d54` → `9ed0015` → `0426ecc` → `d1e39da` → `4f39930`):

1. **Tương thích `mypy` đa nền tảng (`win32`, `linux`, `darwin`):** Hoàn thiện Protocol conformance `SkillRevisionView` / `SkillCandidateRow.sections` (`_skill_delivery_store.py`), gỡ thuộc tính chết ở `SkillActivationGrantView` (`_skill_ports.py`) và gỡ `cast(...)` ở `_daemon_handoff_factory.py`; thu hẹp scope `sys.platform == "win32"` cho `scripts/gate.py`, `test_gate_receipt.py`, `test_apply_backup_mode.py`; bổ sung annotation/narrowing strict cho các ca SP3/SP2 test (`test_sp3_skill_submission.py`, `test_sp3_skill_usage.py`, `test_kernel_send_attempts.py`, `test_mcp_v2_schema.py`, `test_sp3_skill_restore.py`).
2. **Tương thích Python 3.14 POSIX & Windows symlink oracle (`tests/storage/test_sp3_skill_restore.py`):** Thêm `st_mode = stat.S_IFDIR` vào `_FakeReparseStat` và `_NonMountReparseStat`; tách riêng `test_snapshot_root_tree_real_broken_symlink` (không bao giờ skip khi `GITHUB_ACTIONS == "true"` và re-raise mọi `OSError` ngoài nhóm thiếu quyền/không hỗ trợ cục bộ) và chuẩn hóa so sánh `\\?\` trên Win32 qua `_matches_symlink_dst`.
3. **Đóng đủ các phát hiện R1–R7 của Codex:** Chặn comprehension lọc danh sách trong assertion (`proposals_dan` tại `test_sp3_skill_submission.py`, `receipt["phases"]` tại `test_gate_receipt.py`), kiểm tra đủ biên `16 KiB` chữ ký / `8 MiB` canonical bytes (bao gồm ca đa byte UTF-8) trong `_EdSshVerifier`, hoàn tất kiểm kê AST cho `.symlink_to` / `os.symlink` và đồng bộ trích dẫn `@HEAD` trong fix note trước khi reseal ở `4f39930`.

---

## 2. Sổ cái các lần chạy & Review (Ledger)

### 2.1. Các lần review độc lập Codex (`execute_sprint_3_plan`)

| Vòng | Commit | Kết quả | `SEAL_HOLD_LIFT` | Ghi chú |
|---|---|---|---|---|
| R1 | `7078be5` | `REQUEST_CHANGES` | `NO` | Phát hiện proposal filter comprehension, target symlink Win32, SSH verifier caps, fix note |
| R2 | `b918415` | `REQUEST_CHANGES` | `NO` | Siết oracle symlink CI non-skippable, biên `16 KiB`/`8 MiB`, độ phủ fix note |
| R3 | `3089962` | `REQUEST_CHANGES` | `NO` | Yêu cầu test chính xác biên `8 MiB` UTF-8 và duplicate entries `_matches_symlink_dst` |
| R4 | `3182d54` | `REQUEST_CHANGES` | `NO` | 4 P3 độ chính xác tài liệu/AST count/line span trong fix note (0 lỗi code) |
| R5 | `9ed0015` | `REQUEST_CHANGES` | `NO` | 1 P3 wording tại dòng 111 về mọi 32-byte key payload vs khóa hợp lệ |
| R6 | `0426ecc` | `REQUEST_CHANGES` | `NO` | 1 P3 quy chủ ngữ `Ed25519PublicKey.verify` vs `_EdSshVerifier.verify` ở dòng 113 |
| **R7** | **`d1e39da`** | **`APPROVE`** | **`YES`** | Đóng sạch P3 cuối cùng; rà đủ 11 lens trên diff R6→R7 và `e38e91d3..d1e39da` |

### 2.2. Các lần chạy thất bại trước mốc đạt (Failed Attempts)

1. **`e38e91d3` — Local Windows Python 3.11 (`scripts/gate.py --python 3.11 --time-budget-s 600`):**
   - `accepted = False`, `test_job_seconds = 600.219s`, `passed = 3239`, `failed = 1`, `skipped = 45`, `error = 0`.
   - Nguyên nhân: 103 lỗi `mypy` trên 6 file Windows, 1 fail contention ở `pytest-shard-0` (`test_sp2_4_wheel_crash_matrix[handoff-serve@handoff.after_commit_before_ack]`), và `pytest-shard-1` timeout tại `600.219s`.
2. **`e38e91d3` — Hosted CI run `47624417505`:**
   - Thất bại `mypy` 138 lỗi trong 9 file trên Linux/macOS; Python 3.14 Linux/macOS fail 2 test (`test_snapshot_root_tree_junction_and_broken_symlink`, `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse`); `windows-2022` Py 3.11 & 3.14 `part 2/6` fail `test_snapshot_root_tree_junction_and_broken_symlink` (`e38e91d3:2911`).
3. **`4f39930` — Hosted CI run `47640019630` (Attempt 1):**
   - 5/6 cell PASS và 0 fail/error test trên tất cả job; duy nhất `gate-worker (windows-2022, python 3.14, part 4/6)` timeout pha `pytest-serial` ở `300.066s` (vượt `0.066s` so với trần `300.0s`, còn 14 test chưa kịp chạy). Đã xử lý bằng `gh run rerun 47640019630 --failed` (Attempt 2 đạt toàn bộ).
4. **`4f39930` — Local Windows Python 3.11 full 6-shard (`--shards 6 --time-budget-s 600`, attempt `b7e94856`):**
   - `accepted = False`, `test_job_seconds = 600.25s`, `passed = 4418`, `failed = 1`, `skipped = 60`.
   - Nguyên nhân: CPU contention khi chạy 6 shard song song trên host 12 CPU làm `test_t9_client_sighting.py::test_tap_write_json_flushes_immediately_and_preserves_tight_client_deadline` vượt deadline `100ms` (`LoopbackTransportError`) và `pytest-serial` timeout `600.25s`. Thử fallback `--partition 0/3 --time-budget-s 600` bị `gate.py:3024` từ chối (`--time-budget-s cannot be combined with --partition`), nên chuyển sang chạy tuần tự 8 partition (`0/8..7/8`, `--shards 3`, ngân sách nghiêm ngặt `300.0s`/partition) + `scripts/gate.py aggregate`.

---

## 3. Bằng chứng nghiệm thu trên clean sealed SHA `4f399307e099ecd7906bb7bfc094c5c22052c22b`

### 3.1. Hosted CI 6/6 Cells — Run `47640019630` (Attempt 2)

- **URL:** `https://github.com/letruongdan/Super-brain2/actions/runs/47640019630` (`conclusion = success`, 22/22 jobs `success`, mỗi worker `< 300.0s`, 0 fail/error/XPASS).
- **Xác minh `test_snapshot_root_tree_real_broken_symlink`:** `status = passed` (KHÔNG bị skip) trong JUnit XML của **cả 6 cell** (`ubuntu-3.11`, `ubuntu-3.14`, `macos-3.11` `part-0`, `macos-3.14` `part-0`, `windows-3.11` `part-4`, `windows-3.14` `part-4`).

| Cell | `accepted` | `test_job_s` (max worker) | Passed | Skipped | Failed / Error / XPASS | Perf Receipt (`perf-4f399307*`) |
|---|---:|---:|---:|---:|---:|---|
| `ubuntu-latest`, Py `3.11` | `True` | `272.749s` | 4185 | 320 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=25.19ms, p95=29.97ms` |
| `ubuntu-latest`, Py `3.14` | `True` | `295.184s` | 4185 | 320 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=18.40ms, p95=78.33ms` |
| `macos-latest`, Py `3.11` | `True` | `203.523s` | 4178 | 327 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=20.17ms, p95=28.83ms` |
| `macos-latest`, Py `3.14` | `True` | `260.565s` | 4178 | 327 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=17.60ms, p95=27.38ms` |
| `windows-2022`, Py `3.11` | `True` | `297.734s` | 4456 | 55 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=58.51ms, p95=172.73ms` |
| `windows-2022`, Py `3.14` | `True` | `289.819s` (`part-4`: `289.774s`) | 4456 | 55 | 0 / 0 / 0 | `accepted=True`, `warm_prepare p50=43.99ms, p95=150.90ms` |

### 3.2. Local Windows Gates (8 Sequential Partitions + Aggregate)

Mỗi cấu hình chạy tuần tự 8 partition `0/8..7/8` (`--shards 3`, ngân sách nghiêm ngặt `300.0s`/worker) và gộp bằng `scripts/gate.py aggregate --partition-count 8 --expected-commit 4f399307e099ecd7906bb7bfc094c5c22052c22b`:

| Cấu hình | `accepted` | Max Worker `test_job_s` | Passed | Skipped | Failed / Error / XPASS | Ghi chú skipped |
|---|---:|---:|---:|---:|---:|---|
| Local Windows Py `3.11.9` | `True` | `209.875s` (worker `6/8`) | 4451 | 60 | 0 / 0 / 0 | Gồm `test_snapshot_root_tree_real_broken_symlink` skip do `WinError 1314` trên tài khoản non-CI (đã pass unskipped ở CI `windows-2022`) |
| Local Windows Py `3.14.3` | `True` | `202.180s` (worker `0/8`) | 4451 | 60 | 0 / 0 / 0 | Gồm `test_snapshot_root_tree_real_broken_symlink` skip do `WinError 1314` trên tài khoản non-CI (đã pass unskipped ở CI `windows-2022`) |

### 3.3. Kernel Benchmark & O5 Selector Corpus (Py `3.14.3` trên `4f39930`)

- **Kernel Performance Suite (`uv run --no-sync pytest -q -s tests/integration/test_kernel_performance.py`):** `72 passed in 4.96s` (`exit 0`).
- **O5 Local Selector Corpus (`docs/notes/sp3-0-fixtures/o5-selector-corpus.json`):**
  - `pytest -q -s tests/integration/test_sp3_skill_delivery.py -k test_o5_local_selector_corpus_accuracy_budget_and_latency`: `1 passed, 4 deselected in 0.23s`.
  - Đo kiểm độc lập trên `62` skill, `50` lesson, `14` query (`q01..q12b`):
    - **Độ chính xác (`passed_count / query_count`):** `14 / 14` (`100%`, `accuracy_rate = 1.0`).
    - **`jev_enabled` / `total_provider_invocations`:** `false` / `0`.
    - **Độ trễ lọc cục bộ (mục tiêu `< 50.0 ms`):** `min = 0.4643 ms`, `mean = 0.7359 ms`, `median = 0.7342 ms`, `max = 0.863 ms`.
    - **`max_wire_utf8_bytes`:** `7753` bytes.

---

## 4. Ràng buộc kiến trúc & Vệ sinh repo

- **Giới hạn kích thước module `src/**/*.py`:** `300` file, lớn nhất `600` dòng (`src/superbrain/storage/store.py`), `0` file vượt 600 dòng (`over_600 = []`).
- **Ranh giới OS:** `0` tham chiếu `sys.platform` / `os.name` / `platform.system` ngoài `src/superbrain/adapters/os/` (`os_violations = []`).
- **Import Linter (`lint-imports`):** `2 kept, 0 broken` (`layers KEPT`, `forbidden KEPT`, kiểm tra cả cục bộ lẫn trong mọi receipt CI).
- **Type Check (`mypy` `strict = true`):** `0` lỗi trên toàn bộ `595` file nguồn ở cả 3 nền tảng `win32`, `linux`, `darwin`.
- **Trạng thái `.gate/` & Working Tree:** Đã xóa `.gate/`, chỉ duy nhất `execute_sprint_3_plan` là worktree SP3, và `.verification/task9-seal.json` giữ nguyên `exit 0` cho digest đã công bố.
