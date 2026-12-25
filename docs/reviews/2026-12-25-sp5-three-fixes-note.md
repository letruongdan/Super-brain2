# Ba lỗi SP5 sửa trước SP6: F123, F109, F128

Chủ dự án chọn ngày 2026-12-25 11:58 (+07): "Sửa 3 lỗi trước rồi sang SP6". Hai trong ba khu vực đã qua mốc dừng; lựa chọn đó là quyết định của chủ dự án cho đúng ba lỗi này. Nguồn: [rà soát lại SP5](2026-12-25-sp5-full-review.md).

Số lượt: `skill selection / lens 4`: round 1 (area total: 2). `lesson decisions / lens 4`: đã qua mốc dừng (area total: 6). `capture delivery / lens 7`: đã qua mốc dừng (area total: 5).

## F123: Codex không thấy skill có khai khả năng

1. **Quy tắc bị vi phạm.** Mỗi tên công cụ mà brain cấp credential phải có mặt trong mọi bảng tra theo tên đó.
2. **Sửa.** Thêm `codex` vào bảng khả năng. Giữ `codex-cli` vì các credential và test cũ dùng tên đó.
3. **Đã rà chỗ tương tự.** `harness_capabilities_for` được gọi ở `_skills_delivery.py` và `_skill_promotion_operator.py`, cả hai dùng chung bảng này. Các bảng khác theo tên công cụ (`bootstrap`, `host_version`, `hook_session`, `_layer2_live`, `_profile_config_checks`) đã dùng `codex`. Test mới đi qua lệnh nối thật cho mọi công cụ mà lệnh đó nhận, nên thêm công cụ ở SP7 mà quên bảng thì test hỏng.

## F109: ký kích hoạt bài học khi khóa khôi phục đang bật

1. **Quy tắc bị vi phạm.** Không gì được chuyển sang `active` khi danh sách thu hồi để so có thể đang thiếu.
2. **Sửa.** Mọi quyết định có kết quả là `active` bị từ chối với `policy_unavailable` khi khóa bật, ở chỗ đang từ chối vì bài hỏng. Kiểm cả lúc xem, lúc xin thông điệp ký và lúc ghi, trước khi tiêu chữ ký. Thu hồi, tạm dừng và các quyết định không kích hoạt vẫn làm được. Bài chuyển sang chờ khi khóa bật thì phải ký thêm một lần nữa mới `active`, và lần đó được so lại.
3. **Đã rà chỗ tương tự.** Bài học chỉ thành `active` qua `LessonDecisions`; `domain/lessons` không có người gọi nào khác. Nhập skill và đưa skill ra dùng chung đã từ chối khi khóa bật. Việc phục vụ bài học và skill đã dừng khi khóa bật.
4. **Còn mở.** Chưa có lệnh mở khóa (F108). Khi khóa đang bật, chủ dự án thấy lỗi `policy_locked` và chưa tự gỡ được. F107 không đổi.

## F128: ngừng thu sự kiện sau 65.536 sự kiện

1. **Quy tắc bị vi phạm.** Giới hạn của bộ nhớ chống trùng chỉ được giới hạn khả năng nhận ra bản lặp, không được chặn việc ghi sự kiện mới khi các sự kiện cũ đã chuyển xong.
2. **Sửa.** Khi đủ giới hạn, khóa mới thay chỗ khóa cũ nhất **trong cùng bucket** mà brain đã nhận sự kiện. Vẫn chỉ một lần ghi bucket, không thêm file, cờ hay việc dọn dẹp. Ghi gap dự phòng giữ chỗ theo cùng cách.
3. **Không bị thay chỗ:** sự kiện chưa chuyển, và slot có gap mà sự kiện còn có thể tới. Nếu bucket chỉ có các loại đó thì vẫn từ chối như trước, và gap vẫn được ghi.
4. **Crash.** Dừng giữa lúc ghi cursor và ghi bucket: lượt sau phục hồi khóa đang chờ và đếm lại từ đĩa. Số khóa có thể vượt giới hạn 1 mỗi lần crash như vậy; mỗi file bucket vẫn có giới hạn byte riêng.
5. **Đo.** Kho giả có đủ 65.536 khóa đã chuyển, 217 đến 296 khóa mỗi bucket, bucket lớn nhất 62 KB. Ghi thêm 3.000 sự kiện: không lần nào bị từ chối, p50 5,5 ms, p99 9,5 ms trên Linux; số khóa cuối vẫn đúng 65.536.
6. **Đổi hành vi, có chủ ý.** Bản lặp của một sự kiện đã rời cửa sổ (khoảng 65.536 sự kiện sau) được ghi thành sự kiện mới. Số thứ tự cũ không được cấp lại. Slot đã chuyển vẫn được nhận ra nhờ sổ xác nhận, nên gap dự phòng không ghi đè lên nó.
7. **Đã rà chỗ tương tự.** Hai chỗ kiểm giới hạn là `enqueue_hook_event` và `_reserve_slot`; cả hai đã sửa. `reconcile_matched_hook_frame_cursor` thêm khóa cho frame đã công bố và không kiểm giới hạn, như trước; hook được cài không đi vào nhánh này với khóa mới. Phục hồi và nâng cấp từ bản cũ đếm lại từ đĩa nên không đổi. Dạng file không đổi, bản cũ vẫn đọc được.
8. **Không làm.** F129 (sổ xác nhận lớn dần sau một khoảng trống) là phần khác và vẫn mở.

Test cũ `test_r7_finding1...` khẳng định từ chối cả khi mọi sự kiện đã chuyển; đó chính là lỗi này, nên phần đó được đổi. Các test từ chối khi sự kiện chưa chuyển giữ nguyên.

## Bảng lens (cho phần sửa)

| Lens | F123 | F109 | F128 |
|---|---|---|---|
| 1. Crash giữa hai bước bền | không áp dụng: bảng hằng | đạt: từ chối trước khi tiêu chữ ký và trước khi ghi | đạt: có test dừng giữa cursor và bucket |
| 2. Khôi phục, quay lui, nâng cấp | đạt: credential đã cấp dùng được ngay | sửa ở đây | đạt: phục hồi đếm lại từ đĩa |
| 3. Bản cũ, dữ liệu cũ | đạt: giữ tên `codex-cli` | không áp dụng: không đổi dạng lưu | đạt: dạng file và số phiên bản không đổi |
| 4. Mọi đường vào | sửa ở đây: test theo mọi công cụ nối được | đạt: xem, xin thông điệp, ghi | đạt: sự kiện và gap dự phòng |
| 5. Đồng thời, tắt máy, hạn chót | không áp dụng | đạt: khóa chỉ đổi khi brain tắt | đạt: nằm trong khóa hàng đợi có sẵn, vẫn một lần ghi bucket |
| 6. Quyền và danh tính | đạt: chỉ đổi điều kiện hiển thị | đạt: không thêm quyền | đạt: chủ slot chưa chuyển không mất chỗ |
| 7. Từ chối khi chạm giới hạn hoặc không rõ | đạt: tên lạ vẫn có tập rỗng | đạt: không so đủ thì không kích hoạt | sửa ở đây |
| 8. Thứ gì đã thật sự gửi đi | không áp dụng | không áp dụng | đạt: chỉ thay chỗ khi brain đã xác nhận nhận sự kiện |
| 9. Môi trường ngoài brain | không áp dụng | không áp dụng | đạt: dùng lại cách ghi file có sẵn |
| 10. Bằng chứng và test | đạt: hỏng trước khi sửa | đạt: hỏng trước khi sửa | đạt: hỏng trước khi sửa, có đo ở giới hạn thật |
| 11. Tài liệu khớp nhau | đạt | đạt: spec 8.3 | đạt: spec, đoạn về quyền sở hữu slot |
