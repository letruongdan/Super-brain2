# Rà soát lại toàn bộ SP5

Ngày 2026-12-25, theo yêu cầu của chủ dự án: rà soát lại toàn bộ SP5, cho agy duyệt độc lập thêm một lần, nếu ổn thì sang
SP6. Phạm vi: `git diff a5aa3e68..ca66abcd`. Không sửa mã trong lượt này.

## Cách làm

- **Claude** đọc lại các phần SP5 và đối chiếu với đặc tả.
- **agy** (`gemini-4-neon-xhigh`, chỉ đọc) duyệt bốn phần riêng, không được biết ý kiến của Claude. Từng phát hiện được
  kiểm lại trong mã, phần lớn bằng test tạm.
- **Test:** CI trên `main` (lượt 51719584380) xanh ở mọi phần Windows và Ubuntu. macOS xanh 4 trên 6 phần, 2 phần bị hủy
  vì GitHub không cấp máy, nên macOS chưa có lượt nào đủ cả sáu phần.

## Kết quả

| Phần | agy | Sau khi kiểm lại |
|---|---|---|
| Bài học, bàn giao, trang duyệt | Chưa đủ | 10 điểm mới (2 điểm chỉ đúng một phần), 2 điểm agy xếp chặn |
| Riêng tư, nhật ký, doctor, khôi phục, nâng cấp kho | Chưa đủ | 6 điểm mới; điểm chặn duy nhất trùng với phần trên |
| Nhập skill, chọn skill và bài học | Đủ | 7 điểm mới, 2 điểm agy nêu không phải lỗi |
| Thu sự kiện, nối Claude Code và Codex | Đủ | 8 điểm mới (1 điểm chưa rõ), 1 điểm agy nêu không phải lỗi |

agy không tìm ra cách nào để bài học hay skill được kích hoạt mà thiếu chữ ký của chủ trong vận hành thường, hay lộ sang
repo hoặc chủ khác. Claude thêm một điểm về bài học tạm ngừng sau khôi phục (F107).

**Hai điểm agy xếp chặn (F108, F109)** đều chỉ xảy ra sau khi mất policy store và khôi phục thảm họa. Khi đó khóa an toàn
đang bật nên không skill hay bài học nào được phục vụ, và sản phẩm chưa có lệnh mở khóa. Vì vậy Claude đánh giá chúng không
cản việc bắt đầu SP6, nhưng F108 phải xong trước khi có lệnh mở khóa và trước khi phát hành.

**Hai điểm ảnh hưởng trực tiếp tới số liệu SP6:** Codex không thấy skill có khai khả năng (F123), và mỗi checkout ngừng
thu sau 65.536 sự kiện (F128).

Mọi điểm mới được ghi ở `docs/deferred-work.md`, F107 đến F134. Các điểm agy nêu mà kiểm lại không đúng: dấu `'` trong
đường dẫn làm hỏng việc nối Codex; `brain skill import` dừng khi tên có dấu; tên file khác chữ hoa, thường bị từ chối (đây
là chủ ý, có test).
