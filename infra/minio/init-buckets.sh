#!/usr/bin/env bash
# Tạo 3 bucket (lake, artifacts, langfuse). Idempotent. Dùng `mc` có sẵn trong container minio
# (không thêm container riêng để giữ đúng 22 dịch vụ). Chạy ở gốc repo: bash infra/minio/init-buckets.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
docker compose exec -T minio sh -c '
  set -e
  mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null
  for b in lake artifacts langfuse; do mc mb --ignore-existing "local/$b"; done
  mc ls local
'
