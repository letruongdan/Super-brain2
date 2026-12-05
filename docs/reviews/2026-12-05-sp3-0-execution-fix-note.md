# SP3-0 · Fix note sau review toàn bộ SP3

Ngày 05/12/2026. Phạm vi sửa là tài liệu. Năm finding chờ xác nhận độc lập. Oracle runtime, O11 và gate vẫn còn mở.

| Finding | Invariant | Sibling sweep |
| --- | --- | --- |
| F1 Migration | Mọi định dạng kho mới phải nối tiếp migration đã phát hành và được binary cũ từ chối trước khi ghi. | Plan SP3-2, bảng seam, ma trận R7 và version fence. Kiểm các migration đã đăng ký trên baseline, cùng startup, migrate, backup, restore, gc. |
| F2 Wire | Kết quả đọc skill giữ nguyên định danh revision và phân biệt được cách cấp ở mọi nhánh. | Plan SP3-1, hợp đồng result trong §3.6, binding Delivery, đường explicit, redaction và ACK. Handoff SP2 giữ hình dạng cũ. |
| F3 Gate | Mỗi phạm vi nghiệm thu phải ghim topology, tiêu chí và bằng chứng tương ứng với quyết định dự án. | Ràng buộc chung, SP3-6, plan tổng 01/12, receipt M1 và CI hậu merge. |
| F4 Tìm kiếm | Mỗi điểm vào tìm kiếm phải có oracle kiểm đúng phạm vi và quy tắc xếp hạng riêng. | Bảng tool của spec, selector prepare_task, search_knowledge, đối chứng ngoài scope và bộ đo O5. |
| F5 O11b | Tín hiệu đã áp dụng phải có hành vi định trước và giữ được nguồn xuất xứ qua từng lượt đo. | O11a, hai repo O11b, mẫu dự phòng, log quan sát và ranh giới M2. |

| Lens | F1 | F2 | F3 | F4 | F5 |
| --- | --- | --- | --- | --- | --- |
| 1 Crash | holds · giữ ma trận staging/swap | n/a · wire | n/a · tiêu chí | n/a · đọc | n/a · phép đo |
| 2 Restore | fixed here · R7 và fence cập nhật | holds · giữ epoch của ref | n/a · gate | n/a · xếp hạng | n/a · phép đo |
| 3 Version | fixed here · v12/v9 nối baseline | holds · nhánh handoff giữ shape | n/a · gate | n/a · xếp hạng | n/a · phép đo |
| 4 Entry point | fixed here · startup và maintenance | fixed here · Delivery/explicit/ACK | holds · hai phạm vi gate | fixed here · oracle search riêng | fixed here · cả X/Y |
| 5 Concurrency | holds · giữ staging/swap | n/a · thay đổi contract | n/a · gate | n/a · xếp hạng | n/a · lượt cô lập |
| 6 Authority | holds · giữ cổng restore | fixed here · kiểm binding trước redaction | holds · seal cần reviewer | fixed here · đối chứng ngoài scope | holds · chỉ chạy trong phạm vi host được duyệt |
| 7 Limits | fixed here · fence phiên bản mới | fixed here · thiếu trường bị từ chối | fixed here · ngưỡng theo phạm vi | holds · giữ cap O5 | holds · báo riêng mẫu dự phòng |
| 8 Disclosure | n/a · chỉ thay phiên bản | holds · không hé trạng thái ngoài scope | n/a · receipt gate | holds · ref ngoài scope bị loại | holds · lọc log và dữ liệu tổng hợp |
| 9 External | n/a · oracle kho | n/a · schema result | holds · ghi đúng runner và OS | n/a · xếp hạng | fixed here · checkout sạch, harness và artifact ghim |
| 10 Oracle | fixed here · cập nhật đích migration | fixed here · oracle thiếu field/sai binding | fixed here · ràng buộc SHA và inventory | fixed here · kiểm thứ tự có đối chứng | fixed here · hành vi và kết quả định trước |
| 11 Nhất quán | fixed here · plan/seam/matrix | fixed here · plan/hợp đồng result | fixed here · plan SP3 và quyết định 01/12 | fixed here · spec và SP3-4 | fixed here · giao thức và tiêu chí chấm |

Khi review lại, ghi invariant, lens và biến thể liền kề cho từng finding còn mở. Kiểm đặc biệt receipt cũ sau migration, result redacted với binding sai, sự khác nhau giữa mốc Windows và đa nền tảng, thứ tự FTS5 khi nội dung trùng và lượt O11b chỉ dùng mẫu dự phòng.


Rà độc lập vòng này nêu hai điểm cần làm rõ ở F3 và F5. Plan ghi mặc định hosted dưới 300 giây và yêu cầu quyết định riêng để áp ngoại lệ cho SP3. Oracle O11b bao phủ cả trường hợp có artifact nhưng không có bản đủ điều kiện. Hai thay đổi chờ reviewer xác nhận.

## F6 · Receipt khi đọc skill

**Invariant** · Chỉ một send attempt đã cấp nội dung cho đúng binding mới cung cấp receipt có thể dùng làm ACK.

**Sibling sweep** · Skill Delivery và explicit, result ok/redacted/no_longer_eligible/not_found, replay sau pin/quarantine, ACK ở submit_episode và record_outcome, contract handoff v2, fixture R8 lịch sử và witness SP3-1.

| Lens | Kết quả rà thiết kế |
| --- | --- |
| 1 Crash | holds · tiếp tục dùng state send attempt SP2, oracle runtime kiểm pending và lỗi sau gửi. |
| 2 Restore | holds · ACK giữ epoch và digest của ref đã cấp. |
| 3 Version | holds · giữ nhánh handoff v2, thêm nhánh skill theo digest schema mới. |
| 4 Entry point | fixed here · yêu cầu receipt cho cả hai mode ok. Cấm ID cấp nội dung trên nhánh bị chặn. |
| 5 Concurrency | holds · yêu cầu một attempt đã cấp, giữ đối chiếu trạng thái trước ACK. |
| 6 Authority | fixed here · binding hợp lệ trước khi trả redacted, không phát ID để dùng lại khi bị chặn. |
| 7 Fail closed | fixed here · skill ok thiếu receipt và ACK thiếu digest lỗi. |
| 8 Disclosure | holds · result bị chặn không cấp bytes hay receipt cấp nội dung. |
| 9 External | n/a · chỉ áp dụng hợp đồng MCP của Super-brain2. |
| 10 Oracle | fixed here · design nêu receipt đúng attempt, ca dương và các nhánh âm. Runtime chờ SP3-1/5. |
| 11 Nhất quán | fixed here · plan và §3.6 cùng quy định ref, mode, receipt và ánh xạ ACK. |

## Rà độc lập gói A

| Finding | Invariant | Sibling sweep |
| --- | --- | --- |
| A1 Full ref | Mọi projection skill mang đúng bốn thành phần định danh và chỉ một nhánh wire có thể nhận. | Delivery/L0 `id`, search `artifact_id`, ObjectRef `id`, get_artifact full ref lồng và ACK theo attempt. Giữ R8 lịch sử. |
| A2 Metadata SP4 | Mã skill_review_pending và metadata đi cùng nhau, với đúng trường theo reason. | PrepareTaskWorkResult, hai nhánh reason, test thiếu hoặc thừa metadata và material_refs. |
| A3 Pin sau restore | Chỉ thiếu đúng pin ref trong snapshot mới dựng dấu mất pin. | Pin còn tồn tại nhưng bị revoke/quarantine/dormant, fallback, Delivery replay và restore lặp. |
| A4 Lọc và mutation | Chặn một mục không làm mất mục hợp lệ. Skill mutation dùng trường chung và từ chối trường dành riêng cho handoff. | PrepareTask, Search, đọc trực tiếp, hai nhánh Delivery/explicit, submit episode client/daemon và ACK. |

| Lens | A1 | A2 | A3 | A4 |
| --- | --- | --- | --- | --- |
| 1 Crash | n/a · projection | n/a · metadata | holds · marker đi cùng stage | n/a · contract chưa ghi |
| 2 Restore | holds · full epoch | n/a · shape | fixed here · ref còn không mất pin | holds · giữ phạm vi khi replay |
| 3 Version | holds · handshake digest | holds · nhánh mới có điều kiện | holds · giữ fence SP3-2 | holds · giữ input cũ cho non-skill |
| 4 Entry point | fixed here · chiếu đủ tuple | fixed here · cả hai chiều | fixed here · pin hiện hữu vẫn lọc | fixed here · list/direct và client/daemon |
| 5 Concurrency | n/a · shape | n/a · metadata | holds · đề xuất staging nguyên tử | n/a · semantics read/mutation |
| 6 Authority | fixed here · skill_id không mơ hồ | holds · blocked không chứa ref | fixed here · chặn fallback ngầm | holds · đọc trực tiếp kiểm binding |
| 7 Limits | fixed here · thiếu epoch bị từ chối | fixed here · reason rời nhau | holds · ref mất được phát hiện | fixed here · cấm fields dành riêng |
| 8 Disclosure | holds · chặn trước projection | fixed here · cấm refs khi blocked | holds · policy vẫn chặn bytes | fixed here · loại item cấm khỏi list |
| 9 External | n/a · wire | n/a · wire | n/a · store restore | n/a · nội bộ MCP |
| 10 Oracle | fixed here · kiểm nhánh partial | fixed here · ca thiếu và thừa | fixed here · phân biệt absent và blocked | fixed here · positive sibling và mutation trộn |
| 11 Nhất quán | fixed here · R8 và wire map | fixed here · §8.11 | fixed here · §8.8 | fixed here · bảng trạng thái và wire |

Baseline `bd4ef4b` có cùng tree với r64 nội bộ Windows. Seal local đạt 306 file. Baseline Python 3.11 có 48 kiểm tra tập trung pass; lượt Python 3.14 dùng interpreter hệ thống thiếu hatchling và phát sinh hai lỗi thiết lập wheel. CI hậu merge vẫn còn lỗi pre-check seal. Worktree đã fast-forward tới baseline, giữ nguyên các file chuẩn bị chưa commit.


## Rà mã sản phẩm SP3-1

| Finding | Invariant | Sibling sweep |
| --- | --- | --- |
| W1 Nội dung bắt buộc | Mỗi phần nội dung được gửi phải có ít nhất một ký tự ngoài lớp khoảng trắng được đóng băng. | Bốn phần draft và patch, schema client/daemon, normalize_call, ASCII/Unicode và đối chứng handoff legacy. |
| W2 Adoption chờ duyệt | Revision đang chờ kích hoạt không được báo đã thay pin. | Cả hai nhánh stored/pending, pin cũ, proposal_ref, kiểu pin metadata, các ca có và không đổi pin. |
| W3 DTO | Domain và wire dùng cùng mô hình field bắt buộc, giữ phân biệt bỏ trường với gửi danh sách rỗng. | DTO draft/patch, pin target/clear, result revision/pin/policy, full SkillRef và lookup field thiếu. |

| Lens | W1 | W2 | W3 |
| --- | --- | --- | --- |
| 1 Crash | n/a · validation trước commit | n/a · schema result | n/a · DTO |
| 2 Restore | n/a · nội dung input | holds · không đổi pin khi pending | holds · full ref có epoch |
| 3 Version | holds · digest schema đổi | holds · handoff cũ giữ shape | holds · giữ tuple đã chốt |
| 4 Entry point | fixed here · draft/patch, schema/runtime | fixed here · pending result cả schema và DTO | fixed here · DTO làm nguồn required/optional |
| 5 Race | n/a · validation thuần | n/a · semantics output | n/a · DTO |
| 6 Authority | n/a · hợp lệ nội dung | fixed here · pending không có quyền adopt | holds · từ chối thiếu ref |
| 7 Limits | fixed here · ký tự Unicode được ghim | fixed here · const false khi pending | fixed here · malformed ref trả invalid_input |
| 8 Disclosure | n/a · không đổi egress | holds · output pending chỉ metadata | holds · không đổi ACL |
| 9 Ngoài daemon | n/a · nội dung | n/a · pin result | n/a · DTO |
| 10 Oracle | fixed here · RED 12/60, GREEN 60/60 | fixed here · RED 3/4, GREEN 4/4 | holds · ruff/mypy, oracle normalize và case rỗng |
| 11 Nhất quán | fixed here · bốn phần đúng §3.1 | fixed here · cùng §8.11 và §3.5 | fixed here · kiểu dựa trên hợp đồng A |

Bản ngay trước các sửa này đạt 80 kiểm tra tích hợp tập trung. Phép kiểm loopback riêng chặn sáu yêu cầu skill và kiểm số hàng episodes, evidence, send attempt và idempotency giữ nguyên, sau đó submission legacy ghi đúng một Episode. Ứng viên sau sửa cần chạy lại integration và kiểm seal mới. Gate đầy đủ SP3-6 giữ riêng.


Ứng viên cuối sau W1–W3 đạt 80 test tập trung trên Windows/Python 3.11, với cùng phép thử loopback không ghi thêm dữ liệu skill. Reviewer duyệt mã và reseal sau sửa. Schema SHA-256 `8954b68048fbb4921e349d1cca349f96cfe8e864379dcc6c52adb6aab20fea02`, Task9 ordinal seal `sha256:41279ae9f3d6377993e680d05950797e5fa6532ea6368191d867982ea3daec2e` (306 input), supplemental `sha256:564bb4be852e0d6088c54083e1706012a587f458cd7fb4bbd025bcd648e7de7c` (6 input). Receipt integration nằm tại `C:/Users/letru/AppData/Local/Temp/sb2-sp3-integration-20261205-181407/receipt.json`, receipt review tại `C:/Users/letru/AppData/Local/Temp/sp3-rereview-seal-vo97ljj_/reviewer-receipt.json`.
