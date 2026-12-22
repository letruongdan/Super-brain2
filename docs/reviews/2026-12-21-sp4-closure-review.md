# SP4 · Kiểm tra điều kiện đóng ngày 21/12/2026

**Kết luận: giữ SP4-6 mở.** Bước 3B đã đạt trên candidate `cf4541dd`. Hai việc có thể tiến hành song song là thu bằng chứng native cho O9/M2 trên đúng candidate và đưa bản đã duyệt lên PR để chạy hosted CI. Sau đó cần hai kết luận cuối, ký hồ sơ, merge và xác nhận CI main.

## 1. Phạm vi và thay đổi từ 20/12

| Đối tượng | Kết quả đối chiếu |
|---|---|
| Candidate C | `cf4541dd10b4f6d481835ccbe9dc035de483c1d4` là SHA của hai aggregate Windows. |
| Tip local SP4 | `3f7e41e06849f17dc9721c02d84ea26aaffa318f`. So với C chỉ đổi một tệp ghi kết quả gate trong docs/reviews. |
| Remote SP4 | `2609932c850c0510464216a5e2eed758a519e24a`. Nhánh local đi trước 313 commit. |
| Main | `25d22f233655f173960c1012e63fb85e7a3f446e`. Cần ghi lại base và merge SHA mà Actions thực sự sử dụng khi PR được đồng bộ. |
| [PR #4](https://github.com/letruongdan/Super-brain2/pull/4) | OPEN, draft, MERGEABLE, UNSTABLE. Chưa merge. Danh sách review trên PR rỗng tại thời điểm kiểm tra. |

Nguồn quyết định là [kế hoạch đóng SP4](../superpowers/plans/2026-12-20-sp4-final-closure.md), [kế hoạch 19 finding](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md) và [review trước](2026-12-20-sp4-closure-review.md). Bản kế hoạch trên đĩa hiện đã ghi bảy partition theo quyết định G1. Workflow cũng dùng bảy partition Windows và aggregate cùng số lượng.

## 2. Ma trận nghiệm thu

| Bước | Trạng thái | Việc còn lại hoặc căn cứ |
|---|---|---|
| 0 và 2 · Ghim nguồn | Xác định được C | Dùng C cho bằng chứng, ghi quan hệ với HEAD tài liệu và SHA merge thử. Nếu có sửa đổi thực thi, ghim lại bản mới. |
| 1A và 3A · O9/M2 | Chờ bằng chứng | Receipt native đã commit ở `149250e7`. Cần đối chiếu biên bản mới cho task thật. |
| 1B · Seal | Đạt kiểm tra Task9 | 339 tệp khớp, biến CI khớp, bốn biên bản trước/sau đều OK. Khi ký lưu cả hồ sơ người giữ oracle độc lập. |
| 1C · Phân loại CI cũ | Đã có sửa và review theo nhóm | Kiểm lại những job lỗi cũ trên bản mới. Lỗi trên remote thuộc SHA trước. |
| 3B · Windows local | **Đạt** | 14 worker, hai aggregate và hai benchmark được chấp nhận trên C. |
| 3C · Hosted CI | **Chưa đạt** | Chưa có run trên phiên bản mới của SP4. PR vẫn giữ SHA cũ. |
| 4 · Hai review cuối | Chờ xác nhận | Các review kỹ thuật từng nhóm có phạm vi riêng. Cần hai verdict tổng hợp trên phiên bản và bằng chứng cuối. |
| 5 · Merge và bàn giao | Chưa thực hiện | Sau ký, xác minh main chứa thay đổi và có kết quả CI sau merge. |

## 3. Bằng chứng 3B đã kiểm trực tiếp

| Chỉ số | Python 3.11.9 | Python 3.14.3 |
|---|---:|---:|
| Worker accepted | 7/7 | 7/7 |
| Aggregate accepted | Có | Có |
| Tổng số test | 5.404 | 5.404 |
| Passed / skipped | 5.344 / 60 | 5.344 / 60 |
| Failed / error / xfailed / xpassed | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| test_job_seconds | 276,594 giây | 268,495 giây |
| Benchmark accepted | Có | Có |

Hai aggregate ghi cùng inventory `sha256:51fd302dc80ed9113820cd5de90eab7f19fd91b072255974846d1db701948c57`. So với ngày 14/12, mỗi bản Python có thêm 93 ca đạt, số skip vẫn là 60. Thời gian trong bảng là số đo aggregate của gate, khác với tổng thời gian chạy tuần tự trên máy.

- [Receipt 3.11](</C:/Users/letru/sb2-trusted-local/evidence/cf4541dd/a1/py311/aggregate/attempt-20261221T011813743840Z-696c415d/receipt.json>) mang digest `sha256:15bd3d4afbbba02f567bb6d7dbfffe4eabcd4f6ba5124afc5ced3e8a8685ab9d`.
- [Receipt 3.14](</C:/Users/letru/sb2-trusted-local/evidence/cf4541dd/a1/py314/aggregate/attempt-20261221T014800544038Z-61335d97/receipt.json>) mang digest `sha256:06cf2d67b80410fc94b87164da52dd594495f077720aae87b90d07716c217940`.
- [Thư mục chứng cứ](</C:/Users/letru/sb2-trusted-local/evidence/cf4541dd/a1>) chứa worker, log, benchmark và bốn kết quả kiểm seal trước/sau. Chạy lại test_lock với digest lấy từ biến GitHub cho kết quả OK trên 339 tệp. Digest hiện tại là `sha256:d458d4bfb87fd801395fd4036505598109a1261a08578e82686507215134fb31`.
- [Review R5 phân bổ tải](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/reviews/2026-12-21-sp4-partition6-codex-r5-review.md>) cho phép chuyển sang 3B. [Biên bản bổ sung sau lần chạy](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/reviews/2026-12-21-sp4-partition6-shard-balance-fix-note.md:95>) ghi kết quả trên C và cập nhật biến CI. Hai mục từng chờ trong review R5 đã có bằng chứng thực hiện.

## 4. Đánh giá 19 finding và M2

[Ledger](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/2026-12-10-sp4-remediation-ledger.md>) lưu 19/19 ở trạng thái closed của đợt trước. Bản ký cuối cần bổ sung mốc sau khi F16 được mở lại và thay đổi gate/O9. Không có kết luận tái phát đồng loạt từ lần kiểm tra này.

| Luồng | Đánh giá hiện tại |
|---|---|
| A · F01–F03 | Có sửa và review O9. Cần receipt hồ sơ tương ứng build thực thi, đúng công cụ, cấu hình, tài khoản, kênh quan sát và TTL. |
| B · F04–F10 | Có kết quả hồi quy chung trên C. Giữ bằng chứng riêng về kiểm quyền trước gửi, snapshot, holder, quota, settlement và mốc hoạt động phiên khi ký. |
| C · F11–F15 | Giữ bằng chứng CLI/operator, activation, default, dormant và resource. Ca promotion thật, pin và biến thể thuộc 3A. |
| D · F16–F18 | [Mã native](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/scripts/rehearse_m2.py:2036>) xử lý checkout thật và [kiểm nguồn](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/scripts/rehearse_m2.py:3462>). [Receipt trong repo](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/sp4-5-m2-receipts/native-m2-receipt.json>) vẫn ghi `149250e7` và thiếu real_task_provenance. Cần bằng chứng mới về task thật và ACK. |
| E · F19 | Phần local đã đạt. Kiểm hosted theo quy trình PR để khép yêu cầu CI của mốc. |

**Điều kiện chấp nhận 3A.** Nếu nhóm đã chạy riêng, lấy receipt gốc trước khi quyết định chạy lại. Ghi mã nguồn, build và định danh Git của X/Y, task được duyệt, artifact có đối chứng, nguồn real_git_checkout và synthetic_repos_seeded=false. Xác minh daemon mặc định, lớp 2, A ghi tại X, B dùng ở X, Y bị từ chối trước promotion và B nạp ở Y sau approval thật. So Delivery, ServedReceipt và ReadAck với task, principal, full ref, digest của mọi resource. Kiểm mất ACK, file local trùng digest, biến thể và pin. Phiên bị dừng cần draft/patch đúng task hoặc pending đúng binding. Ghi rõ nhánh thực tế. Giữ fixture riêng.

## 5. Công việc còn lại theo thứ tự

1. **Song song A/D và CI.** A/D kiểm chứng cứ O9/M2 cho C, thực hiện ca còn thiếu trong phạm vi được duyệt. Điều phối CI đồng bộ PR #4 khi được phép, kiểm head/base/merge SHA và chạy workflow pull_request. Nếu giữ HEAD tài liệu, lưu diff một tệp so với C.
2. **Chốt 3C.** [Run CI cũ](https://github.com/letruongdan/Super-brain2/actions/runs/49292823871) thất bại. [Windows M1](https://github.com/letruongdan/Super-brain2/actions/runs/49292823908) bị bỏ qua. Cả hai ở `2609932c`. Thu kết quả hosted mới của hai Python, bảy worker mỗi phiên bản, aggregate, benchmark, JUnit và kiểm seal. Kiểm các ca dùng chung phụ thuộc OS và required checks của nhánh theo chính sách Windows-first.
3. **Ký bước 4.** Reviewer có thể đọc diff song song với 3A/3C. Chốt sau khi đủ bằng chứng, ghi hai verdict và phạm vi, cập nhật ledger F16 và hồ sơ SP4-6. Nếu có thay đổi code, test, runner, cấu hình hoặc seal, đánh giá lại tính hợp lệ của 3B và chạy lại các gate bị ảnh hưởng.
4. **Đóng bước 5.** Khi được duyệt, chuyển PR sang ready, merge, xác minh SHA và CI main, ghi báo cáo cuối và bàn giao SP5/SP6.

**Giới hạn của báo cáo.** Đã đọc trực tiếp Git, trạng thái PR/Actions, receipt local và các tài liệu nêu trên. Đã chạy kiểm seal. Chưa chạy lại M2, toàn suite hay từng mutation. Các thư mục chứng cứ ngoài repo chưa được cung cấp có thể chứa biên bản bổ sung. Báo cáo giữ nguyên PR, mã nguồn và quyết định nghiệm thu của nhóm triển khai.
