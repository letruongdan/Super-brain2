# SP5 bước 4 phần 2: hiện "lệnh lỗi, sửa, chạy đạt" cho chủ, ghi chú tự kiểm

- **Chủ dự án chọn (2026-12-23):** hệ thống hiện bằng chứng, chủ vẫn ký từng bài. Không tự xác minh, không tự kích hoạt.
- **Phạm vi:** dữ kiện mới của hook, `domain/lessons/observed_fixes.py`, `storage/_lesson_work.py`, mục `observed_fixes` trong `brain lesson show`, khi xin ký `confirm` và trên trang duyệt bằng passkey; F17, F18, F19, F20, F21.
- **Không gồm:** proof `tool_observed` (F15), nối phiên của hook với task (F33, PR riêng).
- **Vòng:** xem ghi chú sửa [vòng 1](2026-12-23-sp5-step4b-review-r1-fix-note.md), [vòng 2](2026-12-23-sp5-step4b-review-r2-fix-note.md) và [vòng 3](2026-12-23-sp5-step4b-review-r3-fix-note.md). Khu vực cũ `capture / command proof` đã dừng ở vòng 4; phần viết lại này nhỏ hơn: không kết luận, không lưu trạng thái, không đọc cú pháp shell.

## Đối thủ và điều được tin

- Chống: nhầm lẫn (ghép sai kết quả với lần gọi, sai thư mục, sai phiên), và câu chữ khiến chủ tưởng là đã chứng minh.
- Không chống agent cố ý tạo cặp giả: nó chạy được mọi lệnh trên máy của chủ. Vì vậy cặp chỉ để tham khảo và nằm ngoài chữ ký.

## Thiết kế

- **Hook ghi ba dữ kiện** mà bộ lọc riêng tư sẽ che: `call_ref`, `cwd_ref` (digest có kèm mã phiên) và `edit_inside`. Chỉ cho Claude Code, chỉ với lệnh shell và lượt sửa file, chỉ khi có mã phiên.
- **Tìm cặp lúc đọc.** Không có bảng, cờ hay job mới. Một cặp là: lệnh báo `Exit code N`, rồi ít nhất một lượt sửa trong checkout, rồi lần chạy *kế tiếp* của đúng lệnh đó, cùng shell, thư mục và phiên, và đạt.
- **Không phân tích cú pháp lệnh.** Một ống lệnh hay `|| true` có thể che lỗi nên không bao giờ là lần đỏ. Lần xanh của cùng chuỗi lệnh đó đã từng đỏ, nên không phải do bị che theo cùng cách.
- **Phạm vi đọc:** checkout của task, từ lúc task bắt đầu tới lần gửi cuối của phiên đã gửi bài; nhiều nhất 3 báo cáo mới nhất, mỗi báo cáo 400 thông báo, tổng khoảng 16 MiB. Mỗi báo cáo là một đoạn riêng, không ghép cặp qua hai đoạn. Thông báo có trong kho mà không được đọc trong đoạn thì tính là khoảng trống.
- **Đọc lỗi** thì ghi log và báo `unavailable`; quyết định của chủ không bị chặn.
- **F17:** thông báo của host bị từ chối để lại CaptureGap `privacy_rejected` ở số trống kế tiếp. Sự kiện gửi thẳng theo định dạng của brain thì không ghi, vì số bị bỏ đã là chỗ hổng. Dùng lại đường ghi khoảng trống khi quá hạn, không thêm trạng thái.
- **F18:** thông báo gửi lại được so theo điều host gửi; `source_metadata` (điều hook quan sát lúc nhận) không tham gia. Daemon vốn đã so như vậy.
- **F20:** khoảng trống của thông báo bị từ chối không giữ `event_id`; khoảng trống do quá hạn không giữ `event_id` có chứa mã phiên thô.

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | Đạt. Phần hiện chỉ đọc. Khoảng trống dùng đường ghi có sẵn: giữ slot trước, công bố sau; gửi lại cho cùng kết quả (có test) |
| 2. Restore | Đạt. Không thêm trạng thái. Sau restore về trước, sự kiện không còn thì cặp không hiện |
| 3. Binary và dữ liệu cũ | Không đổi schema. Sự kiện cũ không có `call_ref` nên không tạo cặp. Binding của bản trước vẫn được nhận khi cài đặt không đổi (có test); cài đặt đổi đúng lúc nâng cấp thì bị từ chối như trước. Binary cũ đọc binding mới sẽ từ chối bản gửi lại, không ghi đè |
| 4. Mọi đường | Sửa ở đây. Trên đường host: từ chối bởi bộ lọc, mã phiên thô, quá lớn đều để lại khoảng trống. Loại sự kiện brain không thu thì không. Thông báo quá 2 MiB hay không đọc được vẫn chỉ có log tĩnh |
| 5. Đồng thời | Đạt với giới hạn. Hai hook chạy song song không làm mất khoảng trống. Đọc trên luồng chủ có trần; 100 000 dòng khớp mất khoảng 0,3 giây với một báo cáo, 0,9 giây với ba. Một lượt sửa xảy ra trong lúc lệnh đang chạy không được tính |
| 6. Quyền và danh tính | Đạt. Chỉ đọc task và lần gửi của đúng chủ. Dữ kiện do client gửi nên không cấp quyền gì |
| 7. Giới hạn và điều chưa biết | Đạt. Kết quả có trường lạ, thiếu mã thoát, thiếu phiên, hay lần chạy không có kết quả đều không tạo cặp. Khoảng trống hay nội dung đã hết hạn trong khoảng thì `may_be_incomplete`. Lệnh bị che một phần thì `command_partly_hidden` |
| 8. Điều gì đã ra ngoài | Đạt. Dữ kiện là digest và đúng/sai, không có đường dẫn hay mã gốc. Lượt rà soát skill không gửi `source_metadata`. Cặp chỉ ra kênh của CLI chủ |
| 9. Bên ngoài daemon | Đạt. `edit_inside` dùng lại phép kiểm checkout có sẵn, xét lúc hook chạy |
| 10. Bằng chứng | Test đi từ hook thật qua hàng đợi, dịch vụ nhận và kho tới `brain lesson show` và thông điệp ký; host được giả lập theo khảo sát 2.1.353. 13 đột biến ở bản đầu đều bị test bắt (một cái cần thêm test). Chưa chạy với Claude Code thật; việc đó ở bước 5 |
| 11. Tài liệu | Đặc tả 7.1 và 8.2, việc hoãn F15, F17 tới F21, F33 |

## Giới hạn

- Hai phiên cùng làm trong một checkout: cặp của phiên kia có thể hiện, vì F33 chưa cho biết phiên nào thuộc task. Sau F33 nên lọc theo phiên của task.
- Cặp không chứng minh lượt sửa làm lệnh chạy đạt, hay lệnh đó kiểm đúng điều bài học nói. Câu này đi kèm dữ liệu.
- Bộ lọc có thể che đường dẫn file đã sửa; khi đó hiện `[redacted]`.
- Nếu Claude Code đổi hình dạng kết quả lệnh thì cặp biến mất chứ không sai.
