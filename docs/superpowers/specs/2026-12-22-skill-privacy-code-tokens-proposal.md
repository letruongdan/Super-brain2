# Nới bộ lọc bí mật cho skill: nhận ra code và đường dẫn

**Trạng thái:** chủ dự án duyệt ngày 2026-12-22 (17:11 giờ Việt Nam). Sau lượt duyệt độc lập, chủ dự án chọn siết thêm quy tắc (17:24 cùng ngày); quy tắc và số đo bên dưới là bản sau khi siết. Lượt duyệt cuối tìm ra bí mật đứng sau tên như `DB_PASSWORD=` vẫn lọt; chủ dự án chọn "Sửa theo tên biến" (18:36 cùng ngày), thành điều kiện 4.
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
2. Mỗi từ ngắn hơn 16 chữ cái; từ dài từ 4 chữ cái phải có nguyên âm, trừ vài từ quen thuộc như `http`, `https`, `html`; mảnh ghép từ nhiều từ có trung bình từ 3,5 chữ cái mỗi từ.
3. Ít nhất một nửa số ký tự chữ và số nằm trong mảnh dài từ 4 ký tự.

4. Dòng chứa chuỗi đó không nhắc tới tên nhạy cảm nào trong danh sách của bộ lọc (`password`, `secret`, `token`, `api_key`...), kể cả khi tên nằm trong tên dài như `DB_PASSWORD` hoặc `dbPassword`. `pass` và `passcode` chỉ tính khi đứng ngay trước dấu gán, vì "tests pass" là câu thường gặp.

Chuỗi không đạt vẫn làm skill bị loại như hiện nay. Điều kiện 4 không đọc cú pháp gán: trên một dòng có tên nhạy cảm, kết quả y hệt quy tắc cũ.

**Giữ nguyên:** các mẫu bí mật cố định (GitHub, AWS, Slack, Google, OpenAI, JWT, khoá PEM), `password=...`, header đăng nhập, mật khẩu trong URL, khối `<private>` và đường dẫn cấm. Bộ lọc cho sự kiện phiên, bàn giao và dữ liệu gửi cho lượt review cũng không đổi.

## Số đo

1.000 chuỗi ngẫu nhiên cho mỗi ô; "trong code" là `client.connect("...")`. Số là tỉ lệ **lọt qua** bộ lọc, quy tắc cũ rồi quy tắc mới.

| Loại bí mật ngẫu nhiên | Đứng riêng | Trong code |
|---|---|---|
| Chữ và số, 24 ký tự | 6,9% / 7,0% | 0% / 0% |
| Chữ và số, 32 ký tự | 0% / 0,1% | 0% / 0,1% |
| Chữ và số 40 ký tự, khoá kiểu AWS, base64 của 24 và 32 byte | 0% / 0% | 0% / 0% |
| Mật khẩu có ký hiệu, 24 ký tự | 0,6% / 1,0% | 0% / 2,6% |
| Mật khẩu có ký hiệu, 12 ký tự | 100% / 100% | 2% / 19% |
| 4 nhóm 4 chữ thường (`abcd-efgh-ijkl-mnop`) | 100% / 100% | 8% / 22% |
| 5 nhóm 4 chữ thường | 96% / 96% | 1% / 9% |
| 4 nhóm 6 chữ thường | 71% / 83% | 0,4% / **41%** |
| 15 chữ thường liền nhau | 100% / 100% | 25% / **99%** |
| Base32, 16 ký tự (mã hai lớp) | 100% / 100% | 0% / 13% |
| Số 8 chữ số | 100% / 100% | 81% / **100%** |
| Cụm 5 từ nối bằng gạch ngang | 100% / 100% | 53% / **100%** |

Bảng này là cho dòng **không** nhắc tên nhạy cảm.

Tỉ lệ dòng bị che, quy tắc cũ rồi quy tắc mới, tính trên các dòng không trống: 10,2% / 0,5% (`src`), 12,8% / 1,1% (`scripts`), 19,9% / 2,5% (tài liệu). Điều kiện 4 làm số đoạn 12 dòng bị chặn nhầm tăng từ 2,7% lên 3,9% (`src`), từ 7,1% lên 8,1% (`scripts`) và từ 12,1% lên 13,9% (tài liệu).

## Rủi ro đã chấp nhận

- **Bí mật ngắn hoặc ghép từ các từ thường** nằm trong code dễ lọt hơn trước, theo bảng trên, trừ khi cùng dòng có tên nhạy cảm. Đứng riêng thì quy tắc cũ cũng đã để lọt hầu hết.
- **Tên và giá trị ở hai dòng khác nhau** (giá trị YAML xuống dòng, lệnh ngắt bằng `\`), tên lạ (`pin`, `mã truy cập`) và `getenv("DB_PASS", "...")` không được điều kiện 4 bảo vệ.
- **Số chia nhóm** như số thẻ hoặc số điện thoại trong chuỗi code dài: từ bị chặn thành lọt gần hết. Số liền 9 chữ số trở lên vẫn bị chặn.
- Khoá dài của các dịch vụ vẫn bị chặn: lượt duyệt độc lập thử hơn mười loại, phần lớn lọt 0%, cao nhất là Hugging Face 1,5% (đo trước khi siết).
- Skill vẫn có thể bị loại nếu chứa biểu thức chính quy, mã commit trong chuỗi code, link có mã định danh, tên có hai cụm số (`e2e4x`, `ed25519`) hoặc tên viết tắt dày đặc.

## Nơi phải dùng chung quy tắc

| Nơi | Thay đổi |
|---|---|
| Lưu skill từ review và do agent gửi (`apply_skill_privacy_op`) | Dùng quy tắc mới |
| Kiểm khi thăng hạng skill (`privacy_filter_check`) | Dùng quy tắc mới, nếu không skill lưu được sẽ không thăng hạng được |
| Quét dữ liệu đã lưu của doctor (`scan_stored_bytes`) | Dùng quy tắc mới, nếu không doctor báo rò rỉ với skill hợp lệ. Doctor không biết blob nào là skill, nên phần báo cáo này nới cho mọi blob và log. Chữ doctor in ra vẫn theo quy tắc cũ |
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
