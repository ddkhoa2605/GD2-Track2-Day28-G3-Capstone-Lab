# Quy tắc nghiệp vụ của nhóm

Áp dụng thống nhất cho Silver SQL, Gold, `serving.account_features`, MCP và câu trả lời của agent.

| Trường | Định nghĩa |
|---|---|
| `confirmed_orders` | Số đơn trong `erp.orders` có `status = 'confirmed'` |
| `confirmed_total_vnd` | Tổng `amount_vnd` của các đơn có `status = 'confirmed'`. Đơn `paid` và `draft` **không** tính |
| `open_credit_requests` | Số dòng `erp.credit_requests` có `status = 'submitted'` |
| `credit_vnd` trong Gold | Hạn mức CRM tại `gold_version`. Giá trị hiện tại đọc từ CRM (`read_crm`) |

Trần hạn mức theo phân khúc: sme 400.000.000, mid 2.000.000.000, enterprise 10.000.000.000 VND. Trần được kiểm ở [data contract](../data/contracts/silver.yaml), không đặt CHECK trong Postgres: CRM có thể nhận giá trị sai, còn Gold thì không công bố giá trị đó.

Câu SQL đối chiếu trên Silver:

```sql
SELECT account_id, count(*) AS confirmed_orders, sum(amount_vnd) AS confirmed_total_vnd
FROM orders WHERE status = 'confirmed' GROUP BY account_id;
```
