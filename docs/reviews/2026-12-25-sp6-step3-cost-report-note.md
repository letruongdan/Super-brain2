# SP6 bước 3, PR 1, việc 3: `brain report cost`, ghi chú tự kiểm

- **Phạm vi:** lệnh chỉ đọc cho số token của Codex. Thiết kế: `docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md`, mục 3 và 6.
- **Khu vực:** `cost report`: vòng 0 (tổng khu vực: 0). Chưa có lượt duyệt độc lập nào.

## Đối thủ và điều được tin

- Chống: con số bị hiểu sai (thiếu mà trông như đủ, 0 thay cho không biết, đếm hai lần), agent phải chờ lâu, và câu trả lời quá lớn bị đường truyền từ chối.
- Không chống chương trình cùng người dùng ghi số giả: nó đã ghi được vào hàng chờ của hook. Phép kiểm dạng của từng trường khi đọc chỉ để phần trả lời luôn có trần và chữ in ra là chữ đã biết.
- Không làm: dấu vết cho hai bản cùng `usage_ref` khác số. Đó là một câu giới hạn trong thiết kế.

## Cách làm

Không thêm bảng, cờ, chỉ mục hay trạng thái lưu. Mỗi phần quét một đoạn `rowid` có độ dài cố định, nên thời gian không phụ thuộc cỡ kho. Dòng lệnh giữ vị trí, gộp và cộng.

## Bất biến và những nơi đã kiểm

| Bất biến | Nơi đã kiểm |
|---|---|
| Mỗi câu trả lời có trần | Số yêu cầu, số bản ghi quét, thời gian, độ dài tên repo, độ dài từng trường đọc từ kho. Danh sách in ra: repo và model, phiên |
| Phần bị bỏ được nói ra | Dòng bị cắt, phiên bị cắt, bản ghi lặp, yêu cầu không có phiên, bản ghi cũ chưa quét, repo tắt thu, kho từng khôi phục |
| Không biết thì không là 0 | Năm loại số, ở tổng, từng nhóm, từng luồng, từng phiên; kho trống; phép trừ khi thiếu hoặc khi cache lớn hơn input |
| Một yêu cầu tính một lần | Hai bản ghi cùng mã (dòng lệnh gộp sau khi ghép mọi phần); dòng không có mã được đếm riêng |
| Báo cáo cũ không đổi số | `read_requests` là hàm riêng; hai câu SQL cũ không đổi. Bài so hai báo cáo có và không có `model_request` vẫn đạt |

## 11 lens

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước | not applicable: không ghi gì (bài kiểm so file kho trước và sau) |
| 2. Restore | holds: số quay lui cùng kho, báo cáo nói ra. Kho bị thay giữa hai phần thì vị trí được kéo về trong kho mới; bản ghi lặp vẫn chỉ tính một lần |
| 3. Binary và dữ liệu cũ | holds: không đổi schema. Daemon cũ từ chối đường mới bằng một mã lỗi |
| 4. Mọi đường | fixed here: đường mới phải có trong `OPERATOR_PATHS`. Bài chạy daemon thật bắt được chỗ này, gọi thẳng dịch vụ thì không |
| 5. Đồng thời | holds: mỗi phần là một giao dịch đọc ngắn. Bản ghi tới trong lúc đọc nằm ở vị trí cao hơn nên để cho lần sau |
| 6. Quyền | holds: qua cửa của lệnh chủ dự án; chỉ repo của chủ đang bật thu (có bài kiểm cho cả hai) |
| 7. Giới hạn và điều chưa biết | fixed here: xem bảng trên |
| 8. Gì đã ra ngoài | holds: chỉ trả số, tên model, tên repo và mã băm của phiên, cho chủ |
| 9. Bên ngoài daemon | holds: không đọc file nào ngoài kho |
| 10. Bằng chứng | holds: 30 bài. Cố ý làm hỏng 20 chỗ: 16 bị bắt ngay, 3 bị bắt sau khi thêm bài, 1 là phép đổi tương đương. Dữ liệu tự đặt, chưa chạy với Codex thật |
| 11. Tài liệu tự khớp | fixed here: thiết kế mục 3, 5, 6, 8, 10; đặc tả 12.3; hướng dẫn cài đặt |

## Giới hạn cần biết

- Yêu cầu mà Codex không gửi `session_id` được hook gom vào một phiên chung của checkout, nên có thể hiện như một phiên. Chưa thấy ca nào.
- Một bản ghi hỏng (JSON hay giờ sai) làm cả lệnh dừng với `integrity_failure`, như hai báo cáo kia (F140).
- `--since` vẫn quét hết các bản ghi cũ hơn, từng phần nhỏ.
