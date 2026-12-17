# CP4 ngày 17/12/2026 tại `1516641`

Minh chạy [capture.py](capture.py) từ 16:59:02 đến 16:59:08 (UTC+7) trên commit `15166417afa5d4a3ed503431614e75018bb36697`. [run-cp4.txt](run-cp4.txt) giữ nguyên stdout của script. [Bảng kết quả](../cp4-gateway.txt) là bản trình bày lại để đọc nhanh. Script in các mã HTTP, trường kết quả và số đo cần đối chiếu, không in header xác thực hay toàn bộ nội dung HTTP.

```sh
# Từ thư mục gốc của repo
shasum -a 256 evidence/cp4-1516641/run-cp4.txt
# 6dff4ddabc51778fb11c2f5a4930d12226ecb1450dcb29631a285f74c327ad34
```

| Tệp | Vai trò trong lần chạy |
|---|---|
| [seed.py](seed.py), [docs4.py](docs4.py) | Nạp dữ liệu seed 28 vào PostgreSQL, chạy Bronze, Silver, kiểm tra hợp đồng và đưa 45 tài liệu vào Qdrant. |
| [config.yaml](config.yaml) | Cấu hình LiteLLM riêng của lần đo. Cả hai alias đều gọi Ollama cục bộ. Giá tham chiếu trong YAML phục vụ cơ chế ngân sách của proxy. |
| [read4.py](read4.py) | Đăng nhập, liệt kê công cụ qua LiteLLM và đối chiếu backend với từng MCP server. |
| [write4.py](write4.py) | Tính khóa từ yêu cầu, gọi hai lượt phê duyệt, so sánh dòng ERP, metric và mã HTTP trong log LiteLLM. |
| [a2a.py](a2a.py) | Gọi Research Agent khi thiếu và có token, kiểm tra nguồn trích dẫn và bộ đếm theo trạng thái. |
| [capture.py](capture.py) | Chạy các phép thử, kiểm tra thêm A2A qua Agent API và ghi kết quả ra stdout. |

**Cách đọc mã 503.** Ở commit này, viewer tra `DOC-CREDIT-05` nhận 503 từ Agent và HTTP 200 kèm `isError=true` từ MCP Knowledge. Script gốc kiểm tra nội dung bị ẩn và chấp nhận 403, 404 hoặc 503 ở bước này. Dòng diễn giải cuối phần đọc được viết cố định cho lần đo cũ. Để kiểm tra bản sửa quyền, xem [test hồi quy trong PR #33](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/33).

## Chạy lại trên bản sao riêng

Cần Bash hoặc zsh, Python 3.12, Git, Docker Desktop và Ollama chạy ở cổng 11434. Máy đo dùng `qwen3:1.7b` (`8f68893c685c`) và `embeddinggemma:latest` (`85462619ee72`). Kiểm tra bằng `ollama list`. Container LiteLLM phải truy cập được `host.docker.internal:11434`. Giữ trống các cổng host dùng bởi tám dịch vụ. Dùng môi trường shell sạch và giữ nguyên biến project giữa các bước.

Lệnh dưới đây tạo bản sao tạm từ repo đã có đủ lịch sử. Chỉ chạy với cơ sở dữ liệu thử mới vì script nạp dữ liệu và ghi một yêu cầu ERP. Không dùng khóa của nhóm. Giá trị `ollama` trong `.llm.env` là chuỗi mẫu cho API cục bộ.

```bash
archive="$PWD/evidence/cp4-1516641"
mkdir -p .work
tmp=$(mktemp -d .work/cp4verify.XXXXXX)
git clone -q --local --no-hardlinks --no-checkout . "$tmp/lab"
cd "$tmp/lab" || exit 1
git switch --detach 15166417afa5d4a3ed503431614e75018bb36697
export COMPOSE_PROJECT_NAME="cp4-minh-$(openssl rand -hex 5)"
export COMPOSE_PROFILES=core,models,gateway,agents
cp "$archive"/{capture,read4,write4,a2a,seed,docs4}.py .
cp "$archive/config.yaml" infra/litellm/config.yaml
make env
python3.12 - <<'PY'
from pathlib import Path
p = Path(".env")
p.write_text(p.read_text().replace("LLM_MODEL=openai/gpt-4o-mini", "LLM_MODEL=openai/qwen3:1.7b"))
Path(".llm.env").write_text("LLM_API_KEY=ollama\n")
PY
python3.12 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -q -r gateway/requirements-dev.txt -e ./gateway/auth
python3.12 -m venv .cp4-data
.cp4-data/bin/python -m pip install --disable-pip-version-check -q --only-binary=:all: -r data/pipeline/requirements.txt
docker compose up -d --no-deps --wait --wait-timeout 90 postgres qdrant
```

<details>
<summary>Khắc phục riêng khi Docker Desktop chặn script khởi tạo PostgreSQL (exit 126)</summary>

Ở lần chạy gốc, Docker báo `00-databases.sh: /usr/bin/env: bad interpreter: Permission denied`. Nếu gặp đúng lỗi này trên volume mới, khởi động lại PostgreSQL và kiểm tra trạng thái ban đầu.

```bash
docker compose up -d --no-deps --wait --wait-timeout 90 postgres
docker compose exec -T postgres psql -XAt -U postgres -d postgres -c "SELECT datname FROM pg_database WHERE NOT datistemplate ORDER BY 1;"
docker compose exec -T postgres psql -XAt -U postgres -d postgres -c "SELECT rolname FROM pg_roles WHERE rolname NOT LIKE 'pg_%';"
```

Chỉ khi cả hai truy vấn đều trả duy nhất `postgres`, chạy script của repo qua stdin một lần. Bỏ qua bước này nếu quá trình khởi tạo đã thành công.

```bash
docker compose exec -T postgres bash -s < infra/postgres/init/00-databases.sh
```

</details>

Sau khi PostgreSQL và Qdrant sẵn sàng, dựng các dịch vụ còn lại và kiểm tra dữ liệu. Dừng khi có lệnh lỗi. Hai lệnh trước `capture.py` là bước kiểm tra trước khi đo. Lượt A2A thành công ở đây giải thích vì sao bộ đếm `completed` bắt đầu ở 1.

```bash
docker compose up -d --no-deps --wait --wait-timeout 160 --build \
  mcp-data mcp-actions mcp-knowledge research-agent agent-api litellm
.venv/bin/python infra/litellm/bootstrap.py
.cp4-data/bin/python seed.py
.cp4-data/bin/python docs4.py
.venv/bin/python a2a.py
.venv/bin/python -u read4.py
.venv/bin/python -u capture.py > run-cp4.txt
cat run-cp4.txt
```

Lượt mới tạo tệp trong bản sao tạm. Thời gian, thread, khóa, mã yêu cầu, mã tác vụ và câu trả lời có thể khác. Đối chiếu 8 công cụ, mã phản hồi, số dòng ERP 320 → 321 → 321 và bộ đếm A2A 1 → 1 → 2 → 3. Nếu cần giữ kết quả mới, lưu riêng tệp stdout trước khi dọn bản sao.

Dừng đúng project thử vừa tạo và xóa volume của project này. Bản sao tạm chứa `.env` và `.llm.env` nên cần xóa sau khi đối chiếu.

```bash
case "$COMPOSE_PROJECT_NAME" in
  cp4-minh-*) docker compose down --volumes ;;
esac
```
