# Bộ lọc riêng tư: che bí mật mà lệnh gọi tên (F16)

Ngày 2026-12-23. Nguồn: phát hiện mức Cao ở vòng duyệt thứ hai của PR 14 (SP5 bước 1). Chủ dự án chọn sửa ở PR riêng, ghép trước PR 14.

`privacy / command secrets: round 3 (area total: 3)`. Codex từ chối `0eea44fe` (F01 đến F15), `cc24ca14` (R01 đến R16) rồi `54b3b4d5` (A01 đến A07, B01 đến B05). Đã chạm mức dừng, nên không vá tiếp.

## Quyết định sau vòng 3

Ngày 2026-12-23 chủ dự án chấp nhận bản thu gọn: che mật khẩu và khoá không cần bắt hết mọi lỗi, vì bí mật do người dùng tự nhập. Phần còn sót là rủi ro đã chấp nhận (D19 đến D21), không duyệt thêm vòng.

**Bất biến bị vi phạm ở A03:** che một bí mật không được xoá phần chữ không thuộc bí mật đó.

| Mã | Kết quả |
|---|---|
| A03 mất trường khác trong chuỗi JSON | Sửa bằng cách bỏ mã: luật không còn đi qua dấu phẩy. Đổi lại, danh sách tham số nằm trong một chuỗi JSON không được che và quét kho không báo; danh sách thật vẫn được che |
| A01, A02, A04, A07 | Chấp nhận, D20 |
| A05 lọc lại mất một dấu nháy | Hết ở hai ca được nêu, nhờ lần rút gọn thứ hai dưới đây |
| A06 | Chấp nhận, D21 |
| B01 đến B05 | Chấp nhận, D19; các dạng sót ghi ở đặc tả mục 14.2 |

**Lần rút gọn thứ hai (chủ dự án duyệt ngày 2026-12-23).** Kiểm bản thu gọn trên Windows thấy A03 còn một đường khác: `{"a":"tool --password=abc","b":"keep me"}` mất trường `b`. Luật `key=value` cũ che `abc` và lấy luôn nháy đóng; luật mới coi phần sau `[redacted]` là đuôi của giá trị rồi che tiếp. Nay luật mới không che tiếp khi giá trị mở đầu bằng `[redacted]`. Trong 6.000 chuỗi JSON ngẫu nhiên dày đặc bí mật, số lần mất trường giảm từ 551 xuống 174, bằng đúng số của `main`. Đổi lại, đuôi của `--password=foo;bar` lộ như trên `main` (D19).

**Quét anh em của A03:** cả ba luật dùng chung `_START`, nên lần rút gọn thứ hai áp dụng cho cả ba. Phần tử của danh sách thật không đi qua `_START` và vẫn được che trọn; hai luật còn lại (`_VARIABLES`, `_POWERSHELL`) không đi qua dấu phẩy. Nháy đóng ngay sau tên tham số chỉ còn được nhận khi theo sau là khoảng trắng, `=` hoặc `:`. Giá trị không có nháy vẫn gồm cả dấu phẩy (`--token abc,def`), đúng định nghĩa giá trị.

**Lens của lần đổi này:** 4 và 9 sửa ở đây (A03); 7 chấp nhận rủi ro (D20, D21); 8 chấp nhận rủi ro (D19); 10 sửa ở đây (bảy ca mới trượt trước khi sửa); 11 sửa ở đây (đặc tả, bảng bất biến bên dưới); 5 giữ nguyên vì chỉ bỏ bớt mã, trừ D21; 1, 2, 3, 6 như bảng cuối.

Các mục dưới đây mô tả bản của vòng 2 và vẫn đúng, trừ chỗ được sửa ở trên.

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

1. Với cùng đầu vào, chữ còn lại luôn là kết quả của `main` với một số đoạn bị che thêm. Đầu vào `main` từ chối thì vẫn bị từ chối, trừ trường hợp kích thước ở D20.
2. Giá trị mà lệnh gọi tên theo các dạng ở đặc tả mục 14.2 được cố gắng che; các dạng còn sót ghi ở đó.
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
| 10. Bằng chứng | Sửa ở đây: test so với bộ lọc không có luật mới, gồm 3.000 văn bản ngẫu nhiên; 45 đột biến, còn sống 2 ca không đổi kết quả (một bước lọc nhanh, một lần kiểm hạn). Trên Windows, bản `5c6a26be` đạt 547 ca, trung vị 2.849 ms |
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

- 547 ca của file mới đạt (bản thu gọn); ruff, mypy, lint-imports đạt.
- Các thư mục application, architecture, core, domain, adapters, storage, mcp, cli_api và mọi file integration, composition có nhắc bộ lọc: 2 ca trượt, cả hai cũng trượt trên `main` sạch ở máy này (`test_r36_gate_receipt_guards...[aggregate_manifest_artifact_read_oserror]`, `test_doctor_snapshot_groups_and_durability_tier`).
