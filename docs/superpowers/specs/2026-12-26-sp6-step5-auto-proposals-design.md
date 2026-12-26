# SP6 bước 5: brain tự đề xuất thay đổi

Trạng thái: chủ dự án chọn phạm vi A ngày 2026-12-26 17:56 (+07). Chưa có mã, chưa review.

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

**Phát hiện.** Hàm `outdated_bootstraps(owner_id)` xét mọi cặp checkout và công cụ có một lần `bootstrap` đã áp dụng và chưa
hoàn tác. Cặp có lần áp dụng hay hoàn tác đang dở là `unfinished`. Với mỗi cặp còn lại:

1. Lấy đường dẫn profile từ nội dung proposal đã áp dụng gần nhất, là nội dung chủ đã ký, không lấy từ file trong repo.
2. Kiểm profile đó bằng đúng `PolicyHarnessProfileValidator`, rồi gọi đúng `plan_bootstrap` mà `brain bootstrap` dùng.
3. So digest từng phần của kế hoạch với digest đang áp dụng. Khác, thêm hoặc bớt phần nào thì cặp đó là "đã cũ". Phần
   người dùng viết ngoài khối của brain không được tính.

Hàm chỉ đọc. Kết quả của mỗi cặp là một trong: `current`, `outdated`, `unfinished` (có proposal đang dở), hoặc `unknown` kèm mã
lỗi (repo không còn, file bị sửa tay trong phần của brain, profile không hợp lệ). `unknown` không bao giờ được báo là `current`.

**Báo.** `brain serve` in một dòng khi đã mở xong, và `brain doctor` nối với `serve` cho WARN `harness_config_outdated`. Cả hai
nêu số cặp đã cũ và đúng một lệnh cần chạy. Lỗi khi dò không chặn hay làm chậm việc mở `serve`.

**Soạn.** Lệnh mới:

```
brain bootstrap --outdated --profile <operator_profile>
```

tạo một proposal `bootstrap` cho mỗi cặp `outdated`, qua đúng `create_bootstrap_proposal`, và in `proposal_id` cùng các lệnh
`review` và `apply` tiếp theo. Chủ không phải nhớ checkout, công cụ hay profile nào. Proposal `pending` có đúng cùng các file
gốc và nội dung mới thì được dùng lại thay vì tạo thêm. Một cặp lỗi không chặn cặp khác, và lệnh trả mã khác 0 khi còn cặp lỗi.

**Quy tắc giữ nguyên.** Rủi ro vẫn do server xếp là cao, chủ ký từng proposal, không gì tự duyệt hay tự áp dụng. Không tool MCP
nào tới được lệnh này. Checkout chưa từng áp dụng hoặc đã hoàn tác bản cài đầu thì không được xét. Chủ không muốn cập nhật
thì không chạy lệnh; doctor vẫn nói cấu hình đã cũ vì điều đó đúng. Không tạo yêu cầu gộp nên F163 không bị chạm tới.

## 5. Giới hạn

- Cấu hình chứa đường dẫn trình Python đang chạy `serve`. Chạy `serve` của cùng kho bằng một bản cài khác thì mọi cặp hiện là
  đã cũ. Đó là đúng nghĩa, vì hook đang trỏ tới bản cài kia; lý do trong proposal nêu đường dẫn mới để chủ thấy trước khi ký.
- Sau khi khôi phục kho về trước lần áp dụng, brain không còn nhận phần của mình, nên cặp đó không được xét hoặc là `unknown`.
  Cách xử lý vẫn như runbook hiện nay.
- Bằng chứng là phần khác nhau giữa hai cấu hình, không phải số liệu sử dụng. Không tuyên bố cấu hình mới làm agent tốt hơn.
- Các giới hạn F69, F177 và F186 của phần áp dụng và hoàn tác vẫn như cũ. Bước này không sửa phần đó.

## 6. Kiểm

- Cài bằng nội dung cũ rồi mở bằng bản mới: doctor báo, file và kho không đổi; lệnh tạo đúng một proposal cho mỗi cặp; ký và áp
  dụng xong thì hết báo. Chạy lệnh hai lần liền không tạo thêm; sửa `CLAUDE.md` ngoài khối rồi chạy lại thì proposal mới ký được.
- Hai checkout, hai công cụ: chỉ cặp cũ được soạn. Repo đã xóa, khối bị sửa tay, profile sai kho: `unknown`, cặp khác vẫn xong.
- Cặp đang `applying` hoặc `recovery_required`: `unfinished`. Hoàn tác một bản cập nhật: lại là `outdated`. Hoàn tác bản cài đầu:
  không xét.
- Qua `serve` thật và dòng lệnh thật, trên Linux và Windows.

## 7. Điều kiện đóng

Test đạt, review không còn lỗi nặng, và một lần thật trên máy chủ dự án: sau một lần cập nhật có đổi cấu hình, brain tự báo, chủ
chạy một lệnh, ký, và công cụ chạy bằng cấu hình mới. Đặc tả 11.1 phải ghi rõ nguồn nào chưa làm và vì sao (mục 1).
