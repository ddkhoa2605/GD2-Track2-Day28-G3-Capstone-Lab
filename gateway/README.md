# Gateway của Minh

Ba MCP server chạy Streamable HTTP tại `/mcp`. Research Agent nhận JSON-RPC tại `/`. Bốn dịch vụ dùng chung [Dockerfile](Dockerfile). Xem [hợp đồng API](../docs/API-SPEC.md) và [quyền từng công cụ](auth/rbac.py).

## Chạy kiểm thử từ gốc repo

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r gateway/requirements-dev.txt -e ./gateway/auth
.venv/bin/python -m pytest -q gateway/tests
.venv/bin/ruff check gateway
sh gateway/tests/run-integration.sh
```

Bộ Docker tạo project ngẫu nhiên với PostgreSQL 16 và Qdrant v1.20.3. Cả schema và dữ liệu chỉ dùng cho lần thử. Các phản hồi API pipeline, embedding và chat được mô phỏng. Script tự tạo khóa tạm và dọn project khi kết thúc. Không cần `.env` hoặc khóa nhà cung cấp mô hình. Hai tùy chọn có thể dùng cùng nhau.

- `--proxy` khởi động Agent API, LiteLLM có DB và virtual key riêng, chạy test Agent và thử duyệt thật qua HTTP với checkpoint trong PostgreSQL. Chế độ này dùng mẫu lệnh rõ ràng, không gọi nhà cung cấp LLM.
- `--prometheus` dùng cấu hình `observability/prometheus/` của nhóm hoặc đọc hai file từ `origin/khanh` nếu nhánh hiện tại chưa có. Nếu máy chưa có ref này thì chạy `git fetch origin khanh`. Bộ thử chỉ kiểm tra 4 target Gateway.

```sh
sh gateway/tests/run-integration.sh --proxy --prometheus
```

## Ghép với Compose của Khoa

Compose gốc đã include `gateway/compose.yaml`. Các mạng chung là `core-net`, `agents-net` và `obs-net`. Dùng mạng của dịch vụ để kết nối nội bộ. Các cổng host chỉ lắng nghe trên 127.0.0.1.

| Service | Cổng | Phụ thuộc |
|---|---:|---|
| `mcp-data` | 28112 | PostgreSQL, API pipeline |
| `mcp-knowledge` | 28113 | Qdrant, LiteLLM alias `embed` |
| `mcp-actions` | 28114 | PostgreSQL |
| `research-agent` | 28111 | MCP Knowledge, LiteLLM alias `llm` |

Dùng `.env` cục bộ hoặc biến môi trường. Chỉ LiteLLM cần khóa nhà cung cấp. Các giá trị sau cần thống nhất với bootstrap của nhóm.

| Tên biến | Yêu cầu |
|---|---|
| `JWT_SECRET` | Dùng chung với Agent API. Tối thiểu 24 ký tự, nên sinh bằng `openssl rand -hex 32`. |
| `APP_DB_PASSWORD` | Tài khoản `agent_app`, DB `capstone`. Mặc định `PGHOST=postgres`, `PGPORT=5432`. |
| `PIPELINE_TOKEN`, `PIPELINE_URL` | Bearer của pipeline. Trong mạng Docker, MCP Data mặc định gọi `http://pipeline:8000`. Từ máy host, dùng `http://127.0.0.1:28116`. |
| `QDRANT_API_KEY`, `QDRANT_URL` | API key và URL mặc định `http://qdrant:6333`. |
| `LITELLM_KEY_KNOWLEDGE`, `LITELLM_KEY_RESEARCH` | Hai virtual key riêng do Khoa cấp. Thiếu key thì thao tác embedding hoặc tổng hợp tương ứng sẽ lỗi. |
| `LITELLM_URL` | Mặc định `http://litellm:4000`, không kèm `/v1`. |
| `A2A_TOKEN` | Bearer chung giữa Agent API và Research Agent. |
| `RESEARCH_PUBLIC_URL` | URL trong agent card, mặc định `http://research-agent:28111/`. |
| `APPROVAL_SECRET` | Khóa ký riêng tối thiểu 32 ký tự, khác `JWT_SECRET`. Compose chỉ truyền cho Agent API và MCP Actions. |
| `LITELLM_KEY_AGENT` | Virtual key của Agent API. Bootstrap cấp quyền cho 3 MCP server và giữ nguyên khóa đã tạo ở CP1. |

Chạy `make env` cả trên máy đã có `.env` để bổ sung `APPROVAL_SECRET`. Sau khi có cấu hình model, schema và dữ liệu của nhóm, chạy ở gốc repo. Lệnh `make up` của nhóm cũng gọi bootstrap khi LiteLLM đã chạy.

```sh
docker compose --profile "*" config --quiet
COMPOSE_PROFILES=core,models,data,gateway,agents make up
curl -fsS http://127.0.0.1:28112/health
```

`/health` xác nhận tiến trình đã chạy. Muốn kiểm tra kết nối đến DB hoặc model, cần gọi công cụ tương ứng.

## Tích hợp với Thịnh

Cài riêng gói dùng chung bằng `python -m pip install ./gateway/auth`. Docker Compose truyền thư mục này vào image Agent qua `additional_contexts.gateway_auth`. Ví dụ sau áp dụng sau khi đã kiểm tra tên đăng nhập và mật khẩu. Lấy vai trò từ tài khoản đã xác thực.

```python
from fastapi import HTTPException
from day28_auth import InvalidToken, TOOL_ROLES, allowed, issue, verify

token = issue(user_id, role, ttl=3600)
# Ở mỗi yêu cầu sau, lấy bearer_token từ Authorization.
try:
    claims = verify(bearer_token)
except InvalidToken:
    raise HTTPException(status_code=401) from None
if tool_name not in TOOL_ROLES:
    raise HTTPException(status_code=404)
if not allowed(claims["role"], tool_name):
    raise HTTPException(status_code=403)
```

### Luồng ghi ERP

1. `POST /chat` nhận lệnh tường minh dạng `Tạo yêu cầu nâng hạn mức <số> VND cho C-<số>, lý do <lý do>`. Agent lưu nội dung chờ duyệt theo chủ thread và trả `approval_required`. Đường `/tools/call` luôn từ chối thao tác ghi.
2. Chỉ analyst/admin sở hữu thread được gọi `POST /chat/resume`. Khi `approve=true`, Agent ký chính nội dung đã lưu bằng `APPROVAL_SECRET`. Chữ ký HS256 có hiệu lực 60 giây, gắn với `sub`, `role` và SHA-256 của tên hành động, khách hàng, số tiền, lý do và khóa chống ghi trùng. Khi từ chối, không phát hành chữ ký.
3. LiteLLM chỉ chuyển `x-mcp-mcp_actions-x-day28-approval` cho MCP Actions dưới dạng header `x-day28-approval`. JWT người dùng được gửi riêng. Không đưa hai giá trị này vào tham số công cụ, checkpoint hoặc log.
4. MCP kiểm JWT, quyền, chữ ký và nội dung trước khi mở kết nối ghi. Gọi trực tiếp chỉ có JWT sẽ bị từ chối. Cùng yêu cầu được duyệt lại trên cùng thread có chữ ký mới và cùng khóa, trả cùng mã ERP. Gửi lại `/chat/resume` khi không còn chờ duyệt nhận HTTP 409.

Chế độ `AGENT_LOCAL_DEMO=1` vẫn dùng kho giả, không gửi giao dịch thật. Ở chế độ thường, luồng ghi này hỗ trợ mẫu lệnh trên. Việc chọn công cụ bằng mô hình hội thoại vẫn là phần tích hợp riêng.

### LiteLLM

[Cấu hình nhóm](../infra/litellm/config.yaml) đăng ký ba server. [Bootstrap](../infra/litellm/bootstrap.py) cấp [quyền MCP cho virtual key](https://docs.litellm.ai/docs/mcp_control) của Agent API. Nếu đã dựng máy từ CP1, sau khi nạp lại cấu hình LiteLLM hãy chạy `python3 infra/litellm/bootstrap.py` để bổ sung quyền cho khóa cũ. Dùng [quy ước header của LiteLLM](https://docs.litellm.ai/docs/mcp_config_reference) trên `http://litellm:4000/mcp`.

```python
headers = {"x-litellm-api-key": f"Bearer {agent_virtual_key}"}
for alias in ("mcp_data", "mcp_knowledge", "mcp_actions"):
    headers[f"x-mcp-{alias}-authorization"] = f"Bearer {bearer_token}"
```

Giữ tên đầy đủ của `tools/list` khi gọi qua proxy. Trả tên ngắn trong `tool_calls` và kiểm tra cả lỗi MCP `isError` khi HTTP là 200. Tránh ghi header vào log.

| Công cụ | Dữ liệu trả về chính |
|---|---|
| `describe_dataset` | `datasets` hoặc `name`, `description` |
| `read_crm` | `accounts[]` gồm `id`, `display_name`, `region`, `credit_vnd` và các trường CRM |
| `read_erp` | `orders[]` hoặc `credit_requests[]` tùy `kind` |
| `query_gold` | JSON của pipeline chứa `gold_version`. Cần `account_id` với `account_facts`. |
| `get_lineage` | Sự kiện lineage và `gold_version` |
| `search_documents` | `documents[]` với `doc_id`, `title`, `category`, `content` |
| `get_document` | Một tài liệu theo `doc_id`. Với ID bị ẩn hoặc không tồn tại, MCP trả cùng lỗi `isError=true` và Agent trả HTTP 403 qua `/tools/call`. Lỗi kết nối dịch vụ vẫn trả HTTP 503. |
| `create_credit_request` | `request_id`, `status`, `created`, `idempotent_replay` |

`ask_research_agent` là công cụ của Agent API. Chỉ analyst/admin được gọi. Lấy card qua `GET /.well-known/agent-card.json`. Gửi `POST /` kèm `Authorization: Bearer <A2A_TOKEN>` và JSON-RPC `message/send`. Xem [ví dụ gọi trong kiểm thử](tests/integration.py). Khi tác vụ `completed`, đọc artifact `answer` tại `parts[0].text` và `sources` tại `parts[0].data.doc_ids`. Nếu `failed`, trả thông báo lỗi. Tác vụ lưu trong RAM của Research Agent.

## Hợp đồng dữ liệu với Thắng và Khánh

- `agent_app` cần USAGE hai schema, SELECT trên ba bảng nguồn và INSERT trên `erp.credit_requests`. Cột `idempotency_key` phải UNIQUE, `id` kiểu text chứa được tiền tố `R-` và 29 chữ số.
- `GET /facts/{account_id}` và `GET /gold/region_summary` trả object có `gold_version` cùng dữ liệu đã công bố. `GET /lineage/events?limit=...` trả danh sách hoặc object chứa sự kiện. Khi thiếu phiên bản trong lineage, công cụ đọc phiên bản hiện công bố từ `/publication`.
- Collection `docs` dùng vector 384 chiều và payload có `doc_id` (ánh xạ từ `id` của JSON nguồn), `min_role`, `category`, `title`, `content`. Cả truy vấn theo ID và theo vector đều lọc quyền trong Qdrant.
- Prometheus gọi `http://<tên-service>:8000/metrics` trên mạng Docker, không cần bearer. Cổng 8000 chỉ phục vụ số liệu, không publish lên host. `/metrics` trên cổng API 28111–28114 vẫn cần xác thực như API tương ứng. Prometheus theo dõi `day28_mcp_calls_total{tool,role,outcome}` và `day28_a2a_tasks_total{outcome}`. Agent API phụ trách `day28_agent_tool_denied_total`.
