# Trang xem trực tiếp, chỉ đọc

**Chủ dự án duyệt cách A ngày 2027-01-02 22:07 (+07).** Chủ dự án chọn trang xem trực tiếp ngày 2027-01-02 22:00 (+07), thay cho trang tĩnh mà [kế hoạch gói 5](../plans/2027-01-02-web-dashboard.md) đề xuất. Tài liệu này là phần WEB-0.

## 1. Mục tiêu

Chủ dự án mở một trang trên máy mình và thấy: dữ liệu mới đến đâu, phần nào thiếu, công cụ nào đang được dùng, skill và bài học có được đọc không, token tốn bao nhiêu, việc gì đang chờ mình.

Trang coi là hỏng nếu: nó làm thay đổi kho, làm agent phải chờ, để trang web khác đọc được số liệu, hiện số 0 khi thật ra không biết, hoặc hiện số cũ như số mới.

## 2. Đang có gì

| Nguồn | Cho gì | Lưu ý |
|---|---|---|
| `/v2/operator/report` | Việc, skill, bài học, độ phủ, theo tuần | Một lần hỏi, chỉ đọc |
| `/v2/operator/report/sessions` và `/part` | Cách lệnh kết thúc, lỗi lặp lại | Khoảng 10 giây cho một lần đọc trên kho thật (F234), chia thành nhiều lần hỏi ngắn |
| `/v2/operator/report/cost` | Token theo công cụ và model | Chia thành nhiều lần hỏi |
| `/v2/operator/doctor/report` | Kết quả doctor | **Không dùng được cho trang này**: hết hạn 15 phút thì nó tự xếp một lượt quét mới, tức là có ghi vào kho |
| `brain review --web` | Cách mở một trang cục bộ an toàn | Trang này nắm việc duyệt. Không gộp chung |

## 3. Cách làm

| Cách | Được | Mất |
|---|---|---|
| **A. Lệnh riêng mở trang (đề nghị)** | `brain dashboard` là tiến trình riêng, chỉ mở cổng khi bạn đang xem. Brain không mở thêm cổng nào. Không đổi kho, không phải ký | Tiến trình này dùng hồ sơ của chủ, như `brain report`. Trong mã, nó chỉ gọi được năm đường đọc |
| B. Như A, thêm một thẻ đọc riêng | Nếu tiến trình của trang có lỗi, brain vẫn từ chối mọi thứ ngoài việc đọc | Thêm một loại quyền trong kho quyền, một hồ sơ mới, một lần nâng cấp kho |
| C. Cổng nằm trong brain đang chạy | Địa chỉ cố định, lúc nào cũng mở được | Brain nhận thêm một mặt tiếp xúc với trình duyệt suốt ngày, và lỗi của trang ảnh hưởng tới agent |

**Chống ai.** Hai đối tượng: một trang web khác đang mở trong trình duyệt, và một tài khoản khác trên cùng máy. Chương trình chạy bằng chính tài khoản của chủ thì đã đọc được hồ sơ và kho, nên không dựng rào với nó ([quy tắc dừng](../../../.agents/rules/stop-patching-redesign.md)). Vì vậy cách A là đủ. Cách B chỉ giảm hậu quả khi chính trang này có lỗi.

### Cách A chạy thế nào

1. `brain dashboard --profile <operator_profile>` mở cổng ngẫu nhiên trên `127.0.0.1` rồi mở trình duyệt. Đóng cửa sổ lệnh hoặc nhấn Ctrl+C thì trang tắt. Trên máy chủ dự án sẽ có một file bấm đúp để mở.
2. Địa chỉ mở lần đầu có mã dùng một lần. Mã được đổi lấy một địa chỉ bí mật khác, chỉ trình duyệt vừa mở biết, và hết hiệu lực khi tiến trình tắt. Không dùng cookie: trình duyệt gửi cookie tới mọi cổng của cùng máy, nên chương trình khác trên `127.0.0.1` cũng nhận được.
3. Chỉ nhận `GET` và đúng `Host`. Yêu cầu khác bị từ chối. Trang không có JavaScript, không biểu mẫu, không tải gì từ mạng. `Content-Security-Policy` cấm script.
4. Tiến trình giữ hồ sơ của chủ trong bộ nhớ của nó. Trình duyệt chỉ nhận HTML đã lọc, không nhận mã truy cập hay câu trả lời thô.
5. Trang tự tải lại mỗi 30 giây, có nút tạm dừng. Khoảng đo (7 ngày, 30 ngày, tất cả) chọn ngay trên trang.

### Đọc số liệu mà không làm phiền agent

- Một luồng nền đọc lần lượt, không bao giờ hai lần hỏi cùng lúc, và chỉ đọc khi có người xem trong 2 phút vừa qua.
- Tình trạng và số đếm: mỗi 30 giây. Token: mỗi 5 phút. Phiên: mỗi 10 phút, vì tốn khoảng 10 giây.
- Mỗi mục ghi giờ của riêng nó. Một mục đọc lỗi thì giữ số lần trước, ghi rõ giờ cũ và lý do, các mục khác vẫn chạy. Brain tắt thì trang nói brain đang tắt.
- Cần thêm một đường chỉ đọc trong brain, `/v2/operator/report/status`: lần doctor gần nhất đã lưu (không quét mới), giờ của bản sao lưu mới nhất, số đề xuất cấu hình và skill chờ duyệt. Số sự kiện chờ và lỗi hook đọc từ file mà hook để cạnh hồ sơ, nên vẫn có khi brain tắt.

## 4. Trang hiện gì

| Mục | Nội dung | Nguồn | Khi không biết |
|---|---|---|---|
| Cảnh báo đầu trang | Khoảng sự kiện bị thiếu, sự kiện đang chờ, kho không thu | `report`, file của hook | Không ẩn: nói là chưa đọc được |
| Tổng quan | Việc đã chuẩn bị, phiên đã kết thúc, skill được đọc, lỗi hook 24 giờ, số việc theo tuần | cả ba báo cáo | "chưa có" |
| Phiên theo công cụ | Đã kết thúc, còn mở, lệnh xong, lệnh lỗi, không rõ, thiếu bản ghi | `sessions` | Công cụ chưa đọc được có bảng riêng, không ghi 0; số đếm một phần có dấu "≥" |
| Skill và bài học | Được gợi ý, đã gửi, đã nhận, agent nói đã dùng; tên skill được dùng nhiều | `report` | "Quan sát được là đã dùng: chưa đo" |
| Token | Theo công cụ và model: đầu vào, cache, đầu ra, suy luận, bản ghi thiếu | `cost` | Không cộng chung các công cụ vì cách tính cache khác nhau. Không hiện số tiền |
| Vận hành | Doctor, sao lưu, việc chờ duyệt | `status` | "Khôi phục thử" ghi là chưa có dữ liệu |

**Không bao giờ hiện:** câu lệnh, nội dung lỗi, lời nhắc, nội dung skill hay bài học, đường dẫn, mã phiên, mã việc. Dữ liệu đi qua một danh sách trường được phép. Trường không có trong danh sách thì bị bỏ.

Trang dùng tiếng Việt. Mọi con số là tương quan, và trang nói điều đó.

## 5. Các bước

Mọi bước nằm trong một PR, kèm phần sửa báo nhầm mốc giờ ở nhật ký hook mà chủ dự án đã chọn.

1. Danh sách trường được phép và cấu trúc ảnh chụp số liệu, ở `application`. Test: thiếu khác với 0; trường lạ, đường dẫn và chuỗi bí mật giả không lọt qua.
2. Đường `/v2/operator/report/status`. Test: gọi nhiều lần không thêm dòng nào vào hai kho.
3. Phần dựng HTML. Test: ký tự HTML trong tên skill, trang rỗng, số cũ, số thiếu. Xem bằng mắt ở 390, 768 và 1440 px, và ở mức phóng 200%.
4. Máy chủ cục bộ và lệnh `brain dashboard`. Test: sai `Host`, sai địa chỉ, mã dùng lại, phương thức khác `GET`, brain tắt giữa chừng, hai tab cùng lúc.
5. Chạy trên bản sao kho thật: số trên trang khớp với `brain report`, và agent gọi brain trong lúc trang đọc không chậm đi thấy rõ. Review bằng Codex.

**Xong khi** năm bước trên đạt, và chủ dự án mở trang trên máy mình, thấy số liệu thật.

**Không làm:** duyệt, sửa, khôi phục từ trang; xem từ máy khác; biểu đồ theo thời gian thực; lưu lịch sử của trang.
