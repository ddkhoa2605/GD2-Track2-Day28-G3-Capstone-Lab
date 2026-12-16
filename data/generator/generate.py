"""Sinh dữ liệu CRM/ERP hư cấu, xác định theo seed: cùng seed và cùng --as-of cho cùng bytes.

python data/generator/generate.py --seed 28 --out /tmp/day28   # ghi 3 CSV và in SHA-256
"""
import argparse
import csv
import hashlib
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from random import Random

CAPS = {"sme": 400_000_000, "mid": 2_000_000_000, "enterprise": 10_000_000_000}
MILLION = 1_000_000
REGIONS = ["Đông Bắc Bộ", "Tây Bắc Bộ", "Đồng bằng sông Hồng", "Bắc Trung Bộ",
           "Duyên hải Nam Trung Bộ", "Tây Nguyên", "Đông Nam Bộ", "Đồng bằng sông Cửu Long"]
REGION_WEIGHTS = [8, 5, 25, 9, 13, 7, 22, 11]
FORMS = ["Công ty TNHH", "Công ty Cổ phần", "Công ty TNHH MTV", "Tập đoàn"]
FIELDS = ["Thương mại", "Giáo dục", "Xây dựng", "Dược phẩm", "Logistics", "Công nghệ", "Nội thất",
          "Thực phẩm", "Du lịch", "In ấn", "Tư vấn", "Cơ khí"]
NAMES = ["An Phát", "Bình Minh", "Hoàng Long", "Đại Thành", "Phú Quý", "Thiên Ân", "Minh Khang",
         "Tân Tiến", "Hưng Thịnh", "Việt Hà", "Sao Mai", "Trường Sơn", "Lam Sơn", "Hải Đăng",
         "Đông Á Xanh", "Nam Phong", "Gia Bảo", "Thịnh Vượng", "Phương Nam", "Kim Liên", "Bảo Tín",
         "Thanh Bình", "Vạn Xuân", "Ngọc Lan"]
REASONS = ["Mở rộng chi nhánh, cần thêm máy in", "Trang bị văn phòng mới", "Đơn hàng cuối năm tăng",
           "Thay máy photocopy đã hết khấu hao", "Dự phòng vật tư cho quý sau",
           "Trúng thầu cung cấp thiết bị văn phòng"]
FILES = {
    "accounts": ["id", "display_name", "region", "segment", "status", "credit_vnd", "updated_at"],
    "orders": ["id", "account_id", "amount_vnd", "status", "updated_at"],
    "credit_requests": ["id", "account_id", "requested_vnd", "reason", "status",
                        "idempotency_key", "updated_at"],
}


def generate(seed=28, as_of="2026-12-15", accounts=200, orders=2400, requests=320):
    rng = Random(seed)
    now = datetime.fromisoformat(as_of).replace(tzinfo=timezone.utc)

    def moment(days):
        return (now - timedelta(seconds=rng.randrange(days * 86400))).isoformat()

    companies = rng.sample([f"{form} {field} {name}" for form in FORMS for field in FIELDS
                            for name in NAMES], accounts)
    account_rows = []
    for i, name in enumerate(companies):
        segment = rng.choices(list(CAPS), [60, 30, 10])[0]
        cap = CAPS[segment] // MILLION
        account_rows.append({
            "id": f"C-{1001 + i}", "display_name": name,
            # 8 khách đầu phủ đủ 8 vùng, còn lại phân bố theo trọng số
            "region": REGIONS[i] if i < len(REGIONS) else rng.choices(REGIONS, REGION_WEIGHTS)[0],
            "segment": segment,
            "status": rng.choices(["active", "paused", "pending"], [85, 8, 7])[0],
            "credit_vnd": rng.randint(cap // 10, cap * 9 // 10) * MILLION,
            "updated_at": moment(365),
        })
    # Khách pending chưa phát sinh giao dịch: dùng được cho phép thử xóa mà không vướng khóa ngoại.
    trading = [a for a in account_rows if a["status"] != "pending"]

    order_rows = []
    for i in range(orders):
        account = trading[i] if i < len(trading) else rng.choice(trading)
        top = max(5, account["credit_vnd"] // MILLION // 4)
        order_rows.append({
            "id": f"O-{10001 + i}", "account_id": account["id"],
            "amount_vnd": rng.randint(2, top) * MILLION,
            "status": rng.choices(["draft", "confirmed", "paid"], [20, 40, 40])[0],
            "updated_at": moment(180),
        })

    request_rows = []
    for i in range(requests):
        account = rng.choice(trading)
        top = max(5, account["credit_vnd"] // MILLION // 5)
        request_rows.append({
            "id": f"R-{100001 + i}", "account_id": account["id"],
            "requested_vnd": rng.randint(5, top) * MILLION, "reason": rng.choice(REASONS),
            "status": rng.choices(["submitted", "approved", "rejected"], [30, 45, 25])[0],
            "idempotency_key": f"seed-{seed}-{i + 1:05d}", "updated_at": moment(180),
        })
    return {"accounts": account_rows, "orders": order_rows, "credit_requests": request_rows}


def to_csv(name, rows):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, FILES[name], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def checksums(data):
    return {name: hashlib.sha256(to_csv(name, rows)).hexdigest() for name, rows in data.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=28)
    parser.add_argument("--as-of", default="2026-12-15", help="mốc thời gian cố định của dữ liệu")
    parser.add_argument("--out", type=Path, help="thư mục ghi CSV; bỏ trống thì chỉ in checksum")
    args = parser.parse_args()
    data = generate(args.seed, args.as_of)
    for name, digest in checksums(data).items():
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / f"{name}.csv").write_bytes(to_csv(name, data[name]))
        print(f"{digest}  {name}.csv  {len(data[name])}")


if __name__ == "__main__":
    main()
