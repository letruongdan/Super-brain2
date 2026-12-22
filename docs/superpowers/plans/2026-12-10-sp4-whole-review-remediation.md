# SP4 · Kế hoạch xử lý toàn bộ finding và nghiệm thu lại

> Khi triển khai, dùng quy trình Superpowers phù hợp với cách phân công, Bug-proof Testing và Review Lens. Kế hoạch này theo dõi 19 finding của lượt review toàn bộ SP4. Các ô bắt đầu ở trạng thái chờ.

**Mục tiêu.** Đóng từng finding qua điểm vào sản phẩm, chứng minh lại M2 trên Windows và ký full gate trên một candidate sạch. Giữ nội dung của [kế hoạch tổng thể SP4](2026-12-05-sp4-review-promotion.md), [kế hoạch song song ban đầu](2026-12-06-sp4-parallel-work.md) và [đặc tả hệ thống](../specs/2026-10-30-super-brain2-system-design.md), nhất là §8.6–8.11, §15 M2, §17.3 và §19.

**Baseline review.** `sp4_review_promotion` tại `5187987ebe24dedd12d1af2e5c3e7c9682d6f832`, trên SP3 `4f399307e099ecd7906bb7bfc094c5c22052c22b`. Khi bắt đầu, kiểm lại tip và merge base. Nếu đã có thay đổi sau review, giữ nguyên thay đổi đó, chạy oracle trên bản nguồn gốc đã ghim và phân loại lại từng finding trên candidate hiện tại.

**Bằng chứng đầu kỳ.** Seal kiểm được 312 tệp, 10 test tập trung qua Python 3.14.3 và bốn JUnit lịch sử khớp digest. Các JUnit ghi 5.212 pass và 60 skip mỗi phiên bản Python. Lượt Python 3.11 chạy chung đã lỗi stack overflow trước khi được chạy lại thành ba lô. M2 cũ ghi nhận hai CLI thật trên checkout tổng hợp và một lần `succeeded_no_candidate`. Giữ các biên bản này với đúng phạm vi để đối chiếu khi ký lại.

## 1. Phân công song song và thứ tự ghép

| Luồng | Finding | Có thể bắt đầu | Phạm vi tệp sở hữu khi triển khai |
| --- | --- | --- | --- |
| **A · O9 và wiring daemon** | F01–F03 | Ngay | Resolver và composition O9; adapter bind executable, version, input workspace và launch; test hồ sơ host |
| **B · Admission, worker, provenance, commit** | F04–F10 | Ngay với runner giả tại cổng ngoài; thống nhất hợp đồng launch với A trước khi ghép | `_skill_review_*` trong application/storage, chính sách quota, `_daemon_review_worker.py` và test admission/input/restore |
| **C · Thăng hạng và phục vụ skill** | F11–F15 | Ngay | CLI/operator, `skill_promotion` và các module vòng đời, storage head/default và đường đọc skill, test promotion |
| **D · Bộ kiểm và biên bản M2** | F16–F18 | Ngay với fixture; chạy native cuối sau khi A/B/C được ghép | `scripts/rehearse_m2.py`, `scripts/_m2_helpers.py`, test rehearsal và biên bản M2 |
| **E · Full gate và seal** | F19 | Ngay với việc xác minh lỗi runner Python 3.11, chuẩn bị inventory và topology; chạy chính thức sau khi candidate được khóa | Test/gate hồi quy dùng chung, receipt, quyết định ngân sách và hồ sơ seal |

- [ ] **Bước 0.** Ghim baseline, mở worktree riêng cho từng luồng triển khai và chỉ định một đầu mối tích hợp. Mỗi finding giữ cùng người chịu trách nhiệm từ chẩn đoán đến đóng. Test author độc lập giữ oracle. Reviewer giữ digest và ký kết luận.
- [ ] **Bước 1.** A và B thống nhất điểm giao trước khi sửa wiring. A chịu trách nhiệm xác minh hồ sơ và launch đã ghim. B chịu trách nhiệm quyền gửi, reservation và generation tại thời điểm bàn giao. Luồng nền thực hiện chờ tiến trình và đọc kết quả ngoài owner thread.
- [ ] **Bước 2.** Ghép B theo thứ tự **F05/F06/F07/F08 → F04/F09/F10**. Trước tiên khóa cửa sổ, quyền của đúng nguồn, nhận diện skill agent và reservation. Sau đó nối kiểm tra cuối trước launch, giữ accounting khi kết quả gửi chưa rõ và so mốc hoạt động tại commit.
- [ ] **Bước 3.** Trong C, chuẩn hóa closure **F15** trước khi ghép luồng duyệt **F11/F12**. Chốt cách lưu default ổn định **F13** và đường đọc dormant **F14** trước khi kiểm toàn bộ CLI → operator → MCP. Đầu mối tích hợp xử lý mọi điểm chạm chung trong `prepare_task`, schema, migration, store/restore và `composition`; các worktree gửi test hoặc thay đổi đã rà cho đầu mối thay vì cùng sửa tệp chung.
- [ ] **Bước 4.** Ghép A và B, chạy ca dương qua daemon mặc định và đối chứng 0 spawn. Ghép C và chạy hồi quy promotion qua CLI và MCP. Ghép bộ kiểm D cùng phần sửa runner E, review độc lập và chốt seal trước khi khóa candidate.
- [ ] **Bước 5.** M2 native, full gate local và hosted cùng dùng candidate đã khóa. M2 và gate có thể chạy đồng thời nếu có host hoặc tài nguyên đo độc lập. Trên cùng máy, tách lượt native và chạy hai gate local lần lượt để số đo có thể đối chiếu. Tổng hợp kết quả để ký SP4-6.

## 2. Ledger và tiêu chí theo từng finding

Các số F01–F19 tương ứng đúng 19 finding của review ngày 10/12. Khi thực hiện, thêm trạng thái, người phụ trách, nguồn yêu cầu, ca dương/âm, receipt và kết luận reviewer vào ledger đang dùng của SP4. Với mỗi finding, fix note có một invariant, các điểm cùng áp dụng đã rà và đủ 11 dòng Review Lens. Reviewer ghi biến thể lân cận cần kiểm.

### A · O9 và wiring daemon

| ID | Sửa và điểm vào | Oracle đóng finding |
| --- | --- | --- |
| **F01 · P1** | `_daemon_handoff_factory.py` và guard O9. Từ hồ sơ được duyệt, phân giải argv thực, cấu hình và tài khoản đúng phạm vi, rồi tạo `AuthorizedProfileBinding` hợp lệ cho runner mặc định. Giữ kiểm tra receipt, TTL, build và observer. | Daemon khởi động theo entry point chuẩn, không tiêm runner/resolver, nhận hồ sơ Claude/OpenRouter hợp lệ và gọi đúng một lần. Thiếu receipt, receipt fixture, hết TTL, lệch account/config hoặc binding đều chuyển fallback và 0 spawn review. |
| **F02 · P1** | `_daemon_handoff_factory.py`, `host_version.py`, `host_probe.py`. Dùng chứng cứ phiên bản gắn với executable đã ghim hoặc chạy probe phiên bản bằng cùng cơ chế cô lập có deadline với đúng executable. | Hai bản cài cùng lúc vẫn kiểm đúng bản đã duyệt. Đổi executable, version không khớp hoặc thiếu bằng chứng bị từ chối. Đối chứng quan sát probe không thừa hưởng credential, data root hay CWD của daemon. |
| **F03 · P2** | `review_profile.py` và primitive spawn. Ràng buộc input với thư mục do đúng invocation sở hữu, kiểm input/scratch tách biệt và giữ định danh thư mục tới hết bàn giao launch. | Thư mục hợp lệ chạy thành công. Input ngoài phạm vi job, đường dẫn liên kết, đổi định danh, hoặc trùng scratch đều bị từ chối trước spawn. Kiểm qua daemon và đường gọi adapter trực tiếp. |

**Test và bàn giao.** Chạy `tests/integration/test_sp4_review_host_profile.py` và ca daemon mặc định mới. Dùng cùng điểm vào cho đối chứng dương và âm. Bàn giao hợp đồng launch đã thống nhất với B và receipt O9 theo đúng build/cấu hình.

### B · Admission, quyền gửi và ghi kết quả

| ID | Sửa và điểm vào | Oracle đóng finding |
| --- | --- | --- |
| **F04 · P1** | `_skill_review_exec.py` và `_daemon_review_worker.py`. Đặt quyết định cấp quyền cuối và việc bàn giao spawn vào cùng ranh giới đồng bộ với policy/writer epoch và generation. Dựng I/O trước, giữ owner thread phản hồi được trong khi runner chờ. | Dùng barrier ở cổng runner để quan sát thay đổi trước launch. Đổi quyền nguồn/đích, cờ, receipt, phiên, restore hoặc shutdown khiến 0 invocation. Ca giữ nguyên quyền chạy một lần, và `get_health`/luồng độc lập vẫn phản hồi trong lúc runner chờ. Kiểm cả retry. |
| **F05 · P1** | `_skill_review_preflight.py`, `_skill_review_exec.py`, đường ghi marker. Dựng review từ ref và digest đã ghim khi admission, kiểm lại quyền hiện tại của từng mục, giữ cùng định danh cửa sổ ở invocation và marker. | Event hợp lệ đến muộn không đi vào W1 ở lượt đầu hoặc retry. Payload hợp lệ chỉ chứa mục thuộc cửa sổ đã ghim. W2 chỉ được mở theo trigger và trạng thái terminal đã chốt. |
| **F06 · P1** | `_skill_review_provenance.py`. Dùng hợp đồng đọc Event/lineage đang có để kiểm holder chính xác, quyền, expiry, tombstone và quarantine thay cho chỉ kiểm digest. | Holder của Event hết hạn hoặc bị thu hồi thì mục đó bị loại, kể cả khi một nguồn độc lập giữ cùng digest. Ca holder đúng còn hiệu lực vẫn gửi được. Kiểm cả nguồn trực tiếp, handoff dẫn xuất và retry. |
| **F07 · P1** | `_skill_review_store.py`. Dùng chung predicate đọc outcome thật của `submit_episode` giữa admission, pre-send, fallback và transaction commit. Kiểm các trạng thái SP3 hợp lệ theo contract. | Ghi skill qua MCP bằng luồng SP3 trước admission, giữa admission và gửi, hoặc giữa gửi và commit. Xác nhận đúng điều kiện từ chối và không có skill thứ hai. Thêm đối chứng không có skill phù hợp và các ca pending approval, pin-only theo hợp đồng. |
| **F08 · P1** | `_skill_review_context.py` và policy quota. Đánh giá reservation sống của đúng job/attempt cùng giới hạn hiện hành, giữ hành vi khi quota tắt, accounting bị khóa, retry và đổi ngày UTC. | Quota 1 cho job đầu chạy và tính đúng một lần. Job tiếp theo bị chặn trong cùng kỳ. Kiểm reservation cũ qua nửa đêm, quota bị giảm/tắt, restore policy và retry không có reservation sống. |
| **F09 · P1** | `_daemon_review_worker.py`, `_skill_review_finish.py` và settlement. Bảo toàn trạng thái trước launch, đã gửi và chưa xác định kết quả khi runner/parse/output lỗi. Đặt giới hạn parse ở biên đầu ra bằng cơ chế đã có khi phù hợp. | Lỗi trước launch giải phóng reservation. Lỗi đọc hoặc parse sau launch vẫn giữ lượt đã tính và chi phí chưa biết. Kiểm restart, restore và kết quả đến muộn để settlement không trùng. |
| **F10 · P1** | Kiểm tra trong transaction ở `_skill_review_store.py`. Ghim mốc hoạt động hoặc epoch phiên theo cửa sổ, kiểm lại mốc ngay lúc commit cùng điều kiện binding. | Ca kết thúc rồi mở lại rồi kết thúc trong thời gian worker chạy không được ghi kết quả hoặc dấu thành công của cửa sổ cũ. Ca phiên không đổi ghi đúng một lần. Kiểm lại trước send và qua retry/restore theo cùng invariant. |

**Test và bàn giao.** Chạy `tests/integration/test_sp4_review_admission.py`, `test_sp4_review_input.py` và `test_sp4_review_commit_restore.py`. Giữ daemon, SQLite và đường MCP thật trong ca tích hợp. Runner giả làm cổng quan sát byte và số lần gọi, và kết quả phải ghi rõ phạm vi đó. Chạy hồi quy accounting, session và restore theo các điểm chạm đã rà.

### C · Promotion, default và dormant

| ID | Sửa và điểm vào | Oracle đóng finding |
| --- | --- | --- |
| **F11 · P1** | `review_cli_entry.py`, operator và composition promotion. Nối CLI list/show/challenge/approve với payload canonical và quyền hiện hành. Nối queue, đề xuất merge/default, sweep/restore dormant và cảnh báo đã chốt trong `prepare_task`. | Qua CLI/operator thật, tìm và xem đúng proposal, từ chối payload sai hoặc quyền thiếu, duyệt payload đúng. Kiểm trigger lifecycle và `pinned_variant_dormant` qua điểm vào sản phẩm. |
| **F12 · P1** | `_skill_promotion_variants.py`. Đưa revision mới có script qua trạng thái chờ và cổng `SKILL_ACTIVATE` ghim full ref/resource closure. Giữ đường merge văn bản đã duyệt. | Approval `SKILL_PROMOTE` chỉ hoàn thành bước tương ứng của merge có script. Revision mới chưa được đề cử, đọc hay pin trước khi kích hoạt đúng action. Test script, executable, command reference và ca dương văn bản theo §8.6 và ca 81. |
| **F13 · P1** | `_skill_models.py` và ghi head/default. Ghim default ban đầu ổn định theo owner/family, đổi qua approval default và evidence đã khóa. Nếu cần lưu thêm trạng thái, thiết kế migration tiến và rà version fence, restore và rebuild. | Cập nhật timestamp/head, thêm biến thể, đổi dormant hoặc restore không tự đổi default. Ca duyệt default đủ evidence chuyển biến thể cho repo chưa ghim. Repo có pin vẫn đọc đúng bản đã ghim. |
| **F14 · P1** | Wrapper trong `skill_promotion.py` và đường `get_artifact`. Tính eligibility/cảnh báo cùng luồng ghi kết quả một lần cho mỗi request. | Bản dormant đã ghim được đọc đúng qua Delivery và ghi một result, retry giữ semantics hiện hành. Bản dormant chưa ghim, bị thu hồi hoặc quarantine giữ đúng từ chối. Kiểm các mức đọc liên quan. |
| **F15 · P2** | `domain/skills/promotion.py` và dựng closure. Tái dùng chuẩn path POSIX tương đối của SP3, giữ tên chuẩn và giới hạn tài nguyên. | Resource lồng thư mục hợp lệ đi qua batch, merge và đánh giá default. Đường dẫn không hợp lệ bị từ chối, cả lô giữ nguyên và đối chiếu đúng digest tài nguyên ký duyệt. |

**Test và bàn giao.** Chạy `tests/integration/test_sp4_skill_promotion.py` và hồi quy CLI/operator, submission/activation, Delivery/ReadAck, pin và restore tại điểm liên quan. Dùng batch có đối chứng dương và ca một item mất điều kiện trong lúc những item còn lại vẫn hợp lệ. Seal test dùng chung bằng quy trình reviewer.

### D · Sửa bộ kiểm M2

| ID | Sửa và điểm kiểm | Oracle đóng finding |
| --- | --- | --- |
| **F16 · P1** | `scripts/rehearse_m2.py` và `scripts/_m2_helpers.py`. Chế độ native nhận checkout/task thật trong phạm vi đã duyệt, dùng daemon cấu hình chuẩn. Nhận chứng cứ host/lớp 2 từ kênh quan sát đã đăng ký và ghi capability theo biên bản thực tế. Dữ liệu tạo sẵn và proof tổng hợp thuộc fixture. | Bộ kiểm phân biệt được hồ sơ native và fixture. Thiếu observer, sai build/config/task, hoặc bằng chứng lớp 2 do harness test tự dựng khiến kết quả native không đủ để ký. Hai harness thật chạy qua shim/daemon trên checkout đã ghim. |
| **F17 · P1** | Evaluator ca kill và báo cáo M2. Giữ `succeeded_no_candidate` là kết quả runtime hợp lệ theo §19. Chấm M2 tiêu chí 5 theo §15 và xác minh chính phiên đã bị dừng. | Đạt khi review lưu draft/patch gắn với task đó hoặc phiên kế tiếp qua MCP nhận `skill_review_pending` đúng task/binding. `succeeded_no_candidate`, đã gửi nhưng không có kết quả, và dữ liệu capture fixture không thỏa tiêu chí này. |
| **F18 · P2** | Trình xác minh ReadAck trong `scripts/rehearse_m2.py`. So tất cả trường trước khi tổng hợp `passed`. Ghi kiểm chứng hành vi và lời agent tự khai ở hai mức riêng. | ACK dương khớp Delivery, ServedReceipt, task, principal, full SkillRef gồm epoch/revision/digest, và digest của mọi resource bắt buộc. Mỗi ca đổi một trường sai hoặc hụt một resource phải làm tiêu chí fail. Kiểm lại cả X và Y. |

**Test và bàn giao.** Chạy `tests/integration/test_sp4_m2_rehearsal.py` với fixture dương và các ca thiếu hoặc sai chứng cứ. Khóa bộ kiểm trước khi thu biên bản native. Giữ biên bản fixture và native trong hai đường dẫn riêng.

### E · Khôi phục đường full gate chuẩn

| ID | Sửa và điểm kiểm | Oracle đóng finding |
| --- | --- | --- |
| **F19 · P1** | Chứng minh nguyên nhân runner trên Windows Python 3.11 bằng receipt hiện có và một ca kiểm hồi quy nhỏ. Rà ảnh hưởng của `mypy.api.run` trong `tests/adapters/test_durable.py` lên giới hạn recursion của tiến trình pytest. Cô lập lời gọi hoặc phục hồi trạng thái tiến trình nếu reviewer xác nhận đó là nguyên nhân. Rà giới hạn parse của receipt và đầu ra review với B. | Kiểm runner đặc hiệu chạy được trong topology gate chuẩn, giữ ngưỡng và đủ inventory. Hồ sơ giữ lần lỗi stack overflow, các lượt chẩn đoán và biên bản terminal mới. Mọi thay đổi test sealed qua test author và reviewer. Ba lô pytest cũ là bằng chứng chẩn đoán/độ phủ. |

**Test và bàn giao.** Chạy hồi quy `tests/adapters/test_durable.py`, `tests/architecture/test_gate_receipt.py`, `tests/architecture/test_t9_ci_seal.py` và nhóm parser liên quan trước khi chạy full gate. Kiểm đầy đủ seal trước/sau. Tách việc sửa runner khỏi thay đổi oracle sản phẩm.

## 3. Bằng chứng bắt buộc cho từng finding

1. Test author độc lập đọc yêu cầu, ghi expected state/byte/count trước khi dùng đầu ra hiện có làm tham chiếu. Vì code đã được đọc trong lượt review, người này tự dựng oracle từ spec. Ca dương đi cùng ca từ chối để phát hiện test có thể qua trên kết quả rỗng.
2. Lưu RED đúng assertion trên source gốc `5187987` ở checkout cô lập. Nếu hành vi không xác nhận được, ghi `unverified` kèm lý do. Lưu phép kiểm và tình trạng của các ca lân cận.
3. Reviewer giữ digest seal ngoài quyền sửa của người triển khai. Seal bao gồm test, fixture/helper và runner có thể đổi kết quả. Chạy test không đổi đến GREEN qua đường vào phù hợp. Chạy một kiểm tra đột biến hành vi liên quan trên bản sao cô lập, lưu kết quả riêng cùng hồi quy của module dùng chung.
4. Mỗi finding chỉ đổi sang `closed` khi reviewer đối chiếu invariant, các điểm cùng áp dụng, bảng 11 lens, RED/GREEN, đột biến và seal. Giữ cả lần fail/timeout. Nếu cần đổi oracle do yêu cầu hoặc lỗi của test, test author ghi căn cứ và reviewer duyệt trước khi reseal.

## 4. Nghiệm thu lại M2 trên Windows

- [ ] **Khóa cấu hình chạy.** Ghim SHA sạch, wheel/shim, digest schema/lock/config, OS, phiên bản hai harness, danh tính hồ sơ, repo/checkout X và Y, task và ID kênh quan sát. Dùng task thật trong phạm vi được duyệt. Kiểm chạy bình thường qua daemon mặc định. Claude Code/OpenRouter có thể chạy review sau phiên nếu O9 đúng hồ sơ. Codex tham gia ở vai trò client MCP theo khả năng thực sự đã xác minh.
- [ ] **X tạo và X dùng.** Harness A hoàn tất task thật và ghi skill qua điểm vào chuẩn. Harness B tại X nhận và nạp cùng full SkillRef qua Delivery, có ReadAck khớp.
- [ ] **Y bị từ chối trước thăng hạng.** Kiểm cả đề cử và đọc trực tiếp theo ref từ Y. Lưu mã từ chối, binding và bằng chứng X vẫn đọc được ở cùng thời điểm.
- [ ] **Thăng hạng và Y dùng.** Ký approval thật theo action/manifest đã duyệt, xác nhận đúng transaction. Harness B ở Y làm task tương tự và nạp qua MCP. Chứng minh chuỗi `Delivery → ServedReceipt → ReadAck` cùng task/principal/full ref/resource digests. Lưu riêng năm mức đã chọn, đã gửi, nhận đủ, agent khai áp dụng và hành vi quan sát được.
- [ ] **Ca đối chứng.** Mất kết nối sau gửi chỉ ghi `served_only`. File local cùng digest không tăng số lượt nạp qua MCP. Hai biến thể cùng tồn tại, repo X giữ đúng pin, usage tách theo biến thể.
- [ ] **Ca dừng phiên.** Host đang chạy và chưa ghi skill khi bị dừng. Chuỗi quan sát gắn đúng session/task. Sau đó qua đường chuẩn có draft/patch đã lưu hoặc phiên kế nhận `skill_review_pending` đúng binding. Ghi nhánh thực tế đã chạy và biên bản của từng lần.
- [ ] **Ký M2.** Reviewer đối chiếu từng ca với §15, biên bản native từ kênh quan sát đã đăng ký và digest artifact/source. Giữ các lượt trước và phạm vi kết luận. Receipt `passed` chỉ được tạo sau khi tất cả tiêu chí bắt buộc đã được kiểm.

## 5. Full gate và ký lại SP4-6

1. **Khóa cùng SHA.** Sau A–E, chạy check lint, mypy strict, import-linter, AST và test tập trung. So diff, ghi schema/lock/config digest, danh sách test và selector. Reviewer phê duyệt reseal nếu cần. Ghim SHA cuối cùng cùng digest seal độc lập. Khi CI dùng `T9_TEST_SEAL_R19_SHA256`, đối chiếu biến lấy từ kênh được phép với digest đã duyệt.
2. **Chạy gate Windows local lần lượt.** Dùng môi trường khóa theo `uv.lock` và đường dẫn evidence tuyệt đối ngoài source. Điền `$sp4ApprovedSealDigest` từ digest do reviewer giữ, rồi dùng lệnh check dưới đây trước và sau **từng** lượt. Mỗi lệnh cần kiểm exit code trước khi tiếp tục.

```powershell
$sp4EvidenceRoot = Join-Path $env:TEMP ("sp4-acceptance-" + (git rev-parse --short HEAD))
python .verification/test_lock.py check --root . --manifest .verification/task9-seal.json --expected-digest $sp4ApprovedSealDigest
uv run --locked --python 3.11 python scripts/gate.py --python 3.11 --evidence-dir (Join-Path $sp4EvidenceRoot "py311")
uv run --locked --python 3.14 python scripts/gate.py --python 3.14 --evidence-dir (Join-Path $sp4EvidenceRoot "py314")
```

3. **Chạy hosted và ca OS liên quan.** Lấy kết quả hosted Windows cho đúng SHA cuối và topology workflow của cả hai Python, gồm worker, aggregate và benchmark mà workflow yêu cầu. Nếu sửa mã dùng chung có hành vi phụ thuộc OS, chạy các test liên quan trên macOS/Linux theo kế hoạch tổng. Mốc nghiệm thu đa nền tảng đầy đủ vẫn theo quyết định Windows-first.
4. **Kiểm ngân sách và toàn vẹn.** Giữ ngân sách hiệu lực theo gate và [kế hoạch tổng](2026-11-10-super-brain2-parallel-development.md). Mặc định của `scripts/gate.py` là 300 giây. Mọi ngưỡng tạm local phải có số đo, phạm vi và quyết định ghi trước lượt chính thức theo quy tắc repo. Kiểm terminal receipt, thời gian, hash input/output, inventory và JUnit đầy đủ trên cả hai bản Python. Yêu cầu **0 fail, 0 error, 0 XPASS**. Reviewer đối chiếu skip với baseline và lý do.
5. **Ký và bàn giao.** Ghi verdict, danh sách 19 finding đã đóng, M2 theo từng ca, các biên bản gate bắt buộc, seal trước/sau và phạm vi hỗ trợ host/OS. Nếu source, test, runner, config hoặc seal đổi sau khi ghim, các gate chịu ảnh hưởng chạy lại trên candidate mới. Giữ hồ sơ chưa đạt để reviewer đối chiếu. Sau khi đủ bằng chứng, bàn giao SP5/SP6 theo hợp đồng kế hoạch tổng.

**Checkpoint khi chỉ còn job dài.** Ghi đúng lệnh/cwd, SHA, PID và thời điểm tạo thực của launcher/worker hoặc handle nếu không có PID, log, terminal receipt và bước kế tiếp. Dùng cơ chế nền đã xác minh, rồi trả quyền điều khiển. Khi tiếp tục, đọc receipt trước và chỉ kiểm tiến trình gốc một lần nếu còn thiếu terminal receipt.
