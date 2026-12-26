# SP6 bước 6 phần A: `brain recover` (F108)

Vòng theo quy tắc dừng: `disaster recovery / đường cùng bất biến`: vòng 2 (tổng vùng: 2), cả hai là vòng review thiết kế. Mã chưa được review độc lập.

## F108: khóa sau khôi phục thảm họa không có lối ra, và lối ra trong mã bỏ sót bài học

**Bất biến.** Khi brain mất hồ sơ thu hồi, thứ gì đang phục vụ được mà không còn hồ sơ đều phải được chủ kho xác nhận trước khi phục vụ lại; chữ ký phủ đúng những gì chủ kho đã thấy.

**Rà các chỗ cùng bất biến.**

| Chỗ | Kết quả |
|---|---|
| Phiên bản skill, mọi chủ, mọi trạng thái | Đã có trong `reconcile_skill_blocks`, giữ nguyên |
| Bài học, mọi chủ, mọi trạng thái | Sửa ở đây: bản kê thiếu phần bài học bị từ chối ngay ở kho policy |
| Bài học mất nội dung | Vẫn hiện và vẫn bỏ được |
| Phần còn hồ sơ thu hồi hay cách ly | Giữ nguyên lệnh chặn, nằm ở nhóm riêng, không được gọi là đã xác nhận |
| Lệnh in danh sách rồi mới ký | Lệnh từ chối ký khi digest của thử thách khác danh sách đã in |
| Kho chính đổi hoặc bị khôi phục sau khi in | `restore_epoch` và danh sách được đọc lại dưới khóa ghi lúc commit |
| Người không phải chủ kho | Bị từ chối trước khi thấy nội dung |
| `brain doctor`, cả khi chạy qua daemon lẫn khi có repo | Báo `storage.recovery_lock` |
| Không có lệnh tạo bản sao lưu; `brain restore` chỉ nhận file duyệt làm tay | Chưa sửa, ghi ở F190 và F191 |

**Bảng 11 góc nhìn.**

| # | Kết luận |
|---|---|
| 1 Chết giữa hai bước bền | holds: mọi thay đổi nằm trong một giao dịch của kho policy; chết trước commit thì khóa còn nguyên |
| 2 Khôi phục và quay lui | fixed here: khôi phục kho chính, hoặc thảm họa lần nữa sau khi đã mở, đều đặt lại khóa; có test |
| 3 Bản cũ, dữ liệu cũ | holds: không đổi schema; bài học cũ thiếu `text_key` được tính lại từ nội dung |
| 4 Mọi đường tới cùng bất biến | fixed here: xem bảng rà |
| 5 Đồng thời và hạn giờ | holds: khóa ghi kho chính giữ tới lúc commit, như phần skill trước đây; danh sách dài được đọc theo trang của cùng một digest |
| 6 Quyền và danh tính | fixed here: chỉ chủ kho; chữ ký phủ ID, epoch, phiên bản và digest |
| 7 Từ chối khi vượt trần hoặc không rõ | fixed here: ID hay digest lạ bị từ chối, không đổi gì |
| 8 Dữ liệu rời máy | holds: chỉ in ra cho chủ kho; log và thông báo lỗi không mang nội dung |
| 9 Thế giới ngoài daemon | not applicable: lệnh không ghi file nào ngoài kho |
| 10 Bằng chứng | fixed here: 20 test, gồm một lần chạy daemon thật với lệnh thật; các đột biến ở dưới |
| 11 Tài liệu khớp nhau | fixed here: đặc tả 5.7, runbook doctor mục 6, F108 |

## Thử phá mã

17 lần sửa sai một điều kiện trong mã mới. Lần đầu 6 lần không bị test nào bắt; 5 test được thêm và cả 6 bị bắt khi chạy lại. Lần thứ 7 không bị bắt là phép kiểm chủ của chữ ký trong `Recovery.commit`: cửa duyệt chung đã kiểm điều đó trước (`approvals.py`), nên dòng thừa được bỏ.
