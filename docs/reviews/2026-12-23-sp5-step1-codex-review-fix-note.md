# Ghi chú sửa lỗi: Codex duyệt SP5 bước 1, lượt 1

Codex CLI 0.174.0 duyệt chỉ đọc commit `8706a7f7` và **từ chối**, với 3 lỗi chặn, 7 lỗi lớn, 2 lỗi nhỏ. Kết quả: 10 phát hiện đã sửa, F10 hoãn hai phần có từ trước SP5, F12 sửa bằng test và bằng cách viết lại ghi chú.

`capture / command proof`: round 1 (area total: 1). Lượt sửa này bớt trạng thái: bỏ `source_snapshot.py`, hạn thời gian và khoảng dự trữ trong hook. Không thêm marker, guard hay registry.

## Thiết kế thay thế

- **Bỏ digest bằng git** (F01, F03, F07, F08, F09). Bằng chứng mã nguồn đổi là lượt Edit hoặc Write mà hook đã thu.
- **Quan sát là hàm thuần của thông báo.** Không đọc đĩa, không đồng hồ, không tiến trình con.
- **Một cặp là bốn sự kiện liền nhau của cùng lệnh** (F04), thay cho bảng theo dõi lần chạy đang mở.
- **Ngữ pháp lệnh là danh sách cho phép** (F06), thay cho danh sách cấm.

## Từng phát hiện

| Phát hiện | Bất biến | Đã rà các chỗ cùng loại | Kết quả |
|---|---|---|---|
| F01 | Gửi lại một thông báo phải hoàn tất được slot đã giữ, không phụ thuộc trạng thái bên ngoài | `cwd` trước đây qua `realpath`, nay so theo chữ; `recorded_at`, `event_id`, `sequence` lấy lại từ binding (ổn từ trước); đường gap dự phòng không đổi | Sửa. Test giữ slot, chết trước khi ghi frame, đổi checkout, gửi lại hai lần; thông báo khác nội dung vẫn bị từ chối |
| F02 | Danh tính của lần gọi phải còn phân biệt được sau mọi bước lọc | `session_ref` và `cwd_digest` vốn là digest; nguyên văn lệnh bị che thì bị loại | Sửa bằng `call_digest`. Test qua bộ lọc thật |
| F03 | Quan sát không được chạy chương trình khác | Hook không còn gọi tiến trình con nào | Hết do bỏ digest |
| F04 | Giữa hai lần chạy của một cặp không có lần chạy nào khác của lệnh đó | Chạy nền, bị từ chối, thiếu mã gọi, chồng nhau, kết quả đến muộn, sự kiện lặp, phiên bản quan sát lạ | Sửa, mỗi ca một test |
| F05 | Muốn nói cùng phiên thì phải có mã phiên thật | Phiên thiếu, rỗng, `null`; phiên tên `anonymous` chỉ làm mất cặp, không tạo cặp | Sửa: không có phiên thì `call_digest` là `null` |
| F06 | Trạng thái host báo phải là của chính lệnh | `time !`, ngoặc, `@()`, biến, `coproc`, dấu nháy cong | Sửa |
| F07 | Bằng chứng đổi mã nguồn phải nói về nội dung, không về index của git | Không còn đọc index | Hết do bỏ digest |
| F08 | Phần phụ không được làm mất sự kiện hay thời gian ghi bền | `tool_name` không băm được từng làm mất sự kiện; các trường khác đều kiểm kiểu trước | Sửa, có test |
| F09 | Không đọc nội dung ngoài checkout | Hook không đọc file nào của checkout | Hết do bỏ digest |
| F10 | Kênh mới không được lưu bí mật nhận ra được; sự kiện không ghi được thì phải để lại dấu | Lệnh và `stdout` của `PreToolUse`, `PostToolUse` có cùng lỗ hổng trên `main` | **Hoãn**, F16 và F17 trong deferred-work. Bộ lọc dùng chung với phần skill, cần chủ dự án quyết. Mất một sự kiện của cặp không tạo được cặp sai, vì cặp cần đủ bốn sự kiện liền nhau |
| F11 | Quan sát đã lưu phải đủ mọi trường mới được dùng | Phiên bản kiểu bool, lần đạt có mã thoát, kết quả thiếu trường | Sửa. Giữ việc nhận `Exit code 1` không có xuống dòng: host cắt ở khoảng 10.000 ký tự, nên một chuỗi ngắn như vậy không phải là bị cắt |
| F12 | Ghi chú chỉ nói điều test đã chứng minh | Ghi chú bước 1 viết lại, thêm phần chưa chạy | Sửa |

## 11 lens trên phần mới

| Lens | Kết quả |
|---|---|
| 1. Sập giữa hai bước | fixed here: F01 |
| 2. Restore | not applicable: không thêm trạng thái bền |
| 3. Bản cũ | holds: khóa thêm trong `source_metadata`, có `version` và kiểm chặt; bản quan sát có digest của commit `8706a7f7` chưa từng phát hành |
| 4. Mọi đường | fixed here: F04; sự kiện của lệnh luôn vào chuỗi, kể cả khi quan sát hỏng, nên nó cắt cặp thay vì bị bỏ qua |
| 5. Đồng thời, hạn chót | fixed here: F08; không còn việc nào có thể treo |
| 6. Danh tính | fixed here: F02, F05; F15 vẫn mở |
| 7. Không rõ thì từ chối | fixed here: F06, F11 |
| 8. Dữ liệu rời máy | holds cho phần mới: chỉ thêm digest và trường tĩnh. F16 vẫn mở |
| 9. Thế giới bên ngoài | fixed here: F03, F07, F09. Sửa ngoài Edit và Write làm mất cặp, không tạo cặp sai |
| 10. Bằng chứng | holds: 27 đột biến, ba ca sống sót lượt đầu đã có thêm test và đều bị phát hiện. Chỉ chạy trên Linux, host giả lập |
| 11. Tài liệu khớp nhau | fixed here: đặc tả §7.1 và §8.2, ghi chú bước 1, deferred-work |

## Đã chạy (Linux, Python trong `.venv`)

- 87 test của hai file mới đạt; ruff, mypy, lint-imports đạt.
- `tests/domain`, `tests/adapters`, `tests/architecture` và 77 file có nhắc tới hook hoặc bootstrap: hai lần trượt. `test_r36_gate_receipt_guards...[aggregate_manifest_artifact_read_oserror]` cũng trượt trên `main` sạch ở máy này. `test_tls_expiring_health_uses_clock_and_no_io` trượt một lần khi bốn nhóm test chạy song song, đạt khi chạy lại riêng; nguyên nhân chưa rõ.
- Độ trễ hook, trung vị 15 lượt: 201 ms, so với 302 ms của bản có digest và 221 ms của `main`.
- Chưa chạy trên Windows.
