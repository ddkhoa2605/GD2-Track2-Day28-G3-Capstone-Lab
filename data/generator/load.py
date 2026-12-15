"""Tạo schema, publication, quyền rồi nạp dữ liệu mẫu. Chạy lại không nạp trùng.

--reset xóa dữ liệu nguồn và nạp lại theo seed mới. Dùng DELETE thay vì TRUNCATE vì Debezium mặc định
bỏ qua truncate, khi đó Silver/Gold sẽ giữ lại khách đã mất.
"""
import argparse
import os
from pathlib import Path

import psycopg

from generator.generate import FILES, checksums, generate

TABLES = {"accounts": "crm.accounts", "orders": "erp.orders", "credit_requests": "erp.credit_requests"}
SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=int(os.environ.get("DATA_SEED") or 28))
    parser.add_argument("--as-of", default=os.environ.get("DATA_AS_OF") or "2026-12-15")
    parser.add_argument("--reset", action="store_true", help="xóa CRM/ERP hiện có, kể cả yêu cầu do agent tạo")
    args = parser.parse_args()

    # Thông số kết nối lấy từ PGHOST, PGUSER, PGPASSWORD, PGDATABASE.
    with psycopg.connect() as conn:
        for path in sorted(SQL_DIR.glob("*.sql")):
            conn.execute(path.read_text(encoding="utf-8"))
            print(f"đã áp dụng {path.name}")
        if args.reset:
            for table in reversed(TABLES.values()):
                conn.execute(f"DELETE FROM {table}")
        if conn.execute("SELECT EXISTS (SELECT 1 FROM crm.accounts)").fetchone()[0]:
            print("crm.accounts đã có dữ liệu, giữ nguyên")
            return
        data = generate(args.seed, args.as_of)
        for name, table in TABLES.items():
            columns = FILES[name]
            with conn.cursor().copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
                for row in data[name]:
                    copy.write_row([row[c] for c in columns])
        for name, digest in checksums(data).items():
            print(f"{digest}  {name}  {len(data[name])} dòng")


if __name__ == "__main__":
    main()
