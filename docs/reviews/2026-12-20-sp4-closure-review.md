# SP4 · Rà soát điều kiện đóng task ngày 20/12/2026

**Quyết định đề xuất — giữ SP4-6 mở.** Đã sửa đường chạy native F16, có phê duyệt cho các thay đổi mới và seal khớp. Chưa đủ bằng chứng để ký nghiệm thu bản hiện tại. Việc ưu tiên là ghim một candidate tích hợp, thu M2 trên task thật và chạy lại gate Windows local lẫn hosted cho cùng candidate.

## 1. Phạm vi và phiên bản

| Đối tượng | SHA | Nhận xét |
|---|---|---|
| Main local và remote | `25d22f233655f173960c1012e63fb85e7a3f446e` | Có thêm một commit kế hoạch SP5–SP7 ở phía main. |
| [PR #4](https://github.com/letruongdan/Super-brain2/pull/4) | `2609932c850c0510464216a5e2eed758a519e24a` | Đang mở ở chế độ draft. GitHub trả về danh sách review PR rỗng. |
| Nhánh SP4 local | `70096f018351f2ff2672e62724868ad68274e3db` | Đi trước PR 279 commit. So với main, SP4 có 591 commit riêng và main có một commit riêng. |
| Bản từng đạt gate ngày 14/12 | `149250e7d4cf8d34cc8cf241569591aa3c09e9b0` | Có hai aggregate đạt, M2 và O9 đã lưu. Sau mốc này có 25 tệp thay đổi trong src, scripts và tests. |

Đã đọc Git, PR và kết quả Actions, đối chiếu kế hoạch, mã dựng checkout, ledger, hai review gần nhất, thư mục `.gate`, và biên bản O9/M2 trong repo. Đã chạy `.verification/test_lock.py check` trên nhánh SP4. Lượt này là kiểm tra điều kiện nghiệm thu và phần thay đổi liên quan, chưa chạy lại suite, native host hay từng mutation. Có thể có bằng chứng ngoài các vị trí đã kiểm. Cần đối chiếu SHA và kết quả cuối trước khi dùng thêm bất kỳ biên bản nào.

**Tham chiếu** — [Báo cáo trước](2026-12-14-sp4-closure-review.md) · [Kế hoạch 19 finding](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md) · [Tiêu chí gốc SP4](../superpowers/plans/2026-12-05-sp4-review-promotion.md).

## 2. Trạng thái 19 finding và thay đổi sau 14/12

[Ledger F01–F19](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/2026-12-10-sp4-remediation-ledger.md>) ghi đóng 19/19 trên mốc cũ. Dưới đây là phần cần xác nhận lại sau thay đổi mã và công cụ. Chưa có căn cứ để kết luận toàn bộ 19 lỗi tái phát.

| Luồng | Phạm vi đã xử lý | Kiểm tra còn cần cho bản cuối |
|---|---|---|
| A · F01–F03 | Binding daemon, phiên bản executable và thư mục input. Sau đó tiếp tục chỉnh lưu cấu hình O9, giữ định danh thư mục và kiểm receipt. | Chạy O9 với đúng build, phiên bản host, cấu hình và tài khoản. Giữ ca dương daemon mặc định và ca từ chối khi drift. |
| B · F04–F10 | Quyền trước gửi, cửa sổ nguồn, holder Event, skill do agent ghi, quota, settlement và mốc hoạt động phiên. | Kiểm hồi quy giữa A và B trên mã đã ghép, nhất là ranh giới launch, retry, restore và quyền bị thay đổi. |
| C · F11–F15 | CLI/operator, kích hoạt script, default, đọc bản dormant, resource lồng thư mục. | Xác nhận đủ test promotion sau thay đổi cách tạo và thu hồi thư mục test. Kiểm pin và biến thể trong M2. |
| D · F16–F18 | F16 đã mở lại và sửa đường nhận checkout Git thật. Bộ kiểm còn đối chiếu ca kill và ACK. | Bổ sung biên bản native trên checkout thật cho candidate cuối. F16 đã có triển khai, còn chờ xác minh đầu cuối. |
| E · F19 | Sửa lỗi recursion, giới hạn JSON và phân bổ tải gate. | Xác nhận đủ inventory, JUnit, timing và benchmark trên cả hai Python. Lần thất bại sau 14/12 cần được giữ trong lịch sử. |

### Review mới

- [O9 config store vòng 7](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/reviews/2026-12-19-sp4-o9-config-store-codex-r7-review.md>) ghi APPROVE cho thay đổi đã rà. Reviewer nêu rõ phạm vi xác minh, gồm các phép thử chỉ đọc và giới hạn về POSIX, reseal, full gate.
- [Swarm-9 vòng 8](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/reviews/2026-12-19-sp4-swarm9-codex-r8-review.md>) ghi APPROVE, hết P1/P2/P3 trong phạm vi review. Ca SW9-R7-1 kiểm giải phóng lease, handle, xóa root và khả năng dựng lại cache sau khi clone bị từ chối. [Fix note](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/reviews/2026-12-19-sp4-swarm9-fix-note.md>) ghi 923 pass, 4 skip trên Python 3.14.3 trong tập tập trung. Reviewer kiểm mutation bằng mô phỏng và không tự chạy lại tập pytest đó.
- Commit `70096f01` cập nhật seal sau review. Cần lưu kết luận tổng hợp của hai reviewer cho bản cuối, dẫn chiếu các review đã có, các thay đổi sau review và bằng chứng nghiệm thu. Phê duyệt từng luồng và review hiển thị trên PR là hai nguồn riêng.

## 3. M2 và O9

**F16 đã thay đổi đáng kể.** [Trình rehearsal](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/scripts/rehearse_m2.py:2036>) yêu cầu cấu hình task thật khi chạy native, kiểm đặc tả và phân giải X/Y từ checkout đã cấp. Việc dựng X/Y tổng hợp thuộc nhánh fixture. Repo đối chứng local vẫn được tạo riêng. [Phép kiểm cuối](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/scripts/rehearse_m2.py:3462>) yêu cầu nguồn `real_git_checkout` và `synthetic_repos_seeded=false`. Xem thêm [phụ lục F16](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/2026-12-11-sp4-remed-stream-d.md:637>).

[Receipt native trong repo](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/sp4-5-m2-receipts/native-m2-receipt.json>) vẫn mang SHA `149250e7`, trước khi sửa F16. Receipt ghi ACK X/Y, layer 2, cấu hình daemon mặc định và tiêu chí 5 đạt. Dữ liệu này chứng minh lần diễn tập trước. Chưa tìm thấy receipt cho bản mới có trường nguồn task thật. Các receipt O9 trong repo cũng có lần thay đổi gần nhất ở `1ecca900` ngày 14/12.

**Bộ bằng chứng cần thu**

- [ ] Ghim SHA, wheel/shim, digest schema và cấu hình, OS, hai host, quyền sử dụng checkout và task. Thu O9 mới cho hồ sơ thực thi được duyệt. Ghi riêng capability của từng host.
- [ ] Chạy native với `--task-spec` hợp lệ. Lưu định danh Git của X/Y, mục tiêu công việc, artifact ban đầu và phép kiểm kết quả độc lập, đã lọc dữ liệu nhạy cảm.
- [ ] A tạo skill sau task thật ở X. B nạp ở X. Y bị từ chối trước duyệt khi tìm và đọc trực tiếp. Promotion được duyệt đúng manifest. B dùng skill tại Y trong task tương tự.
- [ ] Đối chiếu Delivery, ServedReceipt và ReadAck theo task, principal, full ref và digest resource. Tách lời khai áp dụng khỏi hành vi quan sát được. Giữ đối chứng mất ACK, file local trùng digest, biến thể và pin.
- [ ] Sau khi dừng phiên đang hoạt động, có draft/patch đã ghi hoặc phiên kế tiếp nhận pending đúng binding. Lưu nhánh thực tế. Giữ receipt fixture riêng và đối chiếu cả hai với candidate.

## 4. Full gate, seal và CI

| Bằng chứng | Kết quả kiểm tra | Ý nghĩa khi đóng |
|---|---|---|
| Seal Task9 hiện tại | 335 tệp khớp. Digest `sha256:f51d2e68fd6a90ff85a607146b9ea636fb02dc8e82c73a79d4ef7d2ec26b13c2` | Biến GitHub `T9_TEST_SEAL_R19_SHA256` đang khớp. Chỉ cần cập nhật lại nếu digest được duyệt thay đổi. |
| Gate local `149250e7` | 3.11 và 3.14 đều 5.251 pass, 60 skip, 0 fail/error/XPASS | Mốc đối chiếu lịch sử. |
| Gate local `2609932c` | Receipt 3.11 ghi `accepted=false`, 663 pass, 13 skip, pytest-serial timeout 300,391 giây, thiếu JUnit và lệch inventory | Không đạt dù số test đã chạy có 0 fail. |
| [CI #49292823871](https://github.com/letruongdan/Super-brain2/actions/runs/49292823871) | Thất bại trên `2609932c`. Cả hai aggregate Windows đều lỗi, có worker Windows, Ubuntu và macOS lỗi. | Cần đối chiếu lỗi theo từng job. Chưa xác định mọi job cùng nguyên nhân. |
| [Run #49292823908](https://github.com/letruongdan/Super-brain2/actions/runs/49292823908) | Skipped trên cùng SHA | Không có kết quả đạt bổ sung. |
| Gate `70096f01` | Chưa thấy receipt trong `.gate` và chưa có kết quả hosted trên tip local | Cần thu trên bản cuối hoặc kiểm chứng receipt ngoài repo nếu đã chạy. |

**Điều kiện pass.** Ghim bản sạch, kiểm seal trước và sau, chạy Windows local Python 3.11 và 3.14 lần lượt. Đối chiếu topology đã duyệt, worker, aggregate, benchmark, đầy đủ JUnit và inventory theo SHA, 0 fail/error/XPASS, mọi skip có lý do. Kiểm thời gian theo ngân sách của lượt chạy. Giữ hosted Windows trên cả hai phiên bản. Với phần dùng chung phụ thuộc OS, kiểm các ca liên quan trên Linux/macOS và phân loại lỗi theo [quyết định Windows-first](../superpowers/plans/2026-11-10-super-brain2-parallel-development.md). Kiểm thêm các điều kiện bảo vệ nhánh khi chuẩn bị merge.

## 5. Thứ tự hoàn tất

1. **Đầu mối tích hợp** đối chiếu commit riêng trên main, chọn candidate cuối và tạo checkout sạch. Worktree hiện có cache Graphify thay đổi. Git không ghi nhận thay đổi ngoài Graphify ở nhánh SP4 khi kiểm tra. Chỉ dùng SHA mới khi có thay đổi cần ghép.
2. **Luồng D và A** chuẩn bị hai checkout/task thật được duyệt, chạy O9 và M2. **Luồng E** có thể rà lỗi CI cũ, chuẩn bị runner và xác minh seal song song. Trên cùng máy nên tách lần đo native khỏi gate.
3. **Đầu mối CI** chạy hai gate local, đồng bộ bản đã duyệt lên PR #4 khi được phép và thu kết quả hosted. Nếu thay mã, test, seal hoặc runner sau khi chạy, xác định lại SHA và thực hiện lại các gate chịu ảnh hưởng.
4. **Hai reviewer cuối** đối chiếu receipt và phạm vi phê duyệt theo SHA. Cập nhật ledger và hồ sơ SP4-6, ghi rõ trường hợp được hoãn và người phụ trách. Chuyển PR khỏi draft khi đủ điều kiện, tích hợp và ghi SHA sau merge cùng kết quả CI tương ứng.

**Điểm dừng quyết định.** Chưa đủ cơ sở ký SP4-6 khi thiếu biên bản M2 task thật, gate hiện hành và xác nhận cuối. Bản đánh giá này giữ nguyên trạng thái Git, PR và ledger của nhóm triển khai ngoài việc thêm báo cáo trong checkout chính.
