# Kiểm thử độc lập phần Agent

Xem [kịch bản demo và bàn giao](DEMO.md) khi chạy trên máy tích hợp của nhóm.

Chạy các lệnh từ gốc repo trong Bash hoặc WSL2. Bật `AGENT_LOCAL_DEMO=1` để dùng trình chọn tool theo mẫu câu và CRM, ERP, Actions giả. Graph checkpoint dùng bộ nhớ mặc định. Có thể cấu hình `AGENT_CHECKPOINT_DSN` với Postgres thử nghiệm để checkpoint tồn tại sau restart. Bộ ghi Actions giả lưu trong tiến trình, nên kiểm tra replay của mock trong cùng một lần chạy API.

## API cục bộ

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r agent/api/requirements.txt ./gateway/auth
python -m unittest discover -s agent/api -v
pip install -r agent/sandbox/requirements.txt
python -m unittest discover -s agent/sandbox -v
```

Để chạy API và runner cùng nhau, tạo `.env` bằng `make env` nếu chưa có. Cấu hình các giá trị `JWT_SECRET`, `ANALYST_PASSWORD`, `VIEWER_PASSWORD` và `SANDBOX_TOKEN` cho môi trường thử riêng.

```bash
docker pull python:3.12-slim
AGENT_LOCAL_DEMO=1 docker compose --profile agents up -d --build
```

API ở `http://127.0.0.1:28101`. Runner dùng Docker daemon của môi trường cục bộ để tạo container tạm, chỉ nhận yêu cầu nội bộ có token. Dùng Docker Linux containers. Runtime `runsc` được chọn khi daemon đã đăng ký runtime này.

## Checklist thủ công

Đăng nhập qua `POST /auth/login` với password đã cấu hình. Gửi JWT qua `Authorization: Bearer …`. Giữ lại `thread_id` từ lần chat đầu. Có thể gửi request bằng giao diện thử API tại `/docs`.

- [ ] **Schema và quyền truy cập.** `GET /health` trả `{"status":"ok"}`. Chat thiếu token trả 401, chat rỗng trả 422. `POST /tools/call` với `{"tool":"read_erp","args":{}}` bằng viewer trả 403. Đổi tên thành `missing` trả 404. Gọi ghi trực tiếp bằng analyst trả 403.
- [ ] **CRM và thread.** Chat `Hạn mức của C-2001?`, sau đó gửi `Khách hàng đó?` với cùng thread. Cả hai trả `C-2001` và `read_crm`. Chủ thread có thể đọc `GET /threads/{id}`; viewer dùng cùng ID nhận 404. Nếu có Postgres thử, restart API giữa hai lượt rồi so sánh kết quả.
- [ ] **Phê duyệt.** Chat `Tạo yêu cầu nâng hạn mức 1000000 VND cho C-1001, lý do mở rộng` bằng analyst. Xác nhận `approval_required` và ba trường trong `interrupt`. Viewer gửi `{"thread_id":"…","approve":true}` tới `/chat/resume` nhận 403. Analyst gửi cùng body nhận mã `R-…`.
- [ ] **Replay và từ chối.** Resume lại khi thread đã xong nhận 409. Gửi lại câu tạo yêu cầu trong cùng thread, duyệt và so mã `R-…` với lần đầu. Gửi lại rồi resume với `approve:false`, kết quả báo đã từ chối. Bộ test tự động đối chiếu số dòng trong bộ ghi giả.
- [ ] **Sandbox.** `GET /sandbox/probe` trả kernel và runtime thực. Chat `Chạy Python: print(sum(range(1, 101)))` trả `5050`. Thử `Chạy Python: import socket; socket.create_connection(("192.0.2.1", 80), 2)` và kiểm tra mã thoát khác 0. Thử `Chạy Python: import time; time.sleep(30)` và kiểm tra báo quá hạn. Sau mỗi lượt, kiểm tra container tạm đã được dọn.
- [ ] **Metrics.** Gọi `GET /metrics` của Agent và Sandbox không kèm token. Kiểm tra counter chat, histogram thời lượng, counter từ chối tool và counter sandbox. Runner vẫn chỉ truy cập được qua mạng nội bộ.

## Khi ghép với nhóm

Khi tắt demo, chat tra cứu gọi model `llm` qua LiteLLM. Agent chuyển JWT người dùng tới MCP Data hoặc Knowledge và kiểm quyền trước mỗi lần gọi công cụ. Research Agent dùng `A2A_TOKEN` riêng và chỉ dành cho analyst/admin. Đường ghi ERP dùng mẫu lệnh tường minh và đi qua bước chờ duyệt. Chạy `make env` để cấp `APPROVAL_SECRET` và xem [cách kiểm thử luồng ghi](../gateway/README.md#luồng-ghi-erp).

- [ ] Đăng nhập viewer, hỏi hạn mức của một khách thật và kiểm tra `tool_calls` có `read_crm`. Đối chiếu tên, vùng và hạn mức với CRM.
- [ ] Với viewer, hỏi đơn hàng và kiểm tra `denied_tools` có `read_erp`. Đăng nhập analyst, hỏi lại và so kết quả với ERP.
- [ ] Khi đã có dữ liệu pipeline và tài liệu, hỏi doanh thu xác nhận, chính sách và nhờ Research Agent tra cứu. Đối chiếu phiên bản Gold, nguồn trích và kết quả A2A.
- [ ] Kiểm tra luồng chờ duyệt, từ chối và gửi lại trên stack nhóm, sau đó chạy bộ nghiệm thu CP5 và kiểm tra Langfuse với Khánh.

Agent gửi trace `agent-chat` đến Langfuse khi có `LANGFUSE_PUBLIC_KEY` và `LANGFUSE_SECRET_KEY`. Tra theo session `<user>:<thread_id>` để xem thời gian xử lý và các span công cụ. Trace chỉ ghi định danh session, tên công cụ, thời điểm và kết quả xử lý. Khi chạy stack thử, dùng `python tests/run_acceptance.py --case 1 --case 7 --case 8` để xác nhận dữ liệu CRM, phân quyền và sandbox trước khi chạy đủ 10 ca.

### Kiểm tra kết nối CP1 từ container Agent

Sau khi Khoa dựng Core và LiteLLM, đặt các giá trị sau trong môi trường chạy Compose hoặc file `.env` cục bộ.

| Biến | Giá trị cần nhận |
|---|---|
| `AGENT_DB_PASSWORD` | Mật khẩu do Platform cấp cho role `agent_state` trên DB `agent`. Agent tự tạo cấu hình kết nối đến `postgres:5432`. |
| `AGENT_CHECKPOINT_DSN` | Ghi đè tùy chọn khi dùng Postgres ở địa chỉ khác. Mã hóa ký tự đặc biệt nếu dùng DSN dạng URI. |
| `AGENT_LITELLM_URL` | URL gốc của LiteLLM từ mạng Docker, mặc định `http://litellm:4000`. |
| `LITELLM_KEY_AGENT` | Virtual key riêng của Agent có quyền gọi alias `llm`. Compose truyền giá trị vào biến nội bộ `AGENT_LITELLM_KEY`. |

Khi chưa có cấu hình PostgreSQL, chỉ chế độ demo cho phép khởi động với bộ nhớ trong tiến trình.

```bash
docker compose --profile core --profile models --profile agents build agent-api
docker compose --profile core --profile models --profile agents run --rm --no-deps agent-api python check_cp1.py
```

Chọn `postgres` hoặc `litellm` sau tên script khi mới nhận được một đầu vào. Phép kiểm Postgres chuẩn bị schema checkpoint, ghi một thread thử, mở kết nối mới để đọc lại rồi xóa thread thử. Phép kiểm LiteLLM gửi yêu cầu bằng key sai để so HTTP 401 và dùng virtual key thật cho một lượt tool calling có thể tính phí. Script chỉ in kết quả và loại lỗi. Gửi hai dòng PASS thật cho Khoa để bổ sung evidence CP1 chung.
