# SP6 bước 5: brain báo cấu hình đã cũ và soạn đề xuất

Thiết kế: `docs/superpowers/specs/2026-12-26-sp6-step5-auto-proposals-design.md`. Chủ dự án chọn phạm vi ngày 2026-12-26.

## Vòng review

- `auto proposals / design: round 1 (area total: 1)`: Codex REJECT, 8 điểm. Trả lời ở mục 8 của thiết kế. Phần dò được thiết kế lại
  để chỉ đọc kho, không thêm lớp bảo vệ nào.
- `auto proposals / code: round 1 (area total: 2)`: Codex REJECT trên `6e392c25`, 8 điểm. Trả lời ở cuối ghi chú. Codex không thấy
  lỗi ở phép so sánh, phần đọc đĩa, tên phần cũ, quyền của Codex hay việc ký.

## Đã đổi

- `application/bootstrap_status.py`: tính cấu hình đã cũ từ proposal đã áp dụng.
- `plan_fresh` của planner: cùng hàm lập kế hoạch, không đọc đĩa.
- Đường gọi `/v2/operator/bootstrap/status`, chỉ đọc, chỉ cho khóa của chủ.
- `brain bootstrap --outdated`, mục `harness.settings_version` của `brain doctor`, một dòng cảnh báo khi `brain serve` mở.
- Không đổi schema, tool MCP, phần áp dụng hay hoàn tác.

## Kiểm

- 21 test mới, trong đó một test chạy `serve` và dòng lệnh thật: báo, soạn, một cặp bị sửa tay vẫn không chặn cặp kia, áp dụng xong
  thì doctor hết báo cặp đó dù báo cáo cũ còn dùng được.
- Thử phá mã ở 10 chỗ. Chín chỗ bị test bắt ngay; chỗ còn lại (trạng thái chung của doctor) đã có thêm test.
- Windows, trên `6e392c25`: chạy thật với kho tạm có khóa riêng (báo, soạn, ký, áp dụng, hết báo, đề xuất thừa bị từ chối, file
  không đổi khi soạn), và với bản sao của kho thật (báo đúng hai cặp của mẫu cũ, một lần hỏi khoảng 40 ms).

## Lens của phần mã

| Lens | Kết quả |
|---|---|
| 1 Dừng giữa hai bước | Giữ: chỉ đọc; việc soạn là đường `bootstrap` cũ |
| 2 Khôi phục, hoàn tác | Giữ: tính lại từ trạng thái proposal mỗi lần |
| 3 Bản cũ | Giữ: không đổi định dạng; tên phần cũ và lệnh `mcp --profile` có test |
| 4 Mọi đường | Giữ: `serve`, doctor và lệnh dùng chung một hàm. Doctor `--offline` và `--fix` không có mục này, có ghi trong thiết kế |
| 5 Luồng chủ | Giữ: test thay hàm đọc đĩa bằng lỗi mà kết quả không đổi |
| 6 Quyền | Giữ: khóa của công cụ bị từ chối; profile được kiểm lại khi soạn |
| 7 Không rõ | Giữ: `unknown` không bao giờ là `current`; một proposal hỏng làm cả phép dò trả lỗi |
| 8 Dữ liệu rời máy | Dòng log chỉ có số lượng. Lý do của proposal có đường dẫn Python, chỉ ở trong kho |
| 9 Bên ngoài đổi | Giữ: việc soạn đọc file lúc đó và ghim như cũ |
| 10 Bằng chứng | Mỗi ca âm có ca dương đi kèm |
| 11 Tài liệu | Đã sửa đặc tả 11.1, runbook và thiết kế |

## Trả lời Codex, vòng 1 của phần mã

| Điểm | Quy tắc | Cách đóng, và chỗ cùng loại đã xem |
|---|---|---|
| F1 | Bản đang cài là bản áp dụng sau cùng, dù đồng hồ bị chỉnh | Thứ tự lấy từ số thứ tự kho ghi cho lần áp dụng (`list_proposals_by_apply`). `serve`, doctor và lệnh cùng dùng. Phần áp dụng và hoàn tác vốn đã theo số thứ tự |
| F2 | Câu hỏi phụ hỏng không được làm mất báo cáo | Bắt lỗi riêng cho câu hỏi thứ hai, ra `settings_version_unknown` |
| F3 | Báo cáo dạng JSON và dạng chữ phải nói cùng một điều | Câu trả lời "đang quét" được giữ nguyên |
| F4 | Mục tóm tắt phải nói được có bao nhiêu cặp | Số cặp đứng đầu dòng, dòng bị cắt ở giới hạn chung. Danh sách đủ ở `--outdated` |
| F5 | Lời báo không bao giờ chặn `serve` | Cả việc ghi log cũng nằm trong phần được che |
| F6 | Đường gọi của chủ kiểm người gọi | **Không đổi.** Đường này kiểm khóa CLI và lọc theo chủ đúng như các đường đọc khác (`proposal/list`, `lesson/list`, `report`). Không có cách nào tạo ra khóa CLI thứ hai của người khác. Siết riêng một đường thì các đường kia vẫn vậy; việc này thuộc phần nhiều người dùng |
| F7 | Lệnh in ra phải dán được | Đường dẫn profile được đặt trong dấu nháy khi cần, cả ba lệnh |
| F8 | Đề xuất đang chờ phải được nêu dù soạn hỏng | In cho mọi trường hợp |

Test yếu Codex nêu: đã sửa năm điểm (đồng hồ lùi, chặn mọi lời gọi `os` khi dò, hai mã đề xuất khác nhau, so cả danh sách file, câu hỏi
thứ hai hỏng). Chưa sửa: dựng một proposal cũ nguyên bản kèm digest cho lệnh `mcp --profile`; test hiện chỉ kiểm phần đọc profile.

## Trả lời Codex, vòng 2 của phần mã

`auto proposals / command rendering: round 2 (area total: 3)`, REJECT trên `f8df9dc2` với một điểm. F1 đến F5 và F8 đã đóng, F6 được chấp
nhận trong mô hình một chủ.

- **R2-1, quy tắc:** đường dẫn trong lệnh in ra phải tới chương trình nguyên vẹn khi dán vào shell mà runbook dùng. Dấu nháy kép của
  bản trước vẫn cho PowerShell thay `$HOME`. Nay dùng nháy đơn của PowerShell, nháy đơn bên trong được viết đôi. `cmd` không được hỗ
  trợ, vì runbook chỉ dùng PowerShell.
- **Chỗ cùng loại đã xem:** cả ba lệnh dùng chung một hàm; `<your key>` do chủ tự điền; dòng cảnh báo của `serve` và doctor chỉ có chỗ
  trống `<operator_profile>`; `proposal_id` chỉ có chữ, số và gạch nối.
- **Test:** trên Windows, PowerShell thật chạy chín đường dẫn và so từng tham số nhận được. Thêm test cho F8 và báo cáo có sẵn lỗi ở F2.
- **Lens:** 4 và 9 sửa ở đây, 10 có test qua shell thật, 11 đã sửa runbook. Các lens khác giữ như bảng trên, vì chỉ đổi chữ in ra.

## Codex, vòng 3 của phần mã, và số test cuối

APPROVE trên `015f338b`, với hai ghi chú nhỏ đã làm ở `958e7440`: runbook nói rõ lệnh in ra dành cho PowerShell chứ không phải `cmd`, và có test giữ
trường hợp báo cáo đang `pass` chuyển thành `warn`. Windows tìm ra hai lỗi trên `015f338b`, cả hai sửa ở `958e7440`: một chỗ bắt mọi ngoại lệ chưa nằm trong
danh sách được phép, và một test so chuỗi `\r\n`.

- **Windows, trọn bộ trên `f8df9dc2`:** 7.761 đạt, 65 bỏ qua, 5 hỏng. Hai lỗi là hai lỗi vừa nêu. Ba lỗi còn lại
  (`test_an_unavailable_drive_is_promptly_refused`, `test_shutdown_drains_with_one_grace...`, `test_one_look_takes_the_whole_backlog`) xảy ra khi máy chạy
  năm nhóm test cùng lúc; mỗi test đạt khi chạy riêng. Chưa so chúng với bản gốc, nên "do máy bận" là suy đoán.
- **Windows trên `958e7440`:** `test_outdated_settings.py` 21 đạt; `tests/architecture` 449 đạt, 4 bỏ qua.
- **Linux, sau khi ghép `main` có PR 50 (`315359c7`):** trọn bộ 7.495 đạt, 386 bỏ qua, 2 hỏng. Hai test đó cũng hỏng trên `main` sạch ở máy này.
