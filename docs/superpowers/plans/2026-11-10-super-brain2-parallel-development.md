# Super-brain2 Parallel Development Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rút ngắn thời gian chờ giữa các task bằng cách làm song song các phần có thể kiểm tra độc lập, rồi tích hợp theo thứ tự nghiệm thu hiện hành.

**Architecture:** Mỗi luồng có một owner, một worktree và phạm vi sửa file rõ ràng. T7 tách stdio dùng fixture khỏi bước nối profile, TLS và CLI. T8/T9 chuẩn bị oracle trước, sau đó dùng chung source pin của đợt 2 để nghiệm thu.

**Tech Stack:** Git worktree, Python ≥3.11, `uv`, pytest, `test_lock.py` và gate runner hiện có.

**Spec:** [Plan SP1 đợt 2](2026-11-04-sp1-increment2-daemon-mcp-kernel.md) · [Plan Task 6b](2026-11-09-sp1-increment2-task6b-loopback-transport.md) · [System design rev 22, §15 và §19](../specs/2026-10-30-super-brain2-system-design.md#15-các-dự-án-con-và-thứ-tự).

## Global Constraints

- **Ngày chốt hiện trạng** · 2026-11-10. Nhánh tích hợp `sp1-increment2` tại `aa62ab1f7c013e8a02d3dbdd0dde14412eb1b0d7`. So với base 6a đã nghiệm thu `47716c020a69349d24ab9a7d4b9da007f2959614`, nhánh tích hợp chỉ thêm bản spec rev 22, đang chờ duyệt làm baseline. Dùng base 6a cho phần T7 có thể kiểm tra độc lập. Dùng rev 22 để chuẩn bị phạm vi các đợt sau. [Review 6a](../../reviews/2026-11-09-sp1-increment2-task6a-final-review-47716c0.md) · [Spec rev 22](../specs/2026-10-30-super-brain2-system-design.md)
- **Phụ thuộc nghiệm thu** · `6b → T7 → T8 → T9`. Phần làm trước có trạng thái riêng như `fixture green` hoặc `reviewed draft`. Chỉ công bố đạt gate hoặc hỗ trợ host khi có receipt đúng source, OS, interpreter và host. [Thứ tự plan đợt 2](2026-11-04-sp1-increment2-daemon-mcp-kernel.md#bản-đồ-file-và-phụ-thuộc)
- **Gates** · Giữ ma trận Windows/macOS/Linux × Python 3.11/3.14, `ruff`, `mypy --strict`, import-linter, kiểm AST và inventory theo gate hiện hành. Mốc F4 của SP1 đợt 2 là 280 giây sau T7 và dưới 300 giây ở gate cuối. Phép đo F4 và benchmark T8 dùng tài nguyên riêng trên máy chạy. Với I4 và các task tiếp theo, áp dụng [chính sách ngân sách full gate](#ngân-sách-full-gate). [Ngân sách F4 đợt 2](2026-11-04-sp1-increment2-daemon-mcp-kernel.md#global-constraints) · [Gate T8](2026-11-04-sp1-increment2-daemon-mcp-kernel.md#task-8--fault-injection-và-full-gate)
- **Cô lập** · Một writer và strict ACL theo spec. Mỗi lần kiểm thử có data root fixture, config, endpoint, log và thư mục tạm riêng. Chạy native theo quyền và phạm vi đã được chủ dự án duyệt, dùng profile fixture riêng. Token, transcript thô và dữ liệu thật nằm ngoài log/receipt. Binding MCP `dan/shared-brain` còn chờ xác nhận cho repo này. Bàn giao qua ledger tại repo.
- **Chủ sở hữu** · Mỗi task có một implementation owner xuyên suốt, test author sở hữu oracle/seal và reviewer giữ digest độc lập. Khi chuyển harness, ghi lại owner kế nhiệm tại checkpoint rồi mới tiếp tục. Giữ các kết quả RED, GREEN, mutation và failure đã có.

### Ngân sách full gate

**Quyết định ngày 25/11/2026.** Áp dụng từ SP1 đợt 4 cho các task và dự án con tiếp theo. Agent lấy quy tắc này làm mặc định khi lập plan, triển khai hoặc nhận bàn giao.

1. **Trong lúc phát triển.** Chạy test tập trung và các ca hồi quy liên quan. Dùng full gate khi chốt candidate hoặc tích hợp các task có ảnh hưởng lẫn nhau.
2. **Khi nghiệm thu.** Giữ ngân sách mặc định. Nếu cần nới ngân sách **toàn lượt full gate local**, agent dùng số đo đầy đủ của cùng môi trường để chọn ngưỡng tạm và ghi trước lượt đo chính thức vào plan của task, gồm phạm vi ô áp dụng, căn cứ, ngưỡng và mục tiêu quay lại. Receipt timeout hoặc thiếu inventory không đủ làm căn cứ duy nhất. Không tự nâng ngưỡng sau mỗi lần timeout. Hosted giữ dưới 300 giây mỗi ô theo đặc tả hiện hành; đổi ngưỡng hosted cần quyết định riêng của chủ dự án.
3. **Giữ nguyên oracle.** Mọi ô bắt buộc vẫn cần cùng SHA sạch và seal đã duyệt, đủ inventory và JUnit cuối, 0 fail/error/XPASS. Giữ deadline bên trong test, cam kết hiệu năng của sản phẩm và cách tính `test_job_seconds`. Giữ nguyên assertion và các ca bắt buộc; không thêm skip hoặc xfail để đạt thời gian. Receipt ghi ngân sách thực tế đã thi hành. Lượt chẩn đoán và receipt chạy trước khi plan ghi ngưỡng tạm không tự trở thành bằng chứng nghiệm thu.
4. **Sau nghiệm thu.** Ghi mục tối ưu riêng vào backlog hoặc plan tiếp theo, với người phụ trách, baseline và mục tiêu đo được. Ghi rõ phần hiệu năng được hoãn khi đóng task. Receipt của các mốc cũ giữ nguyên phạm vi và kết quả đã ghi.

**Áp dụng cho I4.** Hai lượt Windows local Python 3.11 và 3.14 chạy lần lượt, mỗi lượt **dưới 420 giây**. Sáu ô hosted giữ **dưới 300 giây** mỗi ô. Mục tiêu tối ưu sau nghiệm thu là **dưới 275 giây** cho cả hai lượt local. [Plan I4-6](2026-11-21-sp1-increment4-doctor-integration.md#i4-6--gate-đa-os-và-bàn-giao) · [Kết quả đo gói B](../../reviews/2026-11-25-sp1-increment4-gate-time-package-b.md)

### Quyết định ngày 21/12/2026: tốc độ máy không quyết định đạt hay trượt

Quyết định này thay các ngưỡng 300 và 420 giây ở mục trên, cho cả lượt local lẫn hosted, từ commit chứa thay đổi này.

1. **Ngân sách test job.** Từ 300 giây trở lên, receipt ghi vào `warnings` và gate in cảnh báo; lượt chạy vẫn được chấp nhận. Hạn 1.200 giây chỉ để dừng một lượt bị treo. Hạn ngoài của CI phải chứa đủ hạn sync và hạn gate: worker 45 phút, Windows M1 90 phút.
2. **Benchmark.** p95 của bộ lọc, tỷ lệ tăng theo kích thước và yêu cầu 1 MiB đã vào bộ lọc thật nhưng bị daemon từ chối vì quá 100 ms chỉ là cảnh báo. Lỗi chức năng, mẫu thiếu và `prepare_task` quá 1,5 giây vẫn làm benchmark trượt.
3. **Hạn của sản phẩm giữ nguyên.** Mã trong `src` không đổi: 100 ms cho lọc, 1,5 giây cho `prepare_task`, 2 giây cho hook (6 giây từ 2026-12-26, F152) và các hạn khác.
4. **Test logic.** Áp dụng cho test mới hoặc khi sửa test cũ; các test cũ còn đo tốc độ được theo dõi ở mục B7 của `docs/deferred-work.md`. Test không đặt ngưỡng chặt hơn hạn của sản phẩm chỉ để đo tốc độ. Khoảng chờ để bắt treo phải rộng.
5. **Không đổi.** Đủ inventory và JUnit, 0 fail/error/XPASS, cùng SHA sạch và seal. Lượt bị cắt vì treo vẫn thiếu bằng chứng và vẫn trượt. Receipt cũ giữ nguyên kết quả.

### Quyết định ngày 01/12/2026 cho các mốc nội bộ trên Windows

Giữ thứ tự SP1 → SP7 và toàn bộ phạm vi chức năng của từng SP. Khi lập plan và nghiệm thu thay đổi mới cho mốc nội bộ, áp dụng các quyết định dưới đây cho ma trận OS và ngân sách hosted nêu trên. Các receipt đã chốt giữ phạm vi ban đầu.

1. **M1 trên Windows.** Diễn tập bằng Claude Code và Codex thật trên máy dự án theo §15 của đặc tả. Dừng Claude Code giữa task. Trên cùng checkout, Codex phải thực hiện đúng bước tiếp theo, giữ các ràng buộc, tránh phương án đã loại và đọc được dữ liệu đã ACK. Kiểm chứng checkout khác bị từ chối khi tìm và khi đọc trực tiếp. Ghi kết quả cho mốc nội bộ Windows.
2. **Sửa finding theo phạm vi ảnh hưởng.** Sửa ngay lỗi ảnh hưởng đến luồng Windows, độ tin cậy của bằng chứng hoặc phần dùng chung có thể gây lỗi trên nhiều nền tảng. Reviewer chỉ ra đường mã chịu ảnh hưởng. Finding riêng của adapter macOS/Linux được ghi vào backlog cùng điều kiện tái hiện để xử lý khi nghiệm thu nền tảng đó.
3. **Kiểm thử trong mỗi vòng sửa.** Mỗi finding có bằng chứng riêng theo quy trình sửa lỗi và review hiện hành. Chạy test tập trung cho lỗi và các trường hợp liên quan. Thay đổi riêng Windows chỉ cần CI Windows. Khi thay đổi mã dùng chung có hành vi phụ thuộc hệ điều hành, chạy thêm các test liên quan trên macOS/Linux.
4. **Nghiệm thu theo phiên bản.** Gom các finding đã sửa trên cùng SHA sạch để chạy chung full gate Windows với đủ các phiên bản Python, inventory, seal và JUnit bắt buộc. Nếu phải sửa mã sau lượt đó, chạy lại gate cho SHA mới. Timeout làm thiếu kết quả vẫn là thiếu bằng chứng. Với mốc Windows đầu tiên, ghi thời gian thực từng ô CI hosted. Khi mọi điều kiện khác đều đạt, vượt 300 giây riêng ở tổng thời gian của ô không chặn mốc này. Đưa tối ưu về 300 giây vào backlog sau lần bàn giao thành công. Giữ các deadline hành vi bên trong test và chính sách đo ngân sách local.
5. **Mở nghiệm thu macOS/Linux.** Xét ở cuối SP6, khi MCP đã vận hành chính thức trên Windows và được dùng để phát triển chính Super-brain2. Cần ít nhất 3 lần tái sử dụng thành công trên 3 task thật khác nhau của repo, với ít nhất 2 skill khác nhau. Mỗi ca ghi task, skill/revision được cấp qua MCP và thao tác hoặc kết quả kiểm thử chứng minh agent đã áp dụng. Các lượt chạy lại cùng task chỉ đóng góp một ca thành công. Báo cáo cả số ca thành công và tổng số lần thử, kể cả lần thất bại. Khi đạt điều kiện, mở full gate macOS/Linux và xử lý backlog theo nền tảng.

**Cách CI áp dụng (quyết định 2026-12-22).** Pull request chỉ chạy các ô Windows và Ubuntu của `ci.yml`. Các ô macOS chạy sau mỗi lần push vào `main` và khi chạy tay (`workflow_dispatch`). Khi một pull request sửa mã dùng chung có hành vi phụ thuộc hệ điều hành (mục 3), chạy tay `ci` trên nhánh đó trước khi ghép và gắn link lượt chạy vào pull request. Ô macOS bị bỏ qua không phải bằng chứng đạt; nghiệm thu macOS/Linux vẫn theo mục 5.

**Áp dụng khi làm SP5.** Sau các mốc phụ thuộc của SP1–SP4, tiếp tục đầy đủ phạm vi SP5 trên Windows. Ghi lại các task dùng chính MCP của Super-brain2 trong repo này, gồm skill/revision, hành vi áp dụng và kết quả từng lần thử. SP6 dùng các bằng chứng đó để xét ngưỡng ở mục 5. Nghiệm thu đầy đủ macOS/Linux không phải điều kiện bắt đầu hoặc hoàn tất mốc SP5 nội bộ.

## Review Focus

1. Hai branch sửa chung một file hoặc thay đổi cùng một contract dù đường dẫn khác nhau. Đối chiếu phạm vi trước khi giao, kiểm diff tại điểm tích hợp và giao phần chung cho một owner.
2. Receipt xanh của nhánh con có SHA khác source dự định nghiệm thu. So commit, digest, inventory và seal ở bước tích hợp.
3. Worktree khác chạy suite nặng trên cùng máy Windows đang đo F4. Lập lịch tuần tự trên máy đó và ghi lại runner dùng để đo.
4. Stdio nhận notification, frame quá cỡ hoặc request sai lifecycle. T7a kiểm side effect của `ToolCaller` và output framing bằng fixture có cả ca hợp lệ.
5. Fixture T9 bị nhầm thành proof của host thật, hoặc hai profile nói chuyện với hai daemon. T9 kiểm observer, host/process identity và cùng store/epoch/instance trước khi xét receipt.

## Phân công có thể bắt đầu song song

Hai luồng có code được ưu tiên là A và B. Người thứ ba, nếu có, chuẩn bị C/D theo khả năng. Đây là cách chia đề xuất để triển khai các plan hiện có.

| Luồng | Worktree hoặc nhánh | Phạm vi làm trước | Đầu ra bàn giao |
| --- | --- | --- | --- |
| **A · Đóng 6b** | Worktree hiện tại `.worktrees/sp1-increment2-task6b`, nhánh `sp1-increment2-task6b` | Owner 6b tiếp tục transport, đo F4, review và sửa theo finding. Test author giữ phạm vi test 6b đã niêm phong. | Commit cuối, hai receipt Windows và review đóng 6b. |
| **B · T7a stdio** | Đề xuất `codex/sp1-i2-t7-stdio` từ `47716c0` trong worktree riêng | `src/superbrain/mcp/stdio.py` và `tests/mcp/test_stdio.py`. Đọc catalog/codec từ `core/wire.py`. | Stdio chạy được qua fixture, RED/GREEN và một commit có thể ghép vào T7. |
| **C · Chuẩn bị T8** | Đề xuất `codex/sp1-i2-t8-prep` từ `47716c0` | Bản nháp hàng mới trong `docs/design/sp1-crash-table.md`, oracle replay/crash/privacy và cách đo. | Bảng case theo điểm crash, trạng thái durable, bước retry và evidence dự kiến. |
| **D · Chuẩn bị T9** | Đề xuất `codex/sp1-i2-t9-prep` từ `47716c0` | Checklist native, fixture receipt và parser trong phạm vi T9. | Checklist và fixture kiểm observer, process identity, profile và source pin. |

```mermaid
flowchart LR
    A["A · Đóng 6b"] --> I["T7 · Nối profile, CLI và shim"]
    B["B · T7a stdio qua fixture"] --> I
    C["C · Chuẩn bị crash cases"] --> J["T8 · Crash, hiệu năng và CI"]
    D["D · Chuẩn bị native receipts"] --> K["T9 · Host thật và bàn giao"]
    I --> J --> K
```

## A · Tiếp tục và đóng Task 6b

Nhánh 6b tại `f41e27490e5553ed4ab2db9383d8b3859ee1ef2e`. Receipt Windows 3.11.9 của commit này thu thập 1.576 test ID, dừng pytest ở 300,235 giây và thiếu JUnit cuối. Receipt của `09cc086` cũng timeout. [Receipt f41e274](../../../.worktrees/sp1-increment2-task6b/.gate/receipt-f41e27490e55-cpython3.11.9-win32-a17fae4c237a.json) · [Ledger 6b](../../../.superpowers/sdd/2026-11-04-sp1-increment2-daemon-mcp-kernel/task-6b/ledger.md)

- [ ] Owner `task6_implementer` đọc checkpoint và receipt mới nhất trước khi chạy lại. Nếu thiếu receipt của một run đã khởi động, kiểm đúng tiến trình đó một lần.
- [ ] Định vị phần chậm bằng log đã có và, khi cần, đo `--durations` trên nhóm nghi vấn trong bản sao cô lập. Ghi source, lệnh, máy và phần chậm quan sát được trước khi chọn cách sửa.
- [ ] Giữ nguyên bộ oracle đã duyệt. Mọi thay đổi fixture hoặc runner có ảnh hưởng tới oracle đi qua test author và reviewer với seal mới, giữ bản cũ để đối chiếu.
- [ ] Đóng 6b bằng Windows 3.11.9 và 3.14.3 trên cùng source sạch, đủ inventory/JUnit, seal và review độc lập. Reviewer đối chiếu 1.551 ID của 6a, các ID bổ sung đã duyệt và mọi thay đổi so với 1.576 ID của candidate hiện tại. [Tiêu chí đóng 6b](2026-11-09-sp1-increment2-task6b-loopback-transport.md#kiểm-chứng-cuối-và-bàn-giao-t7)

## B · T7a stdio độc lập, T7b nối daemon

**Giao diện T7a đề xuất** · `run_stdio(stdin: BinaryIO, stdout: BinaryIO, call: ToolCaller) -> int` nhận callable nội bộ `ToolCaller(tool: str, arguments: dict[str, JsonValue]) -> CallResult`. Request ID JSON-RPC thuộc stdio. Profile, bearer, `selected_scope` và private HTTP thuộc composition ở T7b. Tái sử dụng `load_catalog()`, `parse_jsonrpc_request()` và `make_mcp_tool_result()`. [Wire helpers](../../../src/superbrain/core/wire.py) · [Task 7](2026-11-04-sp1-increment2-daemon-mcp-kernel.md#task-7--cli-và-mcp-stdio-shim)

- [ ] Ghi base `47716c0` và phạm vi hai file của T7a vào ledger trước khi tạo worktree. Nếu nhánh đã có, đọc checkpoint hiện hữu để tiếp tục.
- [ ] Test author viết `test_stdio_lifecycle_lists_eight_tools_and_calls_fixture`. Gửi `initialize → notifications/initialized → tools/list → tools/call`, kiểm protocol `2025-06-18`, đúng tám tool từ catalog, đúng ID phản hồi, kết quả của fixture trong `structuredContent` và đúng một lần gọi.
- [ ] Viết `test_stdio_rejects_oversize_and_invalid_frames_without_dispatch`. Kiểm frame UTF-8 giới hạn 1 MiB, input hỏng hoặc sai lifecycle, notification hợp lệ không có reply, và stdout chỉ chứa JSON-RPC frames. Dùng ca hợp lệ ở bước trên làm đối chứng.
- [ ] Lưu RED và duyệt seal T7a riêng trước khi sửa code. Sau khi implement stdio, chạy GREEN trên oracle đã niêm phong bằng `uv run --locked pytest -q tests/mcp/test_stdio.py tests/contract/test_mcp_v2_schema.py`. Giữ commit T7a riêng để reviewer đối chiếu trước khi ghép vào T7.
- [ ] Chuẩn bị bảng test T7b cho profile thiếu/sai checkout, đường dẫn và ACL, lỗi transport sau POST, CLI installed wheel và stdout failure. Chờ 6b được nghiệm thu rồi owner T7 nối `adapters/os/daemon_config.py`, `composition/{client_entry,shim_entry}.py`, `cli/main.py` và entrypoints.
- [ ] Ở T7b, composition nạp trust/profile đã kiểm thành `LoopbackTarget`, tạo `ToolCommand` với `selected_scope` của profile cho workspace tool và scope rỗng cho shallow health. Dùng `LoopbackClient` ở `cli_api/loopback.py` của 6b. Đây là điểm cập nhật so với đường dẫn `cli/loopback.py` trong plan T7 cũ. Giữ một TLS client chung, cờ `request_may_have_run` và key retry. Kiểm lại API trên commit 6b đã duyệt trước khi nối.
- [ ] Chạy các ca `tests/integration/test_kernel_cli.py` và `tests/integration/test_kernel_shim.py` qua wheel và daemon thật, kèm sibling suite và gate T7. Xác minh profile đúng, profile lệch checkout, khóa retry và classifier chặn host switch còn dùng process/profile cũ. Ghi số F4 so với checkpoint 280 giây trước khi mở nghiệm thu T8.

## C · T8 chuẩn bị oracle, sau T7 mới chạy qua shim

- [ ] Với mỗi điểm crash của plan T8, ghi trạng thái trước/sau restart, khác biệt kill tiến trình với mất điện, và kết quả replay cùng key. Ưu tiên crash trước/sau commit, response bị mất, lease cũ, policy swap và job usage chưa đối soát.
- [ ] Chuẩn bị dữ liệu canary đã làm sạch và bảng đo riêng cho F4, độ trễ `prepare_task`, bộ lọc privacy và cold start. Giữ ca dương tính chứng minh tool thực sự chạy bên cạnh ca từ chối hoặc không có side effect.
- [ ] Sau T7, ghép test và điểm crash theo cùng commit, rồi mới sửa `core/faults.py`, `tests/support/crash_*.py`, `scripts/gate.py` và CI theo plan T8. Đối chiếu mọi hàng I1 được kế thừa, kết quả recovery, denominator và receipt từng ô. Chạy các ô trên runner độc lập khi có tài nguyên, giữ lượt đo local trên cùng máy tuần tự. [Task 8](2026-11-04-sp1-increment2-daemon-mcp-kernel.md#task-8--fault-injection-và-full-gate)

## D · T9 chuẩn bị fixture, native sau gate T8

- [ ] Chuẩn bị `docs/design/sp1-increment2-native-checklist.md`, `tests/support/inc2_native.py` và `tests/integration/test_kernel_native_receipt_contract.py`. Giữ contract `NativeConnectionProbe` theo plan T9.
- [ ] Viết `test_native_report_requires_registered_observer` và `test_two_principals_one_store_id`. Từ chối observer chưa đăng ký hoặc tuple lệch dù chỉ khác epoch hay instance. Có ca dương tính hai principal nối cùng một daemon và kiểm provenance của quan sát. Chạy `uv run --locked pytest -q tests/integration/test_kernel_native_receipt_contract.py`.
- [ ] Sau T8, chạy Codex desktop và Claude Code với shim đã cài, trên source pin cuối và quyền native đã được cấp. Lặp lại ca đổi workspace của T7 bằng host thật. Ghi riêng `passed`, `failed` hoặc `not_run` cho từng host. Phạm vi của gate này là native connection của I2. M1 còn cần bootstrap, capture và bàn giao cùng checkout. [Task 9](2026-11-04-sp1-increment2-daemon-mcp-kernel.md#task-9--native-connection-và-bàn-giao-đợt-2) · [Tập host đã chốt tại T0](../../reviews/2026-11-06-sp1-increment2-t0-closure-and-d2-freeze.json)

## Quy tắc tích hợp

- [ ] Ghi một hàng bàn giao cho mỗi luồng gồm owner, worktree, base SHA, phạm vi file, contract dùng chung, commit cuối, kết quả test/receipt và bước kế tiếp. Dùng `git worktree list`, `git status --short` và `git diff --name-status "$baseRevision...HEAD"` trong worktree trước khi giao review. Lấy `$baseRevision` từ hàng bàn giao.
- [ ] Giao schema MCP, `core/wire.py`, migrations, `adapters/os/daemon_config.py`, `pyproject.toml`, `uv.lock`, gate runner và fixture chung cho đúng một owner tại mỗi lượt tích hợp. Với file trùng hoặc contract đổi, chốt lại phạm vi và consumer chịu ảnh hưởng trước khi tiếp tục viết.
- [ ] Tích hợp vào `sp1-increment2` theo thứ tự 6b, T7, T8, T9. Sau khi nhập test của một luồng, test author/reviewer đối chiếu inventory và seal của mốc mới. Receipt cũ giữ nguyên giá trị trên SHA đã chạy. Khi source nghiệm thu thay đổi, chạy gate yêu cầu trên pin mới.
- [ ] Chốt source đợt 2 gồm thay đổi T8, fixture T9 và tài liệu bàn giao trước gate cuối. Thu gate mặc định và receipt native theo thứ tự T8 rồi T9 trên pin đó. Lưu kết quả từng ô và từng host trong thư mục evidence ngoài source đã pin.
- [ ] Dành một khung chạy suite nặng trên mỗi máy đo. Các luồng khác dùng thời gian đó để viết code, review hoặc chuẩn bị fixture. Khi chỉ còn job dài, lưu PID launcher/worker, giờ bắt đầu, lệnh, cwd, source, log và receipt, rồi bàn giao theo checkpoint.

## Phần có thể làm song song sau SP1 đợt 2

Các mốc dưới đây dùng để lập plan riêng sau khi pin baseline. Ưu tiên SP1 đợt 3 và SP2 vì cả hai cùng cần cho M1.

| Công việc có thể chạy cùng lúc | Mốc phải ghép tuần tự |
| --- | --- |
| **SP1 đợt 3 và SP2** · Một owner lập plan bootstrap, signer, ApplyJournal và restore. Owner kia làm fixture capture/continuity và khảo sát adapter Claude Code/Codex. | Một owner điều phối migration và các thay đổi chung theo thứ tự đã chốt. SP2 thêm `schema_digest` cho cả shim và daemon ở task đầu, trên transport đã ổn định. M1 dùng bootstrap đã duyệt và capture thật cùng kho/cùng checkout. |
| **SP1 đợt 4 và phần domain của SP2** · Chuẩn bị rule `doctor`, fixture chẩn đoán và ma trận OS cùng lúc với parser/outbox. | Chạy chẩn đoán end-to-end trên kernel và đường cài đặt đã tích hợp. Chốt O12 trong plan SP1 đợt 3 trước khi thay đổi phạm vi nghiệm thu OS/kênh duyệt. |
| **SP3 và bước khảo sát SP4** · Một owner thiết kế kho skill, selector local và fixture theo scope. Owner kia khảo sát chế độ chỉ đọc và provenance cần cho lượt rà. | Job rà soát và thăng hạng dựa trên skill refs/Delivery của SP3, provenance SP2 và approval SP1. Giao `domain.skills` và schema cho một owner tại điểm nối. |
| **SP5, SP6 và SP7** · Chuẩn bị corpus/nhãn offline và giấy phép nguồn cho SP5, định nghĩa metric cho SP6, fixture riêng từng host cho SP7. | Ghép selection SP5 sau API SP3. Report, holdout và xuất công khai SP6 dựa trên evidence, ref và policy đã pin. Từng adapter SP7 nghiệm thu trên contract capture ổn định và host thật tương ứng. |

### Định hướng dữ liệu có cấu trúc ở SP3–SP6 (lót đường cho Web Dashboard chỉ-đọc về sau)

- **Trả dữ liệu có cấu trúc ở tầng `application/` trước khi format CLI:** Mọi lệnh truy vấn và báo cáo xây dựng trong SP3–SP6 (`brain report`, danh sách/chi tiết skill và biến thể, hồ sơ sử dụng theo repo/harness, danh sách bài học và trạng thái xác minh, hàng đợi rà soát/thăng hạng, tín hiệu thụ động, holdout và chi phí) phải trả về **typed dataclass / JSON canonical** ngay tại tầng `application/`. Tầng `cli` chỉ tiêu thụ cấu trúc này để định dạng văn bản ra terminal — không nhúng logic tính toán, lọc hay tổng hợp vào lớp hiển thị chữ.
- **Tách ranh giới Dashboard chỉ-đọc khỏi `review_web`:** Web Dashboard (triển khai sau khi hoàn tất phần lõi SP1–SP6) chỉ chạy ở chế độ **chỉ-đọc (observability)**, dùng thẳng cấu trúc JSON của `application/` qua endpoint read-only tách quyền hoặc kết nối `open_readonly` không tranh lock; tuyệt đối không mang khóa ký duyệt hay gộp chung với `review_web` (vẫn giữ vai trò trang duyệt đơn nhiệm, tạm thời và xác thực bằng Passkey/WebAuthn).
- **Phạm vi áp dụng:** Bắt buộc ghi vào tiêu chí thiết kế khi lập từng plan riêng của **SP3, SP4, SP5 và SP6**; không làm thay đổi phạm vi, hợp đồng hay schema đã chốt của SP1 và SP2.

[Roadmap và mốc M1–M3](../specs/2026-10-30-super-brain2-system-design.md#15-các-dự-án-con-và-thứ-tự) · [Thay đổi contract SP2](../specs/2026-10-30-super-brain2-system-design.md#74-sổ-bàn-giao-q21) · [Các quyết định còn mở](../specs/2026-10-30-super-brain2-system-design.md#18-việc-còn-mở-không-chặn-việc-viết-plan-cho-sp1)

## Tự rà trước khi bàn giao

- **Crash, restore và version fence** · C sở hữu oracle crash/replay. SP1 đợt 3 và SP2 có bước ghép chung cho migration, restore epoch và thay đổi handshake.
- **Đường gọi, concurrency và quyền** · B dùng fixture stdio rồi test wheel thật ở T7b. A giữ một owner, F4 có lịch riêng, T9 dùng observer và profile đã kiểm.
- **Giới hạn, egress và tác động bên ngoài** · B có ca vượt cap/sai lifecycle, luồng sau dùng dữ liệu fixture và log an toàn, host thật đi qua gate native.
- **Bằng chứng và tính nhất quán** · Các mốc dùng receipt đúng source, tách bằng chứng fixture khỏi native. Thứ tự tích hợp trùng với đồ thị và plan đợt 2.
