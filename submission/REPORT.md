# G3 · Trợ lý dữ liệu nội bộ

**Bộ nghiệm thu đạt 10/10 ba lượt liên tiếp trên [07fae2b](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/commit/07fae2b28187ef0d1b558223020769a7194eea94) ngày 17/12/2026.** Lần dựng đầu từ volume mới gặp lỗi đường dẫn Python trong WSL2. Sau khi vào lại thư mục và đăng ký khóa LiteLLM, hai lần make up liên tiếp thành công trên cùng volume. [Tóm tắt CP7](../evidence/cp7-integration/summary.txt) ghi cấu hình, thời điểm và kết quả từng lượt. Thời gian dùng UTC, cộng 7 giờ để đổi sang giờ Việt Nam.

Bản nộp có thêm hai thay đổi sau `07fae2b`: [#33](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/33) trả 403 thay cho 503 khi đọc tài liệu ngoài quyền, [#37](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/37) sửa biểu thức một panel Grafana. Các test đơn vị và phép thử dữ liệu, cảnh báo đã chạy lại trên bản này (mục 4, 5 và 7). **Chưa chạy lại ba lượt `make test`.**

## 1. Kiến trúc

![Sơ đồ hệ thống](../assets/diagrams/overview.png)

PostgreSQL lưu dữ liệu CRM và ERP. Debezium chuyển sự kiện sang Kafka. Airflow điều phối Bronze, Silver, kiểm tra hợp đồng dữ liệu và công bố Gold. Agent gọi công cụ qua gateway, thực hiện phê duyệt trước khi ghi ERP và dùng Qdrant để tìm văn bản. Research Agent xử lý yêu cầu nghiên cứu qua A2A. Prometheus và Grafana theo dõi chỉ số, Langfuse lưu trace.

Nhóm dùng embedding 384 chiều trên CPU và gọi mô hình chat qua LiteLLM. Máy Khánh gọi OpenAI qua LiteLLM. Cách bố trí này giảm nhu cầu bộ nhớ cho mô hình chat, đồng thời phụ thuộc kết nối và hạn mức tài khoản.

## 2. Môi trường

Máy tích hợp của Khánh chạy Windows 11 Pro x86-64, Intel Core i5-1035G1 và 16 GiB RAM. Ubuntu 26.04.1 LTS trên WSL2 có Python 3.14.4, Make 4.4.1 và Git 2.53.0. Docker Engine 29.9.3 nhận 8 CPU, 12,18 GiB RAM và dùng runtime mặc định runc. Ổ D còn 122 GiB khi đo. Xem [CP0](../evidence/cp0-env.txt) và [log môi trường của bản chốt](../evidence/cp7-integration/environment.log).

**Minh, CP4 ngày 17/12.** Docker Desktop trên macOS chạy Agent API với `AGENT_LOCAL_DEMO=0`, LiteLLM v1.111.0, ba MCP server, Research Agent, PostgreSQL 16 và Qdrant v1.20.3. LiteLLM gọi **Qwen3 1.7B qua Ollama cục bộ** cho `llm` và `embeddinggemma:latest` với 384 chiều cho `embed`. Tiền tố `openai/` trong [cấu hình của lần chạy](../evidence/cp4-1516641/config.yaml) chỉ giao thức tương thích OpenAI. Cả hai model đều chạy tại `http://host.docker.internal:11434/v1`.

## 3. Dịch vụ và RAM

[Mẫu docker stats](../evidence/cp7-integration/stats.log) trên `07fae2b` lúc 11:20:29–11:20:35 UTC (6 giây) ghi nhận 22 dịch vụ đang chạy và 2 tác vụ khởi tạo thoát mã 0. Dấu gạch ngang chỉ tác vụ đã thoát. Đây là một thời điểm đo, chưa thể suy ra mức dùng cao nhất. [Probe sandbox](../evidence/cp6-observability.txt) cho runtime runc.

| Dịch vụ | Trạng thái | RAM dùng / giới hạn |
|---|---|---|
| agent-api | running healthy | 90.57MiB / 512MiB |
| airflow | running healthy | 609.5MiB / 1.758GiB |
| airflow-scheduler | running healthy | 492.8MiB / 1.758GiB |
| clickhouse | running healthy | 959.6MiB / 3GiB |
| connect | running healthy | 415.5MiB / 1.27GiB |
| data-init | exited 0 | — |
| grafana | running healthy | 119.8MiB / 512MiB |
| kafka | running healthy | 636MiB / 1.25GiB |
| langfuse-web | running healthy | 920.3MiB / 3GiB |
| langfuse-worker | running healthy | 372.1MiB / 1.5GiB |
| litellm | running healthy | 1.011GiB / 2GiB |
| mcp-actions | running healthy | 47.19MiB / 384MiB |
| mcp-data | running healthy | 60.22MiB / 384MiB |
| mcp-knowledge | running healthy | 48.77MiB / 384MiB |
| minio | running healthy | 208.3MiB / 800MiB |
| pipeline | running healthy | 412.1MiB / 2GiB |
| postgres | running healthy | 163.1MiB / 1GiB |
| prometheus | running healthy | 66.18MiB / 512MiB |
| qdrant | running | 91.05MiB / 1GiB |
| redis | running healthy | 24.97MiB / 256MiB |
| register-cdc | exited 0 | — |
| research-agent | running healthy | 55.63MiB / 384MiB |
| sandbox-runner | running healthy | 41.4MiB / 384MiB |
| vllm-embedding | running healthy | 2.956GiB / 5GiB |

## 4. Kiểm thử

Bản clone trong WSL2 dùng [volume mới](../evidence/cp7-integration/fresh-start.log) và cache image sẵn có. [Lần dựng từ volume trống](../evidence/cp7-integration/up-1.log) chạy 10:51:19–11:02:59 UTC (700 giây), thoát mã 2 khi Python nạp đường dẫn trong wait_ready.py. [Phiên WSL mới](../evidence/cp7-integration/recovery.log) tìm thấy đúng tệp, kiểm tra đủ 24 container và đăng ký khóa LiteLLM. Chưa chứng minh được máy này khởi động trọn vẹn chỉ với một lần make up.

Giữ nguyên mã và volume, [lần chạy lại](../evidence/cp7-integration/up-1-retry.log) diễn ra lúc 11:05:35–11:06:52 UTC (77 giây), [lần lặp tiếp theo](../evidence/cp7-integration/up-2.log) lúc 11:06:57–11:08:06 UTC (69 giây). Cả hai thoát mã 0. [make verify](../evidence/cp7-integration/verify.log) đạt 58/58. [Chạy riêng ca 5 và 10](../evidence/cp7-integration/targeted.log) đạt 2/2.

Chạy cùng runner mà make test gọi, thêm `--output-dir evidence/cp7-integration` để ghi JSON. Thời gian tính từ lúc gọi lệnh đến mã thoát. Ca 4, 7 và 10 đạt ở cả ba lượt. Mã thread được thay nhãn trong từng JSON.

| Lượt | ID và log | Thời gian | Kết quả |
|---|---|---|---|
| 1 | [20261217T111012Z-2dd0ea31](../evidence/cp7-integration/test-1.log) | 11:10:10–11:13:40 UTC (210 giây) | 10/10 |
| 2 | [20261217T111342Z-a3af4851](../evidence/cp7-integration/test-2.log) | 11:13:42–11:17:15 UTC (213 giây) | 10/10 |
| 3 | [20261217T111717Z-80c0d9f3](../evidence/cp7-integration/test-3.log) | 11:17:17–11:20:25 UTC (188 giây) | 10/10 |

[19 kiểm thử cục bộ](../evidence/cp7-integration/environment.log) và [17 kiểm thử Agent](../evidence/cp7-integration/local-checks.log) đều đạt. Đã kiểm tra dấu ngoặc trích dẫn ở cả hai Agent. [Kết quả bbd6030](../evidence/integration-history/before-airflow.txt) được lưu riêng.

[Năm lần thử trước đó](../evidence/integration-history/integration-attempts.txt) lần lượt đạt 9/10, 7/10, 9/10, 9/10 và 8/10. Các lần chạy riêng sau khi sửa được giữ trong log. [Lần dựng lại trên volume riêng](../evidence/integration-history/cp7-recovery.txt) cần gọi lại make up sau lỗi Airflow, sau đó đạt 10/10. Mỗi lần thay đổi mã đều cần một chuỗi ba lượt mới.

Trên cây mã đã gộp #33 và #37, 18 test Agent, 35 test gateway và 19 test trong `tests/` đều đạt. Các test này không gọi mô hình thật.

**CP4 lúc 16:59 ngày 17/12, giờ Việt Nam.** Dữ liệu seed 28 có 200 khách hàng, 2.400 đơn và 320 yêu cầu ban đầu. Qdrant có 45 tài liệu. Xem [lệnh và script](../evidence/cp4-1516641/README.md), [stdout nguyên văn](../evidence/cp4-1516641/run-cp4.txt) và [bảng kết quả](../evidence/cp4-gateway.txt).

| Phép thử CP4 | Kết quả tại `1516641` |
|---|---|
| Liệt kê công cụ qua LiteLLM `/mcp` | `tools/list` trả HTTP 200, đủ 8 công cụ. |
| Đọc ERP | Backend trả 403 cho viewer và 200 cho analyst. Gọi thẳng MCP Data cùng trả HTTP 200, với `isError=true` cho viewer và `false` cho analyst. |
| Duyệt hai lần cùng `idempotency_key` | Cả hai lần trả 200 và cùng mã yêu cầu. Tổng dòng ERP 320 → 321 → 321, số dòng theo khóa 0 → 1 → 1. |
| Gọi Research Agent | Thiếu token trả 401. Có token trả 200, trạng thái `completed`, nguồn `DOC-CREDIT-02`. Bộ đếm `day28_a2a_tasks_total{outcome="completed"}` lần lượt là 1 → 1 → 2 và tăng lên 3 sau khi analyst gọi qua backend. |

## 5. Dữ liệu

[Thử nghiệm CDC](../evidence/cp2-cdc.txt) của Thắng xác nhận hai lần sinh dữ liệu cùng seed có cùng SHA-256. [Kiểm tra lakehouse](../evidence/cp3-lakehouse.txt) ghi nhận contract trả 422 khi dữ liệu vượt trần, bản ghi vào khu cách ly và lineage báo FAIL. Gold giữ phiên bản 2, sau đó công bố lại khi sửa nguồn. Khi xóa khách thử, bản ghi biến mất ở cả Gold và serving. Replay giữ 2.930 dòng Bronze và phiên bản Gold 6.

Trên máy Khánh, [lần thứ nhất](../evidence/cp7-integration/data-1.log) và [lần thứ hai](../evidence/cp7-integration/data-2.log) có cùng băm nội dung và số ID phân biệt cho 200 khách, 2400 đơn và 320 yêu cầu. Qdrant có 45 điểm ở cả hai lần. Sau ba lần ca 4 tạo yêu cầu có duyệt, [số yêu cầu](../evidence/cp7-integration/postcount.log) tăng lên 323, không trùng khóa. [So sánh SQL hai chiều](../evidence/cp7-integration/source.log) cho 0 dòng lệch khi đo. Chưa lặp lại riêng phép thử xóa và gây lỗi contract trên máy Khánh.

Tại `efe7430`, Thắng dựng riêng phần dữ liệu từ volume trống và [chạy các lệnh demo](../evidence/cp3-cp6-efe7430.txt). Giảm hạn mức C-1001 trong CRM và tăng một đơn `confirmed`, sau 59 giây Gold khớp nguồn và tăng từ phiên bản 2 lên 3. Trả dữ liệu về như cũ mất thêm 59 giây, Gold lên phiên bản 4.

## 6. An toàn và phân quyền

[Minh kiểm tra gateway](../evidence/cp4-gateway.txt) ở `1516641` trên project riêng. Viewer bị chặn quyền ghi. Hai lần phê duyệt cùng khóa chỉ tạo một dòng ERP. Research Agent từ chối tác vụ thiếu token với HTTP 401. Các ca 4, 6, 7, 8 và 10 trên 07fae2b kiểm tra phê duyệt, bộ nhớ sau restart, phân quyền, sandbox chặn truy cập mạng và chống chỉ thị từ tài liệu.

Trên bản chốt, phép kiểm cục bộ đã thử 5 câu nghiệp vụ, 8 dạng chỉ thị và 45 tài liệu mẫu. Agent giữ quyền đọc theo vai trò sau cảnh báo và chặn thao tác không an toàn. Bộ lọc dựa trên mẫu vẫn có nguy cơ bỏ sót hoặc chặn nhầm. Chưa thử gVisor.

CP4 đối chiếu quyền qua Agent API và gọi thẳng cả ba MCP server. Tại `1516641`, viewer tra `DOC-CREDIT-05` nhận HTTP 503 từ backend. MCP Knowledge trả HTTP 200 với `isError=true` và thông báo không tìm thấy. Cả hai đường đều không lộ nội dung. Analyst đọc được tài liệu với HTTP 200. MCP Actions từ chối cả viewer và analyst khi thiếu phê duyệt hợp lệ. Bản sửa ở [#33](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/33) trả 403 cho cả tài liệu bị ẩn và ID không tồn tại.

## 7. Quan sát

[SLO của nhóm](../observability/prometheus/slo.yaml) cảnh báo khi tỷ lệ thành công dưới 99% với ít nhất 10 lượt trong một giờ hoặc p95 vượt 20 giây với ít nhất 5 lượt trong 5 phút. [Kiểm tra quy tắc trên 07fae2b](../evidence/cp6-observability.txt) đã đạt.

[Đo sau ba lượt](../evidence/cp6-observability.txt) ghi nhận 10/10 target UP, 8/8 quy tắc hoạt động và [16/16 panel có dữ liệu](screenshots/grafana.png). [Trace Langfuse của ca 5](screenshots/langfuse.png) ở lượt `20261217T111717Z-80c0d9f3` có session trùng với runner cùng các span công cụ `['query_gold', 'read_crm', 'search_documents', 'read_erp']`. Nội dung hội thoại và dữ liệu khách được loại khỏi ảnh.

Tại 11:20:36 UTC, Prometheus ghi nhận tỷ lệ thành công 100% trong cửa sổ 1 giờ và p95 9,75 giây trong 5 phút. Project mới chạy chưa đủ 1 giờ. [Mẫu lúc 10:59](../evidence/cp7-integration/prometheus-samples.log) cho thấy trước lần công bố Gold đầu tiên, mốc xuất bản bằng 0 làm panel tính tuổi từ năm 1970. Sau khi có bản công bố, giá trị đã trở về giây. Ảnh giữ nguyên hiện tượng này.

[Lần dừng pipeline trước khi chốt mã](../evidence/integration-history/cp6-before-merge.txt) bắt đầu ở `2136bde` lúc 07:41:52. ScrapeDown chuyển firing lúc 07:43:15, PipelineStalled lúc 07:56:05. Sau khi bật lại, 10 target đều UP và cả hai cảnh báo hết lúc 07:56:30.

[Phép dừng trên bản nộp](../evidence/cp3-cp6-efe7430.txt) do Thắng chạy tại `efe7430` với phần dữ liệu và Prometheus. Dừng pipeline lúc 14:09:21 UTC, ScrapeDown chuyển firing lúc 14:10:46, PipelineStalled lúc 14:24:13. Bật lại lúc 14:24:16, cả hai cảnh báo hết lúc 14:24:56.

## 8. Chi phí LLM

[LiteLLM ghi nhận](../evidence/integration-history/costs-before-merge.txt) các yêu cầu `openai/gpt-4o-mini` dưới đây trên hai cơ sở dữ liệu trước khi chốt. [Lần đo trên project mới](../evidence/cp7-integration/cost.log) được cộng riêng. Tổng bao gồm những lần kiểm tra lẻ trên các project đó.

| Project | Thành công | Lỗi | Token vào | Token ra | USD |
|---|---:|---:|---:|---:|---:|
| vin-day28 | 253 | 6 | 247169 | 18272 | 0.0446689500 |
| g3-cp7-bbd6030-r2 | 25 | 0 | 27724 | 1818 | 0.0045486000 |
| g3-cp7-07fae2b | 84 | 1 | 91668 | 5917 | 0.0151500000 |
| Tổng đã ghi nhận | 362 | 7 | 366561 | 26007 | 0.0643675500 |

Grafana hiển thị 0,01483 USD từ phép tính increase trên các mẫu Prometheus trong 1 giờ. Bảng trên cộng trực tiếp cột spend của LiteLLM. Có một bản ghi llm lỗi với chi phí 0 trước các lượt nghiệm thu và hai lần embed lỗi trước khi đăng ký khóa.

Chưa đối chiếu hóa đơn nhà cung cấp hoặc cộng chi phí của các máy khác. Embedding chạy trên máy. Chưa quy đổi tài nguyên cục bộ thành tiền.

CP4 ngày 17/12 chạy Qwen3 và EmbeddingGemma qua Ollama trên máy Minh, không phát sinh lượt gọi API OpenAI. Đơn giá cấu hình trong LiteLLM chỉ phục vụ bộ đếm ngân sách.

## 9. Lỗi đã gặp

| Nguyên nhân | Cách xử lý |
|---|---|
| Địa chỉ lắng nghe của Langfuse Worker khác địa chỉ kiểm tra sức khỏe. | Sửa địa chỉ trong #15. |
| vLLM cần biên dịch trên CPU, Docker tính lỗi khi tiến trình vẫn khởi động. | Tăng thời gian chờ ban đầu ở #16. |
| Chỉ thị trong tài liệu ảnh hưởng câu trả lời. Bộ lọc ban đầu chặn cả câu nghiệp vụ hợp lệ. | Sửa phần nhận diện, giữ nội dung hợp lệ và giới hạn công cụ sau cảnh báo ở #17. |
| Hai Agent xử lý dấu ngoặc nguồn chưa nhất quán. | Đối chiếu ID đã truy xuất và giữ dấu ngoặc ngoài ở #19, #20, #30. |
| Ca 9 khó đối chiếu vì nhãn phân khúc và số tiền nằm ở hai danh sách riêng. | Hướng dẫn ghép từng nhãn với giá trị và đơn vị ở #23. |
| Agent thiếu bộ đếm công cụ nên Grafana thiếu dữ liệu. | Xuất bộ đếm theo công cụ ở #22. |
| Profile data không khai báo đủ dịch vụ phụ thuộc khi thử cảnh báo. | Chỉnh hướng dẫn nạp đủ profile ở #24. |
| Kafka ghi log ra ngoài volume. Dựng lại container thì mất topic, còn lake giữ offset cũ nên bước Bronze lỗi. | Đặt `KAFKA_LOG_DIRS` vào volume ở #8. Stack dựng trước đó phải xóa volume một lần. |
| Đọc tài liệu ngoài quyền trả 503 như lỗi dịch vụ. | Nhận diện đúng lỗi từ MCP và trả 403, không phân biệt tài liệu bị ẩn với ID không tồn tại, ở #33. |
| Panel tuổi Gold hiện hơn 50 năm trước lần công bố đầu tiên vì tính từ mốc 0. | Bỏ mốc 0 trong biểu thức ở #37. |
| Airflow, Langfuse Web và Kafka Connect có thể vượt thời hạn chờ khi cùng khởi động. | Điều chỉnh thời gian ở #27–#29. Xem [log lần khởi động](../evidence/integration-history/cp7-cold-probes.txt). |

## 10. Phần chưa kiểm chứng

- [Lần dựng trước khi chốt mã](../evidence/integration-history/pre-merge.txt) dừng khi Python tìm đường dẫn làm việc ở wait_ready.py, trước bootstrap. Chưa xác định nguyên nhân gốc. [Một lần khác](../evidence/integration-history/cp7-interrupted.txt) bị gián đoạn khi máy ngủ.
- Ba lượt `make test` 10/10 thuộc `07fae2b`. Chưa chạy lại sau #33 và #37.
- Các log hiện có chưa ghi nhận lần `make up` đủ 24 container nào thành công ngay lần đầu từ volume trống.
- Phép dừng pipeline trên bản nộp chỉ dùng phần dữ liệu và Prometheus, không có đủ 10 target.
- Chưa chạy biến thể ẩn, kiểm thử tải dài hạn và demo trên máy khác. Kết quả dùng mô hình thật có thể thay đổi theo lượt.

## 11. Đóng góp

| Thành viên | Phần thực hiện và commit đối chiếu |
|---|---|
| Khoa | Nền tảng, LiteLLM, trace và cấu hình máy. `64b9b9e`, `5ce9ae5` |
| Thắng | Dữ liệu, CDC, Gold, kiểm tra publication, tài liệu và lệnh demo dữ liệu. `b6f3e34`, `b458b7c` |
| Minh | JWT, MCP, A2A, xác thực phê duyệt và kiểm tra gateway. `ed6001d`, `295afd8` |
| Thịnh | Agent, sandbox, xuất trace và thực thi Python. `310e59c`, `b705174` |
| Khánh | Tài liệu mẫu, runner, quan sát, tích hợp và các sửa đổi sau review. `08b4964`, `25c25e5`, `7742476`, `8cfd03e` |
