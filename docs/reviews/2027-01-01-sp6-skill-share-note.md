# SP6: xem skill agent viết và cho dùng ở mọi repo (F194)

Trước đây đưa một skill của agent ra ngoài repo gốc đòi một file JSON làm tay, và không lệnh nào liệt kê skill đó.

**Invariant.** Mọi skill mà brain đưa cho agent thì chủ phải thấy được, chia sẻ được và gỡ được bằng lệnh bình thường; chữ ký luôn phủ đúng những byte đã hiện.

**Cách làm.** `application/skill_sharing.py` chỉ đọc: soạn manifest thăng hạng, toàn văn file và lý do bị từ chối. Việc ký và ghi đi qua đường có sẵn `/v2/operator/proposal/approve`, nên không có đường ghi mới, trạng thái mới hay thay đổi kho. `brain skill remove` tìm thêm trong skill của agent.

**Đổi một test cũ.** `test_only_an_imported_skill_is_listed_and_can_be_removed_here` khẳng định skill của agent không gỡ được. Nếu giữ thì chia sẻ xong không rút lại được, nên test chỉ còn phần mã không tồn tại; phần còn lại thay bằng `test_skill_sharing.py`.

**Sibling sweep.**

| Nơi | Kết quả |
|---|---|
| `brain skill list`, `share`, `remove` | sửa ở đây |
| `brain skill publish` | đọc skill phạm vi owner, chạy được ngay sau khi chia sẻ (có test) |
| `brain review approve --promotion-file` | giữ nguyên, cùng một manifest |
| `brain recover` | đã liệt kê cả hai phạm vi từ trước |
| Skill nhập từ ngoài | đã ở phạm vi owner; `share` trả `not_found` |
| Agent qua MCP | không có tool nào gọi được đường này; `OPERATOR_PATHS` đòi profile của chủ |

**Lens.**

| Lens | Kết luận |
|---|---|
| 1 Dừng giữa hai bước | not applicable: phần mới chỉ đọc; ghi vẫn là một bước của đường duyệt cũ |
| 2 Restore | holds: gỡ ghi ở policy store; manifest có `revision_epoch` |
| 3 Bản cũ | not applicable: không đổi kho; bản cũ không biết đường mới thì trả lỗi |
| 4 Mọi đường tới cùng luật | fixed here sau review (F1, F2): danh sách và trạng thái lấy từ cùng luật chọn skill cho agent; lúc ghi kiểm tra lại tất cả |
| 5 Chạy đồng thời | holds: skill đổi giữa lúc xem và lúc ký thì digest hoặc head không khớp, đường duyệt từ chối |
| 6 Quyền | fixed here sau review (F3): lệnh nói skill nào bị thay; chữ ký phủ ref đầy đủ, digest từng file và repo nguồn |
| 7 Giá trị lạ | fixed here sau review (F5): danh sách cắt ở 200 và nói số còn lại. Ngoài ra thiếu hay thừa trường, sai kiểu đều `invalid_input`; khóa sau thảm họa, repo tắt, skill chưa dùng đều bị từ chối |
| 8 Cái gì đi ra ngoài | holds: toàn văn chỉ về terminal của chủ; log không có nội dung |
| 9 Thế giới bên ngoài | fixed here sau review (F4): dòng của file được in sau dấu gạch đứng, và tên skill không xuống dòng được |
| 10 Bằng chứng | fixed here sau review (F8): mỗi lần từ chối có cặp đạt; một test chạy daemon thật, hai công cụ, hai repo |
| 11 Tài liệu | fixed here: đặc tả 8.7 và 11.3, hai runbook, F194 |

## Review độc lập, vòng 1

Người review là một Claude riêng, chỉ đọc (Codex hết credit, agy chưa đăng nhập). Kết luận: từ chối, 8 điểm, đều tái hiện được hoặc đúng khi đọc mã; cả 8 đã xử lý. Đường ký và ghi không có lỗi.

| Điểm | Invariant | Xử lý |
|---|---|---|
| F1 cao, lens 4 | Mọi bản mà brain còn có thể đưa ra thì chủ thấy được và gỡ được | `list_written_by_agents` lấy bản mới nhất, bản đang dùng và bản được ghim. Trạng thái lấy từ `list_active_candidates_in_scope` cùng pin. Bản đã gỡ báo `removed` dù chưa từng có hiệu lực |
| F2 cao, lens 4 và 10 | Chia sẻ thành công nghĩa là mọi repo nhận được | Từ chối biến thể không phải mặc định: `another_variant_is_shared` |
| F3 vừa, lens 6 | Mọi tác dụng mà chữ ký cho phép phải hiện ra trước khi ký | `replaces` và một dòng nêu tên skill dùng chung bị thay |
| F4 vừa, lens 9 | Không chữ nào của agent tạo được khung của màn hình ký | Tên skill in trên một dòng, ký tự xuống dòng thành mã |
| F5 thấp, lens 7 | Danh sách quá dài thì bị cắt và nói ra, không mất | Tối đa 200, `not_shown`; gỡ vẫn tìm trong tất cả |
| F6 thấp, lens 11 | Lý do nêu ra khớp nguyên nhân | `withdrawn` chỉ khi chính bản đó bị gỡ |
| F7 thấp, lens 11 | Chủ nhận ra được repo | Hiện tên chủ đặt khi nối |
| F8 thấp, lens 10 | Mỗi luật có test làm nó sai được | Thêm 7 test; hai lý do mới được đối chiếu với lời từ chối của đường ghi |

**Sibling sweep.** Phần thăng hạng cũ (`_skill_promotion_batch.py`) cũng chỉ nhận bản là head, nên bản đang dùng nằm dưới một bản chờ duyệt thì cả hai đường đều từ chối, cùng lý do; hệ quả còn lại ghi ở F205. Biến thể mặc định đã bị gỡ: F205. Skill nhập từ ngoài không có bản chờ, biến thể hay fork tại chỗ; agent sửa nó thì bản sửa là `agent_reported` và nằm trong danh sách. Tên file không chứa được ký tự xuống dòng. `brain skill import` giới hạn tên skill nên không giả được tiêu đề.

Vùng `skill sharing` / lens 4: round 1 (area total: 1).

## Review độc lập, vòng 2

Cả 8 điểm vòng 1 đã đạt. Còn 4 điểm, đều tái hiện được, đã sửa.

| Điểm | Invariant | Xử lý |
|---|---|---|
| R2-1 vừa, lens 4 | Mọi trạng thái trong `list` lấy từ luật chọn skill cho agent | Skill nhập từ ngoài cũng qua `SkillSharing.use` |
| R2-2 vừa, lens 4 và 10 | Chia sẻ được, và `active`, nghĩa là có ít nhất một công cụ nhận được | `some_harness_has`, dùng cho cả danh sách và `share` (`needs_something_no_tool_has`) |
| R2-3 thấp, lens 7 | Khi cắt danh sách, bản đang dùng bị cắt sau cùng | Xếp bản đang dùng trước, bản đã gỡ sau cùng |
| R2-4 thấp, lens 11 | Đặc tả nói đúng cái gì được kiểm lại lúc ghi | Sửa câu trong đặc tả. Đường ghi từ SP4 không đổi: hai lệnh ký chồng nhau mới gặp, và `list` vẫn báo đúng |

**Sibling sweep.** Các điều kiện của bộ chọn: bị gỡ, cách ly, trạng thái, phạm vi, năng lực, pin, head, biến thể mặc định, khóa phục hồi. Nay `use` cùng `_state` phủ đủ. Nhập lại một skill đã bị thay vẫn trả `already_imported`; `list` cho thấy nó `not_offered`. Trạng thái `dormant` chưa xảy ra được vì chưa có gì gọi lượt quét.

**Lens.** 4, 7, 10, 11: fixed here. 1, 2, 3, 8, 9: như bảng đầu, phần sửa chỉ đọc. 5: R2-4. 6: holds, phần ký không đổi.

Vùng `skill sharing` / lens 4: round 2 (area total: 2).

## Review độc lập, vòng 3

Chấp nhận, không có điểm mới. Ghi lại để nhớ: nếu sau này có gì gọi lượt quét `dormant`, xem lại skill `dormant` được ghim, vì nó vẫn được đưa ra.

## Điểm của Graphify trên PR 54

| Điểm | Kết luận |
|---|---|
| Xem trước khi gỡ skill của agent báo `unreadable` và ghi một sự cố giả | Đúng, đã sửa. **Invariant:** màn hình ký nói đúng những gì `list` nói về cùng một skill. Danh sách và bước gỡ nay dùng chung `_entries`; một test so hai nơi cho skill nhập, skill đang dùng, bản bị thay và bản chờ duyệt |
| `promotion` bị ẩn khi ký | Không đúng. Thông điệp được ký, với mã của skill và mã băm từng file, được in đầy đủ ở phần `signing`; skill bị thay cũng có dòng riêng. Phần ẩn là dạng thô của cùng các giá trị đó |

**Sibling sweep.** Bước nhập dùng `view()` của chính nó, không đọc kho. `share` tự kiểm trạng thái. `publish` có phần xem riêng. Trước bản sửa, skill nhập đã bị thay cũng hiện `active` ở bước gỡ; nay là `not_offered`.

**Lens.** 4, 10, 11: fixed here. 1, 2, 3, 5, 6, 7, 8, 9: không đổi, phần sửa chỉ đổi chữ hiện ra, không đổi cái được ký hay được ghi.

Vùng `skill sharing` / lens 4: round 3 (area total: 3).

## Review độc lập, vòng 4

Phần sửa theo Graphify đạt. Ba điểm mới, đều tái hiện được.

| Điểm | Invariant | Xử lý |
|---|---|---|
| R4-1 vừa, lens 6 và 11: gỡ một bản thì không bản nào của skill phát hành được nữa | Trước khi ký, chủ được nói mọi tác dụng của chữ ký, và tài liệu nói cùng điều đó | Màn hình gỡ có `effect`, một câu cố định nói phạm vi của việc gỡ. Sửa đặc tả 8.7 và runbook |
| R4-2 vừa, lens 6 và 11: skill có nội dung y hệt cũng bị gỡ | như trên | cùng câu đó, và `same_content` nêu mã các skill đang có cùng nội dung |
| R4-3 thấp, lens 9: nội dung skill nhập giả được tiêu đề (mã có từ trước) | Không chữ nào của bên ngoài tạo được khung của màn hình ký | `import` in mỗi dòng sau dấu gạch đứng như `share`, dùng chung một hàm |

Việc gỡ và luật xuất gói không đổi: cả hai là thiết kế đã có, chỉ là trước đây không nói ra. Câu `effect` cố định nên đúng cho mọi biến thể: gỡ bản ghim, fork, biến thể, và bản quay về nội dung cũ.

**Sibling sweep.** Mọi chữ ký khác về skill: `share` nói skill bị thay; `import` và `publish` hiện toàn văn; `recover` có bảng riêng. Gỡ skill nhập dùng cùng màn hình nên cũng có `effect`.

**Lens.** 6, 9, 11: fixed here; 10: một test đi qua cả hai tác dụng thật rồi so với câu đã hiện. 1, 2, 3, 4, 5, 7, 8: không đổi, không có gì mới được ghi.

Vùng `skill sharing` / lens 6: round 2 (area total: 4). Thêm một vòng có điểm mới thì dừng và hỏi chủ dự án.

## Review độc lập, vòng 5

Chấp nhận, không điểm nào chặn PR. Ba điểm thấp còn lại về chữ mô tả việc gỡ, ghi ở F206.

Vùng `skill sharing` / lens 6: round 3 (area total: 5). Đã tới mức dừng cứng: không sửa mã hay chữ trong vùng này nữa cho tới khi chủ dự án chọn chấp nhận giới hạn, bỏ bớt, hay thiết kế lại.

## Codex review cả PR ở `3bc02e66`

Codex từ chối: 1 điểm cao, 4 vừa, 3 thấp. Đã đọc mã, cả tám đều có thật. Điểm Codex chấm cao (bản cũ vẫn đọc được bằng mã đầy đủ và không gỡ được) được hạ xuống vừa: đường đọc đó có từ trước, brain không tự đưa bản cũ ra, và chỉ agent vốn được đọc skill mới dùng được. Codex không tìm thấy cách để agent tự chia sẻ hay gỡ skill, hoặc để chữ ký áp vào nội dung khác.

Không sửa mã vì vùng này đã tới mức dừng cứng. Tám điểm ghi ở F207, chờ chủ dự án chọn: chấp nhận giới hạn, thiết kế lại phần gỡ, hoặc tách riêng bản sửa F202. Câu "không bao giờ gỡ thiếu" ở F206 sai và đã được sửa.

Vùng `skill sharing` / lens 4: round 4 (area total: 6).

## F207 điểm (6): test so `brain --help` với bộ đọc tham số

Đúng, đã sửa, chỉ đổi test. Trước khi sửa, thêm lệnh `mcp2` vào bộ đọc tham số mà không thêm vào `--help` thì test vẫn qua.

**Invariant.** Mọi lệnh và tuỳ chọn mà mã của bộ đọc tham số so sánh bằng chuỗi viết thẳng, hoặc bằng nhóm hằng mà test đọc được, đều được đối chiếu với `--help`, khi tên chỉ gồm chữ, chữ số, `_` và gạch ngang. Tên có ký tự khác, như `mcp.2`, hoặc đặt trong một biến chuỗi riêng, test chưa thấy.

**Sửa.** `_WORD` nhận mọi chữ, chữ số và `_`, kể cả ở đầu tên, và tuỳ chọn một gạch. Chỉ hằng chuỗi được tính là từ, nếu không số `2` trong `len(args) == 2` cũng thành tên lệnh. Test mới thêm lệnh `mcp2`, `2fa` và tuỳ chọn `--http2` vào bộ đọc: thiếu trong `--help` thì cả ba bị báo, có đủ thì không báo gì. Với mẫu cũ, test này đỏ.

**Sibling sweep.** `_WORD` dùng ở hai chỗ, từ trong mã và từ trong `--help`; chỗ sau trước đây đọc `mcp2` thành `mcp`, nay cũng đúng. `_TOKEN` tách theo dấu ngoặc và khoảng trắng nên đã nhận chữ số. `_command` và `_help` của sản phẩm so nguyên từ, không dùng mẫu ký tự.

| Lens | Kết luận |
|---|---|
| 1, 2, 3, 5, 6, 8, 9 | not applicable: chỉ đổi test, không có trạng thái, quyền hay dữ liệu gửi đi |
| 4 | fixed here: lệnh một từ và tuỳ chọn có test mới; lệnh hai từ dùng chung danh sách từ |
| 7 | fixed here: tên có ký tự lạ trước đây bị bỏ qua không báo |
| 10 | fixed here: test mới có cả chiều phải báo và chiều không được báo |
| 11 | fixed here: dòng F207, số đo và trọng số của file test đã cập nhật |

Vùng `test so --help` / lens 10: round 1 (area total: 1). Vùng này tách khỏi `skill sharing`: không đổi mã hay chữ nào của việc chia sẻ và gỡ skill.
