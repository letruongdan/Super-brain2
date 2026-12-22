# SP4 · Báo cáo đóng và bàn giao SP5 (2026-12-22)

**Kết quả:** SP4 đã nằm trên `main` tại `dff0b8cd`. O9 đạt 7/7, M2 thật đạt cả 5 tiêu chí, CI đạt trên Windows và Ubuntu với Python 3.11 và 3.14. Bằng chứng, giới hạn và kết luận duyệt: [hồ sơ ký](../notes/2026-12-22-sp4-6-final-signoff.md).

**Trạng thái ký:** chủ dự án đã ký ngày 2026-12-22, xem [mục 6 của hồ sơ ký](../notes/2026-12-22-sp4-6-final-signoff.md).

## 1. Các bước của kế hoạch đóng

| Bước | Kết quả |
|---|---|
| 1. Chuẩn bị task thật, oracle, phân loại CI cũ | Xong |
| 2. Khóa candidate | C là `dff0b8cd` |
| 3A. M2 trên hai checkout thật | Đạt ở lượt thứ sáu |
| 3B. Gate Windows hai bản Python | Đạt trên máy CI (11 phần mỗi bản). **Lệch kế hoạch:** kế hoạch đòi chạy trên máy local. Chủ dự án đã chấp nhận, xem mục 6 của hồ sơ ký |
| 3C. CI trên PR | PR #12, 30/30 |
| 4. Duyệt độc lập và ký | Xem hồ sơ ký |
| 5. Ghép và kiểm sau ghép | PR #4, #5, #6, #7, #8, #9, #11 (gồm #10), #12 đã ghép; #8 bỏ macOS khỏi CI của PR. Đến 20:01 (giờ Việt Nam): 11/11 phần test Windows đạt trên mỗi bản Python; Ubuntu trượt đúng 1 bài đo thời gian (181 ms so với mốc 100 ms, Python 3.14, mục B7), cùng cây mã đã đạt trong CI của PR #12; macOS mới xong 1/6 phần (đạt), 3 phần bị hủy vì GitHub không cấp được máy. |

## 2. Sáu lượt M2 thật

| Lượt | Bản | Kết quả | Nguyên nhân và cách xử lý |
|---|---|---|---|
| 1 | `b27a4791` | Trượt | Quyền thư mục của bản sao repo; sửa trên bản sao |
| 2 | `b27a4791` | Trượt | Kiểm hồ sơ review chiếm luồng chính khoảng 6 giây; sửa ở PR #7 |
| 3 | `bcf46bce` | Trượt tiêu chí 5 | Kịch bản không có lỗi thật để rút skill; sửa ở PR #9 |
| 4 | `4e7f6c85` | Trượt tiêu chí 5 | Nhiều khả năng do bộ lọc bí mật loại code thường (nội dung skill không được lưu); sửa ở PR #11 |
| 5 | `5f372f2e` | Đạt | Lượt duyệt sau đó tìm ra bộ lọc quá lỏng; sửa ở PR #12 |
| 6 | `dff0b8cd` | Đạt | Bản nghiệm thu |

## 3. Bàn giao cho SP5

- **Điểm xuất phát:** tạo nhánh từ `main` tại `dff0b8cd` hoặc mới hơn. Các nhánh chuẩn bị SP5 cũ phải ghép `main` trước, nếu không sẽ trượt bước kiểm niêm phong.
- **Phiên bản kho:** `brain.db` v14, `policy.db` v11. Không sửa migration đã phát hành, chỉ thêm mới.
- **API và điểm nối:** [bàn giao SP4-6, mục 6](../notes/2026-12-07-sp4-6-acceptance-handover.md) vẫn đúng: `request_improvement(job_kind="skill_review")`, `degraded_codes` và `SkillReviewSeam` của `prepare_task`, `SKILL_PROMOTE`.
- **Host review:** chỉ Claude Code trên Windows, bằng tài khoản mặc định. Codex chỉ là client MCP. Biên nhận O9 gắn với đúng commit và hết hạn sau 7 ngày, nên mỗi bản muốn chạy review thật cần một lượt O9 mới.
- **Skill có code:** bộ lọc skill cho qua code thường. Dòng nào chứa `pass`, `secret`, `token`, `key`, `auth`... thì giữ quy tắc cũ, nên khoảng 27% đoạn tài liệu 12 dòng vẫn bị chặn nhầm.
- **Niêm phong:** sửa file trong `tests`, `scripts` hoặc `.github` thì phải niêm phong lại và chủ dự án duyệt đổi biến CI. Cả repo dùng chung một biến, nên ghép SP5, SP6 và SP7 lần lượt từng nhánh.

**Việc cũ cần xem trước khi SP5 dùng tới:** C8 (M2 chưa đi qua hook), B4 (chạy cả bộ test bằng một lệnh dưới 300 giây), E4 (`find_host_executable` và thư mục junction). Danh sách đầy đủ: [deferred-work](../deferred-work.md).

**Bước đầu của SP5:** [kế hoạch song song SP5](../superpowers/plans/2026-12-06-sp5-parallel-work.md), ba luồng A, B và C.
