# SP6 bước 5: brain tự đề xuất thay đổi

Trạng thái: chủ dự án chọn phạm vi A ngày 2026-12-26 17:56 (+07). Chưa có mã.
Codex REJECT bản đầu với 8 điểm; bản này thiết kế lại phần dò, xem mục 8.

## 1. Mục tiêu và điều có thật hôm nay

Đặc tả mục 11.1 muốn brain tự soạn `ChangeProposal` cho các thành phần ngoài skill, từ tín hiệu đã thu, và chủ luôn là
người duyệt. Từng nguồn đề xuất trong đặc tả, đối chiếu với kho và mã:

| Nguồn trong đặc tả | Hôm nay |
|---|---|
| Lời người dùng sửa lặp lại → rule | Không thu được. Hook chỉ thấy lệnh của công cụ, không thấy lời người dùng |
| Skill được đưa ra mà thất bại lặp lại → sửa skill | Từ bước 4 mọi kết quả đều được lưu. Bản vá skill thuần văn bản có hiệu lực ngay trong repo, không qua `ChangeProposal`, và câu chữ phải do agent viết |
| Chiến lược thành công → skill mới | Agent tự ghi (mục 8.9). Bước 4 đã thêm lời nhắc |
| Cấu hình harness do brain quản lý đã cũ | **Có thật.** Sau mỗi lần cập nhật bản cài có đổi hook hay rule, phải chạy tay `brain bootstrap` cho từng công cụ và từng checkout. Quên thì công cụ chạy bằng cấu hình cũ mà không ai báo |
| Bài học được nhiều việc báo có ích → rule cố định | Chưa bài nào có lời báo có ích. Bài đó vốn đã được `prepare_task` đưa ra |

## 2. Lựa chọn phạm vi

- **A. Chỉ làm phần cấu hình cũ (đã chọn).** Brain so cấu hình đã cài với cấu hình bản hiện tại sẽ ghi, tự báo khi
  khác và soạn proposal `bootstrap` khi chủ gọi một lệnh. Chủ chỉ còn ký. Dùng lại nguyên đường `bootstrap`, `review`, `apply` đã có.
- **B. A, cộng đề xuất đưa bài học thành rule cố định.** Phải thêm một khối thứ hai vào `CLAUDE.md` và `AGENTS.md`. Việc
  này đụng phần ghi và hoàn tác file dùng chung, là khu vực đã quá mốc dừng (F177, F186), và hiện có 0 bài đủ điều kiện.
- **C. Để cả bước 5 lại.** Bước 6 và 7 không phụ thuộc bước này.

Phần dưới mô tả A. Nguồn "skill thất bại lặp lại" không cần proposal: nó thuộc việc nhắc agent vá skill, và để lại tới
khi có số liệu thật.

## 3. Không soạn sẵn từ lúc mở `serve`

Bản nháp đầu cho `serve` tự lưu proposal lúc khởi động. Đọc lại mã thì cách đó sai:

- Một proposal ghim từng byte và định danh vật lý của file lúc soạn (`_preflight_apply_targets`). `CLAUDE.md` và `AGENTS.md`
  được sửa thường xuyên, nên proposal nằm chờ vài ngày thường đã hỏng khi chủ mở ra ký.
- Proposal hỏng chỉ đóng được bằng chữ ký từ chối. Soạn lại mỗi lần khởi động thì chủ phải ký để dọn, và cần thêm trạng
  thái để nhớ cái gì đã từ chối, đã hoàn tác, đã thay thế.

Vì vậy brain **tự phát hiện và tự báo**, còn proposal được soạn ngay lúc chủ gọi, từ file của lúc đó. Không có trạng thái mới,
không có việc nền mới, không đổi schema.

## 4. Hành vi

### 4.1 Phát hiện, chỉ từ kho

Digest của từng phần do brain quản lý không phụ thuộc phần còn lại của file (đã chạy thử với cả hai công cụ, file trống và file
có nội dung riêng). Vì vậy brain biết cấu hình đã cũ mà **không mở file nào trong repo và không đọc profile**:

1. Lấy mọi proposal `bootstrap` của chủ, gộp theo checkout (đường dẫn đã ký) và công cụ. Công cụ được xác định từ đích MCP:
   `.mcp.json` là Claude Code, `.codex/config.toml` là Codex.
2. Lấy proposal mới nhất đã chạm vào file, tức là không tính `pending`, `approved`, `rejected` và `rolled_back`. Không có thì
   không xét. Thứ tự là thứ tự kho ghi các lần áp dụng, không theo đồng hồ.
3. Proposal đó không ở `applied` thì cặp là `unfinished`, kể cả khi chưa từng có lần nào áp dụng xong. Một lần hỏng **cũ hơn** một lần
   áp dụng xong thì không tính: chủ đã dọn tay và cài lại theo runbook, và proposal hỏng đó còn ở `recovery_required` mãi.
4. Đọc nội dung mới mà chủ đã ký cho đích MCP trong proposal đó, lấy đúng một giá trị ngay sau `--profile` trong `args`. Cả hai
   kiểu lệnh từng dùng đều có tham số này. Thiếu, có hai, không phải đường dẫn tuyệt đối hay không đọc được thì là `unknown`.
5. Tính các phần mà bản hiện tại sẽ ghi, bằng đúng hàm lập kế hoạch. Hàm đó hôm nay luôn đọc đĩa, nên nó nhận thêm cách đọc file
   từ bên ngoài, và ở đây cách đọc luôn trả "chưa có file", không gọi hệ điều hành. So trọn tập
   `(đường dẫn, định dạng, slice_id, digest)` với tập trong proposal đang cài. Bằng nhau là `current`, khác là `outdated`.

Nội dung một proposal bị mất hay hỏng thì cả phép dò trả một `unknown` chung, vì không còn biết nó thuộc cặp nào. Không bao giờ là
`current`.

So với đúng một proposal, không với toàn bộ sổ, nên tên phần cũ và phần của công cụ kia không làm báo sai. Quyền "luôn cho phép"
của Codex không nằm trong digest nên không bị tính.

Việc này là một lần đọc kho cộng với tính toán, nên chạy được trên luồng chủ. Nó không trả lời "file trong repo có bị sửa tay
không"; câu đó thuộc phần dò lệch sẵn có của doctor và bước soạn ở 4.3.

### 4.2 Báo

- `brain serve` ghi một dòng cảnh báo lúc mở, nếu có cặp `outdated`. Dòng này chỉ có số lượng và lệnh cần chạy.
- `brain doctor` nối với `serve` có thêm mục WARN `harness.settings_version` khi có cặp `outdated` hoặc `unknown`, nêu từng cặp và lệnh
  cần chạy. `unfinished` đã có cảnh báo riêng.
- Lệnh doctor hỏi danh sách này ngay lúc chạy và thêm vào khi in, không lưu nó vào báo cáo. Vì vậy báo cáo đã lưu không thể làm
  cảnh báo cũ sống lại, và phần doctor trong `serve` không đổi. `--offline` và `--fix` không có mục này.
  Câu hỏi thứ hai này hỏng thì báo cáo vẫn được in, kèm mục đó ở dạng không rõ. Khi doctor trả lời là còn đang quét thì không
  thêm gì. Dòng chi tiết mở đầu bằng số cặp và bị cắt ở giới hạn chung của báo cáo; danh sách đủ do `--outdated` in.

Lỗi khi dò chỉ thành `unknown` và một dòng log, không chặn việc mở `serve`.

### 4.3 Soạn

```
brain bootstrap --outdated --profile <operator_profile> [--json]
```

Không dùng chung với `--harness`, `--checkout`, `--harness-profile`. Lệnh hỏi `serve` danh sách cặp (một đường gọi mới, chỉ đọc, chỉ
cho chủ), rồi gọi **từng cặp** `outdated` qua đúng đường `bootstrap` hiện có. Vì vậy mọi bước kiểm profile, checkout, định danh
và file vẫn như khi chạy tay, một yêu cầu không phải làm việc của nhiều cặp, và cặp lỗi không chặn cặp khác.

Mỗi cặp in: công cụ, checkout, `proposal_id` hoặc mã lỗi. Sau đó in các lệnh `review` và `apply`. Mã thoát là 0 khi mọi cặp
`outdated` đều có proposal, kể cả khi không có cặp nào; là 1 khi có cặp lỗi, `unknown` hoặc `unfinished`. Lý do ghi trong proposal
nêu đường dẫn trình Python mới; phần "keeps your Codex approvals" được giữ nguyên.

**Không dùng lại proposal đang chờ.** Chạy lệnh hai lần tạo hai proposal, như `bootstrap` chạy tay hôm nay. Áp dụng một cái thì cái kia bị
từ chối vì file đã đổi. Trong danh sách, cặp đã có proposal `pending` được nêu kèm mã đó, để chủ biết trước khi soạn thêm.

### 4.4 Giữ nguyên

Rủi ro vẫn do server xếp là cao, chủ ký từng proposal, không gì tự duyệt hay tự áp dụng. Không tool MCP nào tới được lệnh hay danh
sách này. Chủ không muốn cập nhật thì không chạy lệnh; doctor vẫn nói cấu hình đã cũ vì điều đó đúng. Không tạo yêu cầu gộp nên
F163 không bị chạm tới. Không thêm schema, việc nền hay trạng thái.

## 5. Giới hạn

- Cấu hình chứa đường dẫn trình Python đang chạy `serve`. Chạy `serve` của cùng kho bằng bản cài khác thì mọi cặp hiện là đã cũ.
  Đúng nghĩa, vì hook đang trỏ tới bản cài kia.
- Repo đã bị xóa mà chưa hoàn tác vẫn bị báo là cũ, và soạn thì trả `not_found`. Brain không tự kết luận là repo đã mất, vì ổ có thể
  chỉ chưa được gắn.
- Cùng một repo được nối bằng hai cách viết đường dẫn thì có thể hiện thành hai cặp, và cặp cũ hơn bị báo là cũ.
- Sau khi khôi phục kho, kết quả theo đúng những gì kho nói sau bước tự phục hồi: không còn lần cài thì không xét, còn dở thì
  `unfinished`, còn bản cài cũ thì `outdated`. Khi file thật không khớp, bước soạn trả `revision_conflict` và runbook hiện nay áp dụng.
- Bằng chứng là phần khác nhau giữa hai cấu hình, không phải số liệu sử dụng. Không tuyên bố cấu hình mới làm agent tốt hơn.
- F69, F177 và F186 vẫn như cũ. Bước này không sửa phần áp dụng và hoàn tác.

## 6. Kiểm

- Mỗi công cụ, và cả hai trong một checkout: cài sạch là `current`; đổi mẫu là `outdated`; áp dụng xong là `current`. Nâng từ mẫu có tên
  phần cũ (`hooks.PreToolUse`) rồi áp dụng là `current`. Thêm hay bớt một phần là `outdated`.
- Sửa ngoài khối, thêm quyền "luôn cho phép": vẫn `current`. Profile bị xóa hay repo không đọc được: phát hiện không đổi và không treo.
- Lần cài đầu bị ngắt, cập nhật bị ngắt, hoàn tác bị ngắt: `unfinished`. Hoàn tác bản cập nhật: `outdated`. Hoàn tác bản cài đầu: không xét.
- Lệnh kiểu cũ `mcp --profile`, đường dẫn có dấu cách, đường dẫn Windows, thiếu hoặc lặp `--profile`, thiếu nội dung trong kho.
- Doctor chạy lại ngay sau khi áp dụng thì hết cảnh báo, không cần `--rescan`. Khóa của công cụ gọi đường mới bị từ chối.
- Hai cặp cũ trong đó một cặp có khối bị sửa tay: cặp kia vẫn có proposal, mã thoát 1. Khôi phục kho về trước lần áp dụng.
- Qua `serve` thật và dòng lệnh thật, trên Linux và Windows.

## 7. Điều kiện đóng

Test đạt, review không còn lỗi nặng, và một lần thật trên máy chủ dự án: sau một lần cập nhật có đổi cấu hình, brain tự báo, chủ
chạy một lệnh, ký, và công cụ chạy bằng cấu hình mới. Đặc tả 11.1 phải ghi rõ nguồn nào chưa làm và vì sao (mục 1).

## 8. Trả lời review thiết kế

`auto proposals / design: round 1 (area total: 1)`. Codex, 2026-12-26, trên `9af41654`.

| Điểm | Quy tắc bị vi phạm | Cách đóng, và chỗ cùng loại đã xem |
|---|---|---|
| F1 | Định danh bản cài phải lấy từ nội dung chủ đã ký | 4.1 bước 1 và 4. Mọi trường hợp không chắc là `unknown` |
| F2 | Áp dụng sạch mẫu hiện tại thì phải ra bằng nhau | 4.1 bước 5: so với một proposal, so cả tập. Đường soạn vẫn dùng sổ đầy đủ để giữ phần nhận mẫu cũ |
| F3 | Việc dở dang được xét trước mọi so sánh | 4.1 bước 2 |
| F4 | Trạng thái sau khôi phục là trạng thái sau bước tự phục hồi | Mục 5; bỏ câu mâu thuẫn |
| F5 | Dò không được làm I/O ngoài kho trên luồng chủ | Bỏ hẳn I/O ngoài kho khi dò (4.1). Khi soạn, mỗi yêu cầu chỉ một cặp như hôm nay (4.3) |
| F6 | Báo cáo dùng lại phải còn đúng lúc này | 4.2, danh sách không nằm trong báo cáo được lưu |
| F7 | Proposal trả về phải còn áp dụng được | Bỏ việc dùng lại (4.3) |
| F8 | Lệnh được quảng cáo phải đi hết đường tới server | 4.3 nêu cách gọi, đường mới và quyền |

Lens: 1, 2, 4, 5, 6, 7, 9, 10 và 11 sửa ở các mục trên. Lens 3: đọc được proposal của bản cũ, không đổi định dạng nào nên bản cũ vẫn mở
được kho. Lens 8: không áp dụng, không có gì rời máy; dòng log chỉ có mã lỗi.
