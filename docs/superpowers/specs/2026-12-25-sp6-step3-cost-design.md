# SP6 bước 3: chi phí và token mỗi phiên

Ngày 2026-12-25, sửa phần Claude Code ngày 2026-12-26. Trạng thái: **Codex và `brain report cost` (PR 1) đã có mã và đã gộp. Phần Claude Code (PR 2): hook `Stop` và phần đọc của báo cáo (mục 6) đã có mã, đã làm lại đơn giản hơn sau vòng 5 theo lựa chọn của Đan ngày 2026-12-26, chưa gộp.** Ngày 2026-12-25 Đan chọn OpenTelemetry cho phần này; sau khi đo, Đan chọn đường transcript ngày 2026-12-26; ngoại lệ chỉ có hiệu lực trong một checkout sau khi Đan duyệt proposal bootstrap của checkout đó. Đọc mã của PR 1 ở commit `ce0371fc`; đường dẫn mã tính từ `src/superbrain/`. "Đặc tả" là `2026-10-30-super-brain2-system-design.md`.

**Tóm tắt.** Codex gửi số token qua một sự kiện hook mới. Với Claude Code, hook `Stop` đọc số token của hai lượt cuối trong transcript của phiên và ghi **một** bản ghi. Cả hai vào bảng `capture_events` đang có, nên không đổi schema. `brain report cost` đọc ra.

**Nguồn.** [T1] tài liệu Claude Code; [T2] tài liệu Codex `learn.chatgpt.com/docs/hooks`; [T3] schema `model-request.command.input` của Codex 0.180.0; [K] khảo sát trong `sp6-step3`. [P] lần thử ngày 2026-12-25 với Codex 0.180.0: 15 yêu cầu model qua 5 lượt `codex exec`, mã đã băm. [P2] lần đo cùng ngày với Claude Code 2.1.358 trên Windows. [M] đo ngày 2026-12-26 bằng dữ liệu giả, máy rảnh. [R] đếm cùng ngày trên transcript thật của dự án này: 1.415 lượt, 220 file agent, chỉ đếm số. Điều suy ra và chưa biết được ghi rõ; phần còn lại về Claude Code là quyết định.

## 1. Giữ số nào, bỏ gì
Hook chỉ chép các trường **có trong danh sách dưới đây**. Trường lạ bị bỏ, nên trường mới của host không tự lọt vào.

| Giữ | Claude Code (dòng `type=assistant`, `message.usage`) | Codex (`PostModelRequest`) |
|---|---|---|
| Input mới | `input_tokens`, không gồm cache | `input_tokens` trừ `cached_input_tokens`, vì `input_tokens` đã gồm phần cache đọc [P] |
| Cache đọc | `cache_read_input_tokens` | `cached_input_tokens` |
| Cache ghi | `cache_creation_input_tokens`, và phần 5 phút, 1 giờ trong `cache_creation` | `cache_write_input_tokens`; không có TTL |
| Output | `output_tokens` | `output_tokens` (đã gồm `reasoning_output_tokens` [P]), `reasoning_output_tokens`, `total_tokens` |
| Tiền | không có theo từng yêu cầu [P2], nên là `unknown` | không có, nên là `unknown` |
| Khác | model, giờ của dòng, loại luồng: chính (file của phiên) hoặc agent con (file trong `subagents`) | model, giờ, `status`, `kind`, `attempt_number`, loại luồng: chính, agent con, luồng khác (mục 3) |

- **Mã yêu cầu** chỉ dùng để tính `usage_ref` (mã băm, mục 3). Bộ lọc riêng tư che `req_...` nhưng giữ `sha256:...` (tôi đã chạy thử bộ lọc trong bộ nhớ).
- **Bỏ:** `session_id` thô, `prompt_id`, `requestId`, `thread_id`, `turn_id`, `agent_id`, `response_id`, mọi nội dung prompt và trả lời (kể cả câu trả lời cuối trong input của `Stop`), `error`, `cwd`, `transcript_path`, tên và loại agent (`agent_type`), skill, plugin và MCP.
- **Tên model** phải khớp `[a-z0-9.-]{1,64}` sau khi bỏ đuôi `[1m]`; không khớp thì là `unknown`. Bộ lọc còn che vài tên dài, ví dụ tên của Bedrock (đã thử); khi đó cũng là `unknown`.
- **Bẫy của Claude Code.** Dòng có model `<synthetic>` không phải yêu cầu [P2], nên bị bỏ. Phần 5 phút cộng 1 giờ khác tổng cache ghi thì cả hai là `unknown`. Codex có thể gửi `token_usage: null` [T3]; khi đó mọi số là `unknown`.
- **Phép trừ của Codex.** Thiếu một trong hai số, hoặc phần cache lớn hơn input, thì input mới là `unknown`, không phải 0 hay số âm. Cache ghi luôn là 0 trong [P], nên chưa biết nó có nằm trong `input_tokens` không; dòng có cache ghi khác 0 được đánh dấu "chưa đối soát".

## 2. Claude Code: hook `Stop` đọc transcript
**Đã đo [P2].** 38/38 yêu cầu có trong OpenTelemetry có đúng bốn số đó trong transcript; transcript giữ cả yêu cầu OpenTelemetry làm mất. File có thể ghi chậm [T1], nhưng trong 10 phiên thử yêu cầu cuối luôn đã có.

**Mỗi lần đọc bao nhiêu.** Không lưu vị trí đã đọc.

| Cách | Tải mỗi `Stop` | Mất một `Stop` | Tách nhánh, `--since` |
|---|---|---|---|
| (a) Lượt này và lượt trước, mỗi yêu cầu một bản ghi | p90 khoảng 34 bản ghi, mỗi cái 31–51 ms [P2]: hơn 1 giây; p99 quá hạn (suy ra). **Loại** | Lượt sau bù | Đúng |
| **(a2) Như (a), một bản ghi chứa danh sách. Chọn** | Một lần ghi; lọc riêng tư 500 yêu cầu mất 33 ms, 161 KB [M] | `Stop` kế tiếp của cùng phiên bù, nếu còn đọc được trong trần | Đúng: mỗi yêu cầu có mã và giờ |
| (b) Tổng cả phiên | Một bản ghi nhỏ, đọc cả file (tới 59 MB) | Lần sau bù | **Sai, loại**: 4.527 trên 7.779 yêu cầu nằm ở hơn một phiên [P2], mà tổng không bỏ trùng được |
| (c) Cả file, từng yêu cầu | Danh sách vượt trần bản ghi ở phiên dài. **Loại** | Lần sau bù | Đúng |

Giá của (a2): phần đọc của PR 1 phải tách bản ghi (mục 6). Các phiên cùng checkout tách nhau bằng `session_ref`.

**Tìm hai lượt.** Dòng đầu tiên có `promptId` bằng `prompt_id` của hook là đầu lượt này [P2]; `promptId` khác ngay trước đó là lượt trước. Giữ yêu cầu từ đầu lượt trước tới cuối file; khi không có lượt nào trước hai lượt này thì giữ cả yêu cầu đứng trước chúng. Phần đọc được phải bắt đầu từ đầu file, hoặc còn thấy một `promptId` thứ ba trước lượt trước; nếu không, đầu lượt có thể đã bị cắt: chưa đủ. Không thấy `prompt_id` thì danh sách trống. Nén giữ nguyên dòng cũ [P2].

**Bỏ dòng chép.** Khi tách nhánh, Claude Code chép dòng cũ sang file mới và ghi thêm `requestSessionId` là phiên gốc. Dòng có trường đó là tên một phiên khác phiên của file thì bỏ, nên phiên nhánh không gửi lại yêu cầu của phiên gốc. Trên [R], 0 trên 2.816 yêu cầu chỉ có một nơi bị đánh dấu nhầm, và mọi dấu đều chỉ đúng phiên có yêu cầu đó. Thử cách này trên [R]: thấy đủ 8.830/8.830 yêu cầu của phiên chính. Lượt trước bù cho `Stop` bị mất (F152), dòng ghi chậm, và lượt mà `Stop` không chạy (7 trên 986 lượt có yêu cầu [R]). Mô phỏng trên [R]: nếu 5% `Stop` bị mất thì chỉ đọc lượt này mất 3,6% yêu cầu, đọc thêm lượt trước còn mất 1,3%, thêm hai lượt còn 0,5%.

**Agent con: không cần `SubagentStop`.** `Stop` tự đọc mọi `agent-*.jsonl` dưới `<session_id>/subagents`, **kể cả thư mục con** (80 trong 219 file agent nằm ở `subagents/workflows/<mã>/` [R]), có giờ sửa từ đầu lượt trước trở đi, tức giờ của chính dòng mở lượt đó. Dòng mở lượt không có giờ hợp lệ, hoặc có thể đã bị cắt, thì chưa đủ, và đọc mọi file agent trong trần. File đã thấy mà không xem được giờ, không mở được, hay ngắn hơn lúc xem cỡ thì chưa đủ; các file khác vẫn được đọc. Chỉ khi thư mục `subagents` không có ngay từ lần xem đầu thì mới là không có agent; đã thấy rồi mới mất thì là chưa đủ, như với file. File của agent đã xong nằm sẵn ở đó; agent chạy nền xong thì có thêm một `Stop` [P2]. `SubagentStop` thêm một tiến trình mỗi agent, mất thì không bù, và khi nén nó chỉ tới file không tồn tại [P2].

**Trần.** 8 MiB cuối của file chính (hai lượt liền nhau lớn nhất 3,63 MB [R]), bỏ dòng bị cắt ở đầu; 16 MiB cho các file agent, mới nhất trước, đọc trọn từng file; 500 yêu cầu, giữ cái mới nhất; quá 500 ms thì không mở thêm file hay thư mục nào, kể cả file chính. File agent quá trần thì đọc phần đuôi. Mỗi file được đọc đúng tới cỡ đã xem; phần ghi thêm sau đó để lần sau. Đọc và phân tích 24 MiB mất 127 ms [M]. File agent: p90 1,65 MB, lớn nhất 5,88 MB [R]; nhiều agent cùng lúc thì có thể vượt 16 MiB.

**Đường dẫn** do chính Claude Code đưa. Ai sửa được nó là chương trình cùng người dùng, vốn đã đọc được transcript, nên không xây phòng thủ (luật `stop-patching-redesign`, điểm 1). Thư mục agent suy từ đường dẫn đã kiểm, và mỗi file mở ra cũng qua `reject_links`. Chỉ kiểm để **không đọc nhầm phiên**: `session_id` chỉ gồm chữ, số, gạch nối; đường dẫn tuyệt đối tới file thường tên `<session_id>.jsonl`; qua `reject_unsafe_path` và `reject_links` đang có. Không đòi nằm dưới `~/.claude`, vì thư mục đó có thể đặt chỗ khác (suy ra).

**Chỉ số rời hàm đọc:** các trường ở mục 1, không dòng thô, đường dẫn hay lời lỗi.

**Chỉ nói "đủ" khi chứng minh được.** Bản ghi có một trường `incomplete`, đặt **ngoài** danh sách yêu cầu: trống là đủ, có một từ là chưa đủ. Hàm đọc bắt đầu từ "chưa đủ", và chỉ một chỗ, ở cuối hàm, được nói "đủ". Chỗ đó đòi **tất cả**:
- mọi dòng đã đọc đều hiểu được, kể cả dòng trước hai lượt này trong phần file đã đọc;
- mọi thư mục và file agent đã thấy đều được xem hoặc đọc tới hết;
- lượt trước có giờ bắt đầu, và chính lượt này có ít nhất một yêu cầu, đứng sau câu hỏi của nó và trước câu hỏi của lượt khác (ở [R], `Stop` không chạy ở cả 70 lượt không có yêu cầu nào, nên đây không phải chuyện thường);
- không trần nào để lại thứ chưa đọc hay chưa ghi. Hết giờ hay vừa đúng trần khi mọi thứ đã đọc xong thì vẫn là đủ.

Hàm đếm thứ đã thấy trước khi xem và đếm thứ đã xong sau khi xem; hai số lệch nhau thì chưa đủ. Vì vậy đường hỏng nào cũng thành chưa đủ mà không cần ai nhớ ghi lý do. Từ trong `incomplete` chỉ là thông tin thêm và không quyết định gì: `file_unreadable` (file chính), `prompt_not_found`, `over_limit`, `turn_without_request`, và `not_proven` cho mọi trường hợp còn lại.

**Dòng "hiểu được":** parse được thành object và không phải dòng `assistant`; dòng `assistant` của `<synthetic>`; dòng chép có dấu của phiên khác. Dòng `assistant` còn lại phải có `requestId`, `usage` với đủ bốn số hợp lệ, và giờ hợp lệ, và phải giống hệt các dòng khác cùng `requestId` ở mọi thứ được giữ (mục 3). Phép so tính mọi dòng đã đọc, kể cả của lượt cũ không được ghi vào bản ghi này. Dòng thiếu `requestId` hay `usage` không được đếm là yêu cầu; dòng chỉ thiếu số hay giờ vẫn được đếm, phần thiếu là `unknown`.

Các yêu cầu đọc được vẫn giữ; danh sách có thể trống. Không bịa ra yêu cầu nào. Báo cáo in số bản ghi chưa đủ (lọc `--since` theo giờ ghi) và giờ gần nhất, và nói lần sau có thể đã bù. Thông báo thiếu `prompt_id` thì các lần hỏng giống nhau gộp làm một. Không có yêu cầu nào mà có lần chưa đọc đủ thì trạng thái là `unknown`, không phải `no_data`.

**Claude Code đổi định dạng.** Định dạng là nội bộ, có thể đổi ở mọi bản [T1]. Mỗi số phải có mặt và là số nguyên từ 0 tới 2^53 - 1, như phần Codex; không có thì là `unknown`, không lấy 0 thay, và lần đọc đó là chưa đủ. Đổi tên hay bỏ một trong các trường mà dòng `assistant` phải có thì mọi lượt mới thành chưa đủ; báo cáo in số lần đó và giờ gần nhất. Tên model lạ và hai số TTL không khớp thì chỉ thành `unknown`. Trường giữ tên mà đổi nghĩa thì **không phát hiện được**.

**Không có được:** token dùng để nén, vì nó không có dòng `assistant` [P2]; lượt cuối của phiên nếu `Stop` không chạy hay bị mất, kể cả khi phiên nhánh có bản chép, vì nó bỏ dòng chép (trên [R]: 0 trên 135 yêu cầu có dấu chép bị mất vậy); hai `Stop` liền nhau bị mất; file agent luôn bị file mới hơn đẩy ra ngoài trần; tiền. Báo cáo nói rõ. Không dùng tổng ở dòng `cost-state`: ở phiên nhánh nó bắt đầu từ tổng của phiên gốc [P2].

## 3. Không đếm hai lần
Báo cáo tính các bản ghi cùng `usage_ref` một lần và đếm số bản ghi lặp lại. Dòng không có `usage_ref` vẫn được tính, và được đếm riêng là "cannot be checked for duplicates". **Giới hạn:** hàng chờ giữ bản đầu của một `usage_ref` và không để lại dấu vết của bản thứ hai có số khác, nên báo cáo không biết được.

| Tình huống | Cách xử lý |
|---|---|
| Một yêu cầu Claude Code ở nhiều dòng, bản ghi hay phiên | Hàm đọc gộp các dòng cùng `requestId`, ở cả file chính và file agent. `usage_ref` = băm (`claude-code`, `requestId`). Phiên tách nhánh chép dòng cũ, giữ `requestId` nhưng đổi `sessionId` [P2], nên mã **không** gồm phiên. Dòng chép có dấu thì bỏ (mục 2). Dòng thiếu `requestId` không được đếm, vì sẽ bị đọc hai lần. |
| Cùng mã Claude Code, hai lần thấy không giống hệt nhau | Chưa gặp: 0 trên 10.188 nhóm dòng [P2]. So mọi thứ được giữ: bốn số, hai số TTL, tên model. Khác bất kỳ thứ nào thì **mọi số** của yêu cầu là `unknown`; tên model chỉ giữ khi hai bên giống nhau. Luật này giống nhau trong một file, ở hai file và ở hai bản ghi, theo mọi thứ tự. Bản có mọi số `unknown` khác bản có số, nên `unknown` không bao giờ nhường lại cho một số đã biết, và không cần cờ nào để nhớ. Giờ, phiên và loại luồng không thuộc phép so. Trong một lần đọc, mâu thuẫn còn làm lần đó là chưa đủ. Codex không đổi: giữ bản mới nhất. |
| Yêu cầu đó thuộc phiên nào | Phiên gốc, vì phiên nhánh bỏ dòng chép. Bản chép kiểu cũ không có dấu: lần `Stop` đầu của phiên nhánh có thể gửi lại một lượt của phiên gốc, và báo cáo tính lượt đó cho phiên nhánh, vẫn một lần. Không sửa cách chọn của PR 1. |
| Hai `Stop` trong một lượt | Có thật [P2]. Khóa của bản ghi là băm của phiên, `prompt_id`, danh sách đã làm sạch và `incomplete`, nên hai lượt cùng hỏng giống nhau vẫn là hai bản ghi, còn gửi lại y hệt trong một lượt thì là một; dùng `prompt_id` như hook đang làm thì lần hai bị xung đột và mất. |
| Codex thử lại | `request_id` giữ nguyên qua các lần thử, `attempt_number` là số thứ tự lần thử [T3]. Trong [P] `attempt_number` luôn là 1; chưa gặp lần thử lại nào. `usage_ref` = băm (`session_id`, `request_id`, `attempt_number`). |
| Số cộng dồn của Codex | `token_usage` trong hook là số của **từng yêu cầu** ([T2], đã kiểm trong [P]). Ta cộng từng dòng. Số Codex in ở cuối lượt (`turn.completed`) mới là số cộng dồn cả phiên; ta không đọc số đó. |
| Nhiều yêu cầu trong một lượt | Các yêu cầu Codex trong một lượt có cùng `turn_id` [P]. Dùng nó làm khóa thì yêu cầu thứ hai bị xung đột (`storage/outbox.py:412-414`) và mất, nên sự kiện này dùng `usage_ref` làm khóa. |
| Agent con và review của Codex | Cả hai mang `session_id` của phiên và `thread_id` riêng [P], nên số thuộc về phiên đó. Hook từ chối khi `thread_id` khác `session_id`; riêng sự kiện này lấy phiên chỉ từ `session_id`. |
| Ba loại luồng của Codex | Có `agent_id`: agent con. Không có, và `thread_id` bằng `session_id`: chính. Còn lại: luồng khác, ví dụ review. Hook chỉ giữ tên loại. Cả ba đều được cộng vào phiên. |
| So với số Codex tự hiện | Số cuối lượt của Codex không gồm agent con, và là 0 với review [P]. Tổng của ta vì thế có thể cao hơn. |
| Reasoning và cache của Codex | Không cộng thêm vào output hay input. `total_tokens` bằng input cộng output ở cả 15 yêu cầu [P]. Nếu khác thì đánh dấu "chưa đối soát". |
| Lượt rà soát do brain tự chạy | Không có gắn phiên nên không vào đây; vẫn ở `brain report` (suy ra). Khác với review của chính Codex. |

## 4. Lưu ở đâu
**Trong `capture_events`, không đổi schema.** Mỗi yêu cầu Codex, hoặc mỗi `Stop` của Claude Code, là một dòng `kind = 'model_request'`. Số nằm trong `source_metadata_json` (`storage/_capture_schema.py:10-30`), cột này đi qua bộ lọc riêng tư (`domain/capture/privacy_gate.py:95-99`). `payload` là một câu cố định, nên gần như không tốn chỗ; câu đó không được có dạng "token <từ dài>", vì bộ lọc sẽ che nhầm và `brain doctor` báo lỗi. Blob hết hạn sau 90 ngày nhưng số vẫn còn.

- **Kích thước.** Đã cho danh sách giả qua hook, hàng chờ và kho thật của mã [M]: 500 yêu cầu là 155 KB ở hàng chờ và 140 KB ở kho, giữ đủ. Trần chạm trước là 1.024 phần tử một mảng (`application/_privacy_rules.py:23`, `core/_json_parse.py:15`): 1.024 yêu cầu qua được, 1.025 thì hook bỏ cả bản ghi. Sau đó mới tới 1.044.480 byte một bản ghi (`ports/capture.py:32`) và 1 MiB một lời gọi (`cli_api/_http_frames.py:19`). Cột `source_metadata_json` không có trần riêng. Trần 500 của ta vì thế đủ xa, và danh sách phải là mảng JSON, không phải chuỗi (trần 64 KiB).
- Cả hai đi đường hook sẵn có. Bản ghi của `Stop` **không được** mang loại `session_end` như bộ chuyển đang gán (`adapters/harness/claude_code.py:25`), vì loại đó đóng phiên trong sổ bàn giao. Như `reduce_model_request` của Codex, thông báo `Stop` phải được thay bằng bản nhỏ **trước** mọi mã khác: đường chung giữ cả `last_assistant_message`, lấy `prompt_id` làm khóa và xoá phần số khi không có lời gọi công cụ (`composition/_hook_adapter_bridge.py`). Bước che của bộ lọc chạy cho từng yêu cầu, để một tên model bị che không xoá cả danh sách.
- **Giới hạn có sẵn của mọi hook:** tắt `automatic_capture` thì daemon không nhận, nhưng hook vẫn ghi hàng chờ và phần đó được nhận khi bật lại (`application/capture_ingest.py:101-112`, `composition/capture_drain_entry.py:110-112`). PR 2 không làm khác đi, nên cần Đan quyết (câu 5).
- **Không dùng bảng tính phí.** `accounting_invocations` được cộng vào trần tiền (`storage/_policy_accounting.py:186-206`). `skill_review_invocations` trừ vào quota rà soát [K]. Cả hai không có cột token.
- **Bốn chỗ phải bỏ qua `model_request`**, nếu không hành vi cũ sẽ đổi: gắn thông báo với việc (`storage/_sessions_worker.py:275-309`, tránh làm F59 nặng hơn); danh sách phiên của `brain report sessions` (`storage/session_report.py:38-44`, nếu không sẽ có phiên thừa); số đếm thu thập của `brain report` (`storage/usage_report.py:284-288`); và việc gắn phiên mới (`storage/sessions.py`, `bind_capture_batch_sessions`, nếu không sổ bàn giao báo nhầm `other_session_active`). Phiên đã gắn vẫn được kiểm chủ như cũ.
- **Hai hệ quả cho `brain report sessions`.** Phiên chỉ còn `model_request` trong 30 phút được coi là đã kết thúc, như trước khi có loại này. Nhưng mất một `model_request` cũng làm phiên bị ghi là thiếu dữ liệu, vì khoảng trống không cho biết loại thông báo.
- **Khôi phục kho** đưa bảng về bản cũ, nên số có thể mất. Báo cáo nói điều này khi `restore_epoch` lớn hơn 0. Bản brain cũ không bị chặn mở kho vì schema không đổi; nó chỉ đếm thừa các dòng này.

## 5. Gắn với phiên, việc, skill
**Chỉ có cấp phiên.** Hai dòng "Việc" và "Skill" dưới đây chưa có mã.
- **Phiên: chắc.** Hook ghi `session_ref` ở mọi dòng. Dòng nào thiếu thì vẫn vào tổng, không vào phiên nào, và được đếm.
- **Việc: chỉ khi rõ.** Phiên có đúng một việc thì ghi tên việc đó. Nhiều việc thì số ở lại cấp phiên và ghi "chưa phân bổ được". Không chia đều.
- **Skill: chỉ nêu tên.** Báo cáo ghi skill nào đã được gửi trong phiên. Không gán tiền hay token cho skill.
- **Vẫn không biết:** token của một skill hay một lệnh; các phần ở cuối mục 2; tiền thật và phần đã nằm trong gói thuê bao.

## 6. Lệnh `brain report cost`
`brain report cost --profile <file> [--since <giờ hoặc ngày>] [--json]`. Chỉ đọc, chỉ credential của chủ dự án, không gọi model. `brain report` và `brain report sessions` không đổi số nào.

**Đã có mã (PR 1 cho Codex, PR 2 cho Claude Code)**: `application/cost_report.py`, `domain/cost_report.py`, `composition/cost_report_entry.py`, và `read_requests` trong `storage/session_report.py`.

- **Đường riêng, đọc từng phần.** `/v2/operator/report/cost` trả một phần mỗi lần gọi, từ bản ghi mới tới cũ theo thứ tự lưu, trong các repo của chủ đang bật `automatic_capture`. Mỗi phần tối đa 1.000 yêu cầu và 20.000 bản ghi được quét. Mỗi câu SQL quét 500 bản ghi và trả từng dòng, vì một bản ghi có thể nặng 161 KB; sau mỗi câu, và sau mỗi bản ghi Claude Code, quá 200 ms thì phần dừng ở đó. Phần lớn nhất nhỏ hơn 1 MiB. Dòng lệnh thôi hỏi khi đã chạm mốc 20.000 yêu cầu **khác nhau** (yêu cầu không có mã được đếm từng cái), nên có thể đếm nhiều hơn tới 999; chữ in nói đã chạm mốc, không nói đã đếm đúng 20.000. Nó cũng thôi hỏi sau 100 phần, kể cả phần trống (con số này là lựa chọn). Báo cáo nói dừng vì trần nào; số bản ghi cũ chưa quét (mọi loại, nên là mức trên) được in ra. Đo trên Windows: kho giả 200.000 bản ghi của PR 1, phần lâu nhất 39 ms; 150 bản ghi, mỗi cái 500 yêu cầu, phần lâu nhất 55 ms, và 205 ms khi `--since` bỏ gần hết.
- **Bản ghi của Claude Code** được tách thành từng yêu cầu. Bản ghi làm phần quá 1.000 yêu cầu thì để trọn cho phần sau, và vị trí chỉ qua các bản ghi đã dùng hết. Một bản ghi tự nó quá 1.000 (hook chỉ ghi tới 500) thì giữ 1.000 yêu cầu mới nhất và tính là chưa đọc đủ. `--since` lọc theo giờ của từng yêu cầu; không có giờ thì dùng giờ của bản ghi. Danh sách sai dạng thì bản ghi tính là chưa đọc đủ; phần tử không có `usage_ref` hợp lệ không phải là yêu cầu và cũng làm bản ghi là chưa đọc đủ; reasoning và total của Claude Code luôn là `unknown`, bản ghi nói gì cũng vậy; `source_metadata_json` không phải JSON hay giờ bản ghi hỏng thì cả báo cáo dừng với `INTEGRITY_FAILURE`, như với Codex.
- **Bỏ trùng trong lúc đọc**, vì mỗi yêu cầu Claude Code thường nằm ở hai bản ghi; báo cáo nói đó là bình thường.
- **Hiện:** tổng của từng công cụ; rồi theo repo, công cụ và model (tối đa 50 dòng); rồi 20 phiên dùng nhiều nhất. Mỗi dòng có số yêu cầu, input mới, cache đọc, cache ghi, output và phần reasoning nằm trong đó, tách `main`, `subagent`, `other_thread`. Dòng bị cắt được đếm. Tiền là `unknown`. Hai công cụ không bao giờ cộng chung, vì `input_tokens` của hai bên khác nghĩa: của Codex gồm cache đọc, của Claude Code thì không. Hai công cụ đứng chung một danh sách, xếp theo tổng token đã biết: Codex là input cộng output, Claude Code là input, cache đọc, cache ghi và output. TTL được lưu và đi kèm câu trả lời để so hai bản ghi (mục 3), chưa hiện.
- **Trạng thái của mỗi công cụ:** `ok`; `no_data`; `unknown` khi không có yêu cầu nào mà có bản ghi chưa đọc đủ. Số bản ghi chưa đọc đủ và giờ gần nhất nằm ở `coverage`, lọc `--since` theo giờ của bản ghi. Nếu lệnh dừng vì trần thì chữ in chỉ nói không thấy yêu cầu nào trong phần đã quét.
- **Lời in cố định, bằng tiếng Anh như các báo cáo khác:** số là ít nhất, trừ khi một yêu cầu không kiểm trùng được bị lưu hai lần; số có thể cao hơn số Codex hiện vì gồm agent con và review; mọi con số chỉ là tương quan; với Claude Code, không có token nén hội thoại, và lượt cuối của phiên có thể thiếu nếu `Stop` không chạy.
- **Không biết thì nói không biết.** Tổng có dòng thiếu thì in "at least X (N requests unknown)". Không dòng nào biết thì in `unknown` (`null` trong JSON). Không có yêu cầu nào thì nói là thiếu dữ liệu, không phải là không dùng.
- **Chưa đối soát** (`not reconciled`), chỉ cho Codex: cache đọc lớn hơn input, reasoning lớn hơn output, `total_tokens` khác input cộng output, hoặc cache ghi khác 0.
- **Chưa làm:** danh sách phiên có hook mà không có số.

## 7. Cấu hình, duyệt và hoàn tác
| | Codex | Claude Code (Đan chọn 2026-12-26) |
|---|---|---|
| File | `.codex/hooks.json` trong checkout | `.claude/settings.local.json` trong checkout, file bootstrap đang quản lý |
| Thêm | nhóm `PostModelRequest`, `matcher: "*"` như các nhóm khác; có hay không có matcher hook đều chạy [P] (`adapters/harness_config/bootstrap_templates.py:302-310`) | nhóm `Stop`, cùng lệnh hook đang có; có `matcher: "*"` hay không hook đều chạy (mục 10) |
| Ai làm | bootstrap tạo proposal; Đan duyệt, rồi tin cậy hook trong `/hooks` | bootstrap tạo proposal; Đan duyệt |

- Hoàn tác bằng `brain rollback` proposal đó. Checkout đã nối cần một proposal mới. Trước khi Đan tin cậy lại, Codex bỏ qua hook đã đổi [T2].
- Hook `Stop` không in gì và luôn thoát 0. Mỗi `Stop` chờ thêm khoảng nửa giây khi máy rảnh (suy ra từ hook đang có); hook tự dừng ở 6 giây (2 giây trước 2026-12-26, xem F152). Hook `Stop` của người dùng được giữ nguyên.

## 8. Câu đã đổi trong đặc tả 12.4
Đặc tả cấm thêm hook và quyền ghi cấu hình, trừ đúng hai ngoại lệ. Ngoại lệ (1), `PostModelRequest` của Codex, không đổi. Ngoại lệ (2) đổi từ sáu khóa OpenTelemetry sang hook `Stop` của Claude Code trong cấu hình của chính checkout, chỉ đọc số đo từ transcript của phiên đó, và ghi rõ: Đan chọn đường transcript ngày 2026-12-26; ngoại lệ chỉ có hiệu lực trong một checkout sau khi Đan duyệt proposal bootstrap của checkout đó.

Cũng đã sửa: 7.1, 12.3, và bỏ bộ nhận OpenTelemetry khỏi 14.1, 14.2.

## 9. Các phương án
| Phương án | Được | Giá |
|---|---|---|
| **A. Chỉ Codex** (đang có) | Token Codex. | Claude Code là chưa có dữ liệu. |
| **B. A cộng đọc transcript** (**Đan chọn ngày 2026-12-26**) | Cả hai công cụ, có TTL. Không cổng, không ghi ngoài checkout, thường bù được một `Stop` bị mất. | Định dạng nội bộ; không có tiền và token nén; mỗi lượt thêm một hook. |
| **C. B cộng bảng riêng** | Database tự chặn trùng, truy vấn dễ hơn. | Đổi schema, phải migrate khi tắt daemon và sửa ít nhất chục bài kiểm [K]. |
| **D. Mod `turn.step` của Claude Code** | Không phụ thuộc định dạng transcript. | Không có mã yêu cầu, TTL hay tiền [K]; phải cài và giữ một plugin. Chưa thử. |
| **E. OpenTelemetry** (Đan chọn trước khi đo) | Định dạng có tài liệu, có `cost_usd`; khớp từng số ở phiên chạy trọn [P2]. | [P2]: mọi sự kiện mang email, mã tổ chức, mã người dùng dù đã tắt; khóa trong file của dự án không có tác dụng, nên phải ghi `~/.claude/settings.json`; bộ nhận tắt 16 giây hay phiên bị giết thì mất số. Cần một cổng HTTP. |

**Đã chọn B.** Checkout nào không muốn dựa vào định dạng nội bộ thì không duyệt proposal có `Stop`, và ở lại A. Chỉ E có tiền của từng yêu cầu. Chuyển sang C chỉ khi đọc chậm.

**Bỏ lại:** bảng giá cho Codex và so lệch giá; chi phí trên mỗi việc thành công; token theo skill; thời gian từng yêu cầu; cảnh báo ngân sách; mọi can thiệp vào phiên. 12.4 vẫn đòi hai mục đầu, nên bước này **chưa đóng hết** 12.4.

## 10. Kiểm thử
**Tự động, dữ liệu tổng hợp.** Mỗi bài "không được có" đi kèm một bài "phải có".
- Riêng tư: đưa email, mã tài khoản, mã tổ chức, prompt và trường lạ vào; dòng lưu không có chúng, nhưng có đủ số.
- Đếm: hai yêu cầu một lượt; hai lần thử; agent con và luồng khác được cộng vào đúng phiên, còn sự kiện hook khác vẫn từ chối `thread_id` lệch; hai bản ghi cùng mã; dòng không có mã; hai lần gọi thật giống hệt số vẫn là hai.
- Input mới của Codex: trừ đúng phần cache; cache lớn hơn input thì `unknown`; cache ghi khác 0 thì "chưa đối soát".
- Không biết: `token_usage: null`, TTL không khớp tổng, model lạ; không chỗ nào in 0.
- Đọc transcript: hai `Stop` một lượt; file agent trong thư mục con; mất một `Stop` rồi bù; hai lượt cùng hỏng giống nhau; cùng mã mà khác bất kỳ thứ gì được giữ, trong một file, ở hai file, ở hai bản ghi và hai phần, theo mọi thứ tự, có bản thứ ba, và khi một `Stop` thấy mâu thuẫn còn `Stop` trước và sau thì không; phiên nhánh bỏ dòng chép, và dòng chép không có dấu vẫn chỉ tính một lần; agent con; nén giữa lượt; dòng cuối dở; dòng không hiểu được ở trong và trước hai lượt, mà số yêu cầu không tăng; từng bước xem và mở một file agent bị lỗi, mà các file khác vẫn được đọc; lượt không có giờ; file ngắn đi hoặc dài ra lúc đọc; phiên bình thường có agent con, nén, dòng lạ và dòng chép là **đủ**; đầu lượt bị cắt; đúng trần và trần cộng một, cả ở hàng chờ, daemon và phần trả lời; chữ mồi trong `last_assistant_message` và transcript không có ở đâu; không đọc file của phiên khác; `Stop` không đóng phiên.
- Câu trả lời: mọi bài của `brain report cost` đi qua `make_success_envelope`, và một bài hỏi daemon thật bằng dòng lệnh.
- Không đổi cũ: `brain report` và `brain report sessions` cho cùng số trước và sau khi thêm dòng `model_request`.
- Cấu hình: ghép, trùng khóa, hoàn tác trả đúng nội dung trước đó.

**Chỉ kiểm được bằng công cụ thật:**
- Codex, **đã kiểm** trong [P], chỉ với `codex exec` 0.180.0: hook chạy cả khi có và không có matcher; số là của từng yêu cầu; `total_tokens` bằng input cộng output; agent con và review mang `session_id` của phiên; `PreToolUse` có cùng `session_id` đó; `kind` luôn là `sampling`, `status` luôn là `completed`.
- Codex, **đã đo nhưng chưa chắc**: script thử chạy riêng mất 90 đến 130 ms. Có vẻ Codex không chờ hook xong hẳn mới chạy công cụ kế tiếp. Hook thật của brain chưa đo.
- Codex, **chưa kiểm**: phiên tương tác; yêu cầu lỗi hoặc thử lại; nén hội thoại; `token_usage` là null; cache ghi khác 0.
- Claude Code, **đã đếm** trên [R]: cả 30.651 dòng `assistant` có `timestamp`; dòng chép sang phiên nhánh giữ giờ cũ, nên `--since` đúng; không yêu cầu nào nằm ở cả file chính và file agent; phần 5 phút cộng 1 giờ luôn bằng tổng cache ghi.
- Claude Code, **đã chạy thật** ngày 2026-12-26 trên Windows, 15 phiên `claude -p`, bản 2.1.358, với hook, hàng chờ, shim, daemon và dòng lệnh của mã này: báo cáo bằng số đếm riêng từ transcript (34 yêu cầu, bốn tổng), gồm agent con, agent nền, mở lại, tách nhánh, và phiên bị giết rồi mở lại. `Stop` chạy cả khi có và không có `matcher`. Hook mất 0,43 tới 0,67 giây khi máy rảnh; khi CPU bão hòa thì 1,5 tới 2 giây và có lúc chạm trần, ngay cả với file rất nhỏ.
- Claude Code, **chưa kiểm**: lượt bị ngắt trong phiên tương tác; ứng dụng desktop; bản khác 2.1.358; macOS, Linux.
- Cả hai: mất thông báo khi chạy song song (F152). PR 1 thêm một hook cho mỗi yêu cầu Codex, PR 2 một hook cho mỗi `Stop`, nên phải đo lại.

## 11. Tự kiểm theo review-lens
| Lens | Kết quả |
|---|---|
| 1 Chết giữa hai bước | Holds: một dòng ghi trong một giao dịch; không lưu vị trí đọc. |
| 2 Khôi phục | Fixed here: số quay lui cùng kho, báo cáo nói ra. Không giữ quyền hay hạn mức nào. |
| 3 Bản cũ | Holds: không đổi schema. Báo cáo của PR 1 chỉ lấy `codex`, nên bỏ qua bản ghi Claude Code. Bản trước PR 1 đếm thừa. |
| 4 Mọi đường tới | Fixed here: một luật so hai lần thấy cho cả hàm đọc và báo cáo (mục 3); bốn chỗ phải bỏ qua loại mới; cả ba loại luồng của Codex đều được nhận; `Stop` không đóng phiên. `storage/_lesson_work.py:29` đã lọc theo loại. |
| 5 Đồng thời | Holds: hook đọc file trước khi giữ khóa hàng chờ; không có luồng mới. |
| 6 Quyền | Còn mở: tắt thu không dừng hook ghi hàng chờ (mục 4, có sẵn). Repo lấy từ hồ sơ của hook; tên file phải khớp `session_id`. |
| 7 Giới hạn, không biết | Fixed here: chỉ nói đủ khi chứng minh được, tại một chỗ (mục 2); quá mức thì đếm hoặc ghi chưa đủ; mỗi phần có trần cố định; `unknown` không thành 0; phép trừ không ra số âm. |
| 8 Gì đã ra ngoài | Holds: không gửi gì ra. Chỉ các trường ở mục 1 rời hàm đọc. |
| 9 Thế giới bên ngoài | Fixed here: file mất hay ngắn đi giữa chừng thì chưa đủ; định dạng đổi thì báo chưa đủ hoặc `unknown`; đổi nghĩa thì không thấy được (mục 2). |
| 10 Bằng chứng | Fixed here: mục 10 tách bài tự động, điều đã kiểm và chưa kiểm. |
| 11 Tài liệu tự khớp | Fixed here: đặc tả đã sửa cùng bản này (mục 8). |

**Số vòng.** Khu vực `cost capture`: vòng 5 (tổng 5), đã chạm mốc dừng. Vòng 1 và 2 là mã của PR 1. Vòng 3 và 4 là bản thiết kế này: Codex REJECT cả hai lần, đã sửa chữ theo các điểm đúng; Codex chưa rà lại. Vòng 5 là mã của PR 2: Codex REJECT. Ngày 2026-12-26 Đan chọn làm lại đơn giản hơn, không vá; mục 2, 3, 6 và 10 mô tả cách mới, chưa có ai rà lại (`docs/reviews/2026-12-26-sp6-step3-claude-cost-note.md`).

## Việc chỉ Đan quyết định được
1. **Đã trả lời.** Đan chọn đường transcript ngày 2026-12-26; ngoại lệ chỉ có hiệu lực trong một checkout sau khi Đan duyệt proposal bootstrap của checkout đó. Một bản Claude Code mới có thể làm số thành `unknown`.
2. **Chưa chấp nhận, cần trả lời lúc gộp PR 2:** thiếu token nén hội thoại, và lượt cuối của phiên có thể bị mất.
3. Có cho chạy thử thêm với Claude Code thật, có tốn token, để kiểm các điều chưa biết ở mục 10 không?
4. **Đã trả lời ở thẻ việc:** không có tiền; để `unknown`.
5. Khi tắt `automatic_capture`: để như hiện nay (hàng chờ giữ lại, bật lên thì nhận), hay bỏ phần ghi trong lúc tắt? Việc này áp dụng cho mọi hook, nên là một PR riêng.
