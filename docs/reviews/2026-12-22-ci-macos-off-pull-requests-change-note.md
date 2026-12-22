# Bỏ các ô macOS khỏi CI của pull request

Chủ dự án duyệt ngày 2026-12-22. Đây là thay đổi chính sách, không phải trả lời một finding.

**Thay đổi.** Hai job `gate-macos-*` có điều kiện `github.event_name != 'pull_request'`. `ci.yml` thêm `workflow_dispatch`. Windows và Ubuntu giữ nguyên điều kiện cũ. Khuôn `ci_gate_jobs.txt` có thêm chỗ điền `@GUARD@`; giá trị theo từng hệ điều hành nằm trong `test_gate_receipt.py`.

**Lý do.** Trong 8 lượt CI đầy đủ ngày 21 và 22/12 (lần chạy đầu), Windows xong ở trung vị 11 phút, macOS 30 phút và luôn xong cuối; 4 trên 8 lượt có job macOS bị huỷ.

**Đánh đổi.** Lỗi riêng của macOS chỉ lộ ra sau khi ghép vào `main`, trừ khi chạy tay trước.

## 1. Invariant

Mỗi ô CI chỉ được bỏ qua theo đúng điều kiện đã duyệt cho hệ điều hành đó, và một ô bị bỏ qua không được tính là bằng chứng đạt.

## 2. Sibling sweep

- `gate-macos-worker` và `gate-macos-aggregate`: cùng điều kiện, nên aggregate không chạy khi thiếu worker.
- Job Ubuntu và Windows: điều kiện không đổi, test đối chiếu từng hệ điều hành.
- Push vào `main` và các nhánh đã khai báo: vẫn chạy đủ ba hệ điều hành.
- Loại trừ `sp2-5-integration` trên macOS: đã nằm trong điều kiện mới, vì nhánh đó chỉ bị loại ở sự kiện pull request.
- `windows-m1.yml`: không đổi.
- `test_t9_ci_seal.py`: vẫn đòi đủ sáu job và hai lần kiểm niêm phong ở mỗi job.
- A1 trong `deferred-work.md`: vẫn cần một lượt xanh đủ ba hệ điều hành trên `main`.
- Branch protection: `main` chưa bật (kiểm qua API ngày 2026-12-22), nên không có check bắt buộc nào bị ảnh hưởng.

## 3. Lens table

| Lens | Kết quả |
|---|---|
| 1. Crash giữa hai bước bền | not applicable: không có trạng thái bền |
| 2. Restore, rollback | not applicable: không chạm kho dữ liệu |
| 3. Binary cũ, dữ liệu cũ | not applicable: không đổi định dạng dữ liệu |
| 4. Mọi đường tới invariant | holds: pull request, push và chạy tay đều đã xét ở mục 2 |
| 5. Đồng thời, tắt | not applicable: không đổi mã chạy |
| 6. Quyền và danh tính | holds: digest niêm phong vẫn lấy từ biến của repo; chạy tay cần quyền ghi |
| 7. Fail closed | holds: sự kiện không phải pull request đều chạy macOS |
| 8. Dữ liệu gửi ra | not applicable: artifact không đổi |
| 9. Thế giới bên ngoài | holds: GitHub thiếu máy macOS không còn chặn pull request; `main` vẫn có thể gặp |
| 10. Bằng chứng | holds: test khoá điều kiện theo hệ điều hành; đột biến ở mục 4 bị bắt |
| 11. Tài liệu nhất quán | fixed here: kế hoạch song song ghi cách CI áp dụng mục 3 và mục 5 |

## 4. Kiểm chứng

- `test_gate_receipt.py`, `test_t9_ci_seal.py`, `test_t9_ci_checkout_bytes.py` trên Linux, Python 3.11: 251 đạt, 2 bỏ qua, 1 lỗi. Test lỗi là `test_r36_...[aggregate_manifest_artifact_read_oserror]`; nó cũng lỗi trên `main` gốc trong cùng container, vì container chạy bằng root nên `chmod 0` không chặn được việc đọc.
- Bốn đột biến đều bị test bắt: macOS worker dùng điều kiện cũ; macOS aggregate bỏ điều kiện; Ubuntu bỏ qua pull request; thiếu `workflow_dispatch`.
- Chưa chạy: CI trên GitHub, Windows, Python 3.14. Chưa chạy `graphify update .` vì container không có lệnh `graphify`.

Đã niêm phong lại sau khi PR #7 ghép (`bcf46bce`), giữ nguyên danh sách selector; chỉ ba file ở mục Thay đổi khác digest. Giá trị mới của `T9_TEST_SEAL_R19_SHA256` là `sha256:01dea99e352f84b50409023df76c9a1057722638f49f72c002d75a22c84771b8`, chờ chủ dự án duyệt.
