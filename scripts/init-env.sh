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
# Bổ sung biến mới của .env.example vào .env đã có (không đổi giá trị cũ)
while IFS= read -r l || [ -n "$l" ]; do
  l="${l%$'\r'}"
  [[ "$l" =~ ^([A-Z0-9_]+)= ]] && ! grep -q "^${BASH_REMATCH[1]}=" .env && printf '%s\n' "$l" >> .env
done < .env.example
tmp="$(mktemp)"
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"
  if [[ "$line" =~ ^([A-Z0-9_]+)=(.*)$ ]]; then
    key="${BASH_REMATCH[1]}"; val="${BASH_REMATCH[2]}"
    if [ -z "$val" ] && [[ ! "$key" =~ $SKIP_RE ]]; then
      case "$key" in
        LITELLM_KEY_*) line="$key=sk-$(rand)" ;;
        LANGFUSE_ENCRYPTION_KEY) line="$key=$(rand)$(rand)" ;;
        LANGFUSE_PUBLIC_KEY) line="$key=pk-lf-$(rand)" ;;
        LANGFUSE_SECRET_KEY) line="$key=sk-lf-$(rand)" ;;
        *) line="$key=$(rand)" ;;
      esac
    fi
  fi
  printf '%s\n' "$line"
done < .env > "$tmp"
mv "$tmp" .env
chmod 600 .env

# .env cũ có thể giữ khóa 32 ký tự; Langfuse cần 64 ký tự hex. Không tự thay: đổi khóa làm mất dữ liệu đã mã hóa.
enc="$(sed -n 's/^LANGFUSE_ENCRYPTION_KEY=//p' .env | head -n1)"
if [[ -n "$enc" && ! "$enc" =~ ^[0-9a-fA-F]{64}$ ]]; then
  echo "LANGFUSE_ENCRYPTION_KEY trong .env dài ${#enc} ký tự, Langfuse cần đúng 64 ký tự hex." >&2
  echo "Chưa có dữ liệu Langfuse: để trống biến này rồi chạy lại. Đã có dữ liệu: xem observability/README.md." >&2
  # chỉ chặn khi đang bật observability, để người chạy core/agents không bị kẹt
  [[ "${COMPOSE_PROFILES:-}" =~ (^|,)(observability|\*)(,|$) ]] && exit 1
fi

if [ ! -f .llm.env ]; then
  cp .llm.env.example .llm.env; chmod 600 .llm.env
  echo "Đã tạo .llm.env: hãy điền LLM_API_KEY (khóa nhà cung cấp mô hình của nhóm)."
fi
echo "OK: .env đã sẵn sàng ($(grep -c '=.' .env) biến có giá trị)."
