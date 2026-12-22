# SP4 · Biên bản các lượt duyệt độc lập cuối (2026-12-22)

Mỗi lượt do một tác tử Claude riêng làm, chỉ đọc, không tham gia viết mã. Đây là bản tóm tắt; nguyên văn báo cáo không được lưu trong repo.

## 1. Bằng chứng trên `5f372f2e` (khoảng 18:30, giờ Việt Nam)

**Phạm vi:** biên nhận O9 và M2, seal, CI, nguồn gốc task. **Kết luận:** chấp nhận, có góp ý.

- CI trên `main` còn đỏ ở một bài 100 ms trên Ubuntu 3.11. Đã sửa ở PR #12.
- Ghi chú nói sự kiện `sed` của M2 bị bộ lọc phiên che là sai: script ghi thẳng vào kho. Đã đính chính, theo dõi ở C8.
- Biên nhận không ghi worktree và wrapper; `served_events` luôn bằng 0. Đã nêu trong hồ sơ ký.

## 2. Mã trên `5f372f2e` (khoảng 18:35)

**Phạm vi:** `src`, đường vào sản phẩm, 11 lens. **Kết luận:** yêu cầu sửa.

- Chặn ghép: bộ lọc skill lưu bí mật đứng sau tên như `DB_PASSWORD=`. Sửa ở PR #12.
- Nhỏ: số chia nhóm chưa được công bố (đã ghi vào thiết kế); `ReviewProfileChecker` thử lại quá nhanh (C9).
- Phần còn lại được chấp nhận, gồm phần mở tiến trình review đã thiết kế lại.

## 3. Bản sửa `f68511f` (khoảng 18:43)

**Kết luận:** chấp nhận, có góp ý. Cơ chế khớp trên 29.247 ca ngẫu nhiên. Các tên `API_KEYS`, `ACCESS_KEY`, `MYTOKEN` còn sót, nên chủ dự án chọn danh sách rộng hơn. Bài đo thời gian không bắt được trường hợp chờ có giới hạn; đã siết.

## 4. Bản sửa `0f90f9d` (khoảng 19:00)

**Kết luận:** chấp nhận, không có lỗi chặn. 43.250 dòng có tên nhạy cảm cho kết quả giống quy tắc cũ; 81.888 dòng khác giống `5f372f2e`. Bốn góp ý về tài liệu, đã sửa. **Không kiểm:** cả bộ test, CI, bảng tỉ lệ lọt.

## 5. Hồ sơ ký trên `dff0b8cd` (khoảng 20:05)

**Phạm vi:** hồ sơ ký, báo cáo đóng, hai biên nhận, ledger, danh sách việc hoãn. **Kết luận:** chấp nhận, có góp ý.

- Không thấy SHA, digest, số đếm hay giá trị biên nhận nào sai. Tree của merge ref trong CI trùng với `dff0b8cd`. Build digest của O9 khớp commit và khớp biên nhận M2.
- Hai điểm lệch kế hoạch cần chủ dự án chấp nhận: gate Windows chạy trên máy CI thay cho máy local, và ký khi chưa có lượt macOS xanh.
- Các góp ý còn lại là câu chữ và nguồn dẫn, đã sửa.
- **Không kiểm được:** file artifact của CI, test trên Windows, bằng chứng thô của M2.
