# Nới bộ lọc bí mật cho skill: nhận ra code và đường dẫn

**Trạng thái:** chủ dự án duyệt ngày 2026-12-22 (17:11 giờ Việt Nam).
**Nguồn:** lượt M2 thật ngày 2026-12-22 trên `4e7f6c85`. Tiêu chí 5 trượt với `privacy_filter_rejected`. Chủ dự án chọn hướng "Nới bộ lọc bí mật" cùng ngày.

## Vấn đề

Khi lưu skill, bộ lọc chỉ cần che một chỗ là cả skill bị loại. Một trong các quy tắc của nó che mọi chuỗi từ 24 ký tự, không có khoảng trắng, trông ngẫu nhiên (entropy từ 4 bit). Quy tắc này che cả code thường, ví dụ:

- `hashlib.sha256(Path('uv.lock').read_bytes()).hexdigest()`
- `subprocess.run([sys.executable,'-m','pytest'],check=True)`
- `docs/superpowers/plans/2026-12-20-sp4-final-closure.md`

Đo trên mã của repo, 16% số dòng trong `src` và 24% số dòng tài liệu bị che. Một skill dài vài chục dòng vì thế rất dễ bị loại. Nội dung skill ở lượt M2 không được lưu, nên đây là nguyên nhân có khả năng nhất, chưa phải nguyên nhân đã chứng minh.

Bộ lọc này phòng việc bí mật bị chép nhầm vào skill rồi lưu lại hoặc gửi đi. Nó không nhằm chống người cố tình giấu bí mật, vì người đó chỉ cần chèn khoảng trắng.

## Đề xuất

Chỉ khi kiểm nội dung skill, một chuỗi bị quy tắc entropy đánh dấu được cho qua nếu nó **gồm toàn từ ngữ**. Tách chuỗi tại mọi ký tự không phải chữ hoặc số, rồi yêu cầu tất cả điều kiện sau:

1. Mỗi mảnh là số dài tối đa 8 chữ số, hoặc gồm các từ (`readBytes`, `sha256`) kèm nhiều nhất một cụm số dài tối đa 4.
2. Mỗi từ ngắn hơn 16 chữ cái; từ dài từ 5 chữ cái phải có nguyên âm; mảnh ghép từ nhiều từ có trung bình từ 3,5 chữ cái mỗi từ.
3. Ít nhất một nửa số ký tự chữ và số nằm trong mảnh dài từ 4 ký tự.

Chuỗi không đạt vẫn làm skill bị loại như hiện nay.

**Giữ nguyên:** các mẫu bí mật cố định (GitHub, AWS, Slack, Google, OpenAI, JWT, khoá PEM), `password=...`, header đăng nhập, mật khẩu trong URL, khối `<private>` và đường dẫn cấm. Bộ lọc cho sự kiện phiên, bàn giao và dữ liệu gửi cho lượt review cũng không đổi.

## Số đo

Bản thử, 2.000 chuỗi ngẫu nhiên cho mỗi ô; "trong code" là `client.connect("...")`. Số là tỉ lệ **lọt qua** bộ lọc, trước và sau.

| Loại bí mật ngẫu nhiên | Đứng riêng | Trong code |
|---|---|---|
| Chữ và số, 24 ký tự | 6,5% / 6,7% | 0% / 0,25% |
| Chữ và số, 32 ký tự | 0,05% / 0,05% | 0% / 0,05% |
| Chữ và số, 40 ký tự | 0% / 0% | 0% / 0% |
| Khoá kiểu AWS, 40 ký tự | 0% / 0% | 0% / 0% |
| Base64 của 24 byte | 0% / 0% | 0% / 0,05% |
| Mật khẩu có ký hiệu, 24 ký tự | 0,9% / 1,25% | 0% / **2,25%** |
| Mật khẩu có ký hiệu, 32 ký tự | 0% / 0,2% | 0% / 0,6% |
| Cụm 5 từ nối bằng gạch ngang | 100% / 100% | 52% / **100%** |

Số dòng bị che nhầm giảm từ 16,4% còn 0,5% (`src`), từ 21,1% còn 1,3% (`scripts`) và từ 23,6% còn 2,4% (tài liệu).

## Rủi ro cần chấp nhận

- **Mật khẩu ghép từ các từ thường** nằm trong code sẽ lọt, trừ khi đi kèm tên như `password=`. Đứng riêng thì hiện nay nó cũng đã lọt.
- Mật khẩu 24 ký tự có ký hiệu lọt khoảng 2 đến 3% khi nằm trong code.
- Skill vẫn có thể bị loại nếu chứa biểu thức chính quy, mã commit trong chuỗi code hoặc tên biến viết tắt dày đặc.

## Nơi phải dùng chung quy tắc

| Nơi | Thay đổi |
|---|---|
| Lưu skill từ review và do agent gửi (`apply_skill_privacy_op`) | Dùng quy tắc mới |
| Kiểm khi thăng hạng skill (`privacy_filter_check`) | Dùng quy tắc mới, nếu không skill lưu được sẽ không thăng hạng được |
| Quét dữ liệu đã lưu của doctor (`KernelPrivacyScanner`) | Dùng quy tắc mới, nếu không doctor báo rò rỉ với skill hợp lệ. Doctor không biết blob nào là skill, nên phần báo cáo này nới cho mọi blob và log |
| Sự kiện phiên, bàn giao, dữ liệu gửi review | Không đổi |

Quy tắc nằm ở một hàm duy nhất, bật bằng một trường mới trong `FilterPolicy`, mặc định tắt. Không thêm bảng hay trạng thái lưu trữ. Khi loại skill, log ghi thêm tên trường bị loại (ví dụ `procedure`), không ghi nội dung.

## Các cách khác

- **Tăng ngưỡng entropy lên 4,5:** chỉ đổi một con số, nhưng bí mật chữ và số 32 ký tự đứng riêng lọt 36%, 24 ký tự lọt 95%. Không nên.
- **Bỏ quy tắc entropy cho skill:** mọi bí mật không có mẫu cố định đều lọt. Không nên.
- **Chỉ dặn Claude tránh code:** không giảm bảo vệ, nhưng skill nghèo hơn và tuỳ Claude làm theo. Có thể bổ sung sau.

## Kiểm thử trước khi viết mã

- Mỗi ví dụ code ở trên: lưu được, thăng hạng được, doctor không báo.
- Mỗi loại bí mật trong bảng, với hạt giống cố định: tỉ lệ lọt không vượt mức đã đo cộng biên nhỏ. Mọi mẫu cố định vẫn bị chặn khi nằm trong code.
- Sự kiện phiên và bàn giao cho kết quả y hệt trước khi sửa.
- Bộ lọc vẫn chạy tuyến tính và đạt giới hạn thời gian đang có.
- M2 với host giả: sự kiện chứa lệnh `sed` bị che một phần vẫn được tính là đã gửi review, và skill có đoạn code trên được lưu.

## Sau khi được duyệt

Viết test và mã trên nhánh mới, một lượt duyệt độc lập, mở PR. Đổi biến CI, ghép, chạy O9 và chạy M2 vẫn hỏi chủ dự án từng bước.

Đếm vòng: `bộ lọc bí mật cho skill / lens 4 và 10: round 1 (area total: 1)`, tính từ thiết kế này. Bộ lọc gốc từng qua nhiều vòng sửa ở SP1, và tiêu chí 5 của M2 đã ở mốc dừng. Vì vậy, nếu lượt duyệt hoặc M2 tìm ra lỗi mới của chính quy tắc này thì dừng và hỏi, không vá tiếp.
