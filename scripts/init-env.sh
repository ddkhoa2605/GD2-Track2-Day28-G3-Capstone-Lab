#!/usr/bin/env bash
# Sinh .env từ .env.example: điền giá trị ngẫu nhiên (hex 32 ký tự) cho mọi biến bí mật còn trống.
# Idempotent: không ghi đè giá trị đã có. File ra có quyền 600 và đã nằm trong .gitignore.
# Biến LLM_* không tự sinh: khóa mô hình của nhóm đặt trong .llm.env (xem .llm.env.example).
set -euo pipefail
cd "$(dirname "$0")/.."

SKIP_RE='^(COMPOSE_PROFILES|MINIO_ROOT_USER|LLM_API_KEY|LLM_MODEL)$'

rand() {
  if command -v openssl >/dev/null 2>&1; then openssl rand -hex 16
  else python3 -c 'import secrets; print(secrets.token_hex(16))'; fi
}

[ -f .env ] || cp .env.example .env
tmp="$(mktemp)"
while IFS= read -r line || [ -n "$line" ]; do
  if [[ "$line" =~ ^([A-Z0-9_]+)=(.*)$ ]]; then
    key="${BASH_REMATCH[1]}"; val="${BASH_REMATCH[2]}"
    if [ -z "$val" ] && [[ ! "$key" =~ $SKIP_RE ]]; then line="$key=$(rand)"; fi
  fi
  printf '%s\n' "$line"
done < .env > "$tmp"
mv "$tmp" .env
chmod 600 .env

if [ ! -f .llm.env ]; then
  cp .llm.env.example .llm.env; chmod 600 .llm.env
  echo "Đã tạo .llm.env: hãy điền LLM_API_KEY (khóa nhà cung cấp mô hình của nhóm)."
fi
echo "OK: .env đã sẵn sàng ($(grep -c '=.' .env) biến có giá trị)."
