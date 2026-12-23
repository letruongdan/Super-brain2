# Ghi chú sửa lỗi: Codex duyệt SP5 bước 1, vòng 2

Codex CLI 0.174.0 duyệt chỉ đọc commit `6245cfb0` và **từ chối**: 1 lỗi chặn, 7 lỗi lớn, 2 lỗi nhỏ. Các câu trong ghi chú vòng 1 trái với bảng dưới đây được thay bằng bảng này.

`capture / command proof`: round 2 (area total: 2). Nếu lượt duyệt sau còn lỗi trong khu vực này thì dừng, chủ dự án chọn hướng.

## Cách sửa: thu hẹp, không thêm ngoại lệ

- **Quan sát tách khỏi sự kiện.** Hook ghi bản có quan sát; bị từ chối thì ghi bản như hook cũ. Một cơ chế này đóng cả R01 và R06. Không thêm trạng thái trên đĩa.
- **Đọc các lần chạy từ đầu dãy, dừng ở lần đầu không rõ kết cục**, thay cho cửa sổ trượt bốn sự kiện.
- **Danh sách chương trình kiểm tra** và tham số viết thẳng, thay cho danh sách ký tự.

## Từng phát hiện

| Phát hiện | Bất biến | Đã rà các chỗ cùng loại | Kết quả |
|---|---|---|---|
| R01 | Slot do bản hook trước giữ phải hoàn tất được sau khi nâng cấp, và thông báo khác thật vẫn bị từ chối | Slot chưa có frame, frame đã ghi, thông báo khác nội dung. Hạ cấp hook sau khi bản mới đã giữ slot: vẫn xung đột, chấp nhận | Sửa, có test dựng slot như hook cũ |
| R02 | Trạng thái được báo phải là của chính chương trình kiểm tra | `time coproc`, `@args`, ký tự đại diện, `~`, `-not`, biến môi trường đứng trước, `bash -c`, nháy đơn, nháy hở | Sửa |
| R03 | Mọi sự kiện làm bằng chứng cùng phiên phải có phiên thật | Lệnh (ổn từ vòng 1), lượt sửa | Sửa: không có phiên thì không có `source_edit` |
| R04 | Hai lần chạy phải khác nhau, có thứ tự, không có lần nào khác có thể đang chạy | Lần chạy bao ngoài, kết quả muộn không có sự kiện đầu, trùng mã gọi, chạy nền, bị từ chối | Sửa |
| R05 | Tài liệu phải nói đúng điều đường dẫn chứng minh | `cwd` nay so nguyên văn, không gộp hoa thường; ký tự điều khiển bị loại | Sửa phần `cwd` và ký tự lạ. Phần link và thư mục phân biệt hoa thường được ghi rõ là giới hạn: đọc đĩa trong hook sẽ mở lại F01 |
| R06 | Phần thêm không được làm mất sự kiện | Vượt trần bản ghi, mã phiên trùng chữ trong quan sát | Sửa, có test cho cả hai |
| R07 | Kênh mới không lưu bí mật; sự kiện bị từ chối không được biến mất không dấu vết | Bộ lọc dùng chung; mọi thông báo gốc của host bị bộ lọc từ chối | Phần mất dấu: sửa bằng CaptureGap `privacy_rejected`; còn thông báo trên 1 MiB (F17). Phần bí mật: chủ dự án chọn sửa ở PR riêng, ghép trước PR này (F16) |
| R08 | Bằng chứng đã lưu phải đủ trường, đúng kiểu, không mâu thuẫn | Kiểu của năm trường kết quả, `run_in_background` chỉ có ở một đầu hoặc bằng 0, thiếu `exit_code`, digest rỗng, lượt sửa có phiên bản lạ trong lúc chạy | Sửa |
| R09 | Quan sát phải mô tả đúng nội dung được lưu | Lệnh và lượt sửa đều đọc cùng payload được lưu | Sửa |
| R10 | Ghi chú chỉ nói điều đã chứng minh | Ghi chú bước 1, đặc tả §7.1 | Sửa |

**Test cũ đã đổi:** `test_r4_finding3_hook_session_sanitization_and_minimal_imports` từng đòi không có bản ghi nào khi bộ lọc từ chối. Nay nó đòi đúng một CaptureGap `privacy_rejected` cho mỗi sự kiện. Phần kiểm không lộ bí mật giữ nguyên.

## 11 lens trên phần mới

| Lens | Kết quả |
|---|---|
| 1. Sập giữa hai bước | fixed here: R01. Lượt ghi thứ hai chỉ chạy khi lượt đầu bị từ chối trước khi ghi gì |
| 2. Restore | holds: khôi phục outbox cũ rồi gửi lại cũng đi qua đường của R01; không thêm trạng thái bền |
| 3. Bản cũ | fixed here: R01. Hạ cấp hook là giới hạn đã nêu |
| 4. Mọi đường | fixed here: R06, R09. Đường không phải thông báo gốc của host không đổi |
| 5. Đồng thời | fixed here: R04. Lượt ghi thứ hai dùng cùng hạn chót |
| 6. Danh tính | fixed here: R03, R04. F15 vẫn mở |
| 7. Không rõ thì từ chối | fixed here: R02, R08 |
| 8. Dữ liệu rời máy | CaptureGap mới không mang nội dung. F16 còn mở, là điều kiện để ghép PR này |
| 9. Thế giới bên ngoài | holds với giới hạn R05 |
| 10. Bằng chứng | holds: 40 đột biến, hai ca sống sót lượt đầu đã có thêm test và đều bị phát hiện. Chỉ trên Linux, host giả lập |
| 11. Tài liệu khớp nhau | fixed here: đặc tả §7.1, ghi chú bước 1, deferred-work |

## Đã chạy (Linux)

- 118 test của hai file mới đạt; ruff, mypy đạt.
- `tests/domain`, `tests/adapters`, `tests/architecture` và 130 file có nhắc tới hook, capture, outbox hoặc bootstrap. Hai test trượt cũng trượt trên `main` sạch ở máy này: `test_r36_gate_receipt_guards...[aggregate_manifest_artifact_read_oserror]` và `test_doctor_snapshot_groups_and_durability_tier`.
- Windows: bản này chưa chạy. Ở bản trước, test đi qua kho trượt trên máy của chủ dự án vì quyền thư mục `AppData`, không phải vì mã.
