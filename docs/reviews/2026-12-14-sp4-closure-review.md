# SP4 · Báo cáo kiểm tra điều kiện đóng task ngày 14/12/2026

**Kết luận đề xuất: giữ SP4-6 mở.** Đã có bản tích hợp năm luồng A–E và hai full gate Windows local đạt. Ledger ghi 19/19 finding đã đóng. Khi đối chiếu điều kiện ký, còn thiếu bằng chứng task thật cho F16, kết quả hosted CI và hai kết luận review cuối. Có thể tiếp tục phần chuẩn bị độc lập của SP5 trong lúc hoàn tất các mục này.

## 1. Phiên bản được kiểm tra

| Mốc | Định danh | Vai trò |
|---|---|---|
| SP3 trên `origin/main` | `4f399307e099ecd7906bb7bfc094c5c22052c22b` | Mốc tích hợp trước SP4 |
| Bản review ban đầu | `5187987e` | Nguồn gốc 19 finding |
| Test độc lập và ledger RED | `da4610f6` và `9a6a49f5` | Mốc trước khắc phục |
| Candidate chạy gate và M2 | `149250e7d4cf8d34cc8cf241569591aa3c09e9b0` | Mã, bộ test, công cụ và seal |
| Đầu nhánh `sp4_review_promotion` | `1ecca9002c5fac7e3e3bc6c00f7030e2a157f25d` | Bổ sung hồ sơ ký, ledger và receipt |

Đã so diff giữa candidate và đầu nhánh. Cả bảy tệp thay đổi đều trong `docs/notes/`. Worktree SP4 sạch tại thời điểm kiểm tra. Remote chỉ công bố nhánh main và nhánh SP3. SP4 chưa tích hợp lên main. Báo cáo này nằm trong checkout chính, tách khỏi worktree đang giữ candidate.

**Phương pháp.** Kiểm Git và remote, so hồ sơ với kế hoạch, đối chiếu hai seal, đọc receipt aggregate và benchmark từ ổ đĩa, kiểm JSON O9/M2 và đường dựng repo của trình diễn tập. Kết quả các vòng RED/GREEN, mutation và phê duyệt từng luồng dưới đây được trích từ ledger. Lượt kiểm tra này không chạy lại toàn bộ test hoặc gọi lại host native, cũng chưa kiểm chứng độc lập từng mutation.

## 2. Tiến độ theo mốc

| Mốc | Kết quả và giới hạn |
|---|---|
| SP4-0 | O9 Windows ghi Claude Code/OpenRouter 7/7. Codex CLI đạt 3/7, dùng ở vai trò MCP client. |
| SP4-1 | Đã ghép admission, quota và reservation. Luồng B ghi nhận sửa lỗi suất cuối và nhận diện skill đã ghi. |
| SP4-2 | Đã ghép kiểm quyền trước launch, nguồn đúng cửa sổ, holder và cô lập host. A và B đã có lần review chung. |
| SP4-3 | Đã ghép xử lý commit, phiên hoạt động lại, fallback và accounting sau lỗi. Ca kill native đi vào fallback. |
| SP4-4 | Đã ghép CLI/operator, xử lý approval, default, dormant và resource. M2 có promotion và ACK ở Y. |
| SP4-5 | Hai CLI thật và daemon mặc định đã diễn tập thành công trên X/Y tổng hợp. Cần bổ sung ca task thật theo F16. |
| SP4-6 | Hai aggregate và benchmark local đạt. Chờ hosted CI, đối chiếu phạm vi M2 và kết luận review cuối. |

## 3. Đối chiếu đủ 19 finding

Bảng ghi nội dung khắc phục và các mốc bằng chứng trong [ledger](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/2026-12-10-sp4-remediation-ledger.md>). Tất cả dòng trong ledger mang trạng thái `closed`. Cột cuối cho biết phạm vi cần lưu ý khi ký. Mức độ gồm 16 P1 và 3 P2.

| ID | Mức | Hành vi cần bảo đảm | Căn cứ và đánh giá |
|---|---|---|---|
| F01 | P1 | Daemon mặc định dựng đủ binding của O9 | A đã ghi GREEN. Native dùng cấu hình mặc định, ca kill quan sát nhánh dự phòng. |
| F02 | P1 | Kiểm version đúng executable đã ghim trong môi trường cô lập | A đã ghi GREEN. Vẫn có lưu ý triển khai với PATH qua junction. |
| F03 | P2 | Ghim thư mục input theo invocation, tách khỏi scratch | A có test và mutation về phạm vi input. |
| F04 | P1 | Kiểm quyền và generation ngay trước khi gọi runner | B và A đã ghép cổng kiểm trước Popen, review #700–702. |
| F05 | P1 | Dữ liệu gửi giữ đúng cửa sổ đã ghim | B kiểm lọc theo snapshot, kể cả Event đến muộn. |
| F06 | P1 | Kiểm holder, ACL và hạn dùng của đúng Event | B có mutation cho kiểm hạn nguồn. |
| F07 | P1 | Nhận diện outcome thật khi agent đã tự ghi skill | B có predicate dùng chung và mutation liên quan. |
| F08 | P1 | Job đã giữ suất quota cuối được xử lý đúng | B có test và mutation tại cổng đánh giá quota. |
| F09 | P1 | Giữ accounting khi kết quả gửi chưa rõ | B ghi nhận xử lý giới hạn parse. Khi ký cần đối chiếu cả lỗi sau launch và hoàn reservation trước launch. |
| F10 | P1 | Phiên đã hoạt động lại chặn commit cũ | B có kiểm mốc phiên trong transaction. |
| F11 | P1 | CLI/operator và các thao tác lifecycle đi qua đường sản phẩm | C ghi nhận luồng duyệt và cảnh báo pin dormant. |
| F12 | P1 | Merge có script phải giữ điều kiện kích hoạt revision | C có kiểm riêng đối với resource mang script. |
| F13 | P1 | Default owner ổn định, thay đổi qua duyệt | C ghi các ca mutation M3/M6/M12/M15/M16. |
| F14 | P1 | Đọc bản dormant đã ghim chỉ ghi một kết quả | C có mutation tái tạo ghi trùng. |
| F15 | P2 | Hỗ trợ resource lồng thư mục đúng chuẩn SP3 | C có kiểm đường dẫn và closure. |
| **F16** | **P1** | **Host thật, observer thật, daemon mặc định và task thật trên checkout được duyệt** | **Đề nghị mở lại phần task thật.** Trình native vẫn tạo repo tổng hợp. Xem mục 4. |
| F17 | P1 | Dừng phiên phải có draft/patch hoặc pending đúng binding | Receipt native ghi fallback. Fixture ghi draft. |
| F18 | P2 | ACK gắn đúng lần cấp và đủ digest | Cờ xác minh cho X/Y đều true. Ledger ghi mutation trên các trường đối chiếu. |
| F19 | P1 | Khắc phục lỗi runner 3.11 và kiểm đủ inventory | Aggregate local hai bản Python đạt. Hosted còn thiếu ở cấp mốc SP4-6. |

**Dấu vết review.** A có #670/#671 và #723/#726, B có #649/#650 và #700–702, C có #694/#695, D có #667/#668 và #748/#751, E có #600/#615 và #716/#717. Các kết luận này áp dụng theo phạm vi từng thay đổi. Mục 5 trong hồ sơ ký cuối chỉ ghi đã gửi cho hai reviewer.

## 4. M2 và O9

| Tiêu chí | Bằng chứng trên candidate | Đánh giá |
|---|---|---|
| Host, lớp 2 và cấu hình | Native ghi `live_layer2_verified=true`, `used_default_daemon_config=true`. Claude Code 2.1.337 và Codex CLI 0.174.0. | Có bằng chứng cho hai CLI trong lần chạy đã ghi. |
| X tạo, B đọc tại X | Có Delivery, ServedReceipt và ReadAck được trình kiểm xác nhận. | Đạt trong diễn tập. |
| Y trước và sau approval | Trước duyệt, Y không được đề cử và đọc trả `not_found`. Sau `skill_promote`, Y có ACK và năm mức bằng chứng. | Đạt trong diễn tập. |
| Mất kết nối và file local | Mất kết nối ghi `served_only`. File local cùng digest không tăng lượt nạp MCP. | Hai đối chứng đạt. |
| Biến thể và pin | Pin X được giữ, ACK tách theo biến thể. | Đạt trong diễn tập. |
| Dừng phiên | Native có `skill_review_pending_fallback`, lý do `profile_unverified`. Fixture ghi `succeeded_draft`. | Nhánh dự phòng thỏa F17. Việc tạo draft tự động chỉ có chứng cứ fixture ở ca này. |
| Task thật trên checkout đã duyệt | Cả hai mode đều tạo `repo-x`, `repo-y` trong work dir và gọi `_seed_synthetic_repo` trước khi chạy. | Thiếu chứng cứ cho phần task thật của F16. |

**Điểm cần xử lý.** [Kế hoạch F16](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md) và [kế hoạch SP4-5](../superpowers/plans/2026-12-05-sp4-review-promotion.md) yêu cầu task thật. Đối chiếu [trình M2 dòng 1004–1009](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/scripts/rehearse_m2.py:1004>) cho thấy bộ kiểm tự dựng X/Y ngay cả ở chế độ native. Hai host và giao dịch thực đã được ghi nhận, nhưng `passed=true` trong [receipt native](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/sp4-5-m2-receipts/native-m2-receipt.json>) chưa chứng minh nguồn gốc task thật. Cần bổ sung receipt của lần chạy trên task và checkout thật được duyệt, gồm định danh task, checkout, host, build, bằng chứng trước/sau duyệt và ACK đúng binding. Giữ [receipt fixture](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/sp4-5-m2-receipts/fixture-m2-receipt.json>) làm đối chứng.

**Giới hạn O9.** Claude/OpenRouter được xác minh cho đúng profile đã đo. Codex còn `unsupported` với vai trò runner rà soát headless. Khả năng dùng Codex làm client MCP đã được kiểm trong buổi diễn tập. Phạm vi Windows hiện tại cho phép dùng fallback. Việc xác minh Anthropic trực tiếp hoặc mở toàn bộ macOS/Linux có lịch riêng.

## 5. Gate Windows và tính toàn vẹn

| Chỉ số | Python 3.11.9 | Python 3.14.3 |
|---|---:|---:|
| Số partition local | 6 | 6 |
| Tổng ca | 5.311 | 5.311 |
| Đạt / bỏ qua | 5.251 / 60 | 5.251 / 60 |
| Fail / error / xfail / XPASS | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| Partition lâu nhất | 269,016 giây | 262,298 giây |
| Aggregate / benchmark | Đạt / Đạt | Đạt / Đạt |

Cả hai aggregate ghi đúng `149250e7`, cùng inventory và `accepted=true`. Thời gian nêu trên là giá trị lớn nhất trong sáu partition. Hồ sơ ghi thêm 39 test đạt, không tăng số skip so với mốc trước remediation. Lần chạy không chia partition cũ tại `701afb5e` bị timeout và lỗi kiến trúc đã được giữ làm lịch sử. Kết quả hiện hành áp dụng cho topology sáu partition.

- [Receipt Python 3.11](</C:/Users/letru/AppData/Local/Temp/sp4-acceptance-149250e7/py311/aggregate/attempt-20261213T221056217641Z-03f83a12/receipt.json>) có digest `sha256:3b8cb1d34f11b9a64d5dc2b1367d811466fa39ae2b1a0b7e12a0a789f0604ecf`.
- [Receipt Python 3.14](</C:/Users/letru/AppData/Local/Temp/sp4-acceptance-149250e7/py314/aggregate/attempt-20261213T223551970813Z-60b08666/receipt.json>) có digest `sha256:61329c25e099135608d7c681ec22058f554e1f2cacf0f8a440792a847396a163`.
- Inventory chung có digest `sha256:fac9deb2ae1464bb5fffeda368040b92968ab701ef3134f1802469f60b0a3c92`.
- Seal test v9 khớp 314 tệp, digest `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e`.
- Seal Task9 khớp 334 tệp, digest `sha256:5b9ff1257dc4aaf88cfad18328621b602736da9a03d545b0c5e9efb62a8096f7`. Kiểm lại giá trị được duyệt nếu candidate đổi.
- Hai receipt trên nằm trong thư mục tạm của máy Windows. Các định danh và số liệu đối chiếu cũng có trong [hồ sơ nghiệm thu](</C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion/docs/notes/2026-12-14-sp4-6-reacceptance-signoff.md>).

## 6. Điều kiện còn lại và thứ tự đóng

| Thứ tự | Phụ trách | Việc cần làm | Điều kiện kết thúc |
|---|---|---|---|
| 1 | Luồng D và reviewer M2 | Đối chiếu F16 với task thật. Nếu có receipt riêng, xác minh nguồn và SHA. Nếu còn thiếu, bổ sung đường chạy được duyệt và thu bằng chứng. | Có hồ sơ task thật và kết luận reviewer cho đủ phạm vi F16. |
| 2 | Đầu mối tích hợp và reviewer giữ seal | Khóa lại candidate nếu thay đổi script, code, test, cấu hình hoặc seal. Ghi digest reviewer duyệt, đối chiếu trước/sau các gate và chạy lại phần chịu ảnh hưởng. | M2, gate và hồ sơ bàn giao truy được về cùng candidate. |
| 3 | Đầu mối CI | Đối chiếu biến `T9_TEST_SEAL_R19_SHA256` với seal cuối và chạy hosted Windows 3.11/3.14 trên revision được duyệt. Kèm kiểm thử macOS/Linux liên quan khi sửa mã chung phụ thuộc OS. | Có worker, aggregate, benchmark, inventory, JUnit và kết quả theo ngân sách. Tình trạng biến trên remote chưa được xác minh trực tiếp. |
| 4 | Hai reviewer cuối | Nhận và lưu verdict Stage 1 và Stage 2, đối chiếu mọi thay đổi sau review. Có thể chuẩn bị review đồng thời với bước CI. | Hai kết luận gắn với phiên bản cuối, không còn finding chặn. |
| 5 | Đầu mối tích hợp | Cập nhật ledger, ký SP4-6, sau đó tích hợp theo quy trình dự án và bàn giao SP5/SP6. | Ghi SHA được ký, SHA tích hợp và trạng thái kiểm tra sau tích hợp. |

**Căn cứ giữ mốc mở.** Hồ sơ ngày 14/12 ghi hosted chưa chạy ở dòng 43–44 và hai vòng cuối ở trạng thái đã gửi ở dòng 134–135. Các yêu cầu nghiệm thu áp dụng theo [kế hoạch sau review](../superpowers/plans/2026-12-10-sp4-whole-review-remediation.md) và [quyết định Windows-first](../superpowers/plans/2026-11-10-super-brain2-parallel-development.md). Nếu reviewer đã ký ở nơi khác, bổ sung liên kết và SHA để cập nhật kết luận.

**Backlog chuyển tiếp.** Hồ sơ bàn giao ghi hai việc cho SP5 gồm tối ưu hiệu năng khi chạy một lệnh không chia partition và cải thiện tìm executable Codex khi PATH có NTFS junction. Hai việc này được theo dõi riêng với ba điều kiện còn thiếu ở đầu báo cáo.
