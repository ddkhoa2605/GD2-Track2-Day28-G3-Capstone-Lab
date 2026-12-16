"""Thêm biến riêng của observability vào .env, giữ nguyên giá trị đã đặt."""

import argparse
import os
import secrets
import sys
from pathlib import Path

PREFIXES = {
    "REDIS_PASSWORD": "",
    "CLICKHOUSE_PASSWORD": "",
    "GRAFANA_ADMIN_PASSWORD": "",
    "LANGFUSE_NEXTAUTH_SECRET": "",
    "LANGFUSE_SALT": "",
    "LANGFUSE_ENCRYPTION_KEY": "",
    "LANGFUSE_USER_PASSWORD": "",
    "LANGFUSE_PUBLIC_KEY": "pk-lf-",
    "LANGFUSE_SECRET_KEY": "sk-lf-",
}


def extend(path):
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    missing = dict(PREFIXES)
    for index, line in enumerate(lines):
        key, sep, value = line.partition("=")
        key = key.strip()
        if sep and key in missing:
            prefix = missing.pop(key)
            if not value.strip().strip("\"'"):
                lines[index] = key + "=" + prefix + secrets.token_hex(32)
    if missing:
        lines.append("# Observability")
        lines.extend(k + "=" + prefix + secrets.token_hex(32) for k, prefix in missing.items())
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        os.chmod(path, 0o600)
        stream.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=Path(__file__).resolve().parents[2] / ".env")
    args = parser.parse_args()
    if not args.file.name.endswith(".env"):
        parser.error("Chọn tệp riêng có đuôi .env và đã được gitignore")
    extend(args.file)
    print("Đã chuẩn bị các biến observability. Giữ tệp này ở máy cục bộ.")
