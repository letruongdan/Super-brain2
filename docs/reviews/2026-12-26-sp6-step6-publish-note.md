# SP6 bước 6 phần B: `brain skill publish`

Vòng theo quy tắc dừng: `public bundle / khôi phục và quyền`: vòng 2 (tổng vùng: 2), cả hai là vòng review thiết kế. Mã chưa được review độc lập.

## Việc 1: đưa skill ra cho người ngoài

**Bất biến.** Thứ rời máy là đúng những byte chủ đã thấy và ký, từ nguồn biết rõ, không mang dấu vết nội bộ; và đã có thể ra ngoài thì không bao giờ bị quên.

**Rà các chỗ cùng bất biến.**

| Chỗ | Kết quả |
|---|---|
| `skill/publish/preview`, thử thách, và lúc ký | Cả ba dựng lại từ kho bằng cùng một hàm |
| Lệnh in rồi mới ký | Từ chối ký khi `subject_id` khác bản đã in; từ chối ghi file khi byte trả về khác digest đã ký |
| Khôi phục kho chính, kho policy, cả hai theo hai thứ tự, lặp hai lần | Danh sách thu hồi giữ nguyên; có test |
| Mất hẳn kho policy | `brain recover` đòi `--published` hoặc `--nothing-published`; cả tầng ứng dụng lẫn kho policy đều từ chối nếu thiếu |
| Chết ngay sau khi ghi hồ sơ | Gói được tính là đã phát hành; có test |
| Kho chính thôi biết một phiên bản đã bị thu hồi | Định danh đã vào danh sách thì ở lại; có test |
| Tên, tóm tắt, tên file, nơi nhận, nguồn, giấy phép | Cùng phép kiểm bắt buộc; hai trường ghi công chỉ được miễn mẫu chung |
| Nguồn là bài học | Thiếu lúc viết đầu tiên: mọi task có nhận bài học đều bị chặn. Đã sửa, tìm ra bằng luồng chạy thật |
| Cờ `provider_egress` | Thiết kế đòi cờ này, mà nó luôn tắt nên skill của agent không bao giờ xuất được. Đã bỏ điều kiện và sửa thiết kế; F193 |
| Trần của kênh gửi: 64 KiB một chuỗi, 1.024 mục một danh sách | Cùng lớp với điểm 1 của review phần A. Manifest dài hơn 64 KiB từng bị từ chối sau khi hồ sơ đã ghi, nên gói mất mà vẫn tính là đã phát hành; nay gửi theo mảnh, có test. Quá 1.024 định danh đã rút thì từ chối trước khi ký (`too_many_withdrawn`) |
| Dòng do agent viết trong bản in | Cùng lớp với điểm 6 của review phần A: mỗi dòng nội dung in sau dấu gạch đứng, nên không giả được tiêu đề |
| Digest của chính văn bản trong `ORIGIN.json` | Bị bộ lọc bí mật coi là khóa, nên mọi skill nhập bị chặn. Chỉ digest đó được bỏ qua |
| `brain skill list`, gỡ skill | Không đổi |

**Bảng 11 góc nhìn.**

| # | Kết luận |
|---|---|
| 1 Chết giữa hai bước bền | holds: tiêu chữ ký và ghi hồ sơ là một giao dịch, xong mới trả file; không có trạng thái dở |
| 2 Khôi phục và quay lui | fixed here: xem bảng rà |
| 3 Bản cũ, dữ liệu cũ | holds: policy v15 và store v18 tăng theo cặp, `min_reader` mới; bản cũ không mở và không khôi phục đè được |
| 4 Mọi đường tới cùng bất biến | fixed here: bản có đúng `public_id` đã rút bị từ chối kể cả khi là skill khác |
| 5 Đồng thời và hạn giờ | holds: một luồng duy nhất ghi hai kho; tính lại lúc ký |
| 6 Quyền và danh tính | fixed here: chữ ký phủ ref đầy đủ, `restore_epoch`, nơi nhận, câu xác nhận quyền, danh sách thu hồi và digest từng file |
| 7 Từ chối khi vượt trần hoặc không rõ | fixed here: 20 skill, 1.000 file, 700.000 byte; nguồn không rõ thì chặn |
| 8 Dữ liệu rời máy | fixed here: từ chối thay vì sửa; test quét gói tìm mọi tên và mã nội bộ |
| 9 Thế giới ngoài daemon | fixed here: tạo file với điều kiện chưa tồn tại; brain không tải gì lên mạng |
| 10 Bằng chứng | fixed here: 48 test, mỗi lý do từ chối có một ca được nhận; một lần chạy daemon thật với lệnh thật |
| 11 Tài liệu khớp nhau | fixed here: đặc tả 8.7, 14.2, O1; thiết kế B4a; hai runbook; F1, F192 đến F194 |

## Thử phá mã

24 lần sửa sai một điều kiện trong mã mới. Lần đầu 9 lần không bị test nào bắt. 8 lần trong đó nay đã có test bắt được. Lần còn lại là phép so chủ của nguồn với chủ của repo: các hàm đọc nguồn đã tự kiểm chủ, dòng này được giữ vì thiết kế nêu đích danh.
