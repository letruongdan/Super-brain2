# Đợt 5 sau SP7: trang xem trực tiếp

Gồm trang `brain dashboard` ([thiết kế](../superpowers/specs/2027-01-02-dashboard-design.md), chủ duyệt cách A ngày 2027-01-02 22:07 +07) và phần sửa báo nhầm mốc giờ trong nhật ký hook.

**Chủ chọn ngày 2027-01-02 22:00** cho mốc giờ (khu vực `doctor privacy rescan` đã qua mốc dừng): "Bỏ qua đúng mốc giờ". Chỉ bỏ qua đúng dạng `time=<giờ ISO>Z` đứng riêng, chỉ với luật chuỗi ngẫu nhiên. Không sửa gì khác ở khu vực đó.

**Đối thủ của trang:** một trang web khác đang mở trong trình duyệt, và một tài khoản khác trên cùng máy. Không chống chương trình chạy bằng chính tài khoản của chủ, vì nó đã đọc được hồ sơ và kho.

Số lượt: `dashboard / 7`: vòng 1 (tổng của khu vực: 1). `doctor privacy rescan`: thay đổi theo lựa chọn của chủ.

## Bất biến

| Phần | Bất biến | Cách làm |
|---|---|---|
| Mốc giờ | Giờ do brain ghi không phải bí mật | `_HOOK_LOG_TIME_RE` bỏ qua đúng mốc giờ chuẩn. Trong 1.000 mốc, trước đây 239 bị nghi, nay 0; bí mật đặt thử vẫn bị bắt |
| Số liệu | Điều không biết không bao giờ hiện thành 0 | Thiếu trường hoặc sai kiểu thì cả mục báo lỗi. Số chỉ biết một phần có dấu "≥" |
| Lộ dữ liệu | Chỉ trường có trong danh sách mới tới trang | `dashboard_snapshot` chép từng trường; câu lệnh, lỗi, đường dẫn, mã phiên không có chỗ chứa |
| Chỉ đọc | Xem trang không làm đổi kho | Tiến trình chỉ gọi được năm đường đọc; đường mới trả kết quả doctor đã lưu, không xếp lượt quét mới |
| Ai xem được | Chỉ trình duyệt vừa được mở | Mã một lần, rồi một địa chỉ bí mật; kiểm `Host`; chỉ `GET`; không script, không cookie |
| Agent không phải chờ | Nhiều nhất một câu hỏi một lúc, và chỉ khi có người xem | Một luồng đọc; trang luôn trả ngay số gần nhất |

**Khác thiết kế đã duyệt.** Địa chỉ bí mật thay cho cookie: trình duyệt gửi cookie tới mọi cổng của `127.0.0.1`, nên chương trình cục bộ của tài khoản khác có thể nhận được. Khoảng đo chọn trên trang thay cho `--since`. Số sự kiện chờ và lỗi hook đọc từ file trên máy, nên có cả khi brain tắt.

## Các chỗ cùng loại đã soát

- **Mốc giờ:** `brain.log` không bị nghi mốc nào. Cổng riêng tư khi lưu sự kiện không dùng luật này, nên việc che bí mật không đổi.
- **Chỉ đọc:** `/v2/operator/doctor/report` có thể xếp lượt quét mới, nên không dùng. Test đếm số dòng của mọi bảng trong hai kho trước và sau khi xem.
- **Số không biết:** công cụ chưa đọc được kết quả lệnh, báo cáo token bị dừng giữa chừng, nhóm bị bỏ bớt, hàng đợi không đọc được, chưa có doctor, chưa có bản sao lưu.
- **Ký tự lạ:** tên skill, tên model, tên công cụ, mã lỗi đều được đổi thành chữ thường. Trang không có thuộc tính nào chứa dữ liệu của agent trừ phần mô tả biểu đồ, cũng đã đổi.
- **Cửa vào:** `brain review --web` giữ nguyên, không chung mã hay cổng với trang này.

## Bảng lens

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | not applicable: không ghi gì |
| 2. Khôi phục | holds: không lưu trạng thái |
| 3. Bản cũ | holds: brain cũ không có đường mới thì mục Vận hành báo lỗi, các mục khác vẫn chạy |
| 4. Mọi đường | holds: mọi câu hỏi qua một danh sách năm đường, test đối chiếu với mọi đường của chủ |
| 5. Đồng thời, tắt máy | holds: một luồng đọc; tắt trang thì câu hỏi sau bị từ chối; brain tắt rồi mở lại thì kết nối lại |
| 6. Quyền | holds: dùng hồ sơ của chủ như `brain report`; trình duyệt không nhận mã truy cập |
| 7. Không rõ thì từ chối | holds: trường thiếu hoặc lạ thì báo lỗi và giữ số cũ kèm giờ |
| 8. Cái gì đã rời máy | holds: không có gì. Chính sách nội dung cấm tải và cấm gửi |
| 9. Bên ngoài tiến trình | holds: cổng ngẫu nhiên, độc quyền trên Windows |
| 10. Test | holds: 7 lần phá mã của máy chủ và phần đọc. Một lần không bị bắt (thời gian thử lại), đã siết test và bị bắt |
| 11. Tài liệu | fixed here: thiết kế, [hướng dẫn](../runbooks/dashboard.md), cài đặt, đặc tả 12 |

## Vòng 1

Trên Windows: 239 test đạt, 1 bỏ qua. Trên bản sao kho thật, số trên trang khớp ba lệnh `brain report` ở cả ba khoảng đo; 99 bảng của hai kho không đổi số dòng; `prepare_task` mất 206 ms khi trang đang đọc phiên, 195 ms khi rảnh (trung vị). `privacy.rescan` PASS với nhật ký hook thật. Codex nêu 6 điểm, cả 6 được xác nhận và đã sửa.

| Mã | Bất biến | Cách sửa |
|---|---|---|
| R1 | Mỗi số giữ giờ và lỗi của nguồn sinh ra nó | Mỗi ô Tổng quan nhận thẳng câu trả lời của nguồn mình và tự ghi giờ, lỗi. Phần Tổng quan không còn một giờ chung |
| R2 | Số đếm một phần không được trông như số đủ | Phiên chưa đọc, công cụ chưa biết, phiên cũ, dự án bị bỏ bớt đều làm số thành "≥", hoặc "chưa biết" khi chưa đếm được gì. Công cụ chưa biết có bảng riêng |
| R3 | Số đọc được tại máy vẫn hiện khi brain tắt | Ô lỗi hook không phụ thuộc báo cáo. Hàng đợi và nhật ký hook có tình trạng đọc riêng |
| R4 | Đã gửi xong khác với đã bắt đầu gửi | Hiện thêm "(+n không rõ)" |
| R5 | Chỉ nói "đạt" khi có kết quả đạt đã nhận ra | Trạng thái lạ được đếm và nêu tên với ⚠. Bản ghi doctor thiếu hoặc sai mục thì báo lỗi, không bỏ qua |
| R6 | Danh sách bị cắt phải nói là bị cắt | Nêu số dự án không được liệt kê |

**Soát cùng loại.** Đối chiếu từng trường nói về phần thiếu của ba báo cáo với trang. Sửa thêm: khoảng thiếu do chính hook báo (`producer`) trước đây không được đếm; thông báo không đọc được hoặc không thuộc phiên nào; lượt gọi có số không khớp, hoặc không kiểm trùng được; kho từng được khôi phục; "chưa có lần kiểm nào" đổi thành "không thấy lần kiểm nào dùng được". Đã xem và giữ: số phiên không có lệnh hay sửa file (câu chú thích đã nói), skill và bài học bị cắt khỏi danh sách (tổng vẫn đủ).

Phá mã lần này: 6 lần; 1 lần chưa bị bắt (bản ghi doctor sai mục), đã thêm test.

## Còn lại

Giới hạn ghi ở F236 và F237.
