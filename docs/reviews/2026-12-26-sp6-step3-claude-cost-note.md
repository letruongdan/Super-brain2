# SP6 bước 3, PR 2: token của Claude Code từ transcript, ghi chú tự kiểm

- **Phạm vi:** hook `Stop` của Claude Code đọc số token của hai lượt cuối và ghi một bản ghi; `brain report cost` đọc cả hai công cụ. Thiết kế: `docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md`. Đan chọn đường transcript ngày 2026-12-26.
- **Khu vực:** `cost capture`: vòng 4 (tổng khu vực: 4). Vòng 1 và 2 là mã của PR 1, vòng 3 và 4 là bản thiết kế này. Mốc dừng là vòng 5.
- **Commit:** phần thu `80aa6c8f`, phần báo cáo `c1763ff0`.

## Đối thủ và điều được tin

- Chống: nội dung hoặc mã lọt ra khỏi transcript, kể cả từ trường mới; đọc nhầm phiên khác; số bị hiểu sai (thiếu mà trông như đủ, 0 thay cho không biết, đếm hai lần, cộng chung hai công cụ); người dùng phải chờ lâu; `Stop` đóng phiên trong sổ bàn giao.
- Không chống chương trình cùng người dùng: nó đã đọc và sửa được transcript. Số này không cấp quyền và không chạm hạn mức.

## Cách làm

Trước khi mã nào khác đọc thông báo `Stop`, `reduce_stop` thay nó bằng một thông báo nhỏ và danh sách số dựng từ danh sách cho phép. Không lưu vị trí đã đọc: mỗi lần đọc lại lượt này và lượt trước, báo cáo bỏ trùng theo mã băm của yêu cầu. Không thêm bảng, cờ, chỉ mục, hay lần thử lại.

## Bất biến và những nơi đã kiểm

| Bất biến | Nơi đã kiểm |
|---|---|
| Chỉ trường trong danh sách rời hàm đọc | Hàng chờ, kho, log, stdout; tên sự kiện ở mọi trường; `record_kind` giả; tên thư mục và tên agent; lời lỗi. Đường `read_scoped_transcript` không đổi |
| Mỗi yêu cầu tính một lần, cho một phiên | Hai `Stop` một lượt; gửi lại; phiên tách nhánh có dấu và không dấu; hai phần của báo cáo; file chính và file agent |
| Số không phụ thuộc thứ tự | Hai và ba bản ghi khác số, cả hai chiều, cùng phần và khác phần; các dòng của một yêu cầu trong một file; tên model |
| Đọc thiếu thì nói thiếu, và không bịa yêu cầu | Bảy lý do `incomplete`; đầu lượt bị cắt; hai lượt hỏng giống nhau vẫn là hai bản ghi; danh sách sai dạng trong kho |
| Mọi việc đọc có trần | 8 MiB, 16 MiB, 500 yêu cầu, 500 ms và hạn của hook; 1.000 yêu cầu một phần, 200 ms, 100 phần, 20.000 yêu cầu khác nhau; đúng trần và trần cộng một |
| Hai công cụ không cộng chung | Tổng, nhóm, phiên, input mới, xếp hạng, "chưa đối soát" |
| Hành vi cũ không đổi | `Stop` không đóng phiên; `SessionEnd` và `Stop` của Codex như cũ; `brain report` và `brain report sessions` cùng số; báo cáo chỉ có Codex giữ số cũ |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: một bản ghi trong một lần ghi hàng chờ; không có vị trí đọc để lệch |
| 2. Restore | holds: số quay lui cùng kho, báo cáo nói ra; không giữ quyền hay hạn mức |
| 3. Binary và dữ liệu cũ | holds: không đổi schema; mã của PR 1 bỏ qua bản ghi Claude Code. Dạng trả lời của đường báo cáo đổi, nên dòng lệnh mới cần daemon mới; bản cài cập nhật cả hai cùng lúc |
| 4. Mọi đường | fixed here: `Stop` được rút gọn ở mọi trường tên sự kiện, trước mã chung; `is_gap` lấy từ bản đã rút gọn, nên cũng sửa một thông báo Codex tự gọi mình là `capture_gap` |
| 5. Đồng thời | holds: đọc file trước khi giữ khóa hàng chờ; không khóa hay luồng mới. Thêm một tiến trình cho mỗi `Stop` |
| 6. Quyền và danh tính | holds cho phần mới: file phải tên đúng phiên, không đi qua liên kết. Còn mở và có sẵn với mọi hook: tắt thu không dừng việc ghi hàng chờ (F169) |
| 7. Giới hạn và điều chưa biết | fixed here: số sai kiểu, thiếu hay quá lớn là null; mọi trần đều được nói ra |
| 8. Gì đã ra ngoài | holds: không gửi gì ra; bài kiểm dò chữ mồi ở mọi nơi lưu |
| 9. Bên ngoài daemon | fixed here: dòng dở, file mất, định dạng đổi thành chưa đủ hoặc unknown. Đổi nghĩa một trường thì không thấy được (F170) |
| 10. Bằng chứng | holds: mỗi bài "không được có" đi cùng số phải có; làm hỏng mã ở 15 chỗ, test bắt được cả 15; chạy thật ở dưới |
| 11. Tài liệu tự khớp | fixed here: thiết kế, đặc tả 7.1, 12.3, 12.4, hướng dẫn cài đặt, việc hoãn lại |

## Đã chạy thật trên Windows, 2026-12-26

- **Claude Code 2.1.358, 15 phiên `claude -p` trên kho và checkout tạm:** 34 yêu cầu (24 chính, 10 agent con); báo cáo bằng số đếm riêng từ transcript ở cả bốn tổng, không thiếu, không thừa. Có agent con, agent nền, mở lại, tách nhánh, phiên bị giết rồi mở lại.
- **Hàm đọc trên 214 phiên thật của dự án, chỉ đếm số:** khớp số đếm riêng ở cả 214.
- **Codex 0.180.0 (phần của PR 1, hook sản phẩm):** luồng chính bằng số Codex tự in, sau khi cộng một yêu cầu còn trong hàng chờ. Khi CPU bão hòa thì mất số.
- **Test:** 7.500 bài đạt và 63 bài bỏ qua trên Python 3.14 (mọi thư mục test, gồm toàn bộ `tests/integration`); 353 bài của chín file liên quan đạt trên Python 3.11. ruff, mypy và lint-imports sạch.
- **Thời gian hook, trung vị và lâu nhất:**

| Transcript giả | Máy rảnh | CPU bão hòa |
|---|---|---|
| Rất nhỏ | 430 và 560 ms | 1.516 và 2.046 ms |
| 6 MB, 100 yêu cầu | 470 và 510 ms | 1.595 và 1.751 ms |
| 3 file agent 1,6 MB | 585 và 671 ms | 1.735 và 2.072 ms |
| 10 file agent 1,6 MB | 671 và 817 ms | 1.925 và 2.069 ms |

## Giới hạn cần chấp nhận lúc gộp

F169 và F170 trong `docs/deferred-work.md`. Chưa kiểm: lượt bị ngắt trong phiên tương tác, ứng dụng desktop, bản Claude Code khác, macOS và Linux.
