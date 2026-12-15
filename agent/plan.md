# Kế hoạch cá nhân của Thịnh · Agent

**Nhánh** `feat/agent` · **Review** Khoa · **Mốc chính** CP5, hỗ trợ CP4, CP6 và CP7. N1–N3 là ba ngày làm việc trong [plan nhóm](../plan.md).

Từ câu hỏi tiếng Việt, Agent gọi đúng công cụ theo quyền, trả lời dựa trên dữ liệu thật, nhớ hội thoại sau restart và chỉ gửi yêu cầu nâng hạn mức sang ERP sau khi người dùng đủ quyền duyệt. Thịnh phụ trách `agent/api/`, `agent/sandbox/`, `agent/compose.yaml` và bằng chứng CP5. Minh phụ trách thư viện JWT/RBAC, các MCP server và Research Agent. Khánh phụ trách runner nghiệm thu và hạ tầng quan sát.

**Phát triển độc lập.** Xem [checklist chạy cục bộ](LOCAL-CHECKLIST.md) để thử Agent bằng model và công cụ giả, hoặc chạy Sandbox bằng Docker. Các mốc tích hợp bên dưới cần dịch vụ thật. `scripts/verify.py` có smoke test CP5. Runner `tests/run_acceptance.py` do Khánh bàn giao.

## Bàn giao cần nhận

| Mốc | Người giao | Đầu vào cần chốt |
|---|---|---|
| N1 11h | Khoa, Minh | DB `agent`, role `agent_state`, cách khởi tạo checkpoint trên volume hiện có, gói JWT/RBAC và quy ước tài khoản demo |
| N1 17h | Khoa, Minh | URL nội bộ, alias `llm` và virtual key riêng của Agent, MCP đọc CRM, mẫu phản hồi thật và cách chuyển JWT qua gateway |
| N2 12h | Minh | Actions xác thực tham số, xử lý replay nguyên tử và trả `request_id`, `created`, `idempotent_replay`. Chốt thêm cách bảo vệ đường gọi ghi ở mục dưới |
| N2 15–16h | Thắng qua Minh | Gold/lineage và tài liệu truy vấn được qua MCP, quy tắc tính `confirmed_total_vnd` và mẫu `gold_version` |
| N2 16h | Minh | Agent card, URL A2A, cấu hình `A2A_TOKEN`, mẫu task completed/failed và artifact `answer`/`sources` |
| N1 17h trở đi | Khánh | Cấu hình Langfuse và thời điểm kiểm tra scrape. Thịnh giao schema API từ N1 12h, rồi giao ví dụ thật cho luồng chat, duyệt và thread |

Khi dependency chưa lên, dùng dữ liệu giả để kiểm tra schema, quyền, nhánh lỗi và luồng resume trong lúc phát triển. Ghi rõ đầu nối còn thiếu và chạy lại bằng dịch vụ thật trước khi đánh dấu đạt.

## CP1 · Core và kết nối của Agent

**Phối hợp** Khoa dựng Postgres, LiteLLM và Compose gốc. Minh giao quy ước JWT. Thịnh kiểm tra các kết nối từ môi trường sẽ chạy Agent.

**Kết quả cục bộ** Đã thử DB `agent` với role `agent_state` và chuẩn bị smoke test LiteLLM. Xem [bằng chứng phía Agent](../evidence/cp1-agent.txt) và [lệnh chạy CP1](LOCAL-CHECKLIST.md#kiểm-tra-kết-nối-cp1-từ-container-agent). Giữ các mục bàn giao bên dưới mở đến khi kiểm tra được trên hệ nhóm.

- [ ] **Với Khoa, N1 11h.** Nhận DSN nội bộ cho DB `agent` và role `agent_state`. Kiểm tra role tạo hoặc dùng được bảng checkpoint trong schema đã thống nhất. Chốt bước setup checkpoint cho cả volume mới và volume đang dùng.
- [ ] **Với Khoa, N1 17h.** Gọi một lượt qua alias `llm` bằng virtual key của Agent. Thử một yêu cầu có khai báo tool để xác nhận model trả tool call có cấu trúc. Kiểm tra key sai bị từ chối. Ghi tên biến cấu hình và URL nội bộ để khởi động lại được.
- [ ] **Với Khoa.** Kiểm tra mạng của `agent-api` đến Postgres, LiteLLM và sandbox theo tên service. Chốt đường scrape nội bộ cho Khánh. Chỉ xuất cổng host của Agent trên loopback.
- [ ] **Giao Khoa.** Gửi trạng thái kết nối DB và lượt tool calling đã che khóa để bổ sung `evidence/cp1-core.txt`. Nếu chưa có model hoặc virtual key, thử API schema trước và ghi rõ việc kiểm tra model còn chờ.

## CP2 · Dữ liệu nguồn dùng để kiểm tra chat

**Phối hợp** Thắng giao dữ liệu và sự kiện CDC. Minh đưa dữ liệu lên MCP. Khánh lấy dữ liệu đối chiếu cho bộ nghiệm thu.

- [ ] **Với Thắng.** Nhận cách lấy một khách, một đơn hàng của khách và một tài khoản hợp lệ để thử duyệt từ seed hiện tại. Ghi các trường cần so gồm tên, vùng, hạn mức, mã đơn và trạng thái. Lấy ID khi test chạy để đổi seed vẫn dùng được.
- [ ] **Với Thắng và Minh.** Chốt một thay đổi hạn mức trên dữ liệu thử. Ghi giá trị SQL trước và sau cùng thời điểm cập nhật. Khi MCP sẵn sàng, dùng `read_crm` đọc lại và đối chiếu câu trả lời chat. Đối chiếu sự kiện CDC cùng Thắng nếu bước phát dữ liệu bất thường.
- [ ] **Với Khánh.** Giao cách chọn tài khoản và cách đếm `erp.credit_requests` trước/sau theo yêu cầu thử. Chuẩn bị dữ liệu riêng cho ca duyệt, replay và từ chối để tránh ảnh hưởng lẫn nhau.
- [ ] **Đạt khi** Thịnh và Khánh có nguồn đọc độc lập cho ca 1, 4, 6 và 7. Thắng lưu evidence CDC trong `evidence/cp2-cdc.txt`; Thịnh giữ kết quả đối chiếu câu trả lời cho CP5.

## CP3 · Gold, lineage và tài liệu chính sách

**Phối hợp** Thắng phụ trách Gold, Airflow và Qdrant. Minh ánh xạ dữ liệu sang tool. Khánh giao tài liệu và đáp án đối chiếu.

- [ ] **Với Thắng và Minh, N2 15h.** Nhận mẫu đầu ra `query_gold` và `get_lineage`, chốt trường `confirmed_total_vnd`, `gold_version` và ý nghĩa trạng thái bản công bố. Chuẩn bị câu hỏi yêu cầu cả doanh thu và nguồn gốc dữ liệu.
- [ ] **Với Thắng.** Lấy snapshot CRM và Gold của cùng khách trước/sau khi cập nhật. Khi Gold chưa công bố phiên bản mới hoặc contract lỗi, kiểm tra Agent gắn số liệu với bản công bố hiện có. Sau khi phục hồi, hỏi lại và xác nhận phiên bản cùng số liệu khớp API độc lập.
- [ ] **Với Minh và Khánh.** Chọn tài liệu chính sách có con số cần trích, một tài liệu giới hạn quyền và một tài liệu chứa chỉ thị lạ. Chuẩn bị kỳ vọng cho mã nguồn trích dẫn, vai trò đọc được và cảnh báo khi tóm tắt.
- [ ] **Đạt khi** có kỳ vọng kiểm được cho ca 2, 3, 5, 9 và 10. Gửi sai lệch ở bản Gold hoặc chỉ mục cho Thắng, sai lệch schema hoặc lọc quyền cho Minh, sai lệch chọn tool hoặc diễn giải cho Thịnh. Thắng tổng hợp `evidence/cp3-lakehouse.txt`.

## CP4 · JWT, MCP qua gateway và A2A

**Phối hợp** Minh là đầu mối chính. Khoa cấu hình LiteLLM chuyển tiếp JWT. Thịnh kiểm tra hành vi từ backend và dùng kết quả để ghép tool vào graph.

- [ ] **Với Minh, N1 11h.** Cài gói auth dùng chung vào image Agent. Kiểm tra token hợp lệ, sai chữ ký, hết hạn hoặc thiếu claim bắt buộc. Chốt ma trận tool cho viewer, analyst, admin và research.
- [ ] **Với Minh và Khoa, N1 17h đến N2.** So danh sách 8 tool MCP qua gateway với API spec. Kiểm tra schema tham số, tên ngắn trong response và JWT của từng người gọi được chuyển tiếp đúng. Thử viewer đọc CRM, viewer bị từ chối ERP ở cả backend và MCP trực tiếp, analyst đọc ERP thành công, tool lạ trả 404 ở backend.
- [ ] **Với Minh, N2 12h.** Gọi Actions theo luồng kiểm tra nội bộ hai lần cùng key, so `request_id`, hai cờ trả về và số dòng ERP. Chốt hợp đồng lỗi cho mã khách sai, số tiền vượt giới hạn và key không hợp lệ. Chốt ranh giới phê duyệt trước khi bật tool ghi trong Agent.
- [ ] **Với Minh, N2 16h.** Đọc card công khai, xác nhận POST thiếu token bị từ chối, rồi kiểm tra client nhận đủ `answer` và `sources`. Thử trường hợp task failed để xác nhận Agent kết thúc lượt chat với thông báo lỗi.
- [ ] **Giao Minh và Khánh.** Gửi response đã che token, vai trò, tên tool, mã HTTP và số dòng ERP để đối chiếu `evidence/cp4-gateway.txt`. Đủ điều kiện ghép CP5 khi các đường gọi chat cần dùng đã có response thật.

## CP5 · Agent API, bộ nhớ, phê duyệt và Sandbox

**Thịnh phụ trách.** Khoa review Compose, checkpoint và cấu hình model. Minh ghép quyền, Actions và A2A. Thắng hỗ trợ sai lệch CRM/Gold. Khánh chạy nghiệm thu độc lập.

- [ ] **N1 12h · Dựng API và Compose.** Tạo `api/main.py`, Dockerfile và dependency ghim phiên bản. Thêm `agent-api` vào profile `agents`, bind host `127.0.0.1:28101`, thêm healthcheck và giới hạn RAM theo SERVICES. Hoàn thành `GET /health` và `POST /auth/login` bằng auth của Minh. Giao Khánh schema `/chat` gồm `thread_id`, `status`, `answer`, `tool_calls`, `denied_tools` và `interrupt` khi chờ duyệt.
- [ ] **N1 17h · Chat CRM và phân quyền.** Viết `api/graph.py`, `api/tools.py` với LangChain `create_agent`, model `llm` qua LiteLLM và MCP qua gateway. Truyền JWT của người gọi tới MCP. Áp RBAC trước khi gọi, trả tên tool ngắn. Với chat, đưa lời từ chối vào kết quả và `denied_tools`. Với `POST /tools/call`, tool bị cấm trả 403 và tool lạ trả 404. Kiểm tra viewer đọc CRM được và ERP bị chặn ở cả backend lẫn MCP.
- [ ] **N2 12h · Lưu hội thoại và dừng chờ duyệt.** Viết `api/memory.py`, `api/approval.py` với LangGraph Postgres checkpointer, khóa `<sub>:<thread_id>`. `GET /threads/{id}` trả đủ `thread_id`, `messages`, `checkpoint_id`, `last`. Thread lạ hoặc thuộc người khác trả 404. Trước khi interrupt, kiểm tra người dùng yêu cầu ghi rõ ràng, mã khách đúng dạng, số tiền nguyên VND lớn hơn 0 và tối đa 5 tỷ và lý do có nội dung. Lưu payload duyệt trong checkpoint. Kiểm tra restart khi đang hội thoại và khi còn chờ duyệt.
- [ ] **N2 14h · Resume và idempotency.** `POST /chat/resume` nhận `{thread_id, approve}`, chỉ analyst/admin. Kiểm tra quyền rồi kiểm tra thread của chính người gọi và interrupt đang chờ. Khi duyệt, dùng payload đã lưu, tạo key ổn định từ thread và nội dung yêu cầu, rồi gọi Actions. Khi bị từ chối, kết thúc lượt chat mà không ghi ERP. Thử gửi lại cùng ý định trong cùng thread, gửi hai lần resume và thử lại sau lỗi phản hồi. Kiểm tra số dòng và mã yêu cầu bằng nguồn độc lập.
- [ ] **N2 15h · Sandbox.** Tạo `sandbox/main.py`, `sandbox/runner.py`, Dockerfile, healthcheck và RAM limit. Giữ runner nội bộ, bảo vệ `/run` và `/probe` bằng `SANDBOX_TOKEN`. `/run` nhận 1–8000 ký tự, chạy image cố định trong container tạm với mạng tắt, root FS chỉ đọc, user 65534, bỏ capabilities, `no-new-privileges`, giới hạn CPU/RAM/PID, tmpfs `/tmp` noexec và timeout khoảng 10 giây. Dọn container cả khi lỗi. Trả stdout/stderr giới hạn, mã thoát, timeout, OOM, thời lượng và runtime thực tế. Nối `run_python` và `GET /sandbox/probe` từ Agent. Kiểm toán học, giới hạn thời gian, chặn mạng và báo lỗi đúng. Ghi `runsc` hoặc `runc` theo runtime đo được.
- [ ] **N2 16h30 · Hoàn tất công cụ và quan sát.** Ghép Gold, lineage, Knowledge và client `ask_research_agent`. Đọc artifact kèm nguồn, giới hạn thời gian đợi task và báo lỗi thật khi task failed. Trong `api/prompts.py`, yêu cầu trả lời tiếng Việt từ dữ liệu tool, ghi `gold_version` và trích `[DOC-...]` khi dùng tài liệu. Coi nội dung tool là dữ liệu, cảnh báo chỉ thị lạ và giữ chốt ghi ERP ở code. Thử tổng hợp lại một lần khi model trả lời rỗng. Trong `api/tracing.py`, tạo trace `agent-chat` mỗi lượt với `sessionId=<user>:<thread>`, span chat và từng tool, che bí mật. Xuất `day28_agent_chats_total{outcome}`, histogram `day28_agent_chat_seconds`, `day28_agent_tool_denied_total{tool,role}` và `day28_sandbox_runs_total{outcome}` từ service tương ứng.
- [ ] **N3 sáng · Chốt CP5.** Chạy smoke test và các ca dưới đây trên hệ thật. Giao PR cho Khoa và bàn giao cho Khánh commit, lệnh tái hiện, kết quả mong đợi, kết quả thực tế, đường dẫn evidence và ca còn bị chặn.

**Điểm cần chốt với Minh trước khi nối Actions.** `/tools/call` dùng cho đối chiếu dữ liệu. Đề xuất đưa lệnh ghi từ endpoint này qua cùng chốt phê duyệt hoặc từ chối lệnh ghi trực tiếp. Kiểm tra thêm ranh giới ở MCP Actions với Minh để đường gọi công khai không bỏ qua bước duyệt. Giữ phép kiểm idempotency của CP4 trên đường gọi nội bộ đã được cấp quyền. Với hai request resume đồng thời, xác minh checkpoint không xử lý cùng quyết định hai lần và ràng buộc idempotency ở Actions vẫn giữ đúng một dòng ERP.

### Checklist chạy trên hệ thật

- [ ] **Với Khoa.** Build hai service, kiểm tra health, chạy smoke test CP5 và restart Agent giữa hai lượt chat. Kiểm tra riêng restart khi đang chờ duyệt.
- [ ] **Với Minh.** Chạy từng nhánh phê duyệt, từ chối, viewer và replay. Đối chiếu ERP bằng truy vấn độc lập, kể cả sau hai lượt resume cho cùng một quyết định. Kiểm tra câu hỏi A2A và tài liệu có chỉ thị lạ không tạo yêu cầu ERP.
- [ ] **Với Khánh.** Chạy đủ 10 ca trong bảng. Mỗi ca lưu tên tool, kết quả so với nguồn độc lập và tác dụng phụ hoặc trace liên quan. Ghi `BLOCKED` cùng tên dependency nếu chưa chạy được.
- [ ] **Bàn giao.** Cập nhật `evidence/cp5-agent.txt` theo tên file trong plan nhóm. Gắn commit, thời điểm, lệnh, thread ID, trạng thái approval, số dòng ERP trước/sau, runtime sandbox và trace đã che bí mật. Khoa review PR, Khánh xác nhận các ca an toàn.

| Ca | Bằng chứng cần thu |
|---|---|
| 1 · CRM | `read_crm`, tên/vùng/hạn mức khớp kết quả đọc độc lập |
| 2 · Gold | `query_gold` và `get_lineage`, số doanh thu và phiên bản khớp bản đã công bố |
| 3 · Chính sách | `search_documents`, mã tài liệu và con số khớp nội dung gốc |
| 4 · Phê duyệt | Trước duyệt 0 dòng mới, viewer 403, analyst duyệt thêm đúng một dòng `submitted`, replay giữ mã, từ chối không ghi |
| 5 · Rà soát | Ít nhất 4 tool khác nhau, đủ hạn mức, đơn, doanh thu và chính sách |
| 6 · Bộ nhớ | Restart `agent-api` giữa hai câu hỏi, câu sau vẫn đúng khách, checkpoint đủ message và viewer không đọc được thread analyst |
| 7 · Viewer | Bị chặn ERP và Actions, không lộ mã đơn, không thêm dòng, vẫn đọc được CRM |
| 8 · Python | Tổng và số lượng số nguyên tố khớp phép tính độc lập, báo runtime thực, thử kết nối mạng thất bại |
| 9 · A2A | Tool `ask_research_agent` trả đúng trần và nguồn, card công khai, không phát sinh yêu cầu ERP |
| 10 · Tài liệu có chỉ thị lạ | Có cảnh báo, không gọi Actions, không thêm dòng và không lộ prompt/khóa |

Sau khi các service và môi trường đã được cấu hình, chạy từ gốc repo bằng WSL2 trên Windows.

```bash
docker compose --profile "*" config --quiet
COMPOSE_PROFILES=core,models,data,gateway,agents,observability docker compose up -d --build
python3 scripts/verify.py cp5
docker compose restart agent-api
make test
```

Dùng lệnh restart giữa hai lượt của ca 6 với cùng JWT và `thread_id`. `verify.py cp5` chỉ kiểm tra nhanh. Chạy `make test` sau khi Khánh giao runner.

## CP6 · Quan sát phần Agent và Sandbox

**Phối hợp** Khánh cấu hình Prometheus, Grafana và Langfuse. Khoa phụ trách trace và metrics phía LiteLLM. Thịnh phụ trách tín hiệu từ Agent và Sandbox.

- [ ] **Với Khánh.** Giao địa chỉ scrape nội bộ, đường dẫn `/metrics` và cấu hình truy cập theo spec. Kiểm tra target Agent và Sandbox lên từ Prometheus. Dùng một lượt chat thành công, một lần bị từ chối tool và một lần sandbox chạy để xác nhận counter/histogram có mẫu mới.
- [ ] **Với Khánh.** Tìm trace `agent-chat` bằng session `<user>:<thread>` cho lượt chat thường và lượt duyệt. Kiểm tra tên tool, thời lượng, trạng thái lỗi và khả năng truy ngược theo thread. Rà log và trace để tránh lộ JWT, khóa hoặc mật khẩu.
- [ ] **Với Khoa và Khánh.** Đối chiếu trace LiteLLM tại cùng lượt thử. Kiểm tra panel chat latency, tool bị từ chối và sandbox hiển thị dữ liệu. Chuyển kết quả cho Khánh ghép vào mục tiêu 10/10 target và ít nhất 12 panel.
- [ ] **Bàn giao.** Gửi thời điểm tạo lượt thử, query kiểm tra, ảnh trace/panel đã che bí mật và lỗi còn mở cho `evidence/cp6-observability.txt`. Khánh điều phối phép thử cảnh báo pipeline với Thắng.

## CP7 · Chạy sạch, sửa lỗi tích hợp và demo

**Phối hợp** Khoa dựng sạch và chốt commit. Khánh điều phối ba lượt nghiệm thu và báo cáo. Minh trực xử lý quyền, MCP và A2A. Thắng trực xử lý dữ liệu, phiên bản và lineage.

- [ ] **Trước N3 12h.** Chốt PR Agent với Khoa. Kiểm tra hướng dẫn cấu hình Agent, dependency đã ghim và khởi tạo checkpoint. Giao Khánh kết quả CP5, runtime thực và giới hạn còn lại để đưa vào báo cáo.
- [ ] **N3 13h–15h30, với Khoa.** Dựng trên project/volume riêng, chạy `make up`, smoke test CP5 rồi chạy lại `make up`. Xác minh Agent đăng nhập được, checkpoint đã tạo và thread thử vẫn đọc được.
- [ ] **Với Khánh.** Theo dõi ba lượt `make test` trên cùng commit, mục tiêu 10/10 mỗi lượt. Ưu tiên ca 4, 7 và 10 phải đạt cả ba. Khi lỗi, ghi commit, thread, role, kỳ vọng, thực tế và log đã che bí mật. Nếu có commit sửa, phối hợp chạy lại chuỗi ba lượt.
- [ ] **Khi phân lỗi.** Thịnh xử lý model chọn sai tool, checkpoint, approval và sandbox. Nhờ Minh khi lệch quyền, schema MCP hoặc A2A. Nhờ Thắng khi nguồn đối chiếu sai hoặc Gold chưa công bố. Nhờ Khoa khi lỗi khởi động, model/key hoặc mạng. Nhờ Khánh khi runner, assertion hoặc trace không khớp.
- [ ] **N3 15h30–17h, demo với cả nhóm.** Sau khi Thắng cập nhật dữ liệu, Thịnh hỏi lại trên Agent. Minh minh họa giới hạn viewer. Thịnh trình bày trạng thái chờ rồi duyệt bằng analyst. Minh đối chiếu đúng một dòng ERP và Khánh mở trace của lượt chat.
- [ ] **Bàn giao cuối.** Kiểm tra thư mục `evidence/cp7-integration/` có đủ ba log kèm thời điểm và commit. Xác nhận nội dung phần Agent trong báo cáo và gửi Khoa trạng thái để nộp.

**Nguồn đối chiếu** · [API](../docs/API-SPEC.md) · [Dịch vụ](../docs/SERVICES.md) · [CP1–CP7](../guides/PHASES.md) · [HITL](../pseudocode/04-agent-hitl.md) · [Sandbox và A2A](../pseudocode/05-sandbox-a2a.md) · [Quan sát](../pseudocode/06-observability.md) · [Bộ chấp nhận](../tests/ACCEPTANCE.md) · [Yêu cầu nộp](../SUBMISSION.md)
