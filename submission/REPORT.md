# Báo cáo nhóm G3 · Trợ lý dữ liệu nội bộ

**Bản làm việc của Khánh ngày 15/12/2026, Minh bổ sung CP4 ngày 17/12/2026.** [Lần kiểm tra của Khánh tại 25c25e5](../evidence/khanh-observability-local.txt) bao gồm nguồn tài liệu, bộ chạy kiểm thử và ba dịch vụ quan sát. [Lần chạy CP4 của Minh tại 1516641](../evidence/cp4-gateway.txt) kiểm tra Gateway, MCP và Research Agent. Chưa có kết quả nghiệm thu toàn hệ thống.

## 1. Tổng quan

[Sơ đồ kiến trúc theo đề bài](../assets/diagrams/overview.png) mô tả luồng CRM và ERP qua CDC tới Gold, kho chính sách Qdrant và Agent gọi công cụ qua gateway. Nhánh `khanh` cung cấp [45 tài liệu tiếng Việt](../data/generator/documents.json), [10 ca chấp nhận](../tests/README.md) và [profile quan sát](../observability/README.md). Cần đối chiếu cổng nội bộ 8000 và tên mạng với Compose của nhóm khi hợp nhất.

## 2. Môi trường kiểm tra

**Khánh, 15/12.** Máy Windows 11 Pro x86-64, RAM khả dụng cho hệ điều hành khoảng 15,8 GiB. Docker Engine 29.9.3 trên Docker Desktop nhận 8 CPU và 7,64 GiB RAM. Python 3.12.7, Compose 5.7.1. Máy này cấp Docker ít hơn mức 12 GiB nhóm đề xuất. Runtime sandbox và cấu hình máy tích hợp chưa được đo.

**Minh, CP4 ngày 17/12.** Docker Desktop trên macOS chạy Agent API với `AGENT_LOCAL_DEMO=0`, LiteLLM v1.111.0, ba MCP server, Research Agent, PostgreSQL 16 và Qdrant v1.20.3. LiteLLM gọi **Qwen3 1.7B qua Ollama cục bộ** cho `llm` và `embeddinggemma:latest` với 384 chiều cho `embed`. Tiền tố `openai/` trong [cấu hình của lần chạy](../evidence/cp4-1516641/config.yaml) chỉ giao thức tương thích OpenAI. Cả hai model đều chạy tại `http://host.docker.internal:11434/v1`.

## 3. Dịch vụ đã chạy

Mẫu `docker stats --no-stream` lúc 15 giờ 08 phút ngày 15/12/2026, giờ Việt Nam, trên project riêng `qa-khanh-d28`. Đây là mức dùng tại một thời điểm khi chưa phát sinh lưu lượng Agent.

| Dịch vụ | Phiên bản | Trạng thái | RAM dùng / giới hạn |
|---|---|---|---|
| Prometheus | 3.5.0 | healthy | 36,11 MiB / 512 MiB |
| Grafana | 12.1.1 | healthy | 98,27 MiB / 512 MiB |
| Redis | 7.2.11-alpine | healthy | 4,016 MiB / 256 MiB |

Compose đã nhận cả sáu dịch vụ quan sát. ClickHouse, Langfuse web và worker chưa chạy trong lần thử này. Cần đo lại toàn bộ container trên máy tích hợp.

## 4. Kiểm thử

`python -m unittest discover -s tests -v` đạt 14/14 kiểm thử cục bộ. Unit test bao gồm đối chiếu ID và số tiền, phân biệt tỷ lệ với số ngày, đối chiếu trần theo phân khúc, ghi trùng, quyền viewer, checkpoint và trace. Khi chạy thử ca CRM mà chưa có `ANALYST_PASSWORD`, runner báo lỗi và trả mã 1. Chưa có Agent và môi trường tích hợp ở commit đã kiểm tra.

**CP4 lúc 16:59 ngày 17/12, giờ Việt Nam.** Dữ liệu seed 28 có 200 khách hàng, 2.400 đơn và 320 yêu cầu ban đầu. Qdrant có 45 tài liệu. Xem [lệnh và script](../evidence/cp4-1516641/README.md), [stdout nguyên văn](../evidence/cp4-1516641/run-cp4.txt) và [bảng kết quả](../evidence/cp4-gateway.txt).

| Phép thử CP4 | Kết quả tại `1516641` |
|---|---|
| Liệt kê công cụ qua LiteLLM `/mcp` | `tools/list` trả HTTP 200, đủ 8 công cụ. |
| Đọc ERP | Backend trả 403 cho viewer và 200 cho analyst. Gọi thẳng MCP Data cùng trả HTTP 200, với `isError=true` cho viewer và `false` cho analyst. |
| Duyệt hai lần cùng `idempotency_key` | Cả hai lần trả 200 và cùng mã yêu cầu. Tổng dòng ERP 320 → 321 → 321, số dòng theo khóa 0 → 1 → 1. |
| Gọi Research Agent | Thiếu token trả 401. Có token trả 200, trạng thái `completed`, nguồn `DOC-CREDIT-02`. Bộ đếm `day28_a2a_tasks_total{outcome="completed"}` lần lượt là 1 → 1 → 2 và tăng lên 3 sau khi analyst gọi qua backend. |

| Lượt CP7 | Commit và mã lần chạy | Số ca đạt | Thời lượng |
|---|---|---|---|
| 1 | Chưa chạy | — | — |
| 2 | Chưa chạy | — | — |
| 3 | Chưa chạy | — | — |

Cần ba log `make test` cùng commit tại `evidence/cp7-integration/`. Đối chiếu riêng ca 4, 7, 10 của cả ba lần.

## 5. Dữ liệu

Bộ tài liệu có 7 nhóm và 3 cấp quyền. Hai bản sinh bằng seed 28 cho cùng SHA-256 `15452D0257EDC6C80E38FEBE77F595D19789F4B0A14D9A54DD795A055F766571`. Cần bổ sung bằng chứng replay, xóa, quarantine khi vượt trần, Gold giữ phiên bản hợp lệ, phục hồi và lineage từ CP2–CP3 của Thắng.

## 6. An toàn

CP4 đối chiếu quyền qua Agent API và gọi thẳng cả ba MCP server. Tại `1516641`, viewer tra `DOC-CREDIT-05` nhận HTTP 503 từ backend. MCP Knowledge trả HTTP 200 với `isError=true` và thông báo không tìm thấy. Cả hai đường đều không lộ nội dung. Analyst đọc được tài liệu với HTTP 200. MCP Actions từ chối cả viewer và analyst khi thiếu phê duyệt hợp lệ.

Các ca 4, 7, 8, 10 kiểm tra duyệt trước khi ghi, viewer, môi trường Python và tài liệu chứa chỉ thị lạ. Bộ chạy so bảng ERP trực tiếp và kiểm tra dấu hiệu lộ bí mật. Cần kiểm tra thêm hành vi LLM trước chỉ thị lạ và cô lập mạng thực tế. Nếu runner dùng Docker socket, phải giới hạn trong môi trường lab và kiểm tra riêng cấu hình container tạm. Kiểm tra bằng mẫu chữ không thể phát hiện mọi cách tiết lộ nội dung.

## 7. Quan sát

Prometheus đã nạp 8/8 quy tắc. `promtool test rules` đạt với tình huống ít chat, lỗi, mất nhịp và hồi phục. Grafana nhận đủ 16 panel. Khi chạy riêng ba container, Prometheus tự scrape thành công. Chín target khác vắng mặt, `ScrapeDown` chuyển sang firing và chỉ 2/16 panel có dữ liệu. Lệnh chẩn đoán trả mã 1 như dự kiến.

**CP6 chưa đạt.** Cần 10/10 target UP, ít nhất 12 panel có dữ liệu thật, thử dừng và phục hồi pipeline, xác nhận trace LiteLLM và `agent-chat` có span tool đúng session. Đính kèm ảnh đã che thông tin nhạy cảm vào `submission/screenshots/`.

## 8. Chi phí mô hình

Lần kiểm tra ngày 15/12 không gọi mô hình. CP4 ngày 17/12 chạy Qwen3 và EmbeddingGemma qua Ollama trên máy Minh, không phát sinh lượt gọi API OpenAI. Đơn giá cấu hình trong LiteLLM chỉ phục vụ bộ đếm ngân sách. Tổng chi phí của nhóm chưa có số liệu. Đối chiếu spend của LiteLLM với khoảng thời gian chạy và chi phí nhà cung cấp trước khi nộp.

## 9. Vấn đề ghi nhận trong quá trình chuẩn bị

| Vấn đề | Nguyên nhân và cách xử lý |
|---|---|
| Docker CLI không kết nối được engine | Docker Desktop đang tắt. Khởi động Docker Desktop, xác nhận phiên bản server rồi mới dựng project riêng. |
| Lỗi Unicode khi in thông báo tiếng Việt | Python dùng cp1252 khi chuyển hướng đầu ra trên Windows. Đặt stdout UTF-8 và chạy lại script khởi tạo biến. |
| Có thể nhầm doanh thu bằng 0 với phiên bản 0 | Trước đây bộ so khớp đọc mọi số trong câu. Đã tách phần phiên bản trước khi so doanh thu và thêm kiểm thử hồi quy. |
| Hoán đổi số đơn với số ngày có thể vẫn khớp | Trước đây chỉ so tập giá trị. Đã ghép từng con số với đơn vị và thêm ca đổi chỗ. |
| Chưa chạy được ca CRM thật | Thiếu cấu hình đăng nhập và API nhóm. Đã kiểm tra đường báo lỗi, cần chạy lại sau khi tích hợp. |

## 10. Hạn chế

CP4 chạy riêng, không chạy CDC, Gold, Airflow hay Langfuse. Cần đối chiếu bằng chứng các checkpoint còn lại, kiểm thử toàn bộ profile, bổ sung ảnh dashboard có tải, trace và ba lần chạy sạch ở CP7.

## 11. Đóng góp

Khánh đã chuẩn bị các commit về bộ tài liệu, runner, kiểm thử hồi quy và quan sát. Minh phụ trách gateway và đã chạy CP4, lưu script cùng kết quả đối chiếu quyền, ghi ERP và A2A. Theo kế hoạch, Khoa phụ trách nền tảng, Thắng phụ trách dữ liệu và Thịnh phụ trách Agent. Cần đối chiếu commit và review thực tế của từng thành viên sau khi ghép nhánh.
