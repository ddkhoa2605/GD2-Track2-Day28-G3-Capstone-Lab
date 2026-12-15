# Khánh · Ghép hệ quan sát

[Compose con](compose.yaml) cung cấp Redis, ClickHouse, Langfuse web và worker, Prometheus và Grafana. Khoa thêm `observability/compose.yaml` vào danh sách `include` của Compose gốc và giữ các mạng `core-net`, `agents-net`, `obs-net` nhất quán. [Bộ kiểm thử](../tests/README.md) mô tả cách chạy từng ca.

## Khởi động từ gốc repo

1. Chuẩn bị `.env` chung theo [danh sách của Khoa](../.env.example). Cần có `LANGFUSE_DB_PASSWORD`, `MINIO_ROOT_PASSWORD`, `PIPELINE_TOKEN`, `SANDBOX_TOKEN`, `QDRANT_API_KEY`. Dùng mật khẩu hex cho URL Postgres. Đặt `MINIO_ROOT_USER` nếu tên khác `minioadmin`.
2. Chạy `python observability/langfuse/init_env.py` để điền các biến quan sát còn trống trong `.env`. Script giữ các giá trị đã có. Nó sinh `REDIS_PASSWORD`, `CLICKHOUSE_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`, `LANGFUSE_NEXTAUTH_SECRET`, `LANGFUSE_SALT`, `LANGFUSE_ENCRYPTION_KEY`, `LANGFUSE_USER_PASSWORD`, `LANGFUSE_PUBLIC_KEY` và `LANGFUSE_SECRET_KEY`. Không commit tệp này.
3. Khoa tạo DB và role `langfuse` tại `postgres:5432`, bucket `langfuse` tại `minio:9000` trên `core-net` trước khi bật web. Hai dịch vụ này thuộc profile core.
4. Kiểm tra và bật bằng Compose sau khi có file gốc.

```bash
docker compose --profile "*" config --quiet
docker compose --profile core --profile observability up -d
docker compose --profile observability ps
docker compose --profile observability exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose --profile observability exec -T prometheus promtool test rules /etc/prometheus/slo.test.yml
```

Khi chưa có Compose gốc, có thể chạy riêng ba dịch vụ như lần kiểm thử cục bộ. Dùng tệp biến riêng đã có đủ các tên ở bước 1 và 2. Tránh dùng chung cổng với một project đang chạy.

```bash
docker compose -p qa-khanh-d28 --env-file .env -f observability/compose.yaml --profile observability up -d --wait prometheus grafana redis
python tests/check_observability.py --metrics-only
docker compose -p qa-khanh-d28 --env-file .env -f observability/compose.yaml --profile observability down
```

| Giao diện | Đăng nhập và cách dùng |
|---|---|
| [Prometheus](http://127.0.0.1:28106/targets) | Kiểm 10 target và [cảnh báo](http://127.0.0.1:28106/alerts). |
| [Grafana](http://127.0.0.1:28105/d/day28-g3) | `admin` và `GRAFANA_ADMIN_PASSWORD`. Dashboard 16 panel được nạp từ tệp. |
| [Langfuse](http://127.0.0.1:28109) | `LANGFUSE_USER_EMAIL` mặc định `khanh@example.org` và `LANGFUSE_USER_PASSWORD`. Dự án `g3-capstone`. |

Khoa và Thịnh chỉ truyền hai biến `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` cùng địa chỉ nội bộ `http://langfuse-web:3000` cho Agent và LiteLLM trên `obs-net`. Dùng `LANGFUSE_BASE_URL` hoặc `LANGFUSE_HOST` theo thư viện. Mỗi lượt chat cần trace `agent-chat` với `sessionId=<sub>:<thread_id>`, span CHAT và span TOOL có tên công cụ. LiteLLM gửi trace `litellm-acompletion`. Bỏ tiêu đề xác thực và khóa trước khi gửi trace. Tham khảo [khởi tạo Langfuse](https://langfuse.com/self-hosting/administration/headless-initialization) và [healthcheck web, worker](https://langfuse.com/self-hosting/configuration/health-readiness-endpoints).

## Hợp đồng metrics cần chốt khi ghép

[Tên bắt buộc](../docs/API-SPEC.md) giữ nguyên. Cổng nội bộ 8000 của các service Python là giả định cần đối chiếu với Compose gốc. Prometheus truy cập qua mạng chung, scrape mỗi 10 giây. Đường dẫn mặc định `/metrics`. Chỉ cấp token qua Compose secrets cho pipeline, sandbox-runner và API key Qdrant qua header `api-key`. Các endpoint metrics khác cần truy cập được từ Prometheus trên mạng nội bộ.

| Người phụ trách | Target và dữ liệu |
|---|---|
| Thịnh | `agent-api:8000` xuất `day28_agent_chats_total{outcome}`, histogram `day28_agent_chat_seconds` có bucket 20 và trên 20 giây, `day28_agent_tool_denied_total{tool,role}`. Bổ sung `day28_agent_tool_calls_total{tool}` cho panel số lượt gọi. `sandbox-runner:8000` xuất `day28_sandbox_runs_total{outcome}`. |
| Minh | `mcp-data:8000`, `mcp-knowledge:8000`, `mcp-actions:8000` có endpoint scrape. `research-agent:8000` xuất `day28_a2a_tasks_total{outcome}`. |
| Thắng | `pipeline:8000` xuất `day28_pipeline_steps_total{step,outcome}`, `day28_pipeline_gold_version`, `day28_pipeline_published_seconds` (Unix giây), `day28_pipeline_cdc_delay_seconds`. Tăng `step="bronze",outcome="ok"` cả khi không có CDC mới. Khởi tạo các nhãn lỗi bằng 0 để đếm được lần tăng đầu. |
| Khoa | `litellm:4000/metrics/` bật callback [Prometheus của LiteLLM](https://docs.litellm.ai/docs/proxy/prometheus) gồm spend, input/output tokens, request total latency. `qdrant:6333` bật API key. |
| Khánh | `localhost:9090` tự giám sát Prometheus. [SLO](prometheus/slo.yaml) và [bài thử quy tắc](prometheus/slo.test.yml). |

## Xác nhận CP6 trên máy tích hợp

- Tạo lưu lượng bằng [runner](../tests/run_acceptance.py). Chạy `python tests/check_observability.py`. Script đọc API thật, kiểm 10/10 target UP, 8 quy tắc, datasource, ít nhất 12 panel có giá trị hữu hạn trong giờ vừa qua, tên trace Agent và LiteLLM. Runner kiểm tra thêm session và span tool. Khi chỉ chạy profile quan sát, lệnh có thể trả 1 vì thiếu dịch vụ.
- Tỷ lệ thành công dưới 99% chỉ cảnh báo khi có ít nhất 10 lượt trong giờ qua. Trạng thái thành công gồm `ok`, `done`, `success`, `approval_required`. Cảnh báo p95 trên 20 giây cần ít nhất 5 lượt trong 5 phút. Lỗi bước `error` hoặc `failed` được theo dõi 10 phút. Tuổi Gold chỉ để tham khảo.
- Trên máy lab riêng có đủ 10 target, ghi giờ UTC, commit và kết quả ban đầu. Dùng `docker compose --profile data stop pipeline`. Xác minh `ScrapeDown` chuyển firing sau 1 phút và `PipelineStalled` khi mất nhịp Bronze 15 phút. Khởi động lại ngay bằng `docker compose --profile data start pipeline` và kiểm tra cả hai hết cảnh báo khi Bronze thành công. Nếu dừng thử giữa chừng, luôn bật lại pipeline.
- Lưu kết quả thực vào `evidence/cp6-observability.txt`. Chụp Grafana và trace có span tool, che khóa và dữ liệu nhạy cảm rồi lưu ở `submission/screenshots/`. Cập nhật [báo cáo](../submission/REPORT.md).
