# SP6 bước 3: chi phí và token mỗi phiên

Ngày 2026-12-25. Trạng thái: **đề xuất, chưa duyệt, chưa có mã**. Đọc mã ở commit `ce0371fc`; đường dẫn mã tính từ `src/superbrain/`. "Đặc tả" là `2026-10-30-super-brain2-system-design.md`.

**Tóm tắt.** Codex gửi số token qua một sự kiện hook mới. Claude Code gửi qua OpenTelemetry tới một cổng nhỏ trong `serve`. Cả hai ghi vào bảng `capture_events` đang có, nên không đổi schema. Lệnh mới `brain report cost` đọc ra. Làm hai phần: Codex và báo cáo trước, bộ nhận sau.

**Nguồn.** [T1] tài liệu Claude Code `code.claude.com/docs/en/monitoring-usage`; [T2] tài liệu Codex `learn.chatgpt.com/docs/hooks`; [T3] schema `model-request.command.input` của Codex 0.180.0; [K] khảo sát trong `sp6-step3`. Máy này có Claude Code 2.1.358 và Codex 0.180.0. Tôi chưa xem một thông báo thật nào, trừ danh sách tên trường trong [K].

## 1. Giữ số nào, bỏ gì
Hook và bộ nhận chỉ chép các trường **có trong danh sách dưới đây**. Trường lạ bị bỏ, nên trường mới của host không tự lọt vào.

| Giữ | Claude Code (`api_request`) | Codex (`PostModelRequest`) |
|---|---|---|
| Input mới | `input_tokens`, không gồm cache [T1] | giữ nguyên `input_tokens`; tài liệu không nói có gồm cache không |
| Cache đọc | `cache_read_tokens` | `cached_input_tokens` |
| Cache ghi | `cache_creation_tokens`, và phần 5 phút, 1 giờ | `cache_write_input_tokens`; không có TTL |
| Output | `output_tokens` | `output_tokens`, `reasoning_output_tokens`, `total_tokens` |
| Tiền | `cost_usd_micros`, do Claude Code ước tính | không có, nên là `unknown` |
| Khác | model, giờ, `request_status`, `query_source` (chỉ giữ: chính, agent con, nền, không rõ) | model, giờ, `status`, `kind`, `attempt_number`, có phải agent con không |

- **Mã yêu cầu** chỉ dùng để tính `usage_ref` (mã băm, mục 3). Bộ lọc riêng tư che `req_...` nhưng giữ `sha256:...` (tôi đã chạy thử bộ lọc trong bộ nhớ).
- **Bỏ:** `user.id`, `user.email`, `user.account_id`, `user.account_uuid`, `organization.id`, `session.id` thô, `prompt.id`, mọi nội dung prompt và trả lời, `error`, `cwd`, `transcript_path`, `terminal.type`, tên agent, skill, plugin và MCP. Mọi sự kiện OpenTelemetry khác `api_request` bị bỏ cả.
- **Tên model** phải khớp `[a-z0-9.-]{1,64}` sau khi bỏ đuôi `[1m]`; không khớp thì là `unknown`. Bộ lọc còn che vài tên dài, ví dụ tên của Bedrock (đã thử); khi đó cũng là `unknown`.
- **Bẫy số 0.** Claude Code ghi 0 cho cả hai TTL khi API không báo, dù có ghi cache [T1]. Nếu 5 phút cộng 1 giờ khác `cache_creation_tokens` thì TTL là `unknown`. Codex có thể gửi `token_usage: null` [T3]; khi đó mọi số là `unknown`.
- **Bẫy số ước tính.** Yêu cầu bị huỷ hoặc hỏng giữa chừng có `request_status`, và `output_tokens` của nó có thể chỉ là ước tính [T1]. Báo cáo đếm riêng các yêu cầu này. Claude Code cũng ghi các yêu cầu nền, như kiểm tra quota hay khóa API [T1]; báo cáo để riêng, không tính vào số yêu cầu của phiên.

## 2. Bộ nhận OpenTelemetry
**Chạy ở đâu.** Một luồng HTTP nhỏ trong `serve`, dùng thư viện chuẩn, nghe `127.0.0.1` ở một cổng cố định. Không dùng lại cổng đang có được: cổng đó đổi mỗi lần chạy (`composition/_endpoint.py:65`), dùng TLS riêng (`cli_api/_loopback_server_flow.py:45`) và đòi bước nhận dạng trước (`:66`).

**Chỉ loopback.** Địa chỉ ghi cứng, không có tuỳ chọn đổi. Dùng `SO_EXCLUSIVEADDRUSE` như `composition/_endpoint.py:62-64`. Chỉ nhận `POST /v1/logs`, `Content-Type: application/json`, `Host` đúng `127.0.0.1:<cổng>`, không có `Origin`, thân tối đa 1 MiB, có hạn giờ. Nhờ vậy một trang web không gửi được: gửi JSON phải hỏi trước (CORS) và ta không trả lời. Không ghi thân yêu cầu vào log hay đĩa.

**Biết repo nào.** Sự kiện không có thư mục làm việc. Daemon băm `session.id` với đường dẫn của từng checkout đã nối, theo đúng công thức của hook (`core/hook_session.py:32-33`), rồi tìm trong `session_ref_bindings` (`storage/_policy_sessions.py:86-98`). Có đúng một kết quả thì biết repo. Không có thì phiên thuộc dự án khác, và **không lưu gì**. Repo tắt `automatic_capture` cũng không lưu, vì dùng lại `application/capture_ingest.py:101-112`.

**Yêu cầu đầu tiên đến trước hook.** Phiên chỉ được gắn khi thông báo hook đầu tiên tới daemon, và shim gửi 5 giây một lần (`composition/_capture_drainer.py:30`). Vì vậy bộ nhận giữ số **đã làm sạch** trong RAM tối đa 10 phút và 1.000 dòng. Hết hạn thì bỏ và đếm. Phiên không dùng công cụ nào thì không bao giờ được gắn, nên không có số.

**Số giả: chấp nhận.** Đối thủ và điều họ đã làm được:
- *Chương trình cùng người dùng*: đã ghi được vào hàng chờ của hook và đọc được credential. Chặn ở đây không thêm an toàn, nên không xây (luật `stop-patching-redesign`, điểm 1).
- *Người dùng Windows khác*: phải biết `session.id` thật (coi là UUID ngẫu nhiên, chưa kiểm), nếu không dòng bị bỏ.
- *Hậu quả lớn nhất*: một con số tương quan bị sai. Số này không chạm hạn mức tiền, quota hay quyền. Vì vậy không dùng token, và không để bí mật trong file cấu hình.

**Khi `serve` tắt.** Số của Claude Code trong lúc đó **mất**, và không ai ghi lại khoảng mất. Exporter có gửi lại hay không thì tài liệu không nói. Báo cáo vì thế luôn ghi "ít nhất". Codex thường không mất: hook ghi vào hàng chờ và shim gửi sau; hàng chờ đầy thì có khoảng trống được ghi lại (`composition/hook_entry.py:29-33`). Cổng bị chiếm thì `serve` vẫn chạy, bộ nhận tắt, và báo cáo nói rõ.

**Rủi ro còn lại.** Khi `serve` tắt, chương trình khác có thể chiếm cổng và nhận email cùng mã tổ chức. Claude Code không nêu cách tắt `user.email` [T1]. Cần Đan chấp nhận.

## 3. Không đếm hai lần
Mỗi bản ghi có một `usage_ref`. Báo cáo gộp các bản ghi cùng `usage_ref`. Cùng mã mà khác số thì không cộng, và đếm riêng là "mâu thuẫn".

| Tình huống | Cách xử lý |
|---|---|
| Exporter gửi lại một gói | `usage_ref` = băm (`session.id`, `event.timestamp`, `event.sequence`, `request_id`). Gói gửi lại có cùng mã. |
| Claude Code thử lại | Từ 2.1.349 có thể có nhiều `api_request` cho một yêu cầu [T1]. Mỗi cái là một lần gọi thật, nên tính riêng. Vì vậy không gộp chỉ theo `request_id`. |
| Codex thử lại | `request_id` giữ nguyên qua các lần thử, `attempt_number` là số thứ tự lần thử [T3]. `usage_ref` = băm (`session_id`, `request_id`, `attempt_number`). |
| Số cộng dồn của Codex | `token_usage` là số của **lần thử đó** [T2]. Ta cộng từng lần, không bao giờ trừ hai số liền nhau. Phải kiểm bằng Codex thật (mục 10). |
| Nhiều yêu cầu trong một lượt | Hook hiện dùng `turn_id` làm khóa (`composition/_hook_adapter_bridge.py:48-57`), nên yêu cầu thứ hai bị xung đột (`storage/outbox.py:412-414`) và mất. Sự kiện này phải dùng `usage_ref` làm khóa. |
| Agent con của Codex | Hook của agent con mang `session_id` của phiên cha [T2], nên số đã nằm trong phiên cha. Hook hiện từ chối khi `thread_id` khác `session_id` (`composition/_hook_adapter_bridge.py:170-171`). Riêng sự kiện này chỉ đọc `session_id`. |
| Agent con của Claude Code | Mỗi yêu cầu có sự kiện riêng, có `agent_id`. Không dùng `subagent_completed.total_tokens`. |
| Reasoning và cache của Codex | Không cộng thêm vào output hay input. Nếu `total_tokens` khác input cộng output thì đánh dấu "chưa đối soát". |
| Lượt rà soát do brain tự chạy | Không có gắn phiên nên không vào đây; vẫn ở `brain report`. Tôi suy ra điều này, chưa kiểm. |

## 4. Lưu ở đâu
**Trong `capture_events`, không đổi schema.** Mỗi yêu cầu là một dòng `kind = 'model_request'`. Số nằm trong `source_metadata_json` (`storage/_capture_schema.py:10-30`), cột này đi qua bộ lọc riêng tư (`domain/capture/privacy_gate.py:95-99`). `payload` là một câu cố định, nên gần như không tốn chỗ; câu đó không được có dạng "token <từ dài>", vì bộ lọc sẽ che nhầm và `brain doctor` báo lỗi. Tôi không thấy mã nào xoá dòng của bảng này; blob hết hạn sau 90 ngày nhưng số vẫn còn.

- Codex đi đường hook sẵn có. Claude Code dùng một luồng riêng cho mỗi checkout; daemon tự đánh số tiếp theo trên luồng chủ.
- **Không dùng bảng tính phí.** `accounting_invocations` được cộng vào trần tiền (`storage/_policy_accounting.py:186-206`). `skill_review_invocations` trừ vào quota rà soát [K]. Cả hai không có cột token (`storage/_kernel_schema_v4.py:137-147`, `storage/_policy_skill_review_schema.py:197-214`).
- **Ba chỗ phải bỏ qua `model_request`**, nếu không hành vi cũ sẽ đổi: gắn thông báo với việc (`storage/_sessions_worker.py:275-309`, tránh làm F59 nặng hơn); danh sách phiên của `brain report sessions` (`storage/session_report.py:38-44`, nếu không sẽ có phiên thừa); số đếm thu thập của `brain report` (`storage/usage_report.py:284-288`). Tổng số thông báo trong kiểm tra sức khoẻ (`storage/capture_events.py:577`) cũng tăng, nhưng không quyết định gì.
- **Khôi phục kho** đưa bảng về bản cũ, nên số có thể mất. Báo cáo nói điều này khi `restore_epoch` lớn hơn 0. Bản brain cũ không bị chặn mở kho vì schema không đổi; nó chỉ đếm thừa các dòng này.

## 5. Gắn với phiên, việc, skill
- **Phiên: chắc.** Có `session_ref` ở mọi dòng.
- **Việc: chỉ khi rõ.** Phiên có đúng một việc thì ghi tên việc đó. Nhiều việc thì số ở lại cấp phiên và ghi "chưa phân bổ được". Không chia đều.
- **Skill: chỉ nêu tên.** Báo cáo ghi skill nào đã được gửi trong phiên. Không gán tiền hay token cho skill.
- **Vẫn không biết:** token của một skill hay một lệnh; phiên không dùng công cụ; phần mất khi `serve` tắt; yêu cầu lỗi của Claude Code (`api_error` không có token); agent chạy cùng tiến trình có thể hiện như phiên chính, vì không có `agent_id` [T1]; tiền thật và phần đã nằm trong gói thuê bao.

## 6. Lệnh `brain report cost`
`brain report cost --profile <file> [--since <giờ hoặc ngày>] [--json]`. Chỉ đọc, chỉ credential của chủ dự án, không gọi model. `brain report` và `brain report sessions` không đổi số nào.

- **Đọc từng phần** như `brain report sessions` (`storage/session_report.py:116-137`): một lời gọi lấy danh sách phiên, việc, skill; rồi các lời gọi nhỏ lấy số. Mỗi phần tối đa 1.000 dòng, 20.000 dòng quét và 200 ms (mảng trả lời tối đa 1.024 phần tử, `core/_json_parse.py:15`). Đọc từ mới tới cũ, tối đa 20.000 yêu cầu mỗi lệnh; phần không đọc được đếm riêng. Dòng lệnh gộp và cộng.
- **Hiện:** theo repo, công cụ và model: số yêu cầu, từng loại token, tiền ước tính; rồi 20 phiên dùng nhiều nhất. Claude Code và Codex không cộng chung, vì `input_tokens` có thể khác nghĩa.
- **Lời in cố định:** "Tiền là ước tính của Claude Code, không phải hoá đơn." "Số là ít nhất; phần bị mất không đếm được." "Mọi con số chỉ là tương quan."
- **Không biết thì nói không biết.** Tổng có dòng thiếu thì in dạng "ít nhất X, N yêu cầu không rõ". Không dòng nào biết thì in `unknown` (`null` trong JSON). Phiên có hook mà không có số thì nằm trong danh sách "không có số".

## 7. Cấu hình, duyệt và hoàn tác
| | Codex | Claude Code |
|---|---|---|
| File | `.codex/hooks.json` trong checkout | `~/.claude/settings.json`, **ngoài checkout** |
| Thêm | nhóm `PostModelRequest` (`adapters/harness_config/bootstrap_templates.py:302-310`) | sáu khóa `env` dưới đây |
| Ai làm | bootstrap tạo proposal; Đan duyệt, rồi tin cậy hook trong `/hooks` | proposal riêng, một lần cho cả máy; Đan duyệt |
| Hoàn tác | `brain rollback` proposal đó | `brain rollback`, rồi mở lại Claude Code |

- **Vì sao phải ghi ngoài checkout:** Claude Code bỏ qua cấu hình exporter trong file của repo [T1]. Bootstrap hiện chỉ ghi trong checkout (`application/bootstrap.py:69`), nên đây là **quyền ghi mới**. Hệ quả: mọi phiên Claude Code trên máy đều gửi tới cổng này, kể cả dự án không nối; số của chúng không được lưu.
- **Sáu khóa:** `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_LOGS_EXPORTER=otlp`, `OTEL_EXPORTER_OTLP_LOGS_PROTOCOL=http/json`, `OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=http://127.0.0.1:<cổng>/v1/logs`, `OTEL_METRICS_INCLUDE_ACCOUNT_UUID=false`, `OTEL_LOG_USER_PROMPTS=0`.
- File đã có khóa `OTEL_*` nào của người dùng thì dừng và báo, không ghi đè. Bộ ghép hiện chỉ từ chối khi trùng khóa (`adapters/harness_config/json_hook_groups.py:190-191`), nên cần thêm phép kiểm này.
- Checkout Codex đã nối cần một proposal mới. Trước khi Đan tin cậy lại, Codex bỏ qua hook đã đổi [T2].

## 8. Câu phải đổi trong đặc tả 12.4
Câu cũ (dòng 1363): "Không thêm phụ thuộc runtime, kho transcript, hook, lần gọi model hoặc quyền ghi cấu hình vì phần bổ sung này."

Câu mới: "Không thêm phụ thuộc runtime, kho transcript hoặc lần gọi model vì phần bổ sung này. Không thêm hook hoặc quyền ghi cấu hình, trừ đúng hai ngoại lệ của SP6 bước 3, mỗi ngoại lệ chỉ có hiệu lực sau khi chủ dự án duyệt proposal của nó: (1) sự kiện hook `PostModelRequest` của Codex trong `.codex/hooks.json`; (2) sáu khóa `env` OpenTelemetry trong `~/.claude/settings.json`, chỉ gửi nhật ký tới bộ nhận trên `127.0.0.1` của daemon. Cả hai chỉ giữ số đo trong danh sách cho phép, không giữ nội dung hay danh tính người dùng." Nếu chọn phương án A thì bỏ ngoại lệ (2).

Phải sửa cùng lúc để đặc tả không tự mâu thuẫn: dòng 470 (danh sách sự kiện hook), 1342 (`not_measured` có token), 1383 (ghi cấu hình nằm ngoài SP5–SP7), 1434 (credential riêng cho từng harness). F13 đang hoãn mở rộng thu thập tới sau SP7; duyệt bản này là bỏ phần hoãn đó cho token. Câu giải thích ở `domain/usage_report.py:59` cũng trỏ sang lệnh mới.

## 9. Các phương án
| Phương án | Được | Giá |
|---|---|---|
| **A. Chỉ Codex** (đơn giản nhất) | Token Codex. Không cổng mới, không ghi ngoài checkout. | Claude Code là `unavailable`. Không có tiền. Mỗi yêu cầu chạy thêm một tiến trình hook. |
| **B. A cộng bộ nhận** (đề xuất) | Cả hai công cụ, có TTL và tiền ước tính của Claude Code. | Một cổng HTTP, một vùng chờ trong RAM, quyền ghi `~/.claude/settings.json`, email đi qua loopback. |
| **C. B cộng bảng riêng** | Database tự chặn trùng, truy vấn dễ hơn. | Đổi schema, phải migrate khi tắt daemon; [K] đếm ít nhất chục bài kiểm ghim số phiên bản. |
| **D. Mod `turn.step` của Claude Code** | Không cần cổng OpenTelemetry. | Không có mã yêu cầu, TTL hay tiền [K]; phải cài và giữ một plugin. Chưa thử. |

**Đề xuất B, làm hai PR.** PR 1 là A cùng `brain report cost`; tự nó dùng được. PR 2 thêm bộ nhận, chỉ sau khi PR 1 chạy đúng với Codex thật. Dừng ở A nếu Đan không muốn ghi cấu hình ngoài checkout. Chuyển sang C chỉ khi đo thấy đọc chậm.

**Bỏ lại:** bảng giá cho Codex và so lệch giá; chi phí trên mỗi việc thành công; token theo skill; `api_error`; thời gian từng yêu cầu; cảnh báo ngân sách; mọi can thiệp vào phiên. Mục 12.4 vẫn đòi bảng giá có phiên bản và chi phí mỗi việc thành công, nên bước này **chưa đóng hết** 12.4.

## 10. Kiểm thử
**Tự động, dữ liệu tổng hợp.** Mỗi bài "không được có" đi kèm một bài "phải có".
- Riêng tư: đưa email, mã tài khoản, mã tổ chức, prompt và trường lạ vào; dòng lưu không có chúng, nhưng có đủ số.
- Đếm: gửi lại gói; hai yêu cầu một lượt; hai lần thử; agent con; cùng mã khác số; hai lần gọi thật giống hệt số vẫn là hai.
- Không biết: `token_usage: null`, TTL 0 giả, model lạ, chỉ một phần dòng có tiền; không chỗ nào in 0.
- Bộ nhận: sai `Host`, có `Origin`, sai kiểu, quá cỡ, phiên lạ, repo tắt thu, cổng bị chiếm, tắt daemon khi đang nhận.
- Câu trả lời: mọi bài của `brain report cost` đi qua `make_success_envelope` và một daemon thật, vì gọi thẳng dịch vụ đã bỏ sót lỗi tuple của `brain report sessions`.
- Không đổi cũ: `brain report` và `brain report sessions` cho cùng số trước và sau khi thêm dòng `model_request`.
- Cấu hình: ghép, trùng khóa, hoàn tác trả đúng nội dung trước đó.

**Chỉ kiểm được bằng công cụ thật:**
- Codex: hook có chạy với `matcher: "*"` không (tài liệu nói sự kiện này không dùng matcher); số là từng lần hay cộng dồn; `total_tokens` có bằng input cộng output không; agent con có đúng `session_id` cha không; hook làm chậm bao nhiêu.
- Claude Code: `http/json` có đúng dạng bộ nhận đọc không; `session.id` có trùng mã hook nhận không; `api_request` có đủ khi chạy `-p`, `/clear` và agent con không; tắt `serve` rồi bật thì mất bao nhiêu; tổng có khớp số Claude Code tự hiện không.
- Cả hai: mất thông báo khi chạy song song (F152). Phiên viết bản này có 6 lần hook quá 2 giây và mất 4 thông báo, trong lúc máy chạy cả việc khác. Phương án A thêm một hook cho mỗi yêu cầu, nên phải đo lại. Tốc độ đọc với 200.000 dòng (F148) đo được bằng kho giả.

## 11. Tự kiểm theo review-lens
| Lens | Kết quả |
|---|---|
| 1 Chết giữa hai bước | Holds: một dòng ghi trong một giao dịch. Vùng chờ RAM mất khi tắt, đã nói ở mục 2. |
| 2 Khôi phục | Fixed here: số quay lui cùng kho, báo cáo nói ra. Không giữ quyền hay hạn mức nào. |
| 3 Bản cũ | Holds: không đổi schema. Bản cũ đếm thừa. |
| 4 Mọi đường tới | Fixed here: ba nơi đọc phải bỏ qua loại mới. `storage/_lesson_work.py:29` đã lọc theo loại. |
| 5 Đồng thời | Fixed here: luồng HTTP chỉ làm sạch; luồng chủ ghi; có hạn giờ khi tắt. |
| 6 Quyền | Fixed here: repo lấy từ gắn phiên của daemon, không từ gói tin. |
| 7 Giới hạn, không biết | Fixed here: quá mức thì đếm; `unknown` không thành 0. |
| 8 Gì đã ra ngoài | Holds: brain không gửi gì ra. Email chỉ tới loopback; rủi ro chiếm cổng ở mục 2. |
| 9 Thế giới bên ngoài | Fixed here: cổng bị chiếm, người dùng đổi file, khóa có sẵn. |
| 10 Bằng chứng | Fixed here: mục 10 tách bài tự động và bài cần công cụ thật. |
| 11 Tài liệu tự khớp | Fixed here: mục 8 liệt kê bốn dòng phải sửa cùng. |

## Việc chỉ Đan quyết định được
1. Chọn A hay B.
2. Có đồng ý câu mới ở mục 8, và bỏ phần hoãn của F13 cho token không?
3. Nếu B: có cho brain ghi `~/.claude/settings.json`, ảnh hưởng mọi phiên Claude Code trên máy không?
4. Nếu B: có chấp nhận hai rủi ro ở mục 2 không: số giả từ chương trình cùng người dùng, và email tới chương trình chiếm cổng khi `serve` tắt?
5. Tiền của Codex để `unknown`, hay làm bảng giá ở một bước sau?
6. Có cho chạy thử với Codex và Claude Code thật, có tốn token, trước khi viết PR 2 không?
