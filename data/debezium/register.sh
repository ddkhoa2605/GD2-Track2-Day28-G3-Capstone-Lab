#!/usr/bin/env bash
# Đăng ký connector (PUT nên chạy lại an toàn), chờ connector và task RUNNING rồi thoát 0.
set -euo pipefail
URL="${CONNECT_URL:-http://connect:8083}/connectors/vin-day28"

curl -fsS -o /dev/null -X PUT -H 'Content-Type: application/json' \
  --retry 10 --retry-delay 3 --retry-all-errors \
  --data @/debezium/connector.json "$URL/config"

status=""
for _ in $(seq 1 60); do
  status="$(curl -fsS "$URL/status" 2>/dev/null || true)"
  case "$status" in
    *'"state":"FAILED"'*)
      # Lỗi tạm thời (Postgres vừa khởi động lại): cho connector thử lại.
      curl -fsS -o /dev/null -X POST "$URL/restart?includeTasks=true&onlyFailed=true" || true ;;
  esac
  # 2 lần RUNNING = connector và task duy nhất
  if [ "$(grep -o '"state":"RUNNING"' <<<"$status" | wc -l)" -ge 2 ]; then
    echo "connector vin-day28 RUNNING"; exit 0
  fi
  sleep 2
done
echo "connector chưa RUNNING: $status" >&2
exit 1
