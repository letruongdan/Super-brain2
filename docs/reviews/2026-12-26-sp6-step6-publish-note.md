# SP6 bước 6 phần B: `brain skill publish`

Vòng theo quy tắc dừng: `public bundle / khôi phục và quyền`: vòng 2, cả hai là vòng review thiết kế; vòng review mã đầu tiên là vòng 3 (tổng vùng: 3), trả lời ở cuối file.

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

## Trả lời review mã lần 1 (Codex, 2178f798)

`public bundle / nội dung rời máy và trần`: vòng 3 (tổng vùng: 3). Tám điểm, đều tái hiện hoặc đọc thấy đúng, trừ một nửa S5. Không thêm trạng thái nào.

| Điểm | Bất biến | Đã rà | Sửa |
|---|---|---|---|
| S1 tên công khai để lộ tên repo | Mọi dạng của một tên nội bộ mà gói phát ra đều qua phép kiểm riêng tư | Tiêu đề, tóm tắt, tên file, nơi nhận: đã kiểm sẵn. Bỏ dấu, dấu câu, chữ hoa: cùng một phép dựng tên cho hai phía. Tên cũ trong danh sách thu hồi: giữ, vì đã công khai và không được quên | Tên công khai là một trường được kiểm |
| S2 file của agent trái với giấy phép ghi kèm | Giấy phép và nguồn ghi trong gói khớp với file đi cùng | Skill nhập: hai file do chủ ký. Bản sửa của skill nhập, skill gộp: đã bị chặn vì `derived_from_third_party`. Thư mục con, chữ hoa, `COPYING`, `NOTICE` | `states_its_own_licence_or_origin` |
| S3 khai lại không được thứ mình đã phát hành | Mọi manifest phát ra đều dùng được làm lời khai, kể cả gộp nhiều manifest | Một manifest; nhiều manifest; lần khai lặp lại. Chặn ở lúc xuất nên lệnh `brain recover` không phải đổi | Trần tính trên tất cả định danh từng phát hành: `too_many_published` |
| S4 miễn trừ của `source` che chữ khác | Một miễn trừ chỉ có hiệu lực ở đúng trường của nó | `text_digest` trong phép lọc bí mật có cùng lỗi, sửa cùng cách | So theo trường của JSON, không thay chuỗi |
| S5 địa chỉ viết bằng số | Địa chỉ nhận và nguồn là tên máy công cộng | `127.1`, `0x7f.1`, số thập phân, IPv6, mã hóa phần trăm, nhãn rỗng. Nửa sau của điểm này sai: `INC-123` trong nơi nhận đã bị từ chối | Chỉ nhận tên máy, không nhận số IP nào |
| S6 file nhị phân chỉ là cảnh báo | Thứ bộ phân loại gọi là nhị phân thì bị chặn | `SKILL.md` không được bộ phân loại xét chữ ký nhị phân: cùng lỗi, đã xét thêm | Thêm hai nhãn vào danh sách chặn |
| G1 `ORIGIN.json` của bản khác | Nội dung, nguồn và giấy phép nói về cùng một bản | Không lệnh nào tạo ra được | `origin_of_another_text` |
| G2 kho ghi điều chưa ký | Hồ sơ đúng bằng thứ đã duyệt | Nơi nhận, manifest, file, danh sách thu hồi. `family_id` và ref không có trong manifest: vẫn dựa vào phép so của tầng ứng dụng | Kho tự so với manifest đã ký |

Lời "đã thấy mọi file" trong thiết kế nói quá: manifest và `LICENSE` ở gốc được dựng sau bản in. Đã viết lại: chủ thấy toàn văn file của skill và những gì manifest sẽ nói.

| Lens | Kết quả |
|---|---|
| 1. Chết giữa hai bước | holds: vẫn một giao dịch |
| 2. Khôi phục | fixed here: S3 |
| 3. Bản cũ | not applicable: không đổi kho hay định dạng |
| 4. Mọi đường | fixed here: S4, S6 |
| 5. Đồng thời | not applicable: không khóa hay luồng mới |
| 6. Quyền, danh tính | fixed here: S2, G1, G2 |
| 7. Trần, không rõ | fixed here: S3, S5; JSON không đọc được thì kiểm nguyên văn, không miễn gì |
| 8. Dữ liệu rời máy | fixed here: S1 |
| 9. Bên ngoài | holds: brain vẫn không tải gì lên mạng |
| 10. Bằng chứng | fixed here: mỗi lý do mới có ca được nhận đi kèm |
| 11. Tài liệu | fixed here: thiết kế B2, B3, B4; F192 |

17 lần sửa sai một điều kiện trong mã vừa thêm đều bị test bắt. Lần chạy đầu có 5 lần sống: bốn đã có thêm test, một là điều kiện thừa và đã bỏ.
