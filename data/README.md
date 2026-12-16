# Mặt phẳng dữ liệu (Thắng)

```
data-init ─> Postgres (crm, erp) ─> Debezium ─> Kafka vin.* ─> bronze ─> silver ─> contract ─> gold ─> publish ─> serving + manifest
documents.json ─> docs_bronze ─> docs_silver ─> docs_contract ─> docs_embed (LiteLLM alias embed) ─> Qdrant docs
```

Airflow chỉ gọi `POST /steps/<bước>` trên service `pipeline`. Mọi trạng thái nằm trong bucket `lake`.

## Chạy

Cần `.env` (`make env`), mô hình embedding (`make models`) và `generator/documents.json` của Khánh.

```bash
COMPOSE_PROFILES=core,models,data docker compose up -d --build
python scripts/wait_ready.py
python infra/litellm/bootstrap.py     # đăng ký virtual key, pipeline cần để embed
python data/checks/wait_data.py       # chờ Gold và tài liệu lần đầu
python data/checks/run_checks.py cp2 | tee evidence/cp2-cdc.txt       # khoảng 20 giây
python data/checks/run_checks.py cp3 | tee evidence/cp3-lakehouse.txt # khoảng 8 phút, chờ DAG thật
```

Unit test, không cần dịch vụ nào:

```bash
docker run --rm -u 0 -e PIPELINE_TOKEN=x -v "$PWD/data:/w:ro" -w /w vin-day28-pipeline \
  sh -c 'pip install -q pytest==9.2.0 && python -m pytest -q -p no:cacheprovider tests'
```

Đổi seed trên hệ đang chạy. Lệnh này **xóa toàn bộ CRM/ERP**, kể cả yêu cầu do agent tạo; CDC tự đưa thay đổi tới Gold:

```bash
docker compose run --rm data-init python -m generator.load --reset --seed 99
```

Airflow ở http://127.0.0.1:28102, tài khoản `admin`, mật khẩu `AIRFLOW_ADMIN_PASSWORD`.

## Hợp đồng cho người dùng

**Minh** · Trong Docker gọi `http://pipeline:8000` (mạng `agents-net`), header `Authorization: Bearer $PIPELINE_TOKEN`. Thiếu token trả 401.

| Lời gọi | Kết quả mẫu |
|---|---|
| `GET /publication` | `{"gold_version":6,"region_summary_version":6,"published_at":"2026-12-15T09:17:...+00:00","cdc_delay_seconds":...,"accounts":200,...}` |
| `GET /facts/C-1002` | `{"account_id","display_name","region","segment","status","credit_vnd","confirmed_orders","confirmed_total_vnd","open_credit_requests","gold_version","published_at"}`. Khách không có trả 404 |
| `GET /gold/region_summary` | `{"gold_version":6,"published_at":"...","rows":[{"region","accounts","credit_vnd","confirmed_orders","confirmed_total_vnd","open_credit_requests"}]}` |
| `GET /tables` | `{"tables":{"silver/accounts":{"version":1,"rows":200}}}` |
| `GET /lineage/events?limit=20` | `{"gold_version":6,"events":[<OpenLineage RunEvent, mới nhất trước>]}` |

- `erp.credit_requests.id` phải có dạng `R-<số>`, nếu không sự kiện vào quarantine. Dữ liệu mẫu dùng `R-100001` đến `R-100320`, ID suy ra từ key nên nằm ngoài dải này.
- Vai trò `agent_app` chỉ SELECT và INSERT `erp.credit_requests`. Ghi idempotent bằng `INSERT ... ON CONFLICT DO NOTHING` rồi SELECT lại.
- Payload Qdrant `docs`: `doc_id, title, category, min_role, content, revision`. Vector là trung bình của vector tiêu đề và vector nội dung, câu hỏi chỉ cần embed bình thường.

**Khoa** · `data-init` và `register-cdc` chạy một lần rồi thoát 0. `data-init` đã lo schema, publication, quyền và seed, bootstrap chỉ cần tạo vai trò và database trước. Pipeline dùng virtual key `LITELLM_KEY_PIPELINE`, chỉ được gọi alias `embed`.

**Khánh** · Metrics ở `pipeline:8000/metrics`, cần `PIPELINE_TOKEN`. `outcome` gồm `ok`, `failed` (contract từ chối) và `error`. Lượt bronze không có sự kiện mới vẫn tính `ok` nhưng không ghi lineage.

## Khi có sự cố

| Triệu chứng | Cách xử lý |
|---|---|
| `contract_check` đỏ, `silver_to_gold` upstream_failed | Đúng thiết kế. Xem `contracts/latest.json` và `quarantine/silver/` trong bucket `lake`, sửa dữ liệu nguồn |
| `bronze` trả 500 "Kafka kết thúc ở offset..." | Volume Kafka bị tạo lại nhưng lake còn offset cũ. Xóa cả volume MinIO và Kafka rồi nạp lại |
| `docs_bronze` trả 503 thiếu documents.json | Chạy `python data/generator/documents.py` |
| Gold trễ hơn CRM | DAG chạy mỗi phút, đo được 49–68 giây từ lúc đổi nguồn tới lúc công bố |

Định nghĩa doanh thu xác nhận: [docs/business-rules.md](../docs/business-rules.md).
