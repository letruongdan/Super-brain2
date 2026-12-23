# Ghi chú sửa lỗi: Codex duyệt SP5 bước 1, vòng 3

Codex CLI 0.174.0 duyệt chỉ đọc commit `3a39b683` và **từ chối**: 2 lỗi chặn, 5 lỗi lớn, 4 lỗi nhỏ.

`capture / command proof`: round 3 (area total: 3). Đây là điểm dừng của `.agents/rules/stop-patching-redesign.md`. Việc vá đã ngừng, chủ dự án được hỏi và ngày 2026-12-23 chọn **thiết kế gọn lại**: hook chỉ thu thêm sự kiện lệnh lỗi, cặp đỏ → xanh được suy ra lúc đọc kho, bỏ phần siêu dữ liệu và cách ghi khoảng trống mới ở hook.

## Đối thủ và cách bỏ vấn đề

Không phòng thủ trước kẻ ghi được vào kho: người đó đã có cùng quyền, và cặp không tự xác minh điều gì khi host chưa được xác minh. Thứ cần tránh là nhận nhầm do sự kiện thiếu, chồng nhau hoặc mơ hồ. Hook trở về đúng mã của `main`, nên không còn trạng thái, lần ghi thứ hai hay khóa mới nào. Phần suy ra là hàm thuần, chạy lại được bất kỳ lúc nào.

## Từng phát hiện

| Phát hiện | Bất biến | Đã rà các chỗ cùng loại | Kết quả |
|---|---|---|---|
| T01 | Gửi lại cùng một thông báo phải cho cùng một bản ghi | Quan sát lệnh, quan sát lượt sửa, `config_digest` có sẵn trên `main` | Quan sát đã bỏ. Phần `config_digest` có từ trước SP5: F18 |
| T02 | Định danh thô của phiên không được vào kho dưới dạng nào | Khoảng trống do bộ lọc từ chối, `event_id`, `session_ref` | Nhánh ghi khoảng trống mới đã bỏ. Sự kiện bị từ chối lại chỉ có log tĩnh như `main`: F17 |
| T03 | Phần thêm không được làm mất sự kiện | Đầy outbox, vượt trần bản ghi | Không còn phần thêm |
| T04 | Mọi sự kiện của lệnh phải khớp vào một lần chạy thì lệnh mới làm bằng chứng | Kết quả thừa sau lần bị từ chối, hai sự kiện đầu liền nhau, số sự kiện lẻ, sai `kind` ở một đầu | Sửa: một sự kiện lạc làm lệnh mất mọi cặp trong dãy |
| T05 | Một slot chỉ có một bản ghi dù nhiều tiến trình cùng gửi | Khoảng trống `privacy_rejected` | Đã bỏ cùng T02 |
| T06 | Chữ của lệnh phải là thứ shell thật sự chạy | Dấu `\` ngoài nháy, trong nháy kép, trong đường dẫn chương trình | Sửa: loại mọi dấu `\` |
| T07 | Kết cục phải được nêu bởi đúng một dạng thông báo, không mâu thuẫn | Đạt kèm `error` hoặc `is_interrupt`, trượt kèm `tool_response`, mã 0 trong thông báo trượt, `run_in_background` là 0 | Sửa |
| T08 | Hàm đọc không tin dữ liệu mà hook không thể tạo ra | Siêu dữ liệu quan sát | Không còn siêu dữ liệu để đọc; payload sai kiểu thì không cho cặp và không báo lỗi |
| T09 | Hai sự kiện khác nhau không được chiếm một vị trí | Trùng sequence ở mọi thứ tự đầu vào | Sửa: vị trí trùng coi như thiếu, kết quả không phụ thuộc thứ tự |
| T10 | Tài liệu chỉ nói điều đã chứng minh | Đặc tả §7.1, ghi chú bước 1, docstring của module và của `RedGreenPair` | Sửa |
| T11 | Chi phí đọc tăng tuyến tính theo số sự kiện | Nhiều lần chạy, nhiều lượt sửa, nhiều lệnh đổi thư mục | Sửa: tìm bằng bisect, có test tăng cỡ 8 lần |

## Mất đi so với bản trước

- Không còn so được `cwd` và mã gọi. Thay bằng luật đổi thư mục và luật sự kiện liền nhau.
- Đường dẫn của lượt sửa thường bị bộ lọc che (F19). Cặp nêu rõ điều đó qua `edit_in_checkout`, không coi là đã biết.

## 11 lens trên phần mới

| Lens | Kết quả |
|---|---|
| 1. Sập giữa hai bước | not applicable: hàm thuần, không ghi gì; đường ghi giống hệt `main` |
| 2. Restore | holds: suy ra lại được từ kho đã khôi phục, không có trạng thái dẫn xuất |
| 3. Bản cũ | holds: sự kiện đã lưu trước đây đọc được cùng cách. Checkout bootstrap từ trước cần bootstrap lại mới có sự kiện lệnh lỗi (đặc tả §7.1) |
| 4. Mọi đường | holds: `PostToolUseFailure` đi qua cùng bộ lọc và outbox với các sự kiện khác |
| 5. Đồng thời | fixed here: T04, T05. Lượt sửa trong lúc lệnh chạy, kể cả từ phiên khác, làm mất cặp |
| 6. Danh tính | fixed here: phiên ẩn danh không cho cặp. F15 vẫn mở |
| 7. Không rõ thì từ chối | fixed here: T06, T07, T09. Ngoại lệ có chủ ý: đường dẫn bị che vẫn cho cặp, có đánh dấu |
| 8. Dữ liệu rời máy | holds: không ghi thêm trường nào. Văn bản lỗi của lệnh đi vào kho qua bộ lọc; F16 phải ghép trước |
| 9. Thế giới bên ngoài | holds với giới hạn đã nêu: đường dẫn so theo chữ, thư mục làm việc không được lưu |
| 10. Bằng chứng | holds: 50 đột biến, còn sống một ca tương đương (`bisect_left` thay `bisect_right`, hai loại vị trí không bao giờ trùng). Chỉ trên Linux, host giả lập |
| 11. Tài liệu khớp nhau | fixed here: đặc tả §7.1, ghi chú bước 1, deferred-work F16 tới F19 |

## Đã chạy (Linux)

- 149 test của hai file mới đạt; ruff, mypy và lint-imports đạt.
- `tests/domain`, `tests/adapters`, `tests/architecture` và mọi file test có nhắc tới hook, capture, outbox hoặc bootstrap: 3.413 đạt, 2 trượt. Hai test trượt cũng trượt trên `main` sạch ở máy này: `test_r36_gate_receipt_guards...[aggregate_manifest_artifact_read_oserror]` và `test_doctor_snapshot_groups_and_durability_tier`.
- Windows: bản này chưa chạy.
