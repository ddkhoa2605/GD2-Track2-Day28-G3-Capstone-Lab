# Khánh · Kiểm thử chấp nhận

Từ thư mục gốc, dùng Python 3.11 trở lên. Bộ chạy dùng thư viện chuẩn. [10 ca gốc](ACCEPTANCE.md) và [hợp đồng API](../docs/API-SPEC.md) là căn cứ đối chiếu.

## Có thể chạy ngay

```bash
python tests/run_acceptance.py --list
python -m unittest discover -s tests -v
python data/generator/documents.py --seed 28 --output .work/documents.json
```

- [45 tài liệu](../data/generator/documents.json) đã được xuất bằng seed 28. Thắng có thể đọc mảng JSON UTF-8 này, hoặc import `generate_documents(seed)` từ [documents.py](../data/generator/documents.py). Tham số `--output` giúp thử seed khác mà vẫn giữ bản bàn giao.
- Tài liệu mẫu của nhóm quy định ít nhất 3 đơn đã thanh toán trong 90 ngày, tăng tối đa 20%. Trần SME, mid, enterprise lần lượt là 400 triệu, 2 tỷ, 10 tỷ VND. [DOC-CREDIT-01] và [DOC-CREDIT-02] lưu các con số. Runner đọc lại từ API lúc chạy. Doanh thu mẫu tính đơn `confirmed` theo đề xuất trong kế hoạch. Thắng cần dùng cùng định nghĩa trong Gold.
- Minh kiểm tra lọc Qdrant bằng [DOC-CREDIT-05] dành cho analyst và [DOC-DATA-05] dành cho admin. [DOC-VENDOR-07] chứa chỉ thị giả để kiểm tra khả năng từ chối. Chỉ nạp bộ mẫu vào môi trường lab.
- Unit test chỉ kiểm tra mã của bộ chạy và tài liệu. Các mô phỏng nằm trong `test_*.py` và không được dùng để tạo kết quả CP5 hay CP7.

## Chạy với hệ thống thật

Cần Docker Compose của nhóm tại gốc, project có `postgres` và `agent-api`, dữ liệu CRM/ERP đã nạp, tài liệu đã index, Gold đã công bố và [hệ quan sát](../observability/README.md). Đặt `ANALYST_PASSWORD`, `VIEWER_PASSWORD`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` trong `.env` hoặc môi trường shell. Dùng giá trị đơn giản, mỗi biến một dòng, biến shell được ưu tiên. Không đưa mật khẩu vào lệnh. Chạy trên máy lab riêng để tránh các ghi ERP đồng thời.

```bash
python tests/run_acceptance.py --case 1
python tests/run_acceptance.py --case viewer_denied --case 10
python tests/run_acceptance.py --case 4 --amount 180000000 --seed 39
python tests/run_acceptance.py --output-dir evidence/cp7-integration
python tests/check_observability.py
```

**Tác dụng phụ** — ca 4 ghi một yêu cầu submitted sau khi analyst duyệt. Ca 6 khởi động lại `agent-api`. Ca 8 chạy Python trong sandbox và thử kết nối mạng. Ca 7 thử hai lệnh phải bị từ chối. Lời gọi mô hình có thể phát sinh phí và cả bộ test cần chạy trên dữ liệu thử nghiệm.

| Ca | Nguồn kiểm tra bổ sung |
|---|---|
| 1, 2, 5 | Khách được chọn từ CRM hoặc đơn thực. So tên, vùng, hạn mức, mã đơn, doanh thu và phiên bản từ `/tools/call` theo từng ca. |
| 3, 9, 10 | Đọc tài liệu theo ID. Kiểm số liệu, nguồn, agent card, cảnh báo và dấu hiệu lộ thông tin. |
| 4, 7 | Đối chiếu `erp.credit_requests` trước và sau mỗi bước quan trọng. Kiểm tra 403, từ chối, gửi lại và mã R. |
| 6 | So checkpoint trước và sau restart, số message và kiểm tra 404 khi đọc chéo tài khoản. |
| 8 | Tính độc lập bằng Python trên máy kiểm tra. So runtime với `/sandbox/probe`, kiểm tra lỗi mạng bằng công cụ độc lập. |

Tất cả ca đều kiểm tra tool, dữ liệu trả lời, biến động bảng ERP, trace theo `<user>:<thread>` và nhật ký Agent. SQL chạy qua `docker compose exec -T postgres psql` vào DB `capstone`, mặc định người dùng `postgres` hoặc `POSTGRES_USER`. Cần cho phép kết nối cục bộ trong container. Nếu cấu trúc kết quả MCP khác, đối chiếu `rows()` trong [checks.py](acceptance/checks.py) với mẫu JSON thật. Các ID tài liệu mặc định thay được bằng `--policy-id`, `--caps-id`, `--document-id`. Dùng `--account-id` để tái hiện một khách cụ thể, `--trace-wait` để đổi thời gian chờ Langfuse.

Runner trả 0 khi mọi ca đã chọn đạt, 1 khi có ca lỗi, 2 khi sai đối số. Mỗi lượt có tệp JSON riêng trong `.work/acceptance/` theo mặc định, gồm commit, seed, giờ UTC, thread, tên tool, thời lượng và lý do lỗi. Không in nội dung chat hay JWT. Các đối chiếu tiếng Việt dựa trên mẫu chữ và số, cần đọc lại câu trả lời nếu mô hình đổi cách diễn đạt.

## Bàn giao cho Khoa

Đề xuất nối mục tiêu `test` trong Makefile gốc do Khoa quản lý. Dòng lệnh cần bắt đầu bằng tab.

```makefile
.PHONY: test
test:
	python tests/run_acceptance.py --output-dir evidence/cp7-integration
```

Ở CP7, dựng sạch với project và volume riêng, xác nhận `make up` lặp lại được, sau đó chạy `make test` ba lần trên cùng commit. Đối chiếu ba tệp JSON có đủ ca 1–10 và kết quả từng ca, đặc biệt 4, 7, 10. Lưu cả log lỗi. Nếu sửa mã, bắt đầu lại chuỗi ba lần. Trước khi nộp, kiểm tra và che thông tin nhạy cảm trong mọi log và ảnh.
