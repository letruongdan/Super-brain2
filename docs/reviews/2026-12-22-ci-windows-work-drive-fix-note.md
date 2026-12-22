# Dữ liệu test trên Windows chuyển sang ổ làm việc của máy CI

Sửa hai lỗi lúc có lúc không trên Windows: C1 (`daemon exited uncleanly`) và C6/T13 (`daemon unavailable`). Không đổi `src`.

`CI Windows test data location / 9: round 1 (area total: 1)`

## Nguyên nhân

Test đặt kho dữ liệu dưới `%LOCALAPPDATA%\superbrain-tests`, tức ổ `C:` của máy GitHub. Ổ này có lúc khựng hơn một giây khi ghi xuống đĩa. Các test này chạy với hạn thật của sản phẩm: 1 giây cho bắt tay, 2 giây cho dừng daemon.

| Lượt chạy | Dữ liệu test | Kết quả |
|---|---|---|
| [51006339809](https://github.com/letruongdan/Super-brain2/actions/runs/51006339809), 11 job đầu đã xong | `C:` | Gặp lại cả hai lỗi. Đầu dò riêng đo 77 lần khựng trên 0,3 giây ở `C:` (lâu nhất 1,467 giây) và 4 lần ở `D:` (lâu nhất 0,385 giây) |
| [51010228479](https://github.com/letruongdan/Super-brain2/actions/runs/51010228479), 18 job | `D:` | Không gặp lại hai lỗi. `C:` vẫn khựng, lâu nhất 1,833 giây. 3 job lỗi vì quyền ở gốc `D:\` |
| [51012320106](https://github.com/letruongdan/Super-brain2/actions/runs/51012320106), 44 job, đúng bước CI trong thay đổi này | `D:` | Không gặp lại hai lỗi, không lỗi quyền |

- C1: một `COMMIT` mất 1,93 giây trên `C:`, cộng 0,89 giây của một tác vụ khác, nên vượt 2 giây dành cho việc dừng.
- `daemon unavailable`: máy chủ báo hết hạn bắt tay sau khi việc bắt tay mất khoảng 1,8 giây. Cùng nguồn khựng là giả thuyết hợp lý nhất, nhưng chưa đo trực tiếp được bước nào bị chặn.

Ở lượt 44 job, 9 job đỏ. Tám job (phần 4 và 5) đỏ vì lượt thử dùng `ci.yml` rút gọn, còn test ở đó kiểm chính `ci.yml`. Job còn lại là một phép so thời gian thuần CPU, 0,309 giây so với mốc 0,25 giây, thuộc B7.

## Thay đổi

Bước "Prepare physical temporary directory" trên Windows đặt `LOCALAPPDATA` thành `D:\sb2-local`. Sản phẩm từ chối kho dữ liệu khi thư mục cha không đáng tin, nên bước này còn:

- đổi chủ `D:\` sang nhóm Administrators (máy GitHub để là NETWORK SERVICE);
- bỏ quyền của Authenticated Users ở gốc `D:\` (3 trên 18 máy có quyền sửa này).

Kiểm tra quyền của sản phẩm giữ nguyên. Bước này chỉ siết quyền trên máy CI dùng một lần.

## 1. Invariant

Test dùng hạn thời gian thật của sản phẩm phải đặt dữ liệu trên ổ không tự khựng lâu hơn các hạn đó.

## 2. Sibling sweep

- Sáu job của `ci.yml` dùng chung một khuôn, nên cùng có bước này; Ubuntu và macOS bỏ qua phần Windows.
- `gate-windows-aggregate`: có cùng thay đổi. Benchmark đặt dữ liệu qua `make_trusted_test_dir` (`scripts/perf_probe.py`), nên cũng chuyển sang `D:`. Trước khi sửa, benchmark Windows 3.11 đã đỏ vì một `COMMIT` chưa xong sau 1,46 giây (lượt 51018997997). Chưa chạy thử job này.
- `trusted_tmp`, `make_trusted_test_dir`, `inc2_fixture`, `test_kernel_daemon`, `test_restore`, `test_apply_backup_mode`, `scripts/gate.py`: đều đọc `LOCALAPPDATA`, nên đều chuyển theo.
- `TEMP`, `TMP`, `TMPDIR`: đã nằm trên `D:` từ trước.
- `windows-m1.yml`: vẫn đặt dữ liệu trên `C:`. Chưa đổi vì nó có niêm phong riêng (`SP2_M1_TEST_SEAL_SHA256`) và chưa gặp hai lỗi này.
- Máy cá nhân: không ảnh hưởng, chỉ CI đổi biến này.
- C1 trên Ubuntu 3.14 (6 test trong một job, 2026-12-22): thay đổi này không chạm tới, nên C1 còn mở cho Ubuntu.
- T2, T3, T12: cùng kiểu quá hạn trên Windows, có thể cùng nguyên nhân nhưng chưa chứng minh.

## 3. Lens table

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước bền | not applicable: máy CI dùng một lần, bước lỗi thì job dừng |
| 2. Restore, rollback | not applicable: không đổi kho dữ liệu của sản phẩm |
| 3. Binary cũ, dữ liệu cũ | not applicable: không đổi định dạng |
| 4. Mọi đường tới invariant | fixed here: cả worker và aggregate; `windows-m1.yml` nêu ở mục 2 |
| 5. Đồng thời, tắt | holds: hạn 1 giây và 2 giây giữ nguyên |
| 6. Quyền và danh tính | holds: không nới kiểm tra thư mục cha của sản phẩm |
| 7. Fail closed | holds: `icacls` lỗi hoặc thư mục đã có thì job dừng; máy có quyền lạ khác thì sản phẩm vẫn từ chối |
| 8. Dữ liệu gửi ra | not applicable: artifact không đổi |
| 9. Thế giới bên ngoài | fixed here: đã gặp hai kiểu quyền gốc `D:\` khác nhau trên cùng bản máy, bước này xử lý cả hai |
| 10. Bằng chứng | holds: test đối chiếu khuôn bắt được khi một job thiếu bước này; giới hạn ở mục 4 |
| 11. Tài liệu nhất quán | fixed here: `deferred-work.md` và backlog thời gian |

## 4. Kiểm chứng và giới hạn

- Các test về CI trong `test_gate_receipt.py`, cùng `test_t9_ci_seal.py` và `test_t9_ci_checkout_bytes.py`: đạt trên Linux.
- Đột biến: bỏ phần Windows ở riêng job `gate-windows-aggregate` thì test đỏ.
- 44 job sạch không chứng minh lỗi đã hết hẳn. Gặp lại trên Windows thì mở lại C1 hoặc C6.
- Lượt 44 job không ghi quyền gốc của từng máy, nên việc có máy kiểu thứ hai trong đó là suy ra từ tỉ lệ 3 trên 18.
- Chưa chạy `graphify update .` vì container không có lệnh `graphify`.
- Đã niêm phong lại sau khi PR #9 ghép (`4e7f6c85`), giữ nguyên danh sách selector; chỉ `ci.yml` và `ci_gate_jobs.txt` khác digest. Giá trị mới của `T9_TEST_SEAL_R19_SHA256` là `sha256:6383e2d7f18e2bd6c9fa76a6c956a35b752b509210f3326abcdcef57ec62076c`, chờ chủ dự án duyệt. Đến lúc đó CI của PR này đỏ ở bước kiểm niêm phong.
