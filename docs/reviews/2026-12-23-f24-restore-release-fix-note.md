# F24: restore main store phải ghi việc thả dữ liệu vào sổ cái

Nguồn: phát hiện B1 khi duyệt bước 3 của SP5. Lỗi có sẵn từ trước SP5, chủ dự án chọn sửa ở PR riêng ngày 2026-12-23.

**Invariant.** Khi restore main store thả một dòng giữ, sổ cái phải ghi việc thả đó, để kết quả không phụ thuộc policy store còn nhớ lệnh xóa hay không.

**Lỗi.** Khi restore main store, nhánh dữ liệu đã bị xóa dùng `DELETE` thẳng vào bảng, không ghi `cas.release`. Sổ cái vẫn nói dữ liệu đang được giữ; chỉ bản ghi xóa trong policy store che điều đó. Restore policy store về trước lệnh xóa rồi dựng lại projection thì dữ liệu đã xóa đọc lại được, hoặc kho báo hỏng nếu đã dọn rác.

**Cách sửa.** Dữ liệu đã bị xóa và dữ liệu hết hạn đi chung một đường: cùng một giao dịch, cùng `txn.release`, chỉ khác lý do (`tombstoned`, `expired`). Bỏ câu `DELETE` riêng. Không thêm trạng thái, bảng hay cờ nào.

**Đối thủ.** Không có. Đây là lỗi đúng sai của dữ liệu khi chủ máy tự restore, không phải lớp phòng thủ.

## Nơi cùng quy tắc đã xem

| Nơi | Kết quả |
|---|---|
| `HolderProjection.apply` (`storage/cas.py`) | Nơi duy nhất còn ghi vào bảng dòng giữ; tìm toàn bộ `src` không còn câu ghi thẳng nào khác |
| `Store.reconcile_policy` | Ghi `cas.release` cho thứ còn trong bảng (trường hợp dòng giữ đã mất trước đó: F25). Sau restore nó chỉ thả thứ còn giữ, nên không thả hai lần |
| `expire_due` và nhánh hết hạn khi restore | Đúng sẵn. Dữ liệu vừa bị xóa vừa hết hạn được thả một lần với lý do `tombstoned`, không vào danh sách `expired_holders`, như trước |
| Restore về schema cũ hơn 5 | Không chạy đoạn này; `reconcile_policy` thả khi mở lại, nên phải mở kho trước khi restore policy store. Sản phẩm luôn restore về schema mới nhất, chỉ test truyền danh sách migration ngắn mới gặp |
| Restore policy store trước, main store sau | Cả hai kho đều quay về trước lệnh xóa, nên dữ liệu có lại. Đây là hành vi của spec 5.7, không đổi |
| Cách ly (`quarantine`) | Không đổi: spec 5.7 nói restore policy store có thể gỡ cách ly và phải báo trước khi duyệt |

## Lens

| Lens | Kết quả |
|---|---|
| 1. Sập giữa hai bước | Giữ: mọi thay đổi nằm trong một giao dịch trên bản tạm, trước khi tráo thư mục |
| 2. Restore quay lui | Sửa ở đây: sau restore main store, sổ cái tự nhớ việc đã thả. Đường khác còn dựa vào policy store: F25 |
| 3. Bản cũ, dữ liệu cũ | Giữ: `cas.release` với lý do `tombstoned` đã có sẵn, không đổi định dạng. Giới hạn: kho đã restore bằng bản cũ vẫn thiếu dòng này, bản sửa không vá ngược. Bản sao lưu có `handler_version` mới hơn: F26 |
| 4. Mọi đường tới cùng quy tắc | Sửa ở đây: hai nhánh dùng chung một hàm; xem bảng trên |
| 5. Chạy song song | Giữ: vẫn cần khóa ghi và kho đang đóng |
| 6. Quyền | Không áp dụng: không đổi ai được restore |
| 7. Từ chối khi không chắc | Giữ: lỗi khi ghi sổ cái làm hỏng cả lần restore, kho đang dùng không bị đụng |
| 8. Dữ liệu ra ngoài | Sửa ở đây: dữ liệu đã xóa không đọc lại được qua đường restore này; giới hạn ở lens 3 và F25 |
| 9. Bên ngoài dịch vụ nền | Không áp dụng |
| 10. Bằng chứng | Hai test, đều trượt trên code cũ: một test ở tầng kho với hai loại dữ liệu, blob dùng chung và trường hợp vừa xóa vừa hết hạn; một test qua bài học, có và không dọn rác |
| 11. Tài liệu | Sửa ở đây: F24 đóng, F25 thêm vào `deferred-work.md` |

**Đếm vòng.** Restore / lens 2: vòng 1 (tổng khu vực 1).

## Duyệt độc lập, vòng 1

Một Claude mới duyệt `7f2fdfbd`: **đồng ý**, không có lỗi chặn. Năm bản làm hỏng code đều bị test bắt. Hai phát hiện mức thấp, đều có từ trước:

- Dòng giữ ghi vào sổ cái khi chủ của nó đã bị xóa, hoặc dựng lại projection trước khi áp lệnh xóa, vẫn thiếu dòng thả. Ghi thành F25, phải xử lý trước khi bước 4 thêm lệnh xóa.
- Restore về schema cũ hơn 5: đã ghi rõ giới hạn trong bảng trên.

`agy` (Gemini Neon XHigh) đọc cùng commit: **đồng ý**, không có lỗi mới. Hai lỗi có từ trước đã được tái hiện trên cả `main` và nhánh này: F25, và F26 (mức thấp).

Hai người duyệt cũng chỉ ra vài câu quá mạnh trong ghi chú này; đã sửa.
