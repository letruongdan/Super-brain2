# SP6: xem skill agent viết và cho dùng ở mọi repo (F194)

Trước đây đưa một skill của agent ra ngoài repo gốc đòi một file JSON làm tay, và không lệnh nào liệt kê skill đó.

**Invariant.** Mọi skill mà brain đưa cho agent thì chủ phải thấy được, chia sẻ được và gỡ được bằng lệnh bình thường; chữ ký luôn phủ đúng những byte đã hiện.

**Cách làm.** `application/skill_sharing.py` chỉ đọc: soạn manifest thăng hạng, toàn văn file và lý do bị từ chối. Việc ký và ghi đi qua đường có sẵn `/v2/operator/proposal/approve`, nên không có đường ghi mới, trạng thái mới hay thay đổi kho. `brain skill remove` tìm thêm trong skill của agent.

**Đổi một test cũ.** `test_only_an_imported_skill_is_listed_and_can_be_removed_here` khẳng định skill của agent không gỡ được. Nếu giữ thì chia sẻ xong không rút lại được, nên test chỉ còn phần mã không tồn tại; phần còn lại thay bằng `test_skill_sharing.py`.

**Sibling sweep.**

| Nơi | Kết quả |
|---|---|
| `brain skill list`, `share`, `remove` | sửa ở đây |
| `brain skill publish` | đọc skill phạm vi owner, chạy được ngay sau khi chia sẻ (có test) |
| `brain review approve --promotion-file` | giữ nguyên, cùng một manifest |
| `brain recover` | đã liệt kê cả hai phạm vi từ trước |
| Skill nhập từ ngoài | đã ở phạm vi owner; `share` trả `not_found` |
| Agent qua MCP | không có tool nào gọi được đường này; `OPERATOR_PATHS` đòi profile của chủ |

**Lens.**

| Lens | Kết luận |
|---|---|
| 1 Dừng giữa hai bước | not applicable: phần mới chỉ đọc; ghi vẫn là một bước của đường duyệt cũ |
| 2 Restore | holds: gỡ ghi ở policy store; manifest có `revision_epoch` |
| 3 Bản cũ | not applicable: không đổi kho; bản cũ không biết đường mới thì trả lỗi |
| 4 Mọi đường tới cùng luật | holds: xem bảng trên; lúc ghi kiểm tra lại tất cả |
| 5 Chạy đồng thời | holds: skill đổi giữa lúc xem và lúc ký thì digest hoặc head không khớp, đường duyệt từ chối |
| 6 Quyền | holds: chữ ký phủ ref đầy đủ, digest từng file và repo nguồn |
| 7 Giá trị lạ | holds: thiếu hay thừa trường, sai kiểu đều `invalid_input`; khóa sau thảm họa, repo tắt, skill chưa dùng đều bị từ chối |
| 8 Cái gì đi ra ngoài | holds: toàn văn chỉ về terminal của chủ; log không có nội dung |
| 9 Thế giới bên ngoài | holds: dòng của file được in sau `|` nên không giả được tiêu đề |
| 10 Bằng chứng | holds: mỗi lần từ chối có cặp đạt; một test chạy daemon thật, hai công cụ, hai repo |
| 11 Tài liệu | fixed here: đặc tả 8.7 và 11.3, hai runbook, F194 |

Vùng `skill sharing`: round 0.
