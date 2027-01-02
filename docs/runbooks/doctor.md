# Runbook · `brain doctor`

Tài liệu vận hành cho lệnh tự chẩn đoán (SP1 đợt 4, đặc tả §13). Mọi đường dẫn trong lệnh phải là đường dẫn tuyệt đối.

## 1. Chế độ chạy

| Lệnh | Khi nào dùng | Hành vi |
|---|---|---|
| `brain doctor --config <ABS>` | Máy chủ có file config của daemon | Daemon đang phục vụ (có endpoint, giữ writer lock): gửi yêu cầu báo cáo đầy đủ qua kênh operator TLS đã pin. Không có endpoint và không ai giữ writer lock: đọc offline. |
| `brain doctor --profile <ABS>` | Máy client chỉ có profile operator | Như trên. Không dùng chung được với `--config`. |
| `brain doctor --config <ABS> --offline` | Cố ý đọc kho trực tiếp | Chỉ đọc: không lấy writer lease, không đổi byte nào. Nếu writer lock đang bị giữ thì trả `store_busy`. Vẫn chẩn đoán được khi schema mới hơn bản đang cài. |
| `brain doctor … --checkout <ABS>` | Kiểm thêm một checkout | So theo dạng chuẩn của hệ điều hành. Report của một checkout không bao giờ được trả cho lời gọi toàn kho. |
| `brain doctor … --wait-ms <0..10000>` | Chờ job doctor đang chạy | Mặc định 10000. Hết thời gian chờ thì trả `status: running` kèm `job_id`, không có nội dung báo cáo; chạy lại lệnh để đọc kết quả. |
| `brain doctor … --rescan` | Vừa sửa xong một lỗi, muốn quét lại | Khi daemon đang chạy, `brain doctor` dùng lại báo cáo đã lưu chưa quá 15 phút. Trước khi dùng lại, nó chỉ kiểm lại quyền thư mục, hàng đợi thu sự kiện, việc vừa chạy `--fix` và việc kho vừa restore hay daemon vừa khởi động lại; thay đổi khác phải dùng `--rescan` mới thấy. Dòng `Scan finished at` là giờ quét xong (UTC), kèm `stored report` khi dùng lại; trong JSON là `scan_finished_at` và `reused` (`true` hoặc `false`). `--rescan` bỏ báo cáo cũ và quét mới. Nếu đang có lượt quét chạy dở thì mọi lời gọi, có `--rescan` hay không, đều chờ lượt đó; lượt đó có thể đã bắt đầu trước lúc sửa xong. Hết giờ chờ thì chạy lại lệnh **không** kèm `--rescan` để đọc kết quả. Đọc offline và `--fix` luôn kiểm lại nên cờ này không đổi gì, và kết quả của hai cách đó không có hai trường trên. |
| `brain doctor … --json` | Dùng cho script | Kết quả là `{"ok": true, "data": …}`, hoặc `{"ok": false, "error": {"code", "message"}}` khi lỗi. |
| `brain doctor --config|--profile <ABS> --fix` | Áp dụng mọi thao tác sửa an toàn (§3) qua daemon | Chỉ chạy online và cần credential operator thuộc **chủ kho đã ghim** (`store_owner`). Operator hợp lệ khác hoặc khi chưa ghim `store_owner` đều bị từ chối fail-closed với `not_found` (mã thoát `1`, không chạy thao tác nào). Dùng cùng `--offline`, hoặc khi daemon không phục vụ, thì trả `daemon_unavailable`. |

**Mã thoát:** `0` khi có báo cáo, kể cả báo cáo chứa WARN hoặc FAIL; `1` khi gặp lỗi có mã (auth, TLS, scope, daemon không sẵn sàng, identity lệch, store bận…); `2` khi cú pháp sai (`invalid_input`).

**Bảo vệ kiểu fail-closed:** khi lỗi pin, revocation, scope hay identity, lệnh trả lỗi có mã và **không** tự chuyển sang đọc offline. Nếu không có cách xác định ai đang giữ writer lock, lệnh trả `capability_unavailable`.

## 2. Đọc báo cáo

Mỗi mục check có các trường `group`, `name`, `status` (`PASS`, `WARN` hoặc `FAIL`), `reason`, `detail` và `remediation`. Khi một check thiếu bằng chứng native xác minh, phát hiện drift/lỗi quyền hay một nhật ký chưa được đọc hết, nó trả `WARN` hoặc `FAIL` kèm `reason` riêng, không bao giờ làm giả `PASS`. Khi chạy bare CLI chưa nối adapter SP2, `capture.probe` trả `PASS` với `reason="sp2_not_wired"`; trên `run_m1_handover_probe` (`capture.sp2_probes`), thiếu adapter trả `WARN` với `reason="capture_probe_unattached"`; còn `--fix replay_outbox` / `restart_daemon` khi thiếu adapter trả `capability_unavailable`.

| Nhóm | Mã check |
|---|---|
| daemon | `daemon.schema_version`, `daemon.writer_lock` |
| storage | `storage.sqlite_integrity`, `storage.wal_size`, `storage.cas_sample` (FAIL `cas_digest_mismatch` khi nội dung file bị đổi; WARN `files_not_readable` khi có file lúc đó không đọc được), `storage.orphan_blobs`, `storage.ledger_projection_match`, `storage.policy_reconcile`, `storage.disk_space`, `storage.latest_backup`, `storage.durability`, `storage.accounting_locks`, `storage.pending_restore_tombstones`, `storage.active_turn_intents`, `storage.incomplete_journals`, `storage.recovery_lock` (chỉ hiện khi có khóa, hoặc khi không hỏi được: WARN `recovery_lock_unknown`; hỏi lại ở mỗi lần chạy `brain doctor`, cả với `--offline`, và không nằm trong `get_health(deep=true)` hay kết quả của `--fix`: sau `--fix` hãy chạy lại `brain doctor`) |
| permissions | `permissions.tree` (quyền rộng, link, reparse point; cũng FAIL, với lý do `could_not_check`, khi có file hay thư mục không xem được nên lượt kiểm chưa trọn) |
| identity | `identity.signers`, `identity.credentials` |
| skill | `skill.status` (WARN `skills_waiting` khi có skill hoặc bản gộp chờ bạn quyết định, xem bằng `brain skill list`; FAIL `skills_damaged` kèm ID khi file của skill bị mất hoặc bị đổi: khôi phục từ bản sao lưu còn skill đó, hoặc gỡ bằng `brain skill remove`; WARN `skills_not_readable` khi có file không đọc được, ví dụ sai quyền; PASS `sampled` khi kho skill lớn nên lần này chỉ kiểm một phần) |
| privacy | `privacy.canaries`, `privacy.rescan` (PASS `sampled` khi kho lớn nên mỗi lần chỉ đọc một phần, lần sau bắt đầu ở chỗ khác; nhật ký của brain và của hook luôn được đọc; chỗ bộ lọc đã che không bị tính; WARN `files_not_readable` khi có file không mở được; WARN `scan_cap_reached` khi một nhật ký quá dài; báo cáo do chính doctor lưu được quét bằng các luật nhận dạng, bỏ phép tìm chuỗi ngẫu nhiên) |
| retention | `retention.tombstones` |
| harness | `harness.layer2` (PASS `never_verified` khi có công cụ chưa từng xác minh, là bình thường: mọi quyết định cần khóa của bạn; WARN `layer2_unverified` khi một công cụ đang kết nối đã được xác minh mà nay không còn đúng), `harness.proposals`, `harness.bootstrap_drift` (WARN kèm tên file khi phần do brain ghi bị đổi hoặc mất; phần bạn tự viết trong cùng file, kể cả lựa chọn "luôn cho phép" của Codex, không tính) |
| capture | `capture.probe` (số liệu do SP2 cấp qua adapter) |
| sp2 | `sp2.capture_queue` (WARN `capture_queue_not_delivered` khi có sự kiện hook chờ quá 10 phút mà chưa vào kho; WARN `capture_queue_unreadable` khi không đọc được một hàng đợi; `get_health(deep=true)` đọc lại mục này ở mỗi lần gọi), `sp2.capture_hook_errors` (WARN `capture_hook_failed` khi hook ghi lỗi vào log trong 24 giờ qua, kèm số lần theo từng mã; WARN `capture_hook_log_unreadable` khi không đọc được log; cũng được đọc lại ở mỗi lần gọi), `sp2.capture_gaps`, `sp2.layer2_drift`, `sp2.integrity` |
| jev | `jev.passive` (kiểm thụ động không nối mạng: `ok` hoặc `price_drift`) |
| lessons | `lessons.status` (WARN `lessons_waiting` khi có bài học chờ chủ quyết định ở `pending_conflict_check` hoặc `conflicted`; xem bằng `brain lesson list`; FAIL `lessons_damaged` kèm ID khi file câu chữ của bài học bị mất hoặc bị đổi: tới khi khôi phục từ bản sao lưu còn bài đó thì không bài nào được kích hoạt. File chưa đọc được, ví dụ sai quyền, nằm sau link hay đang bị khóa, không phải là hỏng: nó được đếm ở `not checked for damage` và nêu trong lỗi toàn vẹn `lesson text read error <ID>: <mã lỗi>`; sửa quyền hoặc link rồi chạy lại, không cần khôi phục. Doctor không kiểm các cột khác của dòng bài học: nếu `brain lesson list` báo `integrity_failure` hoặc `io_error` mà mục này vẫn PASS thì database hỏng, hãy khôi phục main store) |
| chưa có khả năng | `index.status` (`deferred_sp_scope`) |

`get_health(deep=true)` (MCP) trả trạng thái và ref đã lọc của DoctorRun toàn kho gần nhất, cộng các mục được đọc lại ở mỗi lần gọi (khoảng trống capture, Layer 2, hàng đợi hook, lỗi của hook). Nếu run đó cũ hơn 24 giờ, nó xếp hoặc gắn vào một job và trả `job_id`. Muốn xem báo cáo đầy đủ thì cần quyền operator.

### Mẫu output đã lọc (`brain doctor --config <ABS> --json`)

Report gồm tên check, trạng thái, số đếm, mã băm, đường dẫn và mô tả lỗi. Vài mục (hàng đợi hook, Layer 2, thu sự kiện) ghi cả lời của ngoại lệ, và report không đi qua bộ lọc privacy như một khối. Xem lại trước khi gửi report cho người khác:

```json
{
  "ok": true,
  "data": {
    "overall_status": "pass",
    "store_id": "019...",
    "data_root": "<ABS_DATA_ROOT>",
    "schema": {
      "store_version": 5,
      "policy_version": 4,
      "expected_store_version": 5,
      "expected_policy_version": 4,
      "min_store_reader_version": 1,
      "min_policy_reader_version": 1
    },
    "restore_epoch": 0,
    "trust_generation": 1,
    "signer_reset_recorded": false,
    "terminal_channel_eligible": false,
    "signers": [{"signer_id": "sig_...", "channel": "ssh_key", "key_digest": "sha256:...", "tofu": true, "sign_count": 0}],
    "layer2_harnesses": [],
    "unresolved_accounting_locks": [],
    "pending_restore_tombstones": {"present": false, "restore_epoch": null, "expired_holders_count": 0, "corrupt_error": null},
    "pending_proposals": [],
    "bootstrap_drifts": [],
    "checks": [
      {"group": "daemon", "name": "daemon.writer_lock", "status": "PASS", "reason": "stopped_cleanly", "detail": "daemon stopped cleanly (epoch=1, endpoint.json absent (daemon stopped))", "remediation": null},
      {"group": "storage", "name": "storage.cas_sample", "status": "PASS", "reason": "ok", "detail": "verified 0/0 CAS blobs (0B)", "remediation": null},
      {"group": "permissions", "name": "permissions.tree", "status": "PASS", "reason": "ok", "detail": "owner-only tree and ancestors verified", "remediation": null}
    ],
    "remediations": [],
    "integrity_errors": [],
    "active_turn_intents": [],
    "incomplete_journals": [],
    "permission_problems": []
  }
}
```

## 3. Thao tác sửa an toàn

Cả CLI (`brain doctor --config|--profile <ABS> --fix`) lẫn API operator (`POST /v2/operator/doctor/fix`) đều yêu cầu credential operator của **chủ kho đã ghim** (`store_owner`). Operator thuộc principal khác (dù hợp lệ với `brain doctor` / `/v2/operator/doctor/report`) hoặc khi store chưa ghim `store_owner` đều bị từ chối fail-closed với mã `not_found` trước khi chạy bất kỳ thao tác nào. Lệnh `brain doctor … --fix` không chỉ định thao tác nên **mọi** thao tác dưới đây đều được chạy; muốn chỉ chạy một số thao tác thì gọi API operator với `{"actions": [...]}` (không được thêm khoá nào khác ngoài `actions` và `checkout_root`).

| Thao tác | Tác dụng | Ghi chú |
|---|---|---|
| `tighten_permissions` | Thu quyền của cây dữ liệu về chỉ owner | Không đi theo link; giữ nguyên byte của file |
| `reconcile_policy` | Đối soát policy intent đang chờ | Chạy lại check liên quan sau khi xong |
| `rebuild_projections` | Dựng lại projection trên vùng stage rồi swap | Crash trước khi swap thì projection cũ còn nguyên |
| `rotate_logs` | Xoay log | Giữ bản cũ; nếu filesystem bận thì báo lỗi, không mất byte |
| `replay_outbox` | Phát lại outbox capture theo hợp đồng ACK của SP2 | Không có adapter thì trả `capability_unavailable` |
| `restart_daemon` | Khởi động lại qua supervisor đã xác minh | Không có supervisor thì trả `capability_unavailable` |

Mỗi thao tác kiểm principal thuộc `store_owner` đã ghim (nếu lệch hoặc chưa ghim thì fail-closed với `not_found`), writer lease và đích vật lý ngay trước khi ghi, rồi trả kết quả riêng: `applied`, `noop`, `capability_unavailable` hoặc `failed`. Các thao tác sửa **không bao giờ** đổi config của harness, không xử lý ApplyJournal và không restore. Các việc đó đi qua entrypoint có cổng duyệt riêng.

## 4. Chạy nền

- **Lịch tự chạy:** daemon tự chạy doctor khi khởi động (trừ khi đã có run toàn kho hợp lệ trong vòng 24 giờ) và sau đó mỗi 24 giờ. Lịch chạy, deep health và lời gọi doctor online cùng chia một slot job cho mỗi scope.
- **Khi payload của job hỏng:** nếu blob payload bị mất, sai digest, sai loại, là link hoặc có quyền rộng, job doctor kết thúc ở `failed` dưới fence, người gọi nhận `integrity_failure`, và lượt hợp lệ kế tiếp vẫn chạy trong cùng epoch. Lỗi I/O tạm thì được retry có backoff, hết số lần thì vào `dead_letter`.
- **Khi lần ghi không rõ kết quả:** chỉ trạng thái bền mới quyết định. Runner giữ trách nhiệm với job cho tới khi hàng job xác nhận kết quả, và đánh thức daemon để thử lại khoảng mỗi 0,2 giây.
- **Sau restore:** báo cáo của kho hoặc epoch cũ không còn được dùng. Các job doctor cũ bị huỷ (`cancelled`).

## 5. Xử lý sự cố

| Triệu chứng | Làm gì |
|---|---|
| `daemon_unavailable` | Kiểm tra daemon bằng `brain status --profile <ABS>`. Chỉ đọc offline khi chắc chắn daemon đã dừng. |
| `store_busy` khi dùng `--offline` | Có tiến trình đang giữ writer lock. Dùng đường online, hoặc dừng daemon trước. |
| `identity_mismatch`, lỗi pin hay revoked | Không thử chạy offline thay thế; xác minh lại profile hoặc credential operator |
| `not_found` khi chạy `--fix` hoặc gọi `POST /v2/operator/doctor/fix` | Credential operator không thuộc chủ kho đã ghim (`store_owner`) hoặc kho chưa ghim `store_owner`; không có thao tác sửa nào được chạy. Đổi sang credential/profile của `store_owner` rồi thử lại. |
| `status: running` mãi không xong | Đọc lại theo `job_id`, rồi xem `get_health(deep=true)`. Job lỗi sẽ kết thúc ở `failed` hoặc `dead_letter` và không chặn lượt kế tiếp. |
| `permissions.tree` hay `storage.ledger_projection_match` FAIL | Dùng credential operator của `store_owner` đã ghim để chạy `brain doctor --config|--profile <ABS> --fix`, hoặc gọi API `POST /v2/operator/doctor/fix` với `tighten_permissions` hay `rebuild_projections` |
| `sp2.capture_queue` WARN | Để `brain serve` chạy rồi mở công cụ đó trong repo: mỗi công cụ tự chuyển sự kiện của mình trong vài giây. Codex có thể để lại vài sự kiện cuối tới lần mở sau, đó là bình thường. Vẫn còn sau vài phút khi công cụ đang mở thì xem dòng `capture_drain` trong log MCP của công cụ: `invalid_input` hoặc `identity_mismatch` là kho từ chối riêng sự kiện đó, các sự kiện khác vẫn vào kho. Đừng xóa thư mục hàng đợi: số thứ tự sẽ đếm lại từ đầu, kho từ chối sự kiện mới và có thể ngừng nhận hẳn từ công cụ đó |
| `sp2.capture_hook_errors` WARN | Mở file mới nhất trong `capture-logs` cạnh operator profile: `failure=` chỉ dòng code gây lỗi, xem [runbook log](logs.md). `deadline_exceeded` là máy quá bận lúc đó. Cảnh báo tự hết sau 24 giờ không có lỗi mới |
| `storage.recovery_lock` FAIL, `skills_and_lessons_locked` | Kho policy vừa được khôi phục, hoặc tạo lại, mà không còn danh sách những gì đã gỡ. Skill và bài học ngừng được đưa ra cho tới khi bạn xem danh sách và ký: xem mục 6 |
| Có Capture gap | Sự kiện đã mất, không khôi phục được. Số đếm chỉ để biết phần nào thiếu |

## 6. Dùng lại skill và bài học sau khi mất kho policy

Kho policy (`data/policy.db`) giữ danh sách những gì bạn đã gỡ, thu hồi hoặc cách ly. Khi khôi phục kho đó mà không còn bản đang chạy để đối chiếu, brain không biết mình đã quên điều gì, nên ngừng đưa ra mọi skill và bài học. Tìm kiếm và `prepare_task` không trả hai loại đó cho tới khi bạn mở khóa.

```powershell
brain recover --profile <operator_profile>
brain recover --profile <operator_profile> --drop <id> --quarantine <digest> --ssh-key <khóa>
```

1. Lệnh đầu chỉ hiện danh sách, không đổi gì. Danh sách chia bốn nhóm: có thể được dùng lại khi bạn ký, ở nơi hợp điều kiện của nó (`active_again`), chưa dùng sau khi ký nhưng có thể về sau (`could_later`), tiếp tục không dùng (`still_blocked`), và sẽ bị bỏ (`dropped`). Bài học không đọc được câu chữ nằm ở nhóm cuối: nếu có thể khôi phục file đó thì khôi phục trước, đừng ký vội.
2. Đọc kỹ hai nhóm đầu. Thứ gì bạn nhớ là đã gỡ thì thêm `--drop <id>`. Muốn chặn một nội dung ở mọi nơi dùng nó thì thêm `--quarantine <digest>`. Hai tùy chọn này dùng được nhiều lần trong một lệnh.
3. Chạy lại với `--ssh-key`. Lệnh in lại danh sách rồi hỏi passphrase ngay, và chữ ký chỉ đúng cho danh sách vừa in. Nếu kho đổi trong lúc đó, lệnh dừng với `revision_conflict` và không mở khóa gì: chạy lại từ bước 1.

4. Nếu lệnh nói hồ sơ xuất cũng mất, thêm `--published <manifest.json>` cho **mọi** gói skill bạn từng phát hành (dùng được nhiều lần), hoặc `--nothing-published` nếu chưa phát hành gói nào. Mọi skill trong các gói đó sẽ được báo là đã rút trong gói kế tiếp. Brain không kiểm được bạn đã đưa đủ hay chưa.

Chỉ chủ kho làm được việc này. Sau khi ký, chạy `brain doctor` để thấy `storage.recovery_lock` đã qua.

## 7. Bằng chứng nghiệm thu

Receipt gate nằm ngoài cây tracked: `.gate/receipt-<sha>-<python>-<platform>-*.json` trong checkout nghiệm thu, cùng thư mục `--evidence-dir` của mỗi lượt. Biên bản nghiệm thu I4 (fix note R1 tới R11 và A1/A2, ghi chú gói B, kế hoạch bàn giao `2026-11-25-sp1-increment4-acceptance-handoff.md`) nằm trong `docs/reviews/` và `docs/superpowers/plans/` của checkout điều phối.
