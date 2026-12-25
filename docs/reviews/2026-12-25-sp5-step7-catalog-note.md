# SP5 bước 7: nhập và gỡ skill bên thứ ba

Chủ dự án chọn "Làm bản đơn giản" (2026-12-24) rồi duyệt 8 skill và cách làm (2026-12-25). Tên skill và file danh sách nằm trên máy chủ dự án, vì repo công khai.

## Phạm vi

- `brain skill list | import | remove`, bốn đường `/v2/operator/skill/*`. Không thêm tool MCP, không đổi schema kho, không thêm trạng thái mới.
- Nhập: xem trước, hiện toàn văn, ký một lần cho mã băm của mọi mục mới. Kho lưu đúng các byte đã hiện. Tất cả hoặc không.
- Gỡ: ký, rồi một dòng thu hồi trong policy store.

**Đối thủ.** Agent chạy cùng tài khoản và muốn đưa chữ của nó vào skill dùng chung. Nó gọi được lệnh, nhưng không có passphrase để ký. Không chống người đã có khóa. Nội dung độc trong skill bên thứ ba: chủ đọc toàn văn trước khi ký; hệ thống chỉ nêu tên lệnh rủi ro.

**Bất biến.** (1) Skill nhập chỉ hoạt động khi chủ ký đúng các byte của nó, kèm giấy phép và nguồn. (2) Skill đã gỡ không hoạt động lại nếu chủ không ký một nội dung khác.

**Rà cùng loại.**

- Đường tạo skill `owner`: thăng hạng từ dự án (SP4-4) có grant và đối soát riêng, không đổi. Skill do agent tạo không hiện trong `brain skill list` và không gỡ được bằng lệnh này; có test.
- Đường đọc skill (`prepare_task`, `search_knowledge`, `get_artifact`) đã hỏi thu hồi, cách ly và khóa khôi phục trong policy store. Test của PR này kiểm `search_knowledge` sau khi gỡ, sau khôi phục và khi bị cách ly, và kiểm `prepare_task`, `get_artifact` với skill đang hoạt động; phần còn lại dựa vào test của SP3 và SP4.
- Kho dựng lại sau khôi phục trực tuyến nhận dịch vụ mới (`_daemon_restore.py`), như với bài học.
- Bản agent sửa từ skill đã nhập là skill riêng của dự án, không bị gỡ theo: F98.
- Rule `ask` của harness: F101.

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | holds: policy store ghi trước và tiêu approval; kho chính lỗi thì chưa nhập gì, chủ xin lại. Gỡ chỉ có một giao dịch |
| 2. Restore | holds: thu hồi khớp theo mã băm và nằm trong policy store. Khôi phục bản sao lưu cũ có thể làm mất skill nhập sau đó; nhập lại được. Có khóa khôi phục thì không nhập được |
| 3. Dữ liệu cũ | holds: không đổi schema; kho cũ hơn bản 14 hoặc policy cũ hơn bản 11 báo không hỗ trợ |
| 4. Mọi đường | holds: xem rà cùng loại |
| 5. Tranh chấp | holds: mọi việc trên luồng chủ; danh sách được kiểm lại khi nhận chữ ký, nên đổi giữa chừng thì bị từ chối |
| 6. Quyền | holds: chữ ký ràng buộc kho, chủ, action, chủ đề, mã băm, rủi ro; kênh terminal bị từ chối; challenge chỉ dùng một lần |
| 7. Không rõ | holds: thiếu trường, thừa trường, sai kiểu, quá dài, giấy phép lạ hoặc thiếu văn bản đều bị từ chối. Skill không đọc được vẫn hiện ra để gỡ |
| 8. Dữ liệu gửi đi | holds: file chỉ gửi tới daemon trên máy. Bộ lọc bí mật quét mọi trường; báo nhầm ở F100 |
| 9. Bên ngoài daemon | giới hạn: giấy phép và nguồn do người xác nhận, code không tải trang nguồn để đối chiếu |
| 10. Bằng chứng | holds: làm hỏng có chủ ý 31 chỗ, 28 làm test đỏ. Ba chỗ còn lại là phép kiểm trùng: sai chủ, sai action và thiếu người ký đều bị lớp khác chặn |
| 11. Tài liệu | fixed here: đặc tả 8.7, 11.3 và Q6, `docs/runbooks/install.md`, `docs/deferred-work.md` |

## Vòng 1, lỗi tự tìm khi chạy trên Windows

**Lỗi.** Daemon thật từ chối cả bốn đường `/v2/operator/skill/*`, vì danh sách đường được nhận ở cổng HTTP (`OPERATOR_PATHS`) chưa có chúng. Test gọi thẳng `OperatorService` nên không thấy.

- **Bất biến:** một lệnh của chủ chỉ được coi là chạy được khi có test đi từ dòng lệnh, qua cổng của daemon, tới kho.
- **Rà cùng loại:** đã so mọi đường mà `OperatorService` xử lý với `OPERATOR_PATHS`: chỉ thiếu bốn đường này. Kích thước cũng nằm ở cổng (1 MiB mỗi yêu cầu, 65.536 byte mỗi chuỗi), nên test mới dùng danh sách 8 skill cỡ thật có tiếng Việt.
- **Sửa:** thêm bốn đường; thêm test chạy lệnh cài đặt thật với daemon và khóa SSH thật: xem, nhập, liệt kê, nhập lại, gỡ. Test đỏ trước khi sửa.

| Lens | Phần vừa sửa |
|---|---|
| 1, 2, 3, 5 | not applicable: chỉ thêm tên đường vào danh sách |
| 4. Mọi đường | fixed here: bốn đường đi qua cổng |
| 6. Quyền | holds: cổng chỉ nhận credential của chủ trước khi đọc nội dung, như mọi đường khác |
| 7. Không rõ | holds: yêu cầu quá cỡ bị cổng từ chối, chưa nhập gì |
| 8, 9 | not applicable: không đổi dữ liệu hay công cụ ngoài |
| 10. Bằng chứng | fixed here: test qua daemon thật |
| 11. Tài liệu | fixed here: hướng dẫn cài nói rõ phải bỏ mục đã gỡ khỏi danh sách |

## Vòng 1, agy (từ chối: 2 nặng, 6 vừa, 1 nhẹ)

agy không tìm được cách kích hoạt skill mà thiếu chữ ký. Từng điểm đã được thử lại trên Windows.

| Lỗi | Bất biến | Xử lý |
|---|---|---|
| F1. Daemon từ chối bốn đường | như lỗi tự tìm ở trên | đã sửa ở trên |
| F2. BOM che script; lệnh trong giấy phép, tóm tắt, phần đã sửa không được nêu | Phép xếp rủi ro phải đọc mọi chữ mà agent có thể nhận | Bỏ BOM trước khi kiểm, đưa cả các phần đó vào bộ xếp loại; giấy phép là script thì từ chối |
| F3. Tên file khác hoa thường bị báo là file khác | So sánh file phải theo quy tắc của ổ đĩa | Sửa hai lần chưa đúng; xem vòng 3. Lỗi in trên cp1252 không xảy ra khi thử. Đường dẫn tuyệt đối được phép, hướng dẫn nay nói rõ |
| F4. Skill bị cách ly báo `already_imported`; sau khôi phục thảm họa `list` báo `active` | Trạng thái hiện cho chủ phải khớp với thứ đang được phục vụ | Xét cách ly trước; thêm trạng thái `blocked` |
| F5. Mục quá lớn làm xem trước hỏng thay vì nêu lý do | Phần báo lỗi không được hỏng vì chính lỗi nó báo | Mục bị từ chối thì không tính mã băm. Mức 1 MiB: F102 |
| F6. Xem trước không hiện mức rủi ro | Điều chữ ký bao phủ phải thấy được trước khi ký | Thêm `risk_level` cho từng mục. CRLF: F102 |
| F7. Chữ ký gỡ thiếu ref đầy đủ; không so phiên bản quy tắc rủi ro | Approval về skill phải ràng buộc đủ ref và phiên bản quy tắc | Thêm cả hai. Bài học thiếu phép so này: F103 |
| F8. Test yếu | Test phải đỏ khi bỏ phép kiểm nó nêu | Thêm test qua daemon thật, chữ ký đã dùng, nối lại sau khôi phục, giấy phép hiện trên màn hình, file thường nằm cạnh, CRLF đọc từ đĩa, đường dẫn tuyệt đối trên Windows |
| F9. Tài liệu lệch code | Tài liệu phải tả đúng code và phạm vi test | Sửa đặc tả 8.7 và ghi chú này |

**Rà cùng loại.** Bộ xếp loại chung `classify_skill_risk` cũng không bỏ BOM ở nội dung chính. Các đường khác (`submit_episode`, thăng hạng) phục vụ nội dung đó như văn bản và không chạy, nên lần này không đổi hàm dùng chung. Mã trạng thái chỉ hiện cho chủ; đường phục vụ agent vẫn hỏi policy store như cũ.

| Lens | Phần vừa sửa |
|---|---|
| 1, 3, 5 | not applicable: không thêm bước ghi, dữ liệu hay luồng |
| 2. Restore | fixed here: `blocked`; test nối lại dịch vụ sau khôi phục trực tuyến |
| 4. Mọi đường | fixed here: mọi phần chữ của một mục được kiểm |
| 6. Quyền | fixed here: ref đầy đủ và phiên bản quy tắc |
| 7. Không rõ | fixed here: mục quá lớn, mục bị cách ly |
| 8. Dữ liệu gửi đi | holds: không đổi |
| 9. Bên ngoài daemon | fixed here: tên file theo ổ đĩa |
| 10. Bằng chứng | fixed here: xem F8 và phép làm hỏng có chủ ý dưới đây |
| 11. Tài liệu | fixed here: xem F9 |

Làm hỏng có chủ ý: 42 chỗ, 39 làm test đỏ. Ba chỗ còn lại vẫn là ba phép kiểm trùng nêu ở bảng đầu.

Số lượt: `skill import / lens 2, 4, 6, 7, 10, 11`: round 1 (area total: 1).

## Vòng 2, agy (từ chối: 1 vừa, 4 nhẹ) và test trên Windows

| Lỗi | Bất biến | Xử lý |
|---|---|---|
| Test mới hỏng trên Windows vì đọc đầu ra theo UTF-8 | Test phải nói rõ bảng mã khi đọc đầu ra của tiến trình khác | Tiến trình con chạy với `-X utf8` |
| R2-F1. Bỏ ref đầy đủ, bỏ phần nối lại, bỏ cảnh báo P1 đến P5 mà test vẫn đạt; năm phép kiểm lỗi không nêu mã | Mỗi phép ràng buộc, nối lại và cảnh báo phải có test đỏ khi bỏ nó | Thêm test cho cả ba; test nối lại dùng `OperatorService` thật; nêu mã lỗi ở cả năm chỗ |
| R2-F2. P1 đến P5 không đọc `version` và `changes`; bộ xếp loại dùng sai tên file nguồn | Phép kiểm phải đọc mọi phần được phục vụ, theo đúng tên file được lưu | Thêm hai trường, dùng tên `ORIGIN.json`. Cố ý không đưa `source` và giấy phép vào P1 đến P5: mọi địa chỉ `https://` khớp mẫu đường dẫn ổ đĩa (`s:/`) và email tác giả khớp mẫu danh tính, nên cảnh báo sẽ hiện ở mọi mục |
| R2-F3. Giấy phép bắt đầu bằng "MZ" bị từ chối | Không coi văn bản là file chạy chỉ vì hai chữ đầu | Chỉ từ chối script; ca này chỉ còn cảnh báo |
| R2-F4. Link hỏng cạnh `SKILL.md` báo sai lý do | Mọi mục khác trong thư mục đều là file khác, kể cả khi không mở được | So tên, không mở file |
| R2-F5. `list` gọi skill bị cách ly là `unreadable` và ghi lỗi | Trạng thái do chính sách phải tách khỏi hỏng dữ liệu | Thêm trạng thái `quarantined` |

**Rà cùng loại.** Trạng thái `list` nay lần lượt là `blocked`, `removed`, `quarantined`, `unreadable`, `active`. Các test khác gọi lệnh qua `_run` cùng được sửa bảng mã. Hai câu của vòng 1 chưa đúng và nay được thay: "mọi phần chữ của một mục được kiểm" chỉ đúng cho lệnh rủi ro và bí mật; phép làm hỏng có chủ ý khi đó chưa thử ba chỗ ở R2-F1.

| Lens | Phần vừa sửa |
|---|---|
| 1, 3, 5, 8 | not applicable: không đổi bước ghi, dữ liệu, luồng hay dữ liệu gửi đi |
| 2. Restore | holds: test nối lại nay đi qua `OperatorService` thật |
| 4. Mọi đường | fixed here: R2-F2 |
| 6. Quyền | holds: ref đầy đủ nay có test |
| 7. Không rõ | fixed here: R2-F3, R2-F4, R2-F5 |
| 9. Bên ngoài daemon | fixed here: bảng mã, link hỏng |
| 10. Bằng chứng | fixed here: 48 chỗ làm hỏng có chủ ý, 46 làm test đỏ; hai chỗ còn lại (sai chủ, thiếu người ký) cũng bị lớp khác chặn |
| 11. Tài liệu | fixed here: ghi chú này, F102 |

Số lượt: `skill import / lens 4, 7, 10`: round 2 (area total: 2). Lỗi tiếp theo ở khu vực này thì dừng và hỏi chủ dự án.

## Vòng 3, agy (từ chối: 1 vừa, 2 nhẹ): mốc dừng, chủ dự án chọn

Đây là vòng thứ ba ở khu vực này nên việc sửa dừng lại. Chủ dự án chọn "Làm đơn giản hơn, ghi lại phần còn lại" ngày 2026-12-25.

| Lỗi | Bất biến | Xử lý theo lựa chọn |
|---|---|---|
| R3-F1. So tên theo hệ điều hành sai trên macOS, nơi ổ đĩa bỏ qua hoa thường | Cùng một danh sách phải cho cùng kết quả trên mọi hệ điều hành | Bỏ việc đoán: tên trong danh sách phải đúng từng chữ như trên đĩa |
| R3-F2. Giấy phép hoặc `ORIGIN.json` bị cách ly thì `list` vẫn báo `unreadable` | Trạng thái phải xét mọi phần của skill | Xét mã băm của mọi file |
| R3-F3. Giấy phép bắt đầu bằng "MZ" không được nêu tên lệnh; hai cách giấu script sau BOM | Mọi chữ được nhập phải được quét | Chấp nhận, ghi ở F102 |

**Rà cùng loại.** Không còn chỗ nào trong `brain skill` hỏi quy tắc tên file của hệ điều hành. Link hỏng cạnh `SKILL.md` vẫn bị tính là file khác vì chỉ so tên. Lens 4, 7, 9, 10, 11: fixed here như bảng trên; các lens khác không đổi so với vòng 2.

Số lượt: `skill import / lens 4, 7, 9`: round 3 (area total: 3). Khu vực đã qua mốc dừng: lỗi mới phải hỏi chủ dự án.
