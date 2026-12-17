# Nạp bằng: source data/checks/demo.sh   (Bash, đứng ở gốc repo, stack đang chạy)
# Các lệnh cho phần demo dữ liệu. Chỉ dùng trên máy lab: demo_crm và demo_don sửa CRM/ERP thật của stack.
# Không đặt set -e ở đây vì file được nạp vào shell đang dùng.

_sql() { docker compose exec -T postgres psql -U postgres -d capstone -XqAt -F ' | ' -v ON_ERROR_STOP=1 -c "$1"; }
_ma() { [[ "${1:-}" =~ ^C-[0-9]+$ ]] || { echo "Cần mã khách, ví dụ C-1001" >&2; return 1; }; }

# Khách đang hoạt động, có đơn confirmed, hạn mức đủ để giảm 1 triệu
demo_chon() {
  _sql "SELECT a.id, a.display_name, a.segment, a.credit_vnd, count(*) AS don_confirmed, sum(o.amount_vnd)
        FROM crm.accounts a JOIN erp.orders o ON o.account_id = a.id AND o.status = 'confirmed'
        WHERE a.status = 'active' AND a.credit_vnd > 1000000 GROUP BY a.id ORDER BY a.id LIMIT 5"
}

# So nguồn với Gold đã công bố của một khách
demo_xem() {
  _ma "${1:-}" || return 1
  echo "CRM  hạn mức:              $(_sql "SELECT credit_vnd FROM crm.accounts WHERE id = '$1'")"
  echo "ERP  tổng đơn confirmed:   $(_sql "SELECT coalesce(sum(amount_vnd), 0) FROM erp.orders WHERE account_id = '$1' AND status = 'confirmed'")"
  echo "Gold hạn mức | tổng | version | công bố: $(_sql "SELECT credit_vnd, confirmed_total_vnd, gold_version, published_at FROM serving.account_features WHERE account_id = '$1'")"
}

# Đổi hạn mức trong CRM. Mặc định giảm 1 triệu; không tăng vượt trần phân khúc vì contract sẽ chặn công bố.
demo_crm() {
  _ma "${1:-}" || return 1
  local d="${2:--1000000}"; [[ "$d" =~ ^-?[0-9]+$ ]] || { echo "Số tiền phải là số nguyên" >&2; return 1; }
  _sql "UPDATE crm.accounts SET credit_vnd = credit_vnd + ($d) WHERE id = '$1' RETURNING id, credit_vnd"
}

# Đổi đơn confirmed đầu tiên của khách. Mặc định tăng 3 triệu. Đơn draft/paid không tính vào doanh thu Gold.
demo_don() {
  _ma "${1:-}" || return 1
  local d="${2:-3000000}"; [[ "$d" =~ ^-?[0-9]+$ ]] || { echo "Số tiền phải là số nguyên" >&2; return 1; }
  _sql "UPDATE erp.orders SET amount_vnd = amount_vnd + ($d) WHERE id = (SELECT id FROM erp.orders
        WHERE account_id = '$1' AND status = 'confirmed' ORDER BY id LIMIT 1) RETURNING id, status, amount_vnd"
}

# Chờ Gold của khách khớp nguồn, tối đa 180 giây
demo_cho() {
  _ma "${1:-}" || return 1
  local t0=$SECONDS khop
  while (( SECONDS - t0 < 180 )); do
    khop="$(_sql "SELECT count(*) FROM crm.accounts a JOIN serving.account_features f ON f.account_id = a.id
      WHERE a.id = '$1' AND f.credit_vnd = a.credit_vnd AND f.confirmed_total_vnd =
      (SELECT coalesce(sum(amount_vnd), 0) FROM erp.orders o WHERE o.account_id = a.id AND o.status = 'confirmed')")"
    [ "$khop" = 1 ] && { echo "Gold đã khớp nguồn sau $((SECONDS - t0)) giây"; demo_xem "$1"; return 0; }
    sleep 3
  done
  echo "Quá 180 giây Gold chưa khớp. Xem DAG cdc_pipeline ở http://127.0.0.1:28102" >&2; return 1
}
