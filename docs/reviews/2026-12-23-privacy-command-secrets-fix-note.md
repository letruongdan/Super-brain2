# Bộ lọc riêng tư: che bí mật mà lệnh gọi tên (F16)

Ngày 2026-12-23. Nguồn: phát hiện mức Cao ở vòng duyệt thứ hai của PR 14 (SP5 bước 1). Chủ dự án chọn sửa ở PR riêng, ghép trước PR 14.

`privacy / command secrets: round 2 (area total: 2)`. Codex từ chối `0eea44fe` (F01 đến F15) rồi `cc24ca14` (R01 đến R16). Nếu vòng sau còn phát hiện thì dừng, chủ dự án chọn hướng.

## Đối thủ

Không phải kẻ cố giấu bí mật khỏi bộ lọc: người viết lệnh có nhiều cách khác để làm vậy. Thứ cần chặn là mật khẩu, token mà agent hoặc người dùng gõ thẳng vào lệnh rồi vô tình đi vào kho. Đầu vào xấu vẫn không được làm bộ lọc chạy quá tuyến tính.

## Thiết kế thay thế

Bản trước chen luật mới vào giữa các luật cũ, nên hai bên tranh nhau cùng một đoạn chữ. Bản này đổi cấu trúc:

- **Luật mới chạy cuối cùng, trên kết quả của mọi luật cũ, và chỉ thay thêm chữ bằng `[redacted]`.** Nó không thể làm lộ lại hay làm yếu thứ luật cũ đã che. `_privacy_scan.py` giống hệt `main`.
- **Không xét giá trị.** Bỏ mọi ngoại lệ cho tham chiếu, tên có `max`, `min`, `cancellation`, và phép so sánh `==`.
- **Khoá của object không đi qua luật mới**, nên việc từ chối payload hỏng giữ nguyên.
- Tên tham số được đọc một lượt, không lùi lại.

Codex gợi ý gộp các đoạn nhạy cảm trên văn bản gốc. Cách chạy cuối đạt cùng bất biến mà không phải viết lại các luật cũ. Đổi lại, khi luật cũ che mất tên tham số thì phần sau khoảng trắng của giá trị không được nhận ra, đúng như trên `main`.

## Bất biến

1. Với cùng đầu vào, kết quả luôn là kết quả của `main` với một số đoạn bị che thêm, và đầu vào `main` từ chối thì vẫn bị từ chối.
2. Giá trị mà lệnh gọi tên, trong phạm vi cam kết ở đặc tả mục 14.2, bị che trọn và được đếm.
3. Thời gian lọc tăng tuyến tính theo độ dài.

## Trả lời từng phát hiện

| Mã | Kết quả |
|---|---|
| R01 mất dấu hiệu của luật `key=value` | Sửa bằng cấu trúc, có test từng ca |
| R02 danh sách dựng lại từ bản gốc | Sửa: phần tử được sửa trên bản đã lọc |
| R03 làm yếu entropy và đường dẫn cấm | Sửa bằng cấu trúc |
| R04 `--token --password hunter` | Có sẵn trên `main`: luật xác thực `token <chữ>` che mất tên thứ hai. Ghi là không cam kết |
| R05 nháy | Sửa cho chuỗi ghép (`"a"b`, `"--token="b`). Nháy bao cả tham số có khoảng trắng trong văn bản: không cam kết. Trong danh sách tham số thì che trọn |
| R06 ký tự thoát | Sửa cho nối dòng, `\ ` và nối dòng trước `=`. Backtick trước khoảng trắng: không cam kết |
| R07 hai tham số liền nhau trong danh sách | Sửa. Phần tử là số: không cam kết, đã ghi "phần tử là chuỗi" |
| R08 che mà không đếm | Sửa: mọi lần thay đều được đếm. Chỉ một `[redacted]` nguyên vẹn mới không bị thay và không đếm |
| R09 ngoại lệ cho tham chiếu | Bỏ ngoại lệ. `$(...)` có khoảng trắng: chỉ che tới khoảng trắng, đã ghi |
| R10 ngoại lệ theo tên và `==` | Bỏ ngoại lệ |
| R11 thời gian bậc hai | Sửa: 16.323 ký tự từ 421,7 ms (số của Codex) xuống 2 ms, 64.600 ký tự 10 ms |
| R12 đổi cách cắt khúc khi quét kho | Trả lại cách cắt của `main`; luật mới quét trên cả văn bản |
| R13 khoá mới bị loại bỏ qua phần kiểm | Sửa: không đụng tới khoá |
| R14 che nhầm | Một phần là chủ ý: từ đứng ngay sau `--token` luôn bị che. Ca `bash -c '...' 'other'` đã sửa, chữ `other` còn nguyên |
| R15 lọc lần hai mất thêm chữ | Sửa: 3.000 văn bản ngẫu nhiên, luật mới chạy lại trên kết quả của nó không đổi và không đếm gì |
| R16 quá ngân sách | Sửa phần lớn, xem mục Đo |

Các phát hiện F01 đến F15 của vòng 1 nằm trong các dòng trên, trừ tham số ngắn (F08, F09, F15), đã bỏ khỏi phạm vi.

## Quét anh em

| Nơi | Kết quả |
|---|---|
| Đường quét nhanh và đường quét chung | Không đổi; luật mới chạy sau cả hai |
| Giá trị chuỗi, danh sách, danh sách lồng nhau | Đi qua cùng một chỗ trong `_Run.value` |
| Khoá object, `admissible_field_path` | Chủ ý giữ như `main` |
| Quét kho và chẩn đoán | Có thêm luật `command_secret`; mẩu `[redacted]` bị cắt ở cuối khúc không bị báo nhầm |
| Lọc nội dung skill | Cùng luật, có test. Skill có ví dụ `--password abc` sẽ bị bước kiểm báo có nội dung bị che |

## Bảng 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước ghi | Không áp dụng: hàm thuần |
| 2. Restore và rollback | Không áp dụng: không có trạng thái |
| 3. Bản cũ, dữ liệu cũ | Giữ định dạng. Dữ liệu đã lưu **không** được che lại; quét kho nay báo các chỗ đó |
| 4. Mọi đường tới bất biến | Sửa ở đây: R01, R02, R03, R07 |
| 5. Đồng thời, hạn giờ | Đúng: kiểm hạn sau mỗi chuỗi, và chi phí mỗi chuỗi có trần vì tuyến tính (R11) |
| 6. Quyền và danh tính | Không áp dụng |
| 7. Đóng khi quá giới hạn | Sửa ở đây: R08, R12, R13 |
| 8. Thứ thật sự rời máy | Đúng: nơi gửi ra dùng cùng bộ lọc |
| 9. Thế giới ngoài daemon | Thu hẹp: đọc văn bản, không diễn giải cú pháp shell; phần không cam kết ghi ở đặc tả |
| 10. Bằng chứng | Sửa ở đây: test so với bộ lọc không có luật mới, gồm 3.000 văn bản ngẫu nhiên; 49 đột biến, còn sống 2 ca không đổi kết quả (một bước lọc nhanh, một lần kiểm hạn). Chưa chạy trên Windows |
| 11. Tài liệu | Sửa ở đây: đặc tả mục 14.2 |

## Đo (máy Linux, lượt nhanh nhất trong 5, `main` rồi bản này)

| Tải | `main` | Bản này |
|---|---|---|
| 1 MB `--help token `, không có bí mật | 46 ms | 63 ms |
| 1 MB chữ `curl` | 3 ms | 7 ms |
| 925 KB mã nguồn của repo | 102 ms | 137 ms |
| 1 MB `--token abcdefghijklmno ` | 122 ms | 202 ms |

Mã nguồn cỡ gần trần đã vượt 100 ms ngay trên `main`. Danh sách dày đặc bí mật vẫn vượt; hạn giờ cắt đúng.

## Đã chạy (Linux)

- 545 ca của file mới đạt; ruff, mypy, lint-imports đạt.
- Các thư mục application, architecture, core, domain, adapters, storage, mcp, cli_api và mọi file integration, composition có nhắc bộ lọc: 2 ca trượt, cả hai cũng trượt trên `main` sạch ở máy này (`test_r36_gate_receipt_guards...[aggregate_manifest_artifact_read_oserror]`, `test_doctor_snapshot_groups_and_durability_tier`).
