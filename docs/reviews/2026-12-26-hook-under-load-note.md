# F152: hook mất thông báo khi máy quá tải, ghi chú tự kiểm

- **Thay đổi:** một con số. Trần cứng của hook thu phiên từ 2 lên 6 giây. Không đổi cách ghi, khóa, thứ tự, dữ liệu hay cấu hình đã ký.
- **Khu vực:** `capture delivery / lens 5, 7`: đã qua mốc dừng (tổng khu vực: 6, tính cả bản thử bị Codex từ chối). Vì vậy bản này bỏ hết phần thêm vào và chọn cách ít nhất.
- **Đối thủ:** không có. Đây là lỗi khi máy bận.

## Nguyên nhân

Đo trên Windows (12 luồng, Defender bật) với hook thật. Một hook chạy riêng mất khoảng 440 ms, trong đó 282 ms là nạp module, còn khóa và ổ đĩa khoảng 35 ms. Khi 12 hook chạy cùng lúc, riêng nạp module mất 836 ms, nên nhiều hook chạm trần 2 giây trước khi ghi được gì.

## Hai cách đã đo

Lệnh đúng dạng `bootstrap` ghi, có `--profile`, trần 6 giây, chạy xen kẽ, 3 lượt mỗi mức:

| Hook cùng lúc | Chỉ đổi trần: giữ được, chậm nhất | Đổi trần và bớt module: giữ được, chậm nhất |
|---|---|---|
| 1 | 3/3, 0,5 giây | 3/3, 0,4 giây |
| 12 | 36/36, 1,9 giây | 36/36, 2,1 giây |
| 16 | 48/48, 3,2 giây | 48/48, 2,7 giây |
| 24 | 72/72, 4,8 giây | 72/72, 3,8 giây |
| 32 | 85/96, 6,0 giây | 96/96, 4,9 giây (lần đo khác 63/64) |

Với trần 2 giây của main, cùng ngày, lệnh không có `--profile`: 12 hook giữ 20/48, 16 hook giữ 1/64, 24 hook giữ 0/96.

Bản bớt module (`af42bba1`) bị Codex từ chối: nó thêm một bộ đọc tham số thứ hai, bài test của nó không dùng đúng lệnh đã cài, và việc nạp muộn chen vào giữa lúc kiểm hạn và lúc xóa. Nó nhanh hơn 6 tới 18%, không đáng với số mã thêm vào. Bản này bỏ nó.

## Bất biến và những nơi đã kiểm

**Bất biến:** một thông báo mà công cụ đã gửi thì được ghi, hoặc để lại dấu, miễn là hook còn trong thời gian công cụ cho phép.

| Nơi dựa vào trần | Kết quả |
|---|---|
| Hạn làm việc, phần dự trữ cho CaptureGap, watchdog, mốc sớm nhất của giờ khởi động | Đều tính từ một hằng số: 5,55; 5,85; 5,98 và 6 giây |
| Thời gian công cụ chờ hook (cấu hình đã ký) | 10 giây, lớn hơn trần, nên không cần ký lại |
| Hook in câu trả lời trước khi ghi, đọc transcript của `Stop` (tối đa 500 ms) | Dùng hạn chung, không đổi |
| Test ép hết giờ bằng số 2 giây | Bốn file lấy số từ hằng số; ba bài đã đỏ, một bài (`test_outbox_r10_ack_durability`) vẫn xanh nhưng không còn kiểm việc hết giờ |
| Tài liệu và chú thích | Đặc tả 7.1, bảng `sp2-host-capture-matrix`, thiết kế đo token, C13, F45, F50, chú thích trong mã và `gate.py` |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không đổi bước ghi nào |
| 2. Restore | not applicable: không đổi trạng thái lưu |
| 3. Binary và dữ liệu cũ | holds: định dạng, tham số và cấu hình không đổi |
| 4. Mọi đường | holds: mọi đường của hook dùng cùng hằng số |
| 5. Đồng thời | fixed here: nhiều hook cùng lúc có đủ thời gian để lần lượt lấy khóa |
| 6. Quyền | not applicable |
| 7. Giới hạn | fixed here: trần 6 giây; vượt trần thì như trước (F178) |
| 8. Gì đã ra ngoài | not applicable: bộ lọc và log không đổi |
| 9. Bên ngoài daemon | holds: công cụ chờ tối đa 10 giây. Nơi hệ điều hành không cho biết giờ khởi động, trần tính từ dòng Python đầu tiên, nên phần dư cho việc khởi động còn 4 giây thay vì 8 |
| 10. Bằng chứng | holds: đo bằng đúng lệnh đã cài; test đọc hằng số |
| 11. Tài liệu tự khớp | fixed here |

## Giới hạn

- Khoảng 32 hook cùng lúc thì vẫn có thể mất, thường không để lại dấu (F178).
- Hook bị kẹt thật, ví dụ ổ đĩa treo, thì công cụ chờ tới 6 giây thay vì 2, kể cả trước khi chạy tool.
