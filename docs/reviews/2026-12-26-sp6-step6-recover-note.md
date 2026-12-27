# SP6 bước 6 phần A: `brain recover` (F108)

Vòng theo quy tắc dừng: `disaster recovery / đường cùng bất biến`: vòng 5 (tổng vùng: 5), đã dừng. Hai vòng đầu review thiết kế, hai vòng sau review mã. Nếu vòng 5 còn lỗi thì dừng và hỏi chủ dự án.

## F108: khóa sau khôi phục thảm họa không có lối ra, và lối ra trong mã bỏ sót bài học

**Bất biến.** Khi brain mất hồ sơ thu hồi, thứ gì đang phục vụ được mà không còn hồ sơ đều phải được chủ kho xác nhận trước khi phục vụ lại; chữ ký phủ đúng những gì chủ kho đã thấy.

**Rà các chỗ cùng bất biến.**

| Chỗ | Kết quả |
|---|---|
| Phiên bản skill, mọi chủ, mọi trạng thái | Đã có trong `reconcile_skill_blocks`, giữ nguyên |
| Bài học, mọi chủ, mọi trạng thái | Sửa ở đây: bản kê thiếu phần bài học bị từ chối ngay ở kho policy |
| Bài học mất nội dung | Vẫn hiện; từ vòng 3 thì bị bỏ khi ký |
| Phần còn hồ sơ thu hồi hay cách ly | Giữ nguyên lệnh chặn, nằm ở nhóm riêng, không được gọi là đã xác nhận |
| Lệnh in danh sách rồi mới ký | Lệnh từ chối ký khi digest của thử thách khác danh sách đã in |
| Kho chính đổi hoặc bị khôi phục sau khi in | Danh sách được dựng lại ngay trước khi lấy khóa ghi; dưới khóa, `restore_epoch`, tập skill và các cột của bài học được đối chiếu lại |
| Người không phải chủ kho | Bị từ chối trước khi thấy nội dung |
| `brain doctor`, cả khi chạy qua daemon lẫn khi có repo | Báo `storage.recovery_lock` |
| Không có lệnh tạo bản sao lưu; `brain restore` chỉ nhận file duyệt làm tay | Chưa sửa, ghi ở F190 và F191 |

**Bảng 11 góc nhìn.**

| # | Kết luận |
|---|---|
| 1 Chết giữa hai bước bền | holds: mọi thay đổi nằm trong một giao dịch của kho policy; chết trước commit thì khóa còn nguyên |
| 2 Khôi phục và quay lui | fixed here: khôi phục kho chính, hoặc thảm họa lần nữa sau khi đã mở, đều đặt lại khóa; có test |
| 3 Bản cũ, dữ liệu cũ | holds: không đổi schema; bài học cũ thiếu `text_key` được tính lại từ nội dung |
| 4 Mọi đường tới cùng bất biến | fixed here: xem bảng rà |
| 5 Đồng thời và hạn giờ | holds: khóa ghi kho chính giữ tới lúc commit, như phần skill trước đây; danh sách dài được đọc theo trang của cùng một digest |
| 6 Quyền và danh tính | fixed here: chỉ chủ kho; chữ ký phủ ID, epoch, phiên bản và digest |
| 7 Từ chối khi vượt trần hoặc không rõ | fixed here: ID hay digest lạ bị từ chối, không đổi gì |
| 8 Dữ liệu rời máy | holds: chỉ in ra cho chủ kho; log và thông báo lỗi không mang nội dung |
| 9 Thế giới ngoài daemon | not applicable: lệnh không ghi file nào ngoài kho |
| 10 Bằng chứng | fixed here: 20 test, gồm một lần chạy daemon thật với lệnh thật; các đột biến ở dưới |
| 11 Tài liệu khớp nhau | fixed here: đặc tả 5.7, runbook doctor mục 6, F108 |

## Thử phá mã

17 lần sửa sai một điều kiện trong mã mới. Lần đầu 6 lần không bị test nào bắt; 5 test được thêm và cả 6 bị bắt khi chạy lại. Lần thứ 7 không bị bắt là phép kiểm chủ của chữ ký trong `Recovery.commit`: cửa duyệt chung đã kiểm điều đó trước (`approvals.py`), nên dòng thừa được bỏ.

## Vòng 3: review mã 426bebb0

Người review là agy, vì Codex hết tín dụng; agy chỉ đọc mã, không chạy test. Kết luận REJECTED với 8 điểm. Bốn điểm (1, 3, 4, 6a) đã được tái hiện trên kho thử trước khi sửa.

| # | Bất biến | Kết quả |
|---|---|---|
| 1 | Mỗi trang trả về phải qua được mọi trần của kênh gửi | Sửa: trang dừng ở 1.024 dòng hoặc 800.000 byte. Test với 1.025 dòng đi qua đúng phép kiểm của kênh gửi |
| 2 | Cửa ghi tự chứng minh thứ gọi là chặn thì đang bị chặn, thứ gọi là xác nhận thì không | Sửa ở `apply_lesson_answers`, `check_lessons_unchanged` (thêm `text_key`) và phép so digest của skill |
| 3 | Nhóm chủ thấy phải là kết quả của đúng phép quyết định việc phục vụ | Sửa: skill xét theo digest như lúc phục vụ; bài học đi qua chính `ServingRule`, kèm các câu chữ mà bản kê này thu hồi |
| 4 | Thứ không đọc được không thể thành thứ đã xác nhận | Sửa: bài học không đọc được câu chữ bị bỏ khi ký, và bản in nói rõ |
| 5 | Bản kê và mã phải mô tả cùng một cơ chế | Sửa tài liệu A3. Không có đường nào để kho đổi giữa hai bước: cùng một lời gọi, trên luồng duy nhất ghi kho |
| 6 | Tên do agent đặt không được tạo ra dòng của bản in; thứ được ký phải được in | Sửa: mỗi dòng in ra là một dòng; in thêm chủ, epoch và digest của cả mục |
| 7 | Mọi cách chạy `brain doctor` đều báo khóa | Sửa: `--offline` cũng báo; không hỏi được thì WARN. `get_health(deep=true)` không báo, ghi trong runbook, vì lần chạy đã lưu có thể cũ hơn chữ ký |
| 8 | Mỗi test chỉ kiểm "không có" phải có cặp "có" | Sửa sáu test cũ; test thảm họa lần hai có bài học và có cả bản sao lưu sau khi mở khóa; test daemon thật chạy `brain doctor` sau khi mở khóa, cả `--offline` |

**Rà các chỗ cùng bất biến.**

- Trần của kênh gửi (1): `quarantine` và `drop` là danh sách trong yêu cầu nên đã bị chặn ở 1.024 trước khi tới đây; một skill có tối đa 16 file phụ; một dòng luôn nhỏ hơn trần. Giới hạn 1.024 mục cho `--drop` được ghi vào thiết kế.
- Phép quyết định việc phục vụ (3): bài đã bị báo sai trước đây cũng bị gọi nhầm là sẽ dùng lại, cùng lớp lỗi, đã sửa và có test.
- Bản in (6): `brain skill` và `brain lesson` in JSON nên dấu xuống dòng đã được mã hóa; trang review dùng `keep=""`.
- Không đọc được (4): skill luôn có tên trong dòng của nó nên chủ vẫn thấy; `resources_json` hỏng thì cả bản kê dừng, không mở khóa.

**Bảng 11 góc nhìn cho phần vừa sửa.**

| # | Kết luận |
|---|---|
| 1 | holds: vẫn một giao dịch của kho policy |
| 2 | holds: `text_key` rỗng của dòng cũ vẫn được chấp nhận; test khôi phục lần hai mở rộng |
| 3 | holds: không đổi schema |
| 4 | fixed here: điểm 3 và 7 |
| 5 | holds: không thêm luồng hay khóa |
| 6 | fixed here: điểm 2, 3, 6 |
| 7 | fixed here: điểm 1, 4 và WARN khi không hỏi được |
| 8 | holds: phần đọc `--offline` không ghi gì vào kho; bản in chỉ tới chủ kho |
| 9 | holds: `--offline` từ chối đường dẫn là link, và dùng thư mục tạm bị xóa sau khi đọc |
| 10 | fixed here: điểm 8; 14 lần sửa sai mã mới đều bị test bắt (một lần sót ở lượt đầu, đã thêm test) |
| 11 | fixed here: A2, A3, runbook doctor mục 2 và 6 |

## Vòng 4: review mã 27f60343

Người review là Codex, chỉ đọc mã. Kết luận REJECTED với 9 điểm. Không điểm nào cho phép thứ gì hoạt động lại qua lệnh thường mà chủ chưa thấy. Vì vùng này đã ở vòng 4, cách sửa là **bớt trạng thái**, không thêm phép kiểm: bỏ hẳn cờ `erased`, và khóa chữ đã ghi thì không tính lại.

| # | Bất biến | Kết quả |
|---|---|---|
| 1 | Mọi trạng thái mà một lần mở khóa thành công để lại phải mở khóa được lần nữa | Sửa: khóa chữ đã ghi ở kho chính luôn được dùng nguyên. Trước đó, bài cũ bị mất rồi có lại câu chữ làm lần mở khóa sau luôn bị từ chối. Test sáu trường hợp, mỗi trường hợp hai lần thảm họa |
| 2 | Cửa ghi chỉ nhận "bị chặn" khi có dữ kiện bền | Sửa bằng cách bỏ cờ: "bị chặn" chỉ còn nghĩa là có cách ly trong kho policy; bài đã xóa hay bị mất thì bị bỏ |
| 3 | Khóa chữ được thu hồi phải là khóa đã ký | Sửa: `text_key` nằm trong bản được ký. Còn lại: cửa không tự tính khóa của bài cũ, ghi là giới hạn ở A3 |
| 4 | Lời hứa trong danh sách không được rộng hơn điều đã xét | Sửa lời: "có thể được dùng lại, ở nơi hợp điều kiện của nó" |
| 5 | Chỉ kho đã đọc và hiểu được mới được nói là không có khóa | Sửa: thiếu file, file rỗng, thiếu bảng, dòng hỏng, kho mới hơn mã đều thành "không rõ". Có test cho từng trường hợp |
| 6 | Chẩn đoán offline chỉ ghi ngoài thư mục dữ liệu | Không sửa, F196: chỉ xảy ra khi chính chủ đặt `TEMP` trong thư mục dữ liệu |
| 7 | Báo cáo hứa điều gì thì phải có điều đó | Sửa runbook: `--fix` không có mục này, hãy chạy lại `brain doctor` |
| 8 | "Không có" chỉ có nghĩa trong một báo cáo hợp lệ | Sửa test: đọc báo cáo JSON và kiểm một mục luôn có trước |
| 9 | Ghi chú khớp với mã | Sửa bảng rà ở trên |

**Rà các chỗ cùng bất biến.** Khóa chữ còn được tính ở `finish_revocations` và lúc ghi bài: `finish_revocations` chép đúng khóa mà kho policy đã ghi, nên hai kho luôn nói cùng một khóa. Cờ `erased` chỉ có ở phần này. Phần đọc báo cáo doctor cũ đã coi file rỗng và kho mới hơn là lỗi riêng của nó.

**Bảng 11 góc nhìn cho phần vừa sửa.** 1 holds (vẫn một giao dịch). 2 fixed here (điểm 1). 3 fixed here (dòng cũ thiếu khóa, kho mới hơn mã). 4 fixed here (điểm 7). 5 holds (không thêm luồng hay khóa). 6 fixed here (điểm 2, 3). 7 fixed here (điểm 5). 8 holds (chỉ in cho chủ). 9 holds, trừ F196. 10 fixed here (điểm 8, thử phá mã). 11 fixed here (điểm 4, 7, 9).

## Vòng 5: review mã 8ba95ba8, mốc dừng

Codex nêu 3 điểm: khóa chữ của bài rất cũ, dòng khóa bị sửa tay khi chẩn đoán offline, và một câu chữ. Theo quy tắc dừng, không sửa thêm. Chủ dự án chọn "Chấp nhận, ghi vào việc hoãn" ngày 2026-12-27: F197.
