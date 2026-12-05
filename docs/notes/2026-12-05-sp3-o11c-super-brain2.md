# O11c · Cửa sổ công việc Super-brain2

**Cửa sổ** · 28/11–04/12/2026, gồm 7 ngày lịch đã kết thúc theo UTC+07. **Nguồn** · Git commit reachable từ `bd4ef4bab7e0066589565de88935e0f97e6d683b`, PR và issue của chính Super-brain2. Dùng ngày committer để nhóm commit. Task cấp dự án được nhận diện bằng PR hoặc issue có hoạt động trong cửa sổ, gộp commit theo PR và không tính commit thành task.

**Độ bao phủ nguồn** · 7/7 ngày, không có ngày trống trong lịch sử Git đã quét. Có 102 non-merge commit, lần lượt 24, 22, 8, 12, 13, 14 và 9 mỗi ngày. Quan sát được 2 PR và 0 issue trong cửa sổ. Số này chỉ phản ánh công việc có vết trong nguồn. Nguồn Git/PR không cho biết những phiên làm việc bỏ dở, lúc người dùng sửa cách làm trong phiên hay agent có bỏ lỡ cơ hội viết skill.

## Mẫu chấm cơ hội

Dùng một mẫu có chủ đích gồm tám commit, chọn để có quy trình nhiều bước, bản sửa có oracle, bản gần trùng, ứng viên quá riêng cho dự án và một lượt chỉnh tài liệu thuần. Một cơ hội được ghi khi diff và dữ liệu đi kèm cho thấy cách xử lý có thể phát biểu thành trình tự có điều kiện vào và kiểm chứng. Ứng viên gần trùng được gộp khi cùng điều kiện vào, thao tác chính và kiểm chứng. Chỉ lưu phần mô tả khái quát của ứng viên có khả năng dùng lại.

| Commit | Dấu vết quan sát | Phân loại |
| --- | --- | --- |
| `03a4efd` | Đo deadline từ lúc tiến trình thực sự được tạo và kiểm fallback trước trần thời gian. | Ứng viên dùng lại |
| `7ebdc7a` | Chuyển fixture quyền sang adapter theo nền tảng để cùng oracle chạy trên nhiều OS. | Ứng viên dùng lại |
| `efbb722` | Kiểm ràng buộc checkout trước khi trả kết quả replay đã lưu. | Ứng viên dùng lại |
| `34ca138` | Ghim định danh vật lý thư mục khi tạo staging và xác minh trước lần ghi. | Ứng viên dùng lại |
| `368de1b` | Mẫu thư mục trong cùng lớp kiểm định danh cha tại lúc tạo. Dùng một ứng viên cho lớp này. | Gần trùng |
| `22d0ef4` | Lọc kết quả CI qua schema và kiểm thời gian trước khi tổng hợp receipt. | Ứng viên dùng lại |
| `c83cef4` | Biện pháp mã hóa phục vụ giới hạn quét và cấu trúc dữ liệu nội bộ cụ thể. | Một ứng viên bị lọc vì nội dung đặc thù |
| `6a84d4a` | Đồng bộ mô tả tài liệu với oracle đã seal, diff không thể hiện quy trình mới. | Không có cơ hội trong mẫu |

**Kết quả mẫu** · 8 đơn vị chấm, 7 cơ hội quan sát, 6 ứng viên duy nhất trước lọc, 1 lượt gần trùng, 1 ứng viên bị lọc, 5 ứng viên có khả năng dùng lại. `missed_opportunities = unknown`. Khả năng dùng lại ở đây là kết quả phân loại từ nội dung. Chưa có lượt áp dụng độc lập chứng minh 5 ứng viên này đã được dùng lại. Không ngoại suy mẫu tám commit thành tổng số cơ hội trong 102 commit hay trong cả tuần.

Các con số đủ để mô tả mẫu nguồn đã duyệt. §19 cần reviewer và chủ dự án quyết định liệu số liệu này đủ cho từng tham số tạm hay cần bổ sung nguồn có quan sát hành vi trong phiên.

Nguồn điều hướng · [Baseline tích hợp](https://github.com/letruongdan/Super-brain2/commit/bd4ef4bab7e0066589565de88935e0f97e6d683b) · [PR #1](https://github.com/letruongdan/Super-brain2/pull/1) · [PR #2](https://github.com/letruongdan/Super-brain2/pull/2)

