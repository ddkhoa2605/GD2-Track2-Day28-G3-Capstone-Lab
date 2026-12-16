#!/usr/bin/env bash
# Bước hậu khởi động của `make up`, chạy SAU khi compose up và wait_ready.py đã chờ xong.
# Idempotent: chạy lại bao nhiêu lần cũng không nạp trùng hay đổi dữ liệu.
#
# Thứ tự tổng thể: DB/vai trò (init Postgres) -> schema + publication + seed + connector
# (compose của Thắng: data-init, register-cdc, chạy trước nhờ depends_on) -> bước dưới đây:
#   1. quyền cần bảng đã tồn tại   (infra/postgres/grants.sql)
#   2. connector Debezium RUNNING  (chỉ kiểm, không đăng ký lại)
#   3. bucket MinIO                (infra/minio/init-buckets.sh)
#   4. virtual key LiteLLM         (infra/litellm/bootstrap.py)
#   5. image cho sandbox           (tải python:3.12-slim nếu máy chưa có)
# Bước nào mà service chưa chạy (profile chưa bật) hoặc file chưa có thì báo "bỏ qua", không lỗi.
# Thoát 1 nếu một bước ĐÃ áp dụng bị lỗi.
set -uo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-python3}"
rc=0

running() { docker compose ps --services --status running 2>/dev/null | grep -qx "$1"; }
say() { printf '[%s] %s\n' "$1" "$2"; }
step() {  # step <tên> <service> <lệnh...>
  local name="$1" svc="$2"; shift 2
  if ! running "$svc"; then say "bỏ qua" "$name ($svc chưa chạy)"; return; fi
  if "$@"; then say "xong" "$name"; else say "LỖI" "$name"; rc=1; fi
}

grants() {
  [ -f infra/postgres/grants.sql ] || { say "bỏ qua" "grants.sql chưa có"; return 0; }
  docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -q -U postgres -d capstone < infra/postgres/grants.sql
}

connector() {
  # Kiểm connector và task RUNNING qua cổng host của connect (28115); không đăng ký lại (register-cdc lo việc đó)
  local out
  for _ in $(seq 1 30); do
    out="$(curl -fsS "http://127.0.0.1:28115/connectors/vin-day28/status" 2>/dev/null || true)"
    if [ "$(grep -o '"state":"RUNNING"' <<<"$out" | wc -l)" -ge 2 ]; then return 0; fi
    sleep 2
  done
  echo "connector vin-day28 chưa RUNNING: ${out:-không phản hồi}" >&2
  return 1
}

sandbox_image() {
  # sandbox-runner tạo container chạy mã từ image này và không tự tải: thiếu image thì run_python trả 503
  local image=python:3.12-slim   # phải khớp IMAGE trong agent/sandbox/runner.py
  docker image inspect "$image" >/dev/null 2>&1 || docker pull -q "$image"
}

step "quyền Postgres (grants.sql)" postgres grants
step "connector Debezium RUNNING"  connect  connector
step "bucket MinIO"                minio    bash infra/minio/init-buckets.sh
step "virtual key LiteLLM"         litellm  "$PY" infra/litellm/bootstrap.py
step "image python cho sandbox"   sandbox-runner sandbox_image
exit "$rc"
