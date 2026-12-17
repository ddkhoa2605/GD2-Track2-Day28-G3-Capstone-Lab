# Day 28 · Trợ lý dữ liệu nội bộ (nhóm G3)

Trợ lý trả lời bằng tiếng Việt về khách hàng, đơn hàng, hạn mức tín dụng và chính sách nội bộ. Trợ lý được đề xuất nâng hạn mức, nhưng chỉ ghi vào ERP sau khi người có quyền duyệt. Toàn bộ hệ thống chạy bằng Docker Compose trên một máy. Đề bài gốc ở [DE-BAI.md](DE-BAI.md).

![Tổng quan kiến trúc](assets/diagrams/overview.png)

## Yêu cầu máy

- RAM 16 GiB, cấp cho Docker ít nhất 12 GiB; 6 nhân CPU; trống 40 GiB đĩa. Không cần GPU.
- Docker Compose v2.20 trở lên, `git`, `make`, `curl`, Python 3.11 trở lên (kèm `venv`).
- Chạy lệnh trong Linux, macOS hoặc WSL2.
- Một khóa API mô hình (mặc định OpenAI).

## Chạy từ máy trống

```bash
git clone https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab.git
cd GD2-Track2-Day28-G3-Capstone-Lab
python3 -m venv .venv && . .venv/bin/activate
pip install "huggingface_hub>=0.24"
make models                                              # tải mô hình embedding, một lần
cp .llm.env.example .llm.env && chmod 600 .llm.env
nano .llm.env                                            # điền LLM_API_KEY
make up                                                  # sinh .env, dựng và nạp dữ liệu
make verify                                              # kiểm từng chặng
make test                                                # 10 ca nghiệm thu
```

Lần đầu kéo nhiều GiB image nên mất thời gian. `make up` chạy lại được và giữ dữ liệu. `make stop` dừng container, `make status` xem trạng thái.

Muốn bật một phần hệ thống: `COMPOSE_PROFILES=core,models make up`. Các profile: `core`, `models`, `data`, `gateway`, `agents`, `observability`.

## Đổi mô hình

Khóa đặt trong `.llm.env` (`LLM_API_KEY`), chỉ LiteLLM đọc. Tên mô hình đặt trong `.env` (`LLM_MODEL`, định dạng LiteLLM, mặc định `openai/gpt-4o-mini`). Sau khi đổi, chạy lại `make up`. Giá token trong [infra/litellm/config.yaml](infra/litellm/config.yaml) đang là giá của `gpt-4o-mini`; đổi mô hình thì sửa theo để ngân sách tính đúng.

## Cổng

Mọi cổng chỉ mở trên `127.0.0.1`.

| Cổng | Dịch vụ | Đăng nhập (biến trong `.env`) |
|---|---|---|
| 28101 | Agent API | `analyst` / `ANALYST_PASSWORD`, `viewer` / `VIEWER_PASSWORD` |
| 28102 | Airflow | `admin` / `AIRFLOW_ADMIN_PASSWORD` |
| 28103, 28104 | MinIO (S3, console) | `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` |
| 28105 | Grafana | `admin` / `GRAFANA_ADMIN_PASSWORD` |
| 28106 | Prometheus | |
| 28107 | Qdrant | header `api-key`: `QDRANT_API_KEY` |
| 28108 | LiteLLM (model và `/mcp`) | khóa `LITELLM_*` |
| 28109 | Langfuse | `LANGFUSE_USER_EMAIL` (mặc định `khanh@example.org`) / `LANGFUSE_USER_PASSWORD` |
| 28111 | Research Agent (A2A) | `A2A_TOKEN` |
| 28112, 28113, 28114 | MCP data, knowledge, actions | JWT |
| 28115 | Debezium Connect | |
| 28116 | Pipeline | `PIPELINE_TOKEN` |

## Vai trò thành viên

| Thành viên | GitHub | Phần phụ trách | Thư mục chính | Chi tiết |
|---|---|---|---|---|
| Khoa | `ddkhoa2605` | Platform, model, khởi động và tích hợp | `compose.yaml`, `infra/`, `scripts/` | |
| Thắng | `ThangVu2303` | Dữ liệu nguồn, CDC, lakehouse, chỉ mục tài liệu | `data/` | [data/README.md](data/README.md) |
| Minh | `vminh21` | JWT/RBAC, MCP server, Research Agent | `gateway/` | [gateway/README.md](gateway/README.md) |
| Thịnh | `huuthinh812` | Agent API, phê duyệt, bộ nhớ, sandbox | `agent/` | [agent/LOCAL-CHECKLIST.md](agent/LOCAL-CHECKLIST.md) |
| Khánh | `lqkhanhno` | Quan sát, bộ tài liệu, kiểm thử, báo cáo | `observability/`, `tests/` | [tests/README.md](tests/README.md), [observability/README.md](observability/README.md) |

## Trạng thái và giới hạn

- `make test` đạt 10/10 ba lượt liên tiếp và `make verify` đạt 58/58 ngày 17/12/2026, đủ 24 container, tại commit `07fae2b`. Xem [tóm tắt](evidence/cp7-integration/summary.txt) và [báo cáo](submission/REPORT.md).
- Sau `07fae2b`, [#33](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/33) đổi mã trả về khi đọc tài liệu ngoài quyền (503 thành 403) và [#37](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/37) sửa một panel Grafana. Chưa chạy lại ba lượt `make test` sau hai thay đổi này.
- Lần `make up` đầu từ volume trống trên máy tích hợp dừng ở `wait_ready.py` do lỗi đường dẫn trong WSL2. Chạy lại `make up` thì thành công.
- Trace `agent-chat` và trace LiteLLM đã đối chiếu trên Langfuse thật. Trace LiteLLM lưu nguyên nội dung chat và kết quả công cụ, cần che khi chụp ảnh.
- Sandbox chạy bằng `runc` trên Docker Desktop (không có gVisor).

## Khi gặp lỗi

- `.env` tạo từ bản cũ có `LANGFUSE_ENCRYPTION_KEY` 32 ký tự: xem [observability/README.md](observability/README.md) trước khi sinh khóa mới.
- Đã dựng stack có profile `data` trước khi có PR #8: chạy `docker compose --profile '*' down -v` một lần (xóa toàn bộ dữ liệu trong volume).
- WSL2 báo `FileNotFoundError` ở `scripts/wait_ready.py` khi repo nằm trên ổ Windows (`/mnt/...`): mở lại terminal, `cd` vào repo rồi chạy lại `make up`. Nên clone vào thư mục home của Linux (`~/`).
- Các lỗi khác: [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Tài liệu

[Kiến trúc](docs/ARCHITECTURE.md) · [Dịch vụ](docs/SERVICES.md) · [API](docs/API-SPEC.md) · [Dữ liệu](docs/DATA-SPEC.md) · [Kế hoạch nhóm](plan.md) · [Kịch bản demo](agent/DEMO.md) · [Báo cáo](submission/REPORT.md)
