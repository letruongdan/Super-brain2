# SP6 bước 5: brain tự đề xuất thay đổi

Trạng thái: bản nháp ngày 2026-12-26, chưa có mã, chưa review, chờ chủ dự án chọn phạm vi (mục 2).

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

- **A. Chỉ làm phần cấu hình cũ (đề nghị).** Brain so cấu hình đã cài với cấu hình bản hiện tại sẽ ghi, và soạn sẵn
  proposal `bootstrap` khi khác. Chủ chỉ còn ký. Dùng lại nguyên đường `bootstrap`, `review`, `apply` đã có.
- **B. A, cộng đề xuất đưa bài học thành rule cố định.** Phải thêm một khối thứ hai vào `CLAUDE.md` và `AGENTS.md`. Việc
  này đụng phần ghi và hoàn tác file dùng chung, là khu vực đã quá mốc dừng (F177, F186), và hiện có 0 bài đủ điều kiện.
- **C. Để cả bước 5 lại.** Bước 6 và 7 không phụ thuộc bước này.

Phần dưới mô tả A. Nguồn "skill thất bại lặp lại" không cần proposal: nó thuộc việc nhắc agent vá skill, và để lại tới
khi có số liệu thật.

## 3. Hành vi của A

1. Khi `serve` khởi động xong, với mỗi cặp checkout và công cụ mà chủ **đã từng** duyệt và áp dụng `bootstrap`, brain tính
   lại nội dung sẽ ghi, đúng bằng hàm mà lệnh `brain bootstrap` dùng.
2. Kết quả giống file hiện có thì không làm gì.
3. Khác thì tạo đúng một proposal `bootstrap` ở `pending`, lý do bắt đầu bằng "brain đề xuất sau khi cập nhật", kèm phiên
   bản. Không file nào trong repo bị đổi.
4. `brain doctor` và `brain review list` nêu proposal đang chờ, kèm lệnh để ký.

Quy tắc:

- **Không tự duyệt, không tự áp dụng.** Mức rủi ro vẫn là cao, do server xếp.
- **Không lặp.** Đã có proposal đang chờ, đã duyệt hoặc còn dở cho cặp đó thì không tạo thêm. Chủ đã từ chối đúng nội dung
  đó thì không đề xuất lại, tới khi nội dung khác đi.
- **Không cài lần đầu.** Checkout chưa từng có `bootstrap` được áp dụng, hoặc chủ đã hoàn tác bản cài, thì brain không đề xuất.
- **File bị người dùng sửa trong phần của brain** thì đường `bootstrap` vốn từ chối với `revision_conflict`. Brain chỉ báo
  ở doctor, không tạo proposal.
- **Lỗi không chặn `serve`.** Repo không còn, ổ chưa gắn hay file bị khóa: ghi log, thử lại ở lần khởi động sau.
- **Không tạo yêu cầu gộp** nên F163 không bị chạm tới, và vẫn để mở.

## 4. Kiểm và giới hạn

- Kiểm: bản cũ đã cài rồi mở bằng bản mới thì có đúng một proposal và file không đổi; mở lại lần nữa không thêm; từ chối
  rồi mở lại không thêm; hoàn tác rồi mở lại không thêm; đang dở thì không thêm; hai checkout độc lập nhau; dừng giữa lúc
  tạo; khôi phục kho về trước lần áp dụng.
- Bằng chứng của proposal là phần khác nhau giữa hai cấu hình, không phải số liệu sử dụng. Không tuyên bố cấu hình mới
  làm agent tốt hơn.
- Mỗi lần `apply` trên Windows vẫn đặt lại quyền đọc của `AGENTS.md` (F69). Đề xuất nhiều hơn thì gặp F69 nhiều hơn, nên F69
  phải được sửa trước hoặc cùng lúc.

## 5. Điều kiện đóng

Test đạt, review không còn lỗi nặng, và một lần thật trên máy chủ dự án: sau một lần cập nhật có đổi cấu hình, chủ thấy sẵn
proposal, ký, và công cụ chạy bằng cấu hình mới.
