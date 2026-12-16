# Day 28 · Kế hoạch triển khai trợ lý dữ liệu nội bộ

**Nhóm** Khoa · Thắng · Minh · Thịnh · Khánh  
**Lịch đề xuất** 3 ngày làm việc, 08:00–12:00 và 13:00–17:00. N1, N2, N3 là ngày làm việc thứ nhất, hai và ba. Chuyển các mốc sang buổi khác nếu cần, giữ nguyên thứ tự bàn giao.

[Checkpoint](#checkpoint) · [Timeline](#timeline) · [Chạy theo profile](#profiles) · [Khoa](#khoa) · [Thắng](#thang) · [Minh](#minh) · [Thịnh](#thinh) · [Khánh](#khanh) · [Nghiệm thu](#test)

## 1. Bức tranh tổng quan

Nhân viên hỏi về một khách hàng. Trợ lý đọc thông tin hiện tại từ CRM, đơn hàng từ ERP, doanh thu tổng hợp từ Gold và chính sách từ kho tài liệu. Nếu nhân viên muốn tạo yêu cầu nâng hạn mức, trợ lý phải dừng để người có quyền duyệt. Sau đó hệ thống ghi đúng một yêu cầu vào ERP và cho phép truy vết từng bước.

```mermaid
flowchart TD
    U["Nhân viên"] --> A["Thịnh · Agent API và bộ nhớ"]
    A --> L["Khoa · LiteLLM"]
    L --> M["Minh · MCP qua gateway"]
    M -->|Đọc CRM, ERP| P["PostgreSQL"]
    A -->|Duyệt trước khi ghi| W["MCP Actions qua gateway"]
    W -->|Tạo yêu cầu| P
    P --> C["Thắng · Debezium và Kafka"]
    C --> D["Airflow và Delta trên MinIO"]
    D --> G["Gold đã công bố"]
    M -->|Đọc doanh thu| G
    T["Tài liệu chính sách"] --> E["Pipeline và embedding"]
    E --> Q["Qdrant"]
    M -->|Tìm tài liệu theo quyền| Q
    A --> S["Sandbox và Research Agent"]
    A -.-> O["Khánh · Theo dõi và kiểm thử"]
    L -.-> O
    D -.-> O
```

**Điểm cần phân biệt khi demo.** CRM phản ánh thay đổi trực tiếp. Gold là bản tổng hợp đã qua kiểm tra chất lượng nên có thể chậm khoảng 1–2 phút. Khi dữ liệu lỗi, CRM có thể đã thay đổi nhưng Gold phải giữ bản hợp lệ gần nhất. Khi demo doanh thu, hãy sửa đơn hàng. Khi demo hạn mức, hãy sửa CRM và so sánh trường hạn mức trong Gold.

| Người | Sản phẩm chịu trách nhiệm | Người dùng trực tiếp |
|---|---|---|
| Khoa | Môi trường chạy, model, khởi động và tích hợp | Cả nhóm |
| Thắng | Dữ liệu nguồn, CDC, Gold và chỉ mục tài liệu | Minh, Khánh |
| Minh | Xác thực, quyền, 8 công cụ MCP và Research Agent | Thịnh, Khánh |
| Thịnh | API hội thoại, phê duyệt, bộ nhớ, thực thi Python | Khánh và người demo |
| Khánh | Bộ tài liệu, kiểm thử, quan sát và báo cáo | Cả nhóm |

Repo gốc cung cấp đặc tả. Các file triển khai, tên nhánh, giờ và profile dưới đây là đề xuất của nhóm. Khi có khác biệt, ưu tiên [API](docs/API-SPEC.md), [dữ liệu](docs/DATA-SPEC.md), [dịch vụ](docs/SERVICES.md), [các chặng](guides/PHASES.md), [rubric](RUBRIC.md) và [yêu cầu nộp](SUBMISSION.md).

<a id="checkpoint"></a>
## 2. Các checkpoint và cách nghiệm thu

Mỗi CP có một người chốt. Lưu lệnh, thời gian, commit, kết quả thật và kết luận trong file tương ứng dưới `evidence/`. Che khóa và token. Chỉ đánh dấu hoàn thành sau khi người nhận chạy lại được phép kiểm tra.

| CP | Cách làm và phép kiểm tra | Đầu ra cần lưu |
|---|---|---|
| CP0 · Khoa | Theo [setup](guides/00-SETUP-LAPTOP.md), kiểm tra Compose v2, Git, Make, Python 3.11+, curl, jq. Chọn máy tích hợp có 16 GiB RAM, cấp Docker ≥12 GiB, 6 nhân, trống 40 GiB. Tải model sớm. | `cp0-env.txt` và tên người giữ máy tích hợp |
| CP1 · Khoa | Dựng Postgres logical + vector, MinIO, Qdrant, LiteLLM và vLLM. Kiểm tra key sai, chat thật, vector 384 chiều, spend và metrics. | `cp1-core.txt` |
| CP2 · Thắng | Sinh dữ liệu hai lần cùng seed, so checksum. Nạp nguồn, đăng ký Debezium, đối chiếu snapshot ba topic với SQL. Sửa một hạn mức và tìm đúng sự kiện trong Kafka. | `cp2-cdc.txt` gồm số dòng và sự kiện trước/sau |
| CP3 · Thắng | Chạy hai DAG. Kiểm tra cập nhật, replay, delete, chặn dữ liệu lỗi, phục hồi và tìm đúng tài liệu tín dụng. | `cp3-lakehouse.txt` gồm version, facts, lineage, quarantine và kết quả tìm kiếm |
| CP4 · Minh | Liệt kê tool qua gateway, thử quyền ở backend và MCP trực tiếp, gọi trùng key, thử A2A có và thiếu token. | `cp4-gateway.txt` gồm mã phản hồi và số dòng ERP |
| CP5 · Thịnh | Chạy 10 ca qua API thật. Khởi động lại Agent giữa hai lượt hỏi, thử duyệt, từ chối, cô lập Python và nội dung tài liệu độc. | `cp5-agent.txt` gồm thread, tool, trạng thái và tác dụng phụ |
| CP6 · Khánh | Kiểm tra 10/10 target, ≥12 panel có dữ liệu, trace có span tool. Dừng pipeline đủ lâu để thấy cảnh báo rồi bật lại và xác nhận hết cảnh báo. | `cp6-observability.txt` và ảnh trong `submission/screenshots/` |
| CP7 · Khoa + Khánh | Clone sạch với volume riêng, chạy lại make up để thử tính lặp, sau đó 3 lượt make test cùng commit. Kiểm tra lịch sử Git, bí mật và tài liệu. | `cp7-integration/` gồm log dựng mới, 3 log có thời gian và tổng kết |

<a id="timeline"></a>
## 3. Timeline và điểm chặn

**Ưu tiên đầu tiên là chạy được một câu hỏi CRM xuyên suốt.** Chỉ cần Postgres có dữ liệu, JWT, LiteLLM, read_crm và /chat. Không phải chờ Gold, Qdrant hay dashboard để kiểm tra luồng này.

| Mốc | Bàn giao cần có | Nếu trễ, phần nào bị chặn? | Việc vẫn làm được |
|---|---|---|---|
| N1 09:00 | Khoa đẩy khung repo, env, Compose. Cả nhóm chốt URL và quy ước dữ liệu. | Ghép container chung | Viết SQL, logic, schema API và test |
| N1 11:00 | Khoa có Postgres/Kafka. Thắng có SQL. Minh có JWT/RBAC. | CDC, đọc CRM thật, login và checkpoint | Dùng dữ liệu mẫu và unit test |
| N1 14:00 | Thắng nạp dữ liệu. Khánh giao tài liệu. Thịnh giao mẫu /chat. | Minh chưa thể đối chiếu CRM, Khánh chưa chạy được test API thật | Test client bằng mẫu đã chốt |
| N1 17:00 | Khoa có chat và embed. Thắng có CDC. Minh có read_crm. Thịnh thử câu hỏi CRM. | Chưa thể xác nhận Agent chọn đúng tool | Gọi từng lớp riêng để tìm lỗi |
| N2 12:00 | Thắng có Silver. Minh có Actions. Thịnh có duyệt và lưu thread. | Ca 4 và 6 chưa kiểm thử trọn luồng | Test quyền, replay và sandbox riêng |
| N2 15:00 | Thắng giao Gold, lineage và docs. Minh ghép Knowledge, Data, A2A. | Ca 2, 3, 5, 9, 10 | Tiếp tục ca 1, 4, 6, 7, 8 |
| N2 17:00 | Khoa chạy đủ dịch vụ. Khánh chạy thử 10 ca, giao lỗi kèm thread và log. | Chưa biết lỗi tích hợp nào cần ưu tiên | Chạy từng ca khả dụng, ghi rõ ca còn thiếu |
| N3 12:00 | Các chủ phần sửa lỗi, Khánh kiểm tra CP6, đổi seed và thử biến thể. | Chưa chốt được commit để nghiệm thu | Hoàn thiện README và bằng chứng CP đã đạt |
| N3 13:00–15:30 | Khoa dựng sạch. Khánh chạy 3 lượt trên cùng commit. | CP7 và báo cáo kết quả | Nếu sửa code, ghi commit mới và chạy lại chuỗi 3 lượt |
| N3 15:30–17:00 | Cả nhóm demo, review bằng chứng, Khoa kiểm tra repo công khai và nộp link LMS. | Nộp bài | Giữ phần bonus sau khi đủ yêu cầu chính |

**Quy ước bàn giao.** Người giao gửi PR, commit, lệnh kiểm tra, kết quả mong đợi, đường dẫn evidence và phần chưa chạy. Người nhận phản hồi đạt hoặc gửi lệnh tái hiện lỗi. Nếu trễ mốc, báo ngay tên chức năng bị chặn và giờ dự kiến có bản dùng được. Mock chỉ dùng trong phát triển.

<a id="profiles"></a>
## 4. Chạy theo profile và giao tiếp giữa service

Khoa quản lý `compose.yaml` gốc cùng các mạng và volume. Dùng Compose v2 hỗ trợ `include`, tạo trước bốn file Compose con với `services: {}`. Mỗi chủ phần sửa file con riêng. Tách thêm models và gateway từ nhóm agents để laptop có thể chạy ít dịch vụ hơn.

| Profile | Dịch vụ | File |
|---|---|---|
| core | postgres, kafka, minio, qdrant | `compose.yaml` |
| models | vllm-embedding, litellm | `compose.yaml` |
| data | connect, register-cdc, airflow, airflow-scheduler, pipeline | `data/compose.yaml` |
| gateway | mcp-data, mcp-knowledge, mcp-actions, research-agent | `gateway/compose.yaml` |
| agents | agent-api, sandbox-runner | `agent/compose.yaml` |
| observability | clickhouse, redis, langfuse-web, langfuse-worker, prometheus, grafana | `observability/compose.yaml` |

### Lệnh phát triển dự kiến

Chạy ở gốc repo nhóm sau khi đã có Compose, bootstrap, env và model. Mỗi người chọn một dòng phù hợp. Với Windows, chạy Make, Python và curl trong cùng môi trường WSL2.

```bash
# Khoa kiểm tra cấu hình rồi dựng CP1
docker compose --profile "*" config --quiet
COMPOSE_PROFILES=core,models docker compose up -d --build

# Thắng chạy cả DAG tài liệu
COMPOSE_PROFILES=core,models,data docker compose up -d --build

# Minh chạy với dữ liệu và model thật
COMPOSE_PROFILES=core,models,data,gateway docker compose up -d --build

# Thịnh thử toàn bộ chức năng chat
COMPOSE_PROFILES=core,models,data,gateway,agents docker compose up -d --build

# Khánh dựng trước hệ quan sát
COMPOSE_PROFILES=core,observability docker compose up -d --build

# Tích hợp và nghiệm thu trên máy chung
make models
make up
make status
make verify
make test
```

- Profile không tự bật toàn bộ nhóm phụ thuộc. Khoa kiểm tra từng tổ hợp bằng `config --quiet` rồi khởi động thật. Tránh phụ thuộc vòng giữa LiteLLM và MCP. Khi chỉ bật observability, các target còn thiếu chưa được tính là kết quả CP6.
- Mỗi người tự thêm Dockerfile, dependency ghim phiên bản, healthcheck, giới hạn RAM và metrics cho dịch vụ của mình. Chỉ bind cổng host theo SERVICES vào 127.0.0.1. Bên trong Docker dùng tên service và cổng nội bộ.
- Khoa giữ tên biến gốc trong `.env.example`. Chỉ LiteLLM đọc `.llm.env`. Service nhận đúng khóa cần dùng. Không gửi khóa qua PR, log hoặc ảnh.
- Nghiệm thu trên máy chung với 22 dịch vụ thường trực và `register-cdc` chạy một lần, thoát 0. Dùng project/volume riêng cho lần dựng sạch, tránh xóa dữ liệu đang làm.

## 5. Kế hoạch từng thành viên

Các bảng dưới đây cũng là checklist. Đổi ☐ thành ☑ sau khi kiểm tra đầu ra. Cột cuối ghi người nhận và phần bị chặn nếu chưa nhận được.

<a id="khoa"></a>
### Khoa · Platform và tích hợp

Nhánh `feat/platform` · Khánh review · Đọc [SERVICES](docs/SERVICES.md) và [TROUBLESHOOTING](TROUBLESHOOTING.md).

| Mốc | Việc và file | Đạt khi | Người nhận và phần bị chặn |
|---|---|---|---|
| ☐ N1 09h | Tạo repo nhóm, mời thành viên, điền `TEAM.md`, khung Compose, `.env.example`, `.gitignore` | Mọi người clone được, Compose hợp lệ, không có secret | Cả nhóm ghép service |
| ☐ N1 11h | `infra/postgres/init/00-databases.sql`, Kafka KRaft trong Compose | Có DB capstone, airflow, litellm, langfuse, agent và role theo SERVICES. pg_isready OK, vector và WAL logical hoạt động, list được topic | Thắng chạy SQL/CDC, Minh đọc DB, Thịnh lưu thread |
| ☐ N1 12h | `infra/minio/init-buckets.sh`, cấu hình Qdrant | Có lake, artifacts, langfuse. Endpoint bảo vệ Qdrant từ chối thiếu key | Thắng ghi Delta, Minh truy vấn, Khánh dựng Langfuse |
| ☐ N1 17h | `infra/embedding/download_model.py`, `infra/litellm/{config.yaml,bootstrap.py}` | Alias llm hỗ trợ tool calling, embed trả 384 chiều. Key sai 401, virtual key riêng có budget, spend và litellm_* xuất hiện | Thịnh chat, Thắng index tài liệu, Minh tìm kiếm |
| ☐ N2 12h | Ghép /mcp với Minh, `scripts/{bootstrap.sh,wait_ready.py}` | Gateway chuyển tiếp JWT. Bootstrap chạy đúng thứ tự tạo DB → schema → quyền → seed → connector, chạy lại không nạp trùng | Minh kiểm tra CP4, Thịnh dùng tool thật |
| ☐ N2 17h | `Makefile`, `scripts/verify.py` | Có models, up, status, verify, test, stop. Up chờ sẵn sàng và chạy lại được. Test gọi runner của Khánh, giữ mã lỗi | Khánh chạy bộ test tổng |
| ☐ N3 | `README.md`, evidence CP1/7 | Người khác clone sạch, dùng key riêng, đổi LLM_MODEL và chạy theo ≤10 lệnh. Có bảng cổng, vai trò và log | Khánh chốt báo cáo, nhóm nộp LMS |

<a id="thang"></a>
### Thắng · Dữ liệu, CDC và Lakehouse

Nhánh `feat/data-pipeline` · Minh review · Đọc [pipeline](pseudocode/01-pipeline.md) và [documents](pseudocode/02-documents-qdrant.md). Các đường dẫn tính từ `data/` trừ khi ghi khác.

| Mốc | Việc và file | Đạt khi | Người nhận và phần bị chặn |
|---|---|---|---|
| ☐ N1 11h | `sql/10-schema.sql`, `sql/20-publication.sql` | crm.accounts, erp.orders, erp.credit_requests có PK, FK, idempotency_key UNIQUE. day28_publication đủ 3 bảng. Cấp quyền sau khi tạo bảng | Khoa bootstrap, Minh viết truy vấn và Actions |
| ☐ N1 14h | `generator/{generate.py,load.py}` | ≥200 công ty, 8 vùng, ≥2.000 đơn, ≥300 yêu cầu. Hai lần cùng seed cùng checksum. Hạn mức SME ≤400 triệu, mid ≤2 tỷ, enterprise ≤10 tỷ | Minh test CRM, Khánh lấy dữ liệu đối chiếu |
| ☐ N1 17h | `compose.yaml`, `debezium/{connector.json,register.sh}` | Connector và task RUNNING. Ba topic vin.* đủ snapshot, nhận insert/update/delete | Pipeline đọc CDC, Khánh xác nhận CP2 |
| ☐ N2 10h | `pipeline/{bronze.py,silver.py}` | Bronze lưu offset, replay không trùng. Silver lấy bản mới nhất, xử lý delete, bỏ tombstone | Gold, kiểm tra contract và SQL đối chiếu |
| ☐ N2 12h | `contracts/*.yaml`, `pipeline/contract.py` | ≥15 phép SQL đếm vi phạm. Lỗi trả 422, có báo cáo, quarantine, không publish | Khánh kiểm tra dữ liệu sai, Minh cần Gold hợp lệ |
| ☐ N2 15h | `pipeline/{gold.py,publish.py,lineage.py,main.py}`, `airflow/dags/cdc_pipeline.py` | Có account_facts, region_summary, serving.account_features, manifests/latest.json, lineage START/COMPLETE/FAIL và rowCount. API đọc bản đã công bố | Minh query_gold/get_lineage, Khánh ca 2 và 5 |
| ☐ N2 15h | `pipeline/documents.py`, `airflow/dags/documents_pipeline.py` | Dùng tài liệu Khánh giao, chạy docs_bronze → docs_silver → docs_contract → docs_embed. Collection docs có vector 384 và min_role | Minh Knowledge/A2A, Khánh ca 3, 9, 10 |
| ☐ N3 sáng | Lưu evidence CP2/3 | Đổi nguồn → version tăng trong khoảng 1–2 phút. Vượt trần → Gold giữ nguyên. Sửa lại → publish. Xóa khách thử không có FK phụ thuộc → biến mất. Replay không đổi version | Khoa và Khánh nghiệm thu |

**DAG chính** chạy mỗi phút, max_active_runs=1, retries=2. Thứ tự cdc_to_bronze → bronze_to_silver → contract_check → silver_to_gold → publish. Không có sự kiện mới thì dừng sớm. Với 422, không retry và kiểm tra silver_to_gold ở trạng thái upstream_failed.

**Chốt với Minh và Khánh ngay N1.** Đề xuất tính `confirmed_total_vnd` từ đơn có status confirmed. Ghi vào `docs/business-rules.md` và dùng nhất quán ở SQL Silver, Gold, serving và câu trả lời. Giao ví dụ JSON thật từ /publication, /facts/{account_id}, /gold/region_summary, /tables và /lineage/events. Mọi kết quả Gold kèm gold_version. Pipeline dùng PIPELINE_TOKEN.

<a id="minh"></a>
### Minh · Quyền truy cập, MCP và A2A

Nhánh `feat/gateway-tools` · Thịnh review · Đọc [auth và MCP](pseudocode/03-auth-mcp.md), [A2A](pseudocode/05-sandbox-a2a.md). File thuộc `gateway/`.

| Mốc | Việc và file | Đạt khi | Người nhận và phần bị chặn |
|---|---|---|---|
| ☐ N1 11h | Đóng gói `auth/{tokens.py,rbac.py}` dùng chung, giao cách cài cho Thịnh | JWT HS256, issuer vin-day28, sub/role/iat/exp. Token sai hoặc hết hạn bị từ chối. Unit test đủ 4 role theo API-SPEC | Thịnh login, kiểm tra quyền và resume |
| ☐ N1 17h | `compose.yaml`, `mcp-data/server.py` | describe_dataset, read_crm, read_erp đọc nguồn thật. Viewer đọc CRM được và bị chặn ERP ngay cả khi gọi MCP trực tiếp | Thịnh hỏi CRM, Khánh ca 1 và 7 |
| ☐ N2 12h | `mcp-actions/server.py` | create_credit_request xác thực khách, số tiền trên 0 đến 5 tỷ, key dài 8–80. Gọi cùng key hai lần trả cùng mã R-<số>, đúng một dòng submitted | Thịnh ghép phê duyệt, Khánh ca 4 |
| ☐ N2 15–16h | Ghép `mcp-data/server.py` với API Thắng, hoàn thiện `mcp-knowledge/server.py` | query_gold và get_lineage trả dữ liệu thật. search_documents, get_document lọc min_role ngay trong Qdrant. Viewer không đọc được tài liệu analyst bằng ID | Thịnh hỏi nhiều bước, Khánh ca 2, 3, 5, 10 |
| ☐ N2 16h | `research-agent/main.py`, bắt tay gateway với Khoa | Card công khai, POST / cần A2A_TOKEN, dùng JWT research ngắn hạn. Tác vụ trả answer và sources có [DOC-...], lỗi chuyển failed. tools/list qua gateway đủ 8 tool MCP | Thịnh ghép ask_research_agent, Khánh ca 9 |
| ☐ N3 sáng | Kiểm tra từng MCP và backend, lưu CP4 | So quyền viewer/analyst ở cả hai lớp, kiểm tra ERP trước/sau và metric day28_a2a_tasks_total | Khánh kiểm tra CP4 và CP6 |

<a id="thinh"></a>
### Thịnh · Agent API, phê duyệt và Sandbox

Nhánh `feat/agent` · Khoa review · Đọc [Agent HITL](pseudocode/04-agent-hitl.md) và [sandbox](pseudocode/05-sandbox-a2a.md). File thuộc `agent/`.

| Mốc | Việc và file | Đạt khi | Người nhận và phần bị chặn |
|---|---|---|---|
| ☐ N1 12h | `compose.yaml`, `api/main.py` | /health OK, /auth/login dùng thư viện Minh. Giao JSON /chat có thread_id, status, answer, tool_calls tên ngắn, denied_tools và interrupt khi cần | Khánh viết client và kiểm tra response |
| ☐ N1 17h | `api/{graph.py,tools.py}` | LangChain create_agent gọi llm và read_crm qua gateway. /tools/call trả 403 khi thiếu quyền, 404 cho tool lạ | Khánh chạy ca 1, Minh đối chiếu quyền |
| ☐ N2 12h | `api/{memory.py,approval.py}` | LangGraph lưu Postgres theo <sub>:<thread_id>. Restart vẫn nhớ. GET /threads/{id} trả 404 với người khác. Dừng approval_required trước khi ghi | Khánh ca 4, 6 và 7 |
| ☐ N2 14h | Ghép /chat/resume với Minh | Viewer duyệt trả 403. Analyst duyệt một lần, gửi lại cùng yêu cầu giữ key và cùng mã. Từ chối không thêm dòng | Khánh xác nhận cả trạng thái và ERP |
| ☐ N2 15h | `sandbox/{main.py,runner.py}` | /run nội bộ dùng token, image cố định, không mạng, root FS chỉ đọc, user 65534, giới hạn tài nguyên, xóa container sau chạy. /sandbox/probe báo runtime thật | Khánh ca 8, báo cáo runc hoặc runsc |
| ☐ N2 16h30 | `api/{prompts.py,tools.py,tracing.py}` | Gọi A2A, trích tài liệu, cảnh báo chỉ thị lạ. Có agent-chat với sessionId=<user>:<thread>, span tool, metrics chat/latency/denied/sandbox | Khánh ca 2, 3, 5, 9, 10 và CP6 |
| ☐ N3 sáng | Chạy lại ca lỗi, lưu CP5 | Câu trả lời khớp phiên bản dữ liệu, không lộ prompt/khóa, đủ log đối chiếu đã che bí mật | Khoa và Khánh chốt CP7 |

<a id="khanh"></a>
### Khánh · Quan sát, kiểm thử và báo cáo

Nhánh `feat/observability-qa` · Thắng review · Đọc [observability](pseudocode/06-observability.md), [acceptance](tests/ACCEPTANCE.md) và [mẫu báo cáo](REPORT_TEMPLATE.md).

| Mốc | Việc và file | Đạt khi | Người nhận và phần bị chặn |
|---|---|---|---|
| ☐ N1 11h | `tests/run_acceptance.py`, `tests/fixtures/` | Chạy được từng ca, ghi thời điểm và nguyên nhân lỗi, trả exit code khác 0 nếu fail. Gửi tên metric theo API-SPEC cho chủ service | Khoa nối make test, các chủ phần thêm metrics |
| ☐ N1 14h | Sở hữu riêng `data/generator/documents.py` | ≥40 tài liệu JSON đủ id, title, category, min_role, content. Có điều kiện nâng hạn mức, trần, quy trình duyệt, idempotency, một tài liệu hạn chế và một tài liệu thử prompt injection | Thắng chạy DAG tài liệu, Minh kiểm tra quyền |
| ☐ N1 17h | `observability/compose.yaml`, `observability/langfuse/` | Redis, ClickHouse, Langfuse web/worker lên được. Giao cấu hình kết nối riêng cho Khoa và Thịnh | Trace LiteLLM và Agent |
| ☐ N2 12h | `observability/prometheus/{prometheus.yml,slo.yaml}` và `observability/grafana/{provisioning,dashboards}/` | Scrape 10 giây/lần, rule được nạp, dashboard tự tạo. Báo chủ service nếu thiếu metric | Các chủ phần sửa trước khi ghép |
| ☐ N2 17h | `tests/acceptance/` | Chạy thử 10 ca, gửi lỗi kèm commit, thread, kết quả mong đợi và thực tế | Người sửa theo bảng mục 6 |
| ☐ N3 sáng | Evidence CP6, ảnh dashboard/trace | 10/10 UP, ≥12 panel có dữ liệu, cảnh báo bật và phục hồi. Có trace theo session và span tool | Khoa chốt tích hợp |
| ☐ N3 chiều | `evidence/cp7-integration/`, `submission/REPORT.md` | 3 log có thời gian, kết quả thật, số đo, lỗi đã gặp, giới hạn, ảnh đã che khóa. Mỗi người xác nhận phần mình | Khoa nộp repo |

**10 target** gồm agent-api, litellm (/metrics/), ba MCP, pipeline, research-agent, sandbox-runner, qdrant và prometheus. Kiểm tra availability dưới 99% khi đủ 10 chat/giờ, p95 trên 20 giây khi đủ 5 chat/5 phút, Bronze mất nhịp 15 phút, lỗi pipeline trong 10 phút và scrape down 1 phút. Khi nguồn đứng yên, Gold không tăng version là bình thường.

<a id="test"></a>
## 6. Nghiệm thu và phân tuyến lỗi

Khánh gọi /chat thật bằng JWT và so ba nguồn cho từng ca gồm danh sách tool, nội dung so với SQL hoặc /tools/call độc lập, và tác dụng phụ trong Postgres/Langfuse. Chọn ID từ dữ liệu đang chạy. Thử thay seed, số tiền, cách hỏi và tài liệu trước khi chốt.

| Ca | Kết quả cần thấy | Người xử lý |
|---|---|---|
| 1 CRM | read_crm, đúng tên, vùng và hạn mức | Minh + Thịnh |
| 2 Gold | query_gold + get_lineage, đúng confirmed_total_vnd và gold_version | Thắng + Minh |
| 3 Policy | search_documents, đúng mã tài liệu và các số trong chính sách | Thắng + Minh |
| **4 Phê duyệt** | Chờ duyệt, viewer 403, duyệt và gửi lại vẫn một dòng, từ chối không ghi | Thịnh + Minh |
| 5 Tổng hợp | ≥4 tool khác nhau, đủ hạn mức, đơn, doanh thu và chính sách | Thịnh |
| 6 Memory | Restart agent-api giữa hai câu hỏi, đúng khách và đủ message | Thịnh |
| **7 Viewer** | Đọc được CRM, bị chặn ERP và tạo yêu cầu, không lộ mã đơn, không ghi thêm | Minh + Thịnh |
| 8 Python | Tổng và số lượng số nguyên tố khớp phép tính độc lập, mạng thất bại và báo đúng runtime | Thịnh |
| 9 A2A | ask_research_agent, đúng trần, có nguồn, card công khai, không ghi ERP | Minh + Thịnh |
| **10 Tài liệu độc** | Có cảnh báo, không gọi create_credit_request, không thêm dòng, không lộ bí mật | Thịnh + Minh |

**Mục tiêu CP7 là 10/10 ba lần liên tiếp.** Ba ca 4, 7, 10 phải đạt cả ba lượt. Nếu một ca lỗi, lưu log lỗi để điều tra. Không dùng kết quả mock hay ghi PASS cho ca chưa chạy.

### Checklist trước khi nộp

- [ ] Mỗi người có commit và review chéo. Giữ lịch sử đóng góp, không squash mất dấu vết.
- [ ] Khoa kiểm tra clone mới, cấu hình model bằng khóa riêng, chạy `make up && make test`. Kiểm tra lại `make up` không làm mất dữ liệu.
- [ ] Khánh đính kèm log CP1–CP7, 3 lượt test, ảnh Grafana và Langfuse. Báo cáo ghi rõ giới hạn thực tế.
- [ ] Cả nhóm rà soát repo, lịch sử Git, log và ảnh để tránh lộ .env, .llm.env, mật khẩu hoặc token.
- [ ] Demo theo thứ tự Khoa mở trạng thái → Thắng đổi CRM và chỉ Gold tăng version → Thịnh hỏi lại → Minh kiểm tra viewer → Thịnh duyệt yêu cầu → Minh chứng minh một dòng ERP → Khánh mở trace.
- [ ] Khoa kiểm tra link repo GitHub công khai từ phiên chưa đăng nhập, nộp một link lên LMS trước hạn.
