# TokenEconomizer và Super-brain2 · Đối chiếu kỹ thuật ngày 19/12/2026

**Khuyến nghị** — Giữ thứ tự SP1–SP7. Dùng TokenEconomizer làm đối chứng offline. Ưu tiên kiểm tra khả năng đo chi phí, thử chọn bài học ở SP5, tổng hợp chi phí và nhận diện vòng lặp sau phiên ở SP6, rồi xác minh từng host ở SP7. Chưa cài plugin vào đường chạy chính, chưa thêm model call, quyền ghi cấu hình hay điều kiện nghiệm thu.

Đây là báo cáo nghiên cứu và đề xuất. Không thay thế quyết định §19, kế hoạch đã duyệt hay bằng chứng nghiệm thu. Các đường dẫn Super-brain2 ngoài main đọc bằng `git show <SHA>:<path>`. Liên kết TokenEconomizer ghim ở [7cdeb264383e9600445b1d86a6d5a4304a540ead](https://github.com/microsoft/TokenEconomizer/tree/7cdeb264383e9600445b1d86a6d5a4304a540ead), gọi tắt là TE.

## 1. Bản nào đang được đối chiếu?

| Mốc Super-brain2 | Nguồn và ý nghĩa |
|---|---|
| main và origin/main · `4f399307` | [Đặc tả §15](../superpowers/specs/2026-10-30-super-brain2-system-design.md#15-các-dự-án-con-và-thứ-tự) và [kế hoạch tổng](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md). SP3 đã vào main. Không mặc định mọi harness và OS đã được nghiệm thu. |
| SP4 · `613154dd` | `docs/notes/2026-12-07-sp4-decisions-locked.md`. HEAD bổ sung test RED v81 cho O9. Báo cáo cục bộ ngày 14/12 xét candidate `149250e7`, không thể dùng để ký HEAD mới. Chưa xác nhận đóng SP4-6. |
| SP5 · `28e101be` | `docs/design/sp5-a-offline-eval-spec.md`, `sp5-b-license-import-inventory.md`, `sp5-c-lesson-lifecycle-oracle.md`. Đã có corpus, nhãn mù, oracle và review. Một số ngưỡng và chính sách vẫn ghi pending owner approval. |
| SP6 · `1a05544c` | `docs/design/sp6-{metrics-report-oracle,holdout-design,change-proposal-oracle,public-bundle-revocation,handover-ledger}.md`. Ledger xác định rõ mức fixture và thiết kế đã review. Chưa chứng minh M3, storage/CLI production hoặc chạy host thật. |
| SP7 · `20026179` | `docs/design/sp7/` gồm contract chung và ba khảo sát. OpenCode và Antigravity mới khảo sát một phần. Cursor được ghi là chưa cài tại thời điểm khảo sát. Cần ghim lại contract trước tích hợp vì fixture dùng SP2 `bd4ef4b`. |

Các nhánh chuẩn bị có baseline khác nhau. Không chép thẳng fixture hoặc giả định tương thích với schema của SP4. Đối chiếu lại digest, identity, restore và capability tại SHA tích hợp.

## 2. Những gì mã TE thực sự làm

### 2.1 Thu nhận, quy về một phiên và tính chi phí

- [fold.py L544–665](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/plugin/fold.py#L544-L665) lấy khóa, kiểm tra session đã xử lý, đọc transcript, cập nhật cơ chế, append ledger rồi ghi dấu đã xử lý. Đơn vị học của plugin là session. Một task Super-brain2 có thể qua nhiều session, checkout và harness. Một lần tiếp tục công việc không tạo thêm một bằng chứng độc lập.
- Có khoảng giữa append ledger và ghi dấu. Đây là điểm cần thử crash/replay khi mô phỏng, chưa phải kết luận TE tính trùng. Super-brain2 nên giữ sự kiện nguồn bất biến và tạo projection có khóa chống trùng trong giao dịch. Tách retry của cùng dữ liệu khỏi hai lần gọi provider thực sự phát sinh tiền.
- [trace/codex.py L298–347](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/trace/codex.py#L298-L347) đọc bộ đếm lũy kế, cộng đoạn trước reset, trừ phần cache khỏi input, giữ reasoning làm thông tin phụ vì output đã gồm reasoning. Ví dụ hai snapshot input 100 rồi 150 chỉ cho 150, nếu sau reset thêm 20 thì tổng 170. Không áp quy tắc reset này cho host khác khi chưa kiểm tra thứ tự sự kiện, resume và schema.
- [pricing.py L263–304](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/pricing.py#L263-L304), [ledger.py](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/ledger.py) và [aggregate.py](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/experiments/scripts/aggregate.py#L8-L66) tách phí thực thi và phí phụ, phân biệt cache read, cache write thường và 1 giờ. Hàm tính token tương đương có thể trả 0 khi thiếu mọi số liệu. Phần tổng hợp có cờ thiếu dữ liệu riêng. Không dùng số 0 của hàm đơn lẻ làm chứng từ chi phí.
- Theo [kiến trúc TE](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/docs/ARCHITECTURE.md), plugin và bộ thử nghiệm dùng chung cơ chế qua adapter. Nên học cách dùng chung hàm thuần cho replay và production. Ở Super-brain2, adapter dịch log đã được phép, domain chỉ nhận dữ liệu có kiểu, application kiểm quyền và giao dịch. Không cho domain đọc transcript trực tiếp.

### 2.2 Học fact và quyết định có nên đưa vào context

[envfacts.py L344–374](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/microskills/envfacts.py#L344-L374) nhóm lệnh theo mục đích, tìm lệnh thất bại rồi một cách gọi sửa được lỗi cùng loại. Ví dụ sai tên test không đủ kết luận runner sai. [Lifecycle L16–23 và L80–122](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/microskills/lifecycle.py#L80-L122) có hai cổng riêng.

1. Ba xác nhận để thành ACTIVE. Với fact phụ thuộc code, thuật toán duyệt theo thứ tự và giữ tập file không giao với các tập đã giữ. Tập rỗng cũng được tính. Với môi trường có thể bỏ kiểm tra file. Đây là heuristic, chưa xác minh tính độc lập của tác vụ.
2. Chỉ được đưa vào context sau ít nhất bốn cơ hội áp dụng và tỷ lệ phát huy tác dụng theo quy tắc TE đạt 40%. Mẫu số là cơ hội liên quan, không phải mọi session. Cơ chế này không chứng minh số token tiết kiệm.
3. Điểm suy giảm theo hệ số 0,8 mỗi bước, phản chứng nặng gấp 5. Fact ACTIVE bị loại nếu điểm âm hoặc có một phản chứng rõ với loại rủi ro cao. [EnvFacts](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/microskills/envfacts.py#L155-L185) còn xử lý riêng một số phản chứng. Không sao chép các hằng số này thành chính sách Super-brain2.

**Thử trực tiếp lớp Lifecycle** với bốn confirm, tất cả exercised, hai lần đầu fired, rồi một contradict, high=True. Sau ba bước với ba file khác nhau trạng thái là ACTIVE nhưng injectable=False. Bước bốn là ACTIVE/True. Bước năm RETIRED/False. Nếu bốn lần cùng một file và drift=True, vẫn CANDIDATE. Nếu drift=False, cùng file vẫn đạt ACTIVE. Do đó hãy tách độ tin cậy, tính liên quan và quyền phân phối. Không tự cấp quyền từ tần suất.

**Ánh xạ đề xuất.** Một nhận định hẹp về môi trường là ứng viên bài học SP5. Một quy trình có nhiều bước, tài nguyên hoặc lệnh có thể thực thi phải qua skill draft/patch và duyệt SP3–SP4. Trường hợp chỉ có tính tạm thời của task thuộc sổ bàn giao SP2. Không đưa chuỗi lệnh thô, bí mật hoặc output chưa kiểm chứng vào hướng dẫn. Không tự nâng project lên owner. Mâu thuẫn giữa Windows và Linux hoặc giữa hai phiên bản có thể là khác phạm vi, cần kiểm tra trước khi kết luận kiến thức sai.

### 2.3 Vòng lặp và giới hạn của tín hiệu

[envelope.py](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/loopguard/envelope.py#L90-L148) học phân vị độ dài và dấu hiệu bất thường của lượt được coi là thành công. [rules.py](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/loopguard/rules.py#L78-L109) tách bộ lọc rẻ dựa trên lỗi lặp hoặc mật độ lỗi khỏi quyết định mắc kẹt. [turn.py](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/loopguard/turn.py#L480-L495) dùng proxy kết thúc bình thường và trạng thái kiểm tra gần nhất. Không có lỗi sau sửa vẫn có thể chỉ là chưa chạy lại test. Không dùng proxy này làm GREEN hay receipt.

Ở SP6 nên bắt đầu bằng phân tích sau phiên, ghép error signature, pha kiểm thử, thay đổi đầu vào và kết quả xác minh. Chỉ phát tín hiệu khi lịch sử đủ, lỗi lặp cùng pha, không có bằng chứng tiến triển và capture đủ liên tục. Khi thiếu dữ liệu thì trả unknown. Không dùng độ dài làm lý do dừng. Loại RED có chủ đích, mutation bị phát hiện, reviewer đưa invariant mới, đợi job và retry có điều kiện thay đổi. Giữ nguyên quy tắc checkpoint rồi yield khi chỉ còn chờ. Không tạo model wakeup.

### 2.4 Công cụ và bản đồ repository

- [fold.py L359–446](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/plugin/fold.py#L359-L446) phân biệt capability thực sự được nạp, đã dùng, được bảo vệ và đã khôi phục. Plugin sống đòi nhiều bằng chứng hơn benchmark. [denylist.py L438–495](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/plugin/denylist.py#L438-L495) tránh sửa TOML đã track, đánh dấu mục do plugin thêm và có đường khôi phục. Chỉ nên học phần thống kê. Thiếu log không chứng minh tool chưa dùng.
- C4 trong oracle SP6 là hướng dẫn tool. C5 là cấu hình subagent có phạm vi cụ thể. Cả hai không mặc nhiên cho phép tắt collaboration, goals, MCP, review hay công cụ phục hồi. Nếu muốn thử sau SP7, trước hết chỉ xuất khuyến nghị. Muốn ghi cần quyết định riêng về quyền, drift, rollback, khóa, cache và xác minh native.
- [repomap.py](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tokeneconomizer/plugin/repomap.py#L1-L24) có tùy chọn dùng aider, có thể tạm dùng map commit cũ khi tái tạo. Repo này đã có Graphify. Không nạp thêm map mặc định. Nếu đo, so chi phí truy vấn có mục tiêu với chi phí đưa cả map vào prompt, ghi độ mới theo checkout.

## 3. Lịch tích hợp theo SP

| Giai đoạn | Có thể làm | Giới hạn và điều kiện chuyển bước |
|---|---|---|
| SP1 · Kernel | Tái sử dụng policy store, reservation, lineage và restore. Đọc §5–6 và quy tắc accounting tại dòng 340 đặc tả. | Không mở lại kernel để thêm một ledger song song. Báo cáo đọc không được thay đổi quota. Restore dữ liệu không xóa tiền đã chi. |
| SP2 · Capture | Lập ma trận trường đang có theo host, phiên bản, OS và capture tier. Kiểm binding như [sessions.py L405–430](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/src/superbrain/storage/sessions.py#L405-L430). | Chưa xác nhận host hiện thu đủ cache, model và request ID. Thiếu thì báo unavailable. Nếu cần schema mới, version hóa riêng, kiểm tương thích và restore trước khi tiêu thụ. Không quét lịch sử người dùng. |
| SP3 · Skill Loop | Dùng [SkillUsage](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/src/superbrain/storage/_skill_usage_store.py) và [ReadAck](https://github.com/letruongdan/Super-brain2/blob/4f399307e099ecd7906bb7bfc094c5c22052c22b/src/superbrain/application/send_attempts.py). Giữ riêng selected, served, read_ack, agent_claimed, observed, đồng thời ghi outcome độc lập. | ReadAck không chứng minh áp dụng, observed không chứng minh thành công. Giữ SkillRef đủ bốn trường, variant, pin, checkout và isolation. Không chèn fact ngoài Delivery. |
| SP4 · Review và promotion | Hoàn thành scope hiện tại. Chuẩn bị ca tổng hợp kiểm chi phí review timeout, retry, restore, tín hiệu sửa lỗi và provenance. | Không thêm trigger W3 hay một judge trong O9. W2 chỉ có sau W1 discarded và đủ tín hiệu mới hợp lệ theo quyết định locked. Giữ slot, verified exposure, quota và phê duyệt. |
| SP5 · Lessons và Jev | **Ưu tiên thử nghiệm đầu tiên.** Mở rộng fixture A/C bằng cặp lỗi → sửa đúng và phản ví dụ. Tính điểm liên quan cục bộ cho ứng viên đã đủ điều kiện, chạy replay ngoại tuyến. | Qua kiểm chứng nguồn, Conflict Review và chính sách trước khi phân phối. Khi overlap chưa giải quyết và Jev tắt hoặc egress bị chặn, giữ pending. Không phát sinh Jev thật trong pilot. Không nhập fact TE vào catalog B. |
| SP6 · Measurement và improvement | **Ưu tiên tích hợp sản phẩm.** Mở rộng report hiện có với chi phí theo host, độ phủ, phí review/Jev và cảnh báo lặp sau phiên. | Chạy từ dữ liệu tổng hợp đến projection chỉ đọc rồi mới kết nối báo cáo. Giữ nhãn tương quan theo Q7. Không tự động sinh hoặc áp ChangeProposal chỉ vì tốn token. |
| SP7 · Adapters | Kiểm tra khả năng quan sát token, reset, resume, subagent, loaded/used, và phân biệt hook nhận payload với model thực nhận trên từng host. | Mỗi host có contract pin, fixture âm/dương, receipt native và kiểm lớp 2 riêng. Chưa xác minh thì unknown. Không dùng tuyên bố hỗ trợ của TE thay cho bằng chứng của Super-brain2. |
| Sau SP7 · tùy chọn | Cân nhắc nhắc trực tiếp trong phiên hoặc đề xuất giảm tool nếu dữ liệu cho thấy lợi ích. | Không cam kết mở thêm SP. Trước hết phải chứng minh tỷ lệ báo nhầm chấp nhận được, không cản review/gate, có thể tắt độc lập và có đường khôi phục. |

**Điều nên chuẩn bị ngay khi SP4 còn mở** là fixture độc lập, từ điển trường và tập phản ví dụ. Không sửa source, seal hay ngưỡng trên candidate SP4. Các thay đổi shared code phụ thuộc OS vẫn cần test liên quan trên OS tương ứng. Giữ mốc xét nghiệm thu đầy đủ macOS/Linux cuối SP6 theo kế hoạch tổng dòng 40. MCP phải được dùng phát triển chính repo trên Windows, có ít nhất 3 lần dùng lại thành công trên 3 task thật khác nhau với ít nhất 2 skill. Báo cả số lần thử, kể cả thất bại. Không tính ba lần confirm của TE thay điều kiện này.

## 4. Thiết kế tối thiểu cho phép đo SP6

Oracle SP6 đã có 25 metric, trong đó có `session_turns_tokens_duration`, `error_signature_repeat_before_after` và `jev_cost_split`. Nên mở rộng projection và giữ nguyên định nghĩa cũ. Không dùng metric lỗi trước/sau skill để kết luận một turn đang mắc kẹt.

| Dữ liệu đề xuất | Cách dùng |
|---|---|
| Nguồn, repo, principal, checkout, harness/version, session_ref, task_id nếu đã bind, model, thời điểm, phạm vi parent/child | Chỉ join khi cùng thẩm quyền và có binding. Một session phục vụ nhiều task không được nhân toàn bộ phí cho từng task. Khi không chia được, giữ ở cấp session. |
| Kiểu counter, ID request hoặc đoạn lũy kế, thứ tự, digest đã chuẩn hóa, trạng thái capture | Dùng ID nguồn ổn định để chống phát lại. Không cộng snapshot lũy kế với từng request. Nếu parent đã bao gồm child, không cộng child lần nữa. Không xác định được quan hệ thì đánh dấu chờ đối soát. |
| Fresh input, cache read, cache write theo TTL, output, reasoning có nằm trong output không, bảng giá và đơn vị | Phân biệt số gốc, token tương đương và USD. Đối chiếu cùng model hoặc quy đổi cùng đơn vị theo bảng giá đã ghim. Không cộng token tương đương có đơn giá cơ sở khác nhau như tiền. |
| Chi phí host, review, Jev và các lần gọi phụ có thật | Chỉ cộng phần chưa bao gồm trong host. Reservation là cam kết ngân sách, không phải hóa đơn. Tách known, estimated, unknown, unreconciled. Phí timeout chưa rõ không được coi bằng 0. |
| Chất lượng, nguồn bằng chứng, CaptureGap và mẫu số | Ghi kết quả task, thời gian đến test xanh, sửa lời, regression, độ phủ và số mẫu bị loại. Không tính phiên không quan sát được là phiên không lỗi. |

**Ba đại lượng cần tách.** Ngân sách context §6.2 dùng `ceil(UTF-8 bytes / 4)`. Phí quy đổi dùng tổng từng loại token nhân đơn giá đúng model và thời điểm. Phí thực trả cần chứng từ phù hợp. Với gói thuê bao, giảm chi phí quy đổi chưa chứng minh mức giảm hạn mức hay hóa đơn.

**Ví dụ giả lập.** Baseline 100 đơn vị. Phiên có hỗ trợ tốn 78 đã gồm prompt chứa bài học. Review và Jev ngoài phiên tốn 6 và 4. Chênh lệch là 12, không phải 22. Nếu 6 đã nằm trong 78 thì chênh lệch là 18. Nếu Jev chưa biết phí, báo phần đã biết và độ phủ, chưa báo mức tiết kiệm ròng chính xác. CPU, I/O và thời gian chờ báo riêng. Khi nhiều skill cùng xuất hiện, không gán toàn bộ chênh lệch cho từng skill.

## 5. Thí nghiệm đề nghị và tiêu chí quyết định

### A. SP5, kiểm tra chọn đúng bài học

1. Tách tập huấn luyện lịch sử và tập kiểm tra theo thời gian. Với task t chỉ học từ các task đã kết thúc trước t. Ghim task, candidate, nhãn độc lập, thứ tự, tokenizer và cap. Không lấy skill từng được phục vụ làm đáp án. Tách nhãn cho lesson và skill.
2. So sánh bộ lọc hiện hành với cùng bộ lọc cộng điểm liên quan, trước tiên chỉ tính song song và không đổi kết quả delivery. Dùng cùng ngân sách. Thử riêng các ngưỡng của TE để biết độ nhạy. Không dùng các ngưỡng đó làm mặc định.
3. Báo recall_at_cap, never_served_recall, số gợi ý sai khi không có ứng viên phù hợp, byte/token context, số ca bị chặn đúng và sai. Tách ca cold start. Giữ ngưỡng của SP5 ở trạng thái đề xuất tới khi chốt. Nếu giảm context nhưng bỏ sót hướng dẫn bắt buộc, loại phương án.
4. Ca kiểm tra gồm cùng task qua nhiều phiên, cùng repo khác checkout, runner đúng nhưng sai test label, dependency đổi phiên bản, môi trường khác OS, dữ liệu nguồn chưa xác minh, bí mật trong lệnh, quên thủ công rồi import lại và capture bị tắt.

### B. SP6, kiểm tra chi phí và chất lượng

- Chạy replay xác định để kiểm tổng, reset, trùng, thứ tự đảo, session cha/con, giá thiếu, đổi model, retry và restore. Replay chỉ đo cách chọn và cách tính trên trace có sẵn. Nó không thể cho biết agent sẽ hành động thế nào sau khi được nhắc.
- Nếu được phép chạy thí nghiệm có phí sau này, ghép cặp cùng task, source, harness, model, effort, tool, trạng thái cache và grader. Tách kho học từng nhánh. Giữ thứ tự task tương ứng và đo cả giai đoạn chưa có lịch sử. So baseline với chỉ lựa chọn mới, chỉ cảnh báo, rồi kết hợp khi từng cơ chế đạt yêu cầu. Không chạy lại trên checkout chính.
- Báo tổng phí trên mọi lần thử, tỷ lệ thành công lần đầu, tổng phí chia số task thành công nếu mẫu số dương, độ trễ và chênh lệch theo cặp kèm khoảng bất định. Giữ task thất bại trong chi phí. Không bỏ những ca đắt bất lợi. Nếu độ phủ khác nhau, phân tầng và công bố phần chưa biết.
- Với detector, lấy nhãn độc lập stuck/productive/unknown, đo precision, recall, tỷ lệ báo nhầm trên lượt có tiến triển và thời điểm báo đầu tiên. Cảnh báo chạy ngầm không được ghi nhận là tiết kiệm. Khi precision kém, quay về report thụ động.
- Không thay thí nghiệm offline bằng holdout sản phẩm. §12.2 hiện chỉ áp cho bài học đứng riêng. SP6 còn lựa chọn một bài học trọng tâm mỗi task hoặc ngẫu nhiên từng bài học. Giữ assignment khi retry, bảo vệ nội dung an toàn, tránh mất dữ liệu, xác nhận người dùng và handoff. Không gộp các chiến lược khác nhau vào một ước lượng.

### C. SP7, kiểm tra host

Theo từng phiên bản, thử thiếu token, cache không rõ, session resume, context reset, hook lặp, tool được khai báo nhưng chưa load, tool đã load nhưng không dùng, log bị cắt và khác biệt TUI/headless. Ghi rõ receipt chứng minh parser, hook, model nhận, hành vi quan sát hay lớp 2. Bất kỳ proposal giảm tool nào cũng phải loại trừ công cụ bắt buộc, review, approval, khôi phục và công cụ cần cho task hiếm. Không suy luận quyền từ tần suất.

## 6. Bằng chứng và giới hạn nghiên cứu

- Đọc mã ở commit đã ghim, đối chiếu [phương pháp benchmark](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/experiments/README.md), [test workload](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/experiments/tests/test_workloads.py) và [hướng dẫn plugin](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/plugin/README.md). Kết quả 18,4–30,9% trong [README](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/README.md) là mức tác giả báo cáo trên 277 task thuộc 6 repo, không phải dự báo cho Super-brain2, từng cơ chế riêng lẻ hay cấu hình mặc định.
- Windows, Python 3.14.7, pytest 9.1.1, bản sao tạm ở `%TEMP%/te-audit-7cdeb26`. Hai lần chạy có JUnit trả exit 0. 125 ca lõi và 3 ca hook mô phỏng. Lần chạy đầu không in summary đã được chạy lại để lấy JUnit, không tính trùng. Lệnh từ thư mục clone:

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest -o addopts= -q tests/test_ledger.py tests/test_loopguard_rules.py tests/test_loopguard_envelope.py tests/test_loopguard_productive_turns.py tests/test_trace_codex_context_window_reset.py tests/test_generic_microskills.py --tb=short --junitxml=../te-audit-7cdeb26.xml
python -m pytest -q -o addopts= tests/test_live_hooks.py::test_codex_proposes_capabilities_it_never_saw_used tests/test_live_hooks.py::test_codex_never_proposes_a_protected_capability tests/test_live_hooks.py::test_codex_needs_the_full_evidence_before_proposing --tb=short --junitxml=../te-audit-7cdeb26-hooks.xml
```

- [Ba ca hook](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/tests/test_live_hooks.py#L1515-L1585) dùng repository và rollout giả. Không chạy toàn bộ suite TE, benchmark trả phí, native hooks, model judge hoặc gate Super-brain2. Không đọc transcript cá nhân. Không thay đổi mã sản phẩm hay cấu hình.
- Trước khi sao chép mã, kiểm tra [MIT LICENSE](https://github.com/microsoft/TokenEconomizer/blob/7cdeb264383e9600445b1d86a6d5a4304a540ead/LICENSE) và giữ thông báo giấy phép áp dụng. Ưu tiên hiện thực quy tắc tối thiểu bằng interface sẵn có. Không thêm TE như dependency runtime trong đề xuất này.

**Quyết định gần nhất** — Chọn pilot SP5 A/C thuần offline và bổ sung ca kiểm tra kế toán vào fixture SP6 A. Chỉ quyết định mở rộng capture sau khi ma trận dữ liệu chứng minh thiếu trường cụ thể. Để can thiệp trực tiếp và ghi cấu hình ngoài phạm vi hiện tại.
