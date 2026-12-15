# Báo cáo nhóm G3 · Trợ lý dữ liệu nội bộ

**Bản làm việc của Khánh, 15/12/2026.** Đã kiểm tra riêng nguồn tài liệu, bộ chạy kiểm thử và ba dịch vụ quan sát. Chưa có kết quả nghiệm thu toàn hệ thống. [Log cục bộ tại commit 25c25e5](../evidence/khanh-observability-local.txt) ghi thời gian, lệnh, kết quả và mức RAM.

## 1. Tổng quan

[Sơ đồ kiến trúc theo đề bài](../assets/diagrams/overview.png) mô tả luồng CRM và ERP qua CDC tới Gold, kho chính sách Qdrant và Agent gọi công cụ qua gateway. Nhánh `khanh` cung cấp [45 tài liệu tiếng Việt](../data/generator/documents.json), [10 ca chấp nhận](../tests/README.md) và [profile quan sát](../observability/README.md). Cần đối chiếu cổng nội bộ 8000 và tên mạng với Compose của nhóm khi hợp nhất.

## 2. Môi trường kiểm tra

Máy Windows 11 Pro x86-64, RAM khả dụng cho hệ điều hành khoảng 15,8 GiB. Docker Engine 29.9.3 trên Docker Desktop nhận 8 CPU và 7,64 GiB RAM. Python 3.12.7, Compose 5.7.1. Máy này cấp Docker ít hơn mức 12 GiB nhóm đề xuất. Runtime sandbox và cấu hình máy tích hợp chưa được đo.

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

| Lượt CP7 | Commit và mã lần chạy | Số ca đạt | Thời lượng |
|---|---|---|---|
| 1 | Chưa chạy | — | — |
| 2 | Chưa chạy | — | — |
| 3 | Chưa chạy | — | — |

Cần ba log `make test` cùng commit tại `evidence/cp7-integration/`. Đối chiếu riêng ca 4, 7, 10 của cả ba lần.

## 5. Dữ liệu

Bộ tài liệu có 7 nhóm và 3 cấp quyền. Hai bản sinh bằng seed 28 cho cùng SHA-256 `15452D0257EDC6C80E38FEBE77F595D19789F4B0A14D9A54DD795A055F766571`. Cần bổ sung bằng chứng replay, xóa, quarantine khi vượt trần, Gold giữ phiên bản hợp lệ, phục hồi và lineage từ CP2–CP3 của Thắng.

## 6. An toàn

Các ca 4, 7, 8, 10 kiểm tra duyệt trước khi ghi, viewer, môi trường Python và tài liệu chứa chỉ thị lạ. Bộ chạy so bảng ERP trực tiếp và kiểm tra dấu hiệu lộ bí mật. Chưa xác nhận phân quyền ở từng MCP, hành vi LLM hay cô lập mạng thực tế. Nếu runner dùng Docker socket, phải giới hạn trong môi trường lab và kiểm tra riêng cấu hình container tạm. Kiểm tra bằng mẫu chữ không thể phát hiện mọi cách tiết lộ nội dung.

## 7. Quan sát

Prometheus đã nạp 8/8 quy tắc. `promtool test rules` đạt với tình huống ít chat, lỗi, mất nhịp và hồi phục. Grafana nhận đủ 16 panel. Khi chạy riêng ba container, Prometheus tự scrape thành công. Chín target khác vắng mặt, `ScrapeDown` chuyển sang firing và chỉ 2/16 panel có dữ liệu. Lệnh chẩn đoán trả mã 1 như dự kiến.

**CP6 chưa đạt.** Cần 10/10 target UP, ít nhất 12 panel có dữ liệu thật, thử dừng và phục hồi pipeline, xác nhận trace LiteLLM và `agent-chat` có span tool đúng session. Đính kèm ảnh đã che thông tin nhạy cảm vào `submission/screenshots/`.

## 8. Chi phí mô hình

Lần kiểm tra cục bộ không gọi mô hình. Tổng chi phí của nhóm chưa có số liệu. Đối chiếu spend của LiteLLM với khoảng thời gian chạy và chi phí nhà cung cấp trước khi nộp.

## 9. Vấn đề ghi nhận trong quá trình chuẩn bị

| Vấn đề | Nguyên nhân và cách xử lý |
|---|---|
| Docker CLI không kết nối được engine | Docker Desktop đang tắt. Khởi động Docker Desktop, xác nhận phiên bản server rồi mới dựng project riêng. |
| Lỗi Unicode khi in thông báo tiếng Việt | Python dùng cp1252 khi chuyển hướng đầu ra trên Windows. Đặt stdout UTF-8 và chạy lại script khởi tạo biến. |
| Có thể nhầm doanh thu bằng 0 với phiên bản 0 | Trước đây bộ so khớp đọc mọi số trong câu. Đã tách phần phiên bản trước khi so doanh thu và thêm kiểm thử hồi quy. |
| Hoán đổi số đơn với số ngày có thể vẫn khớp | Trước đây chỉ so tập giá trị. Đã ghép từng con số với đơn vị và thêm ca đổi chỗ. |
| Chưa chạy được ca CRM thật | Thiếu cấu hình đăng nhập và API nhóm. Đã kiểm tra đường báo lỗi, cần chạy lại sau khi tích hợp. |

## 10. Hạn chế

Chưa có bằng chứng CP1–CP5 của các phần phụ thuộc, kiểm thử toàn bộ profile, ảnh dashboard có tải, trace và ba lần chạy sạch. Đề nghị giữ báo cáo ở trạng thái bản làm việc đến khi các thành viên bổ sung số đo.

## 11. Đóng góp

Khánh đã chuẩn bị các commit về bộ tài liệu, runner, kiểm thử hồi quy và quan sát. Theo kế hoạch, Khoa phụ trách nền tảng, Thắng phụ trách dữ liệu, Minh phụ trách gateway và Thịnh phụ trách Agent. Cần đối chiếu commit và review thực tế của từng thành viên sau khi ghép nhánh.
