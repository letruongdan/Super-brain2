# F152: hook mất thông báo khi máy quá tải, ghi chú tự kiểm

- **Phạm vi:** thời gian của một hook thu phiên. Không đổi dữ liệu, thứ tự ghi, khóa hàng chờ hay cấu hình hook.
- **Khu vực:** `capture delivery / lens 5, 7`: đã qua mốc dừng (tổng khu vực: 5). Vì vậy lần này không thêm cơ chế, dấu, trạng thái hay lần thử lại nào: chỉ bớt việc mỗi hook phải làm, và đổi một con số.
- **Đối thủ:** không có. Đây là lỗi khi máy bận.

## Nguyên nhân

Đo trên Windows (12 luồng, Defender bật), hook thật chạy cùng lúc. Một hook mất khoảng 440 ms, trong đó 282 ms là nạp module; khóa và ổ đĩa khoảng 35 ms. Khi 12 hook chạy cùng lúc, riêng nạp module mất 836 ms, nên phần làm việc chạm trần 2 giây. Hook nạp cả phần duyệt, phần credential, bộ lập kế hoạch `bootstrap`, các định dạng nén và bộ in trợ giúp của `argparse`, mà không dùng tới.

## Cách sửa

1. **Chỉ nạp phần cần dùng.** `FilterPolicy` và `SafePayload` sang `core/_filter_policy.py`; `RecipientProfile` sang `ports/recipient.py`; danh sách lệnh chỉ người dùng được chạy sang `harness_config/authority_rules.py`. Tên cũ vẫn dùng được ở chỗ cũ. `tempfile`, `shutil` chỉ nạp ở hàm dùng chúng. Hook tự đọc các cặp `--tên giá-trị` mà `bootstrap` ghi; mọi dạng khác vẫn đi qua `argparse`. Mã ngẫu nhiên lấy thẳng từ `os.urandom`, đúng như `secrets.randbits` làm.
2. **Trần cứng từ 2 lên 6 giây.** Hook xong lúc nào thì thoát lúc đó, nên lúc bình thường không chậm đi. Cấu hình đã ký cho công cụ chờ 10 giây, nên không cần ký lại.

## Đo trên máy thật

| Hook cùng lúc | Trước (2 giây) | Bớt module (2 giây) | Bớt module (6 giây) |
|---|---|---|---|
| 12 | giữ 20/48 | 48/48 | 12/12 |
| 16 | 1/64 | 26/64 | 48/48 |
| 24 | 0/96 | 2/96 | 72/72 |
| 32 | chưa đo | 0/96 | 96/96, hook chậm nhất 4,3 giây |

Một hook chạy riêng: 471 xuống 395 ms trên Windows, 141 xuống 91 ms trên Linux. Trần 4 giây giữ đủ ở 24 hook nhưng mất 30/96 ở 32.

## Bất biến và những nơi đã kiểm

| Bất biến | Nơi đã kiểm |
|---|---|
| Hook chỉ trả giá cho phần nó dùng | Chạy thật cả đường của Claude Code và Codex rồi đọc danh sách module; mọi module nặng trong `-X importtime`. Còn lại là thư viện chuẩn, bộ lọc riêng tư và hàng chờ, đều được dùng |
| Tách module không đổi hành vi | Tên cũ xuất lại từ chỗ cũ; mypy hai nền tảng; luật tầng; toàn bộ test |
| Dòng lệnh của hook được hiểu như trước | 11 dạng cho cùng kết quả với `argparse`, 7 dạng sai vẫn bị từ chối với mã 2 |
| Trần nằm ở một hằng số | Phần làm việc, watchdog, phần dự trữ và mốc sớm nhất đều tính từ hằng số; 10 giây của cấu hình lớn hơn trần; các test đọc hằng số thay vì số 2 |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không đổi bước ghi nào |
| 2. Restore | not applicable: không đổi trạng thái lưu |
| 3. Binary và dữ liệu cũ | holds: định dạng hàng chờ, tham số hook và cấu hình đã ký không đổi |
| 4. Mọi đường | holds: đường của hai công cụ, đường ghi khoảng trống, đường log. Đường ít gặp (lượt gọi model có bằng chứng, đổi đoạn phiên) nạp phần nặng khi cần |
| 5. Đồng thời | fixed here: ít thời gian chờ nhau hơn. Khóa hàng chờ không đổi |
| 6. Quyền và danh tính | holds: danh sách lệnh chỉ người dùng được chạy chỉ đổi chỗ, vẫn một nguồn cho `bootstrap`, phần kiểm cấu hình và probe |
| 7. Giới hạn | fixed here: trần 6 giây. Vượt trần thì như trước, xem Giới hạn |
| 8. Gì đã ra ngoài | holds: bộ lọc và log không đổi |
| 9. Bên ngoài daemon | holds: công cụ chờ tối đa 10 giây theo cấu hình, lớn hơn trần |
| 10. Bằng chứng | holds: test chạy lệnh hook thật, đòi sự kiện đã nằm trong hàng chờ rồi mới xét danh sách module |
| 11. Tài liệu tự khớp | fixed here: đặc tả 7.1, chú thích trong mã, F152, F178 |

## Giới hạn

- Vượt trần 6 giây thì vẫn mất thông báo, phần lớn không để lại CaptureGap, vì lúc đó việc ghi khoảng trống cũng không kịp (F178).
- Hook bị kẹt thật, ví dụ ổ đĩa treo, thì công cụ chờ tới 6 giây thay vì 2, kể cả trước khi chạy tool.
- Chưa đo trên Windows với hàng chờ có sẵn nhiều sự kiện sau khi sửa. Trước khi sửa, 1.000 sự kiện có sẵn thêm khoảng 30 ms mỗi hook lúc giữ khóa.
