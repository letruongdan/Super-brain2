# SP6 bước 4 · Bài học tự động hoàn toàn

Ngày 2026-12-26. Thay cho [thiết kế giấu bài](2026-12-26-sp6-step4-holdout-design.md), bản đó được hoãn và không viết mã. Codex đã review bản đầu và từ chối với 12 điểm; mục 11 ghi từng điểm được xử lý ra sao.

## 1. Quyết định của chủ dự án (2026-12-26, 14:41 +07)

- Bài học chạy tự động hoàn toàn, gần giống TokenEconomizer. Người dùng không làm gì và không ký bài nào.
- Làm đúng trước, không cần nhiều bài. Bài sẽ tự nhiều lên để so sánh thật sau này.
- Thứ cần đổi là mục tiêu: bao nhiêu bằng chứng thì đóng việc (mục 7).

## 2. Số đo quyết định thiết kế này

Đo trên bản sao kho thật lấy lúc 12:08 cùng ngày: 25 việc, 10 phiên Claude Code có lệnh, 284 lần chạy lệnh, 4 bài học.

- Quy tắc của mục 8.2 đặc tả (lệnh lỗi, sửa file, cùng lệnh chạy đạt) tìm được **0** cặp. Chỉ 5 lệnh vừa là lệnh đơn vừa không bị che chữ, và không lệnh lỗi nào có mã thoát 1.
- 2 trong 3 bài sửa lỗi được sửa bằng môi trường, không có lượt sửa file nào để thấy. Bài thứ tư là nguyên tắc thiết kế, không lệnh nào chứng minh được.
- 26 dòng lỗi đọc nới, 1 dòng gặp lại ở phiên sau. Đòi 3 lần xác nhận như TokenEconomizer trước khi dùng thì hôm nay có 0 bài.
- 4 trong 25 việc có gửi bài học.

Kết luận: đòi bằng chứng **trước** khi dùng thì không bài nào được dùng. Bằng chứng phải đến **khi** dùng, từ agent nhận bài ở việc khác. GitHub Copilot cũng kiểm ghi nhớ lúc dùng; ACE cũng đếm có ích và có hại.

## 3. Quy tắc

1. **Dùng ngay trong repo gốc.** Bài agent viết **đủ điều kiện** được đưa cho mọi công cụ trên đúng repo sinh ra nó, từ lần `prepare_task` kế tiếp; có được đưa hay không còn tùy bài có khớp mô tả việc và còn ngân sách. Đây là quy tắc skill văn bản phạm vi `project` đang có (đặc tả 8.7). Bài mang nhãn "Written by an agent, not checked by anyone." và được hiện là phạm vi `project`.
2. **Không tự ra khỏi repo gốc.** Repo khác chỉ nhận bài khi agent ở đó tự viết ra bài y hệt. Bài chủ đã ký vẫn dùng ở mọi repo như trước.
3. **Có ích:** một việc **khác** việc viết bài gọi `record_outcome` với `success` và nêu bài trong `applied_refs`. Mô tả tool đã yêu cầu điều này từ trước; trước bước này daemon bỏ qua ref của bài học. Bài đã bị ngưng thì lời báo có ích không được ghi, nên không làm nó sống lại.
4. **Sai:** agent gửi `submit_episode` với evidence `{"kind": "lesson_wrong", "data": {"lesson_id": "...", "reason": "..."}}`. Câu hướng dẫn nằm ngay trong bài được đưa ra, ở cả L0 lẫn toàn văn, ngoài phần bị cắt, và được tính vào ngân sách. Không thêm trường nào vào schema MCP, vì `kind` của evidence vốn là chữ tự do.
5. **Tự ngưng:** bài thôi được đưa ra khi có 1 việc báo sai mà chưa việc nào báo có ích, hoặc khi có 2 việc báo sai. Ngưng ở mọi repo, vì đó là cùng một câu chữ.
6. **Không tự quay lại.** Gửi lại đúng câu chữ đó, dù khai loại hay điều kiện khác, không làm bài sống lại. Agent phải viết bài đã sửa.

Mỗi việc chỉ tính một lần cho mỗi loại. Client không gửi revision: server chỉ tính lời báo khi **revision hiện tại** của bài đã được ghi là đưa cho việc đó; việc chỉ nhận revision cũ, hoặc chỉ thấy bài trong kết quả tìm kiếm, thì không được tính; riêng việc đã viết bài thì được tự báo sai mà không cần điều kiện này, và không được tự báo có ích.

## 3b. Ghi lại cả việc làm sai và việc nhiều bước (chủ dự án đồng ý 14:55 +07)

Số đo: 11 trong 25 việc có gửi tổng kết, 4 việc có gửi bài học, và chưa agent nào tự viết skill. 8 skill trong kho đều là skill nhập.

- **Bài học kiểu "cách này không được, vì sao"** được nhận như mọi bài khác, với loại `strategy`. Không thêm loại mới. Bài không cần cách sửa.
- **Sở thích của người dùng** (`preference`): hướng dẫn agent chỉ ghi khi người dùng nói rõ là áp dụng về sau.
- **Nhắc agent trước khi kết thúc việc.** Đổi câu chữ mô tả của `submit_episode` và `record_outcome`, là chỗ cả Claude Code và Codex đều đọc: báo kết quả của mọi việc, kể cả việc hỏng; cách đã thử mà hỏng, hoặc cách sửa, thì gửi `candidate_lesson`; nhiều bước đã chạy được thì gửi `skill_draft`, kèm mẫu ngắn trước đây chưa có; không có gì đáng giữ thì bỏ qua. Mẫu `skill_draft` nằm ở `record_outcome`, vì Codex chỉ đọc khoảng 850 ký tự đầu của mỗi mô tả và mô tả `submit_episode` đã gần đầy. Trường `finishing_gates` của `prepare_task` không dùng cho lời nhắc: mỗi mục ở đó phải là ref tới một artifact, không phải câu chữ.
- Khu vực `tool contract shown to agents` đã qua mốc dừng. Chủ dự án chọn đổi phần này; chỉ đổi câu chữ, không đổi trường nào. Không dùng hook để chặn hay bắt agent làm thêm.
- Lời nhắc không bảo đảm agent sẽ ghi. Lượt rà soát sau phiên để soạn thay agent (đặc tả 8.10) là việc riêng, vì mỗi lượt tốn một lần gọi model.

## 4. Trạng thái: suy ra, không thêm

Không có trạng thái mới, không có bước chuyển tự động, không có việc nền. Máy trạng thái ở mục 8.3 giữ nguyên, và bài agent viết vẫn là `candidate`.

Một bài **đủ điều kiện được đưa ra** ở repo R khi mọi điều sau đúng. `domain/lessons/serving.py` giữ quy tắc này ở đúng một chỗ, và cả ba đường (`prepare_task`, `search_knowledge`, `get_artifact`) hỏi nó qua `LessonGate`, kể cả khi trả lời lại yêu cầu cũ:

- `active`; hoặc `candidate` có ít nhất một `AgentReport` mà task của nó thuộc R;
- điều kiện repo và hệ điều hành khớp (như hiện nay);
- không bị ngưng theo quy tắc 5;
- nếu là `candidate`: không trùng câu chữ (`text_key`) với bài của cùng chủ đang bị ngưng, `suspended`, `conflicted`, `superseded` hoặc `revoked`, kể cả khi chỉ policy store còn nhớ là đã thu hồi;
- kho không bị khóa phục vụ.

Bài không đủ điều kiện: lần đọc mới bằng `get_artifact` trả `not_found`, yêu cầu cũ gửi lại trả `redacted` kèm lý do (`reported_wrong`, `text_withdrawn` hoặc các lý do có sẵn), tìm kiếm thì bỏ qua. Bài chủ đã ký xếp trước bài chưa kiểm khi độ khớp ngang nhau.

Bài đang chờ chủ quyết định (`pending_conflict_check`) không được đưa ra, như trước. Bài đã ký mà bị báo sai cũng ngưng; muốn dùng lại thì chủ thu hẹp điều kiện, vì revision mới được đếm lại từ đầu. Câu chữ của revision đã ngưng vẫn bị chặn với các bài chưa ký khác.

`verified_by` vẫn là `null` với bài chưa có bằng chứng loại 1 hay chữ ký. "Có ích ở N việc" là lời agent, không phải xác minh, và luôn ghi như vậy.

Ba bài đang `candidate` trên máy chủ dự án đủ điều kiện ngay sau khi cập nhật, trong repo của chúng.

## 5. Dữ liệu

Bảng mới `lesson_feedback`, chỉ thêm dòng, không sửa, không xóa:

| Cột | Ghi chú |
|---|---|
| `lesson_id`, `revision_epoch`, `revision` | bản đã được đưa ra |
| `task_id` | |
| `verdict` | `useful` hoặc `wrong` |
| `owner_id`, `repo_id`, `harness_id` | do server gán |
| `source_id` | outcome hoặc episode đã báo |
| `text_key` | mã câu chữ của revision đó, để chặn gửi lại; tính từ nội dung nên có cả với dòng bài học cũ thiếu cột này |
| `created_at` | |

Khóa chính: `(lesson_id, revision_epoch, revision, task_id, verdict)`. Gửi lại thì bỏ qua. Ghi trong cùng giao dịch với outcome hoặc episode, nên không có trạng thái dở dang. Trả lời lại một yêu cầu cũ không ghi gì. Repo tắt `manual_submission` thì không lời báo nào được ghi. Brain không đọc được bài mà lời báo cần ghi (file bị khóa, mất hoặc hỏng) thì **cả lần gửi báo lỗi và không lưu gì**, để agent gửi lại được; chỉ khi không có bài đó, hoặc câu chữ đã bị xóa hay cách ly, thì lời báo mới bị bỏ qua. Kết quả `failure` và `unknown` không ghi gì về bài học, nên một bài hỏng không chặn việc lưu chúng.

Các số đếm và danh sách câu chữ bị chặn được đọc một lần cho cả lượt. Đo trên máy đám mây với 1.000 bài trong một repo: phần này 0,4 ms, đọc cả 1.000 bài 156 ms, cả lần gọi `prepare_task` 215 đến 263 ms; với 200 bài là 55 ms.

- Lý do báo sai nằm trong evidence của episode, đã qua bộ lọc riêng tư. Không chép sang bảng này.
- `lesson_id` lấy từ dữ liệu trước khi lọc, chỉ sau khi qua kiểm tra dạng mã; không ghi gì khác từ đó.
- Báo về bài không tồn tại, của chủ khác, hay chưa từng đưa cho việc đó: không tính, không báo lỗi, phần còn lại của lần gửi được giữ. Câu trả lời không nói bài có tồn tại hay không.
- `record_outcome` lưu thêm `outcome` vào `payload_json` cho **mọi** việc có gọi, kể cả `failure`. kèm mã việc. Trước đây kết quả chỉ được lưu khi có skill. Đây là dữ liệu cho phép so sánh sau này.
- Kho lên v17, policy lên v14, cả hai với `min_reader_version` bằng chính số đó, làm hàng rào ghép đôi như các lần trước. Bản cũ từ chối mở kho mới trước khi ghi gì: test mô phỏng bằng danh sách migration cũ và so cả hai file kho, và bản cài thật ngày 2026-12-26 cũng đã từ chối một bản sao đã nâng cấp mà không đổi file nào. Migration cũng thêm một chỉ mục cho `artifact_get_results (task_id, artifact_id)`.
- Khôi phục kho về bản cũ thì lời báo sau bản đó mất, và bài có thể được đưa ra lại cho tới lần báo sai kế tiếp. Chấp nhận: đây là chất lượng, không phải quyền hạn. Bài bị chủ thu hồi vẫn không sống lại, như hiện nay.

## 6. Chủ dự án thấy gì

`brain lesson list` và `show` thêm: đang được đưa ra hay không và vì sao, số việc đã đưa, số việc báo có ích, số việc báo sai. Không có lời nhắc, không có việc chờ duyệt. Các lệnh ký cũ vẫn dùng được khi muốn, ví dụ `revoke`, nhưng không bắt buộc.

## 7. Khi nào đóng bước này

1. Test tự động qua hết vòng: viết, đưa ra, báo có ích, báo sai, ngưng, gửi lại câu cũ, gọi lặp, khôi phục kho.
2. Review độc lập không còn lỗi nặng.
3. Chạy thật trên máy chủ dự án, mỗi mục một lần:
   - một bài agent viết được đưa ra mà chủ dự án không làm gì;
   - bài do công cụ này viết được công cụ kia nhận ở việc khác;
   - một bài sai bị báo và sau đó không được đưa ra nữa;
   - một việc thất bại để lại kết quả `failure` và một bài học trong kho;
   - một việc nhiều bước để lại một skill.

Không đòi số bài tối thiểu, và không tuyên bố bài học giúp được bao nhiêu.

## 8. Ai có thể làm sai, và mức hại

- **Agent viết nhầm.** Bài có thể tới các việc sau trong cùng repo trước khi có ai báo sai. Nhãn nói rõ là chưa kiểm và chỉ là dữ liệu tham khảo.
- **Nội dung độc trong repo** khiến agent viết bài xấu. Bài chỉ quay lại đúng repo đã chứa nội dung đó, nên không mở thêm đường sang repo khác.
- **Agent báo sai nhầm** làm mất một bài tốt. Câu chữ vẫn còn trong kho; agent có thể viết lại.
- **"Việc khác" không phải "agent khác".** Cùng một agent, cùng một người, ở việc sau vẫn được tính. Lời báo có ích vì vậy là tín hiệu, không phải kiểm chứng.
- **Đã đưa không có nghĩa là đã đọc.** Dòng ghi lần đưa chỉ nói bài nằm trong câu trả lời của việc đó.
- **Bài được hai repo cùng viết** mang nguồn gốc của cả hai. Nguồn gốc của một việc được ghi lúc đưa bài; repo viết thêm sau đó chỉ có mặt ở những lần đưa sau.
- **Hai bài mâu thuẫn** cùng được đưa ra. Không có model nào so chúng ở phía brain. Nếu cả hai cùng được đưa thì agent thấy cả hai và báo bài sai. Đây là thay đổi so với "mọi bài phải qua Conflict Review trước"; với bài chủ ký, quy tắc cũ giữ nguyên.

Không phòng thủ trước agent cố ý phá: nó đã có quyền ghi vào chính repo đó.

## 9. Không làm

- Giấu ngẫu nhiên, điểm suy giảm theo thời gian, tự cất bài lâu không dùng: xét lại khi kho có nhiều bài.
- Tự đọc lệnh đỏ rồi xanh để xác minh: đo được 0 cặp. Phần hiện bằng chứng cho chủ giữ nguyên.
- Đưa bài ra mọi repo tự động.
- Brain tự viết bài thay agent.

## 10. Đặc tả đã sửa

Q9, 8.1, 8.2, 8.3, 8.4, 8.5, 8.12, 12.2, 12.4, 14.1, 15 (M3) và 19.

## 11. Các điểm Codex nêu ở bản đầu

| Điểm | Xử lý |
|---|---|
| H1 ba cổng đưa bài có thể lệch nhau | Một quy tắc `ServingRule`, một `LessonGate` cho cả ba đường |
| H2 báo sai về revision nào | Server so với revision hiện tại và lần đưa đã ghi |
| H3 báo có ích trễ làm bài sống lại | Bài đã ngưng không nhận thêm lời báo có ích |
| H4 nguồn gốc đổi khi repo khác viết cùng bài; phạm vi hiện sai | Ghi lúc đưa, nêu ở mục 8; `candidate` hiện là `project` |
| H5 repo tắt lưu | Không ghi lời báo nào |
| M1 đã đưa khác đã nhận | Nêu giới hạn ở mục 8 |
| M2 gửi lại yêu cầu cũ | Chỉ ghi ở lần ghi thật; không đọc được bài mà lời báo cần ghi thì lần gửi thất bại |
| M3 dòng cũ thiếu `text_key` | Lời báo tự mang `text_key` tính từ nội dung |
| M4 chỗ đặt câu hướng dẫn | Ở cả L0 và toàn văn, ngoài phần cắt |
| M5 chi phí tính lại mỗi lần | Đọc một lần cho cả lượt, đã đo |
| L1 kết quả chỉ lưu khi có skill | Lưu mọi kết quả, kèm mã việc |
| L2 câu chữ quá lời, thiếu mục đặc tả | Đã sửa, xem mục 10 |
