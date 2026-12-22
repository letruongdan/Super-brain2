# SP4: kiểm tra hồ sơ review ngoài luồng chủ của daemon (thiết kế ngắn và ghi chú sửa lỗi)

Trạng thái: chờ review độc lập. Chủ dự án đã chọn "thiết kế ngắn rồi sửa luôn" ngày 2026-12-22.

`Claude settings loading / native M2`: khu vực này đã quá mốc dừng ba vòng. Bản này làm tiếp theo quyết định của chủ dự án, và chọn cách **chuyển việc nặng đi chỗ khác** thay vì thêm một lớp chặn.

## Lỗi

Lần chạy M2 native thứ hai (bản `b27a4791`) hỏng vì `prepare_task` trả `deadline_exceeded` ba lần và daemon dừng quá hạn 2 giây. Đo trên máy thật: mỗi giây luồng chủ dựng lại hồ sơ review và băm toàn bộ `claude.exe` (311 MB) nhiều lần, hết khoảng 6 giây. Lỗi chỉ hiện khi có biên lai O9 hợp lệ và tệp chạy thật, nên bộ test với tệp giả vài byte không thấy.

"Đối thủ" ở đây không phải kẻ tấn công mà là kích thước tệp, tốc độ đĩa và trình quét virus: những thứ daemon không điều khiển được.

## Các hướng đã xét

| Hướng | Kết luận |
| --- | --- |
| Chỉ dựng hồ sơ khi có việc | Chưa đủ: một task bị từ chối nằm chờ mãi thì vẫn băm mỗi giây |
| Nhớ kết quả băm theo kích thước và thời gian sửa tệp | Loại: thêm bộ nhớ đệm quyết định quyền, tệp đổi mà giữ nguyên hai giá trị thì bị tin nhầm |
| Nhận việc mà không kiểm tệp chạy, để worker kiểm | Loại: làm yếu chặn hiện có, và mỗi lần Claude tự cập nhật sẽ tốn một lượt quota rồi mới bị từ chối |
| **Kiểm tra ở luồng riêng, chỉ khi có việc, dùng một lần** | Chọn |

## Thiết kế

- `ReviewProfileChecker` (`_daemon_review_profile.py`) chạy tối đa một lượt kiểm tra trên luồng `superbrain-review-profile`: hồ sơ mặc định đầy đủ, gồm cả chạy `--version`, rồi gắn runner với đúng hồ sơ đó.
- Luồng chủ chỉ yêu cầu kiểm tra khi có phiên đã kết thúc đang chờ review, hoặc có job `skill_review` đang xếp hàng. Kết quả dùng cho một lượt (quét rồi chạy job) và bỏ ngay.
- Sau mỗi lượt, nghỉ gấp 10 lần thời gian lượt đó. Task bị từ chối mãi thì tốn khoảng 9 % một lõi, thay vì liên tục. Cái giá: lượt review kế tiếp có thể đợi khoảng một phút với tệp 311 MB.
- Hồ sơ cho công cụ handoff (`prepare_task`, `request_improvement`) được kiểm một lần **trước khi daemon công bố endpoint**. Trước đây việc này xảy ra ở lệnh handoff đầu tiên, trên luồng chủ. Restore dùng lại hồ sơ này; biên lai không nằm trong hai kho được restore.
- Quét và handoff nhận một runner không gắn hồ sơ: không đọc tệp chạy và từ chối mọi lần khởi chạy. `build_default_skill_review_service` gọi trực tiếp mà không truyền runner thì vẫn gắn hồ sơ như cũ.

Trạng thái mới: số thế hệ, cờ đang chạy, mốc nghỉ và một ô kết quả. Tất cả chỉ ở bộ nhớ, không cái nào cấp quyền.

**Không đổi:** mọi kiểm tra ngay trước khi khởi chạy Claude (băm lại tệp chạy, giữ handle, cấu hình, cổng của luồng chủ).

## 1. Invariant

Luồng chủ của daemon đang phục vụ không bao giờ thực hiện việc có thời gian phụ thuộc vào thứ daemon không giới hạn được kích thước hay tốc độ.

## 2. Sibling sweep

| Nơi | Kết quả |
| --- | --- |
| Quét tự động mỗi giây | Sửa: chỉ đọc một dòng SQLite rồi yêu cầu kiểm tra |
| Chuẩn bị job đang xếp hàng (`DaemonReviewWorker.step`) | Sửa: chỉ gọi khi đã có hồ sơ; mã worker không đổi |
| Lệnh handoff đầu tiên sau khởi động | Sửa: kiểm trước khi phục vụ |
| Lệnh handoff đầu tiên sau restore | Sửa: dùng lại hồ sơ lúc khởi động |
| Kết thúc job (`finish_daemon_review_worker_run`) | Ổn: nhận sẵn hồ sơ và runner |
| Cổng của luồng chủ ngay trước khi chạy | Ổn: chỉ đọc kho và policy |
| Runner (băm trước khi chạy, giữ handle) | Ổn: đã ở luồng worker |
| `run_daemon_review_worker_step` | Ổn: đồng bộ, chỉ test gọi, daemon không dùng |
| Kiểm tra layer 2 và doctor (`probe_installed_host_version`) | Chưa sửa: chạy `--version` có hạn giờ. Không băm khi không truyền `expected_sha256`. Có đường chạy trên luồng chủ, ghi là việc còn lại |

## 3. Lens table

| Lens | Kết quả | Lý do |
| --- | --- | --- |
| 1. Crash giữa hai bước bền | không áp dụng | Không thêm bước ghi bền; mất kết quả thì kiểm lại |
| 2. Restore và rollback | sửa ở đây | Restore tăng thế hệ và bỏ kết quả cũ; có test |
| 3. Bản cũ, dữ liệu cũ | không áp dụng | Không đổi schema hay định dạng |
| 4. Mọi đường tới invariant | sửa ở đây | Bảng trên |
| 5. Đồng thời, dừng, cắt | sửa ở đây | Một lượt mỗi lúc; dừng không đợi; luồng không khởi động được thì lần sau thử lại; không gọi callback khi giữ khóa |
| 6. Quyền và danh tính | giữ nguyên | Cổng đầy đủ vẫn chạy trên luồng chủ trước mỗi lần gửi |
| 7. Fail closed | giữ nguyên | Lỗi khi kiểm hoặc chưa có kết quả nghĩa là không nhận, không chạy |
| 8. Dữ liệu ra ngoài | giữ nguyên | Log chỉ ghi mã tĩnh, không ghi nội dung lỗi |
| 9. Thế giới ngoài daemon | giữ nguyên | Tệp chạy đổi sau khi kiểm vẫn bị chặn ở lần kiểm trước khi chạy |
| 10. Bằng chứng | sửa ở đây | Test đi qua daemon thật và đỏ trên mã cũ với `deadline_exceeded`; 11 biến thể phá bản sửa đều bị bắt, bản đối chứng xanh |
| 11. Tài liệu khớp nhau | sửa ở đây | `docs/deferred-work.md` không có câu nào nói quét chạy hồ sơ trên luồng chủ |

## Giới hạn cần biết

- Luồng kiểm tra không được đợi khi dừng: băm không ngắt được, và đợi nó sẽ làm dừng quá hạn. Luồng này chỉ đọc, ngoài các tệp cấu hình O9 đặt tên theo nội dung, có thể được ghi ngay sau khi dừng.
- Biên lai O9 cài **sau** khi daemon khởi động: review tự động dùng được ngay, còn `request_improvement` cần khởi động lại daemon. Trước đây cũng vậy nếu đã có một lệnh handoff.
- Khởi động lâu hơn thời gian một lần băm tệp chạy (đo được khoảng 1,2 giây với 311 MB), chỉ khi có biên lai.
- Một lượt kiểm vẫn băm tệp nhiều lần. Gộp lại phải sửa mã niêm phong hồ sơ, nên để riêng.
- Bản dựng đổi, nên phải chạy lại O9 rồi M2 trên máy thật. Trước đó chưa có bằng chứng native cho bản sửa.
