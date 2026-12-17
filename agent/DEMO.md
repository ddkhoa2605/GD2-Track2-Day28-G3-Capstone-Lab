# Bàn giao và demo phần Agent

Thịnh trình bày phần chat, checkpoint và phê duyệt. Minh đối chiếu quyền MCP và bản ghi ERP. Thắng chọn khách và đơn từ dữ liệu seed, kiểm tra bản Gold đã công bố. Khánh mở trace cùng lượt chat. Khoa điều phối stack và commit dùng để demo.

## Chuẩn bị trên máy tích hợp

- [ ] Xác nhận commit đang demo, tất cả target cần thiết UP và `AGENT_LOCAL_DEMO=0`. Chọn một khách đang hoạt động có đơn hàng và có số liệu Gold. Ghi mã khách, hạn mức và `gold_version` để đối chiếu.
- [ ] Chuẩn bị phiên viewer và analyst riêng. Dùng dữ liệu lab và lý do demo riêng để tìm bản ghi ERP. Chỉ hiển thị câu trả lời, trạng thái, tên tool và mã yêu cầu trên màn hình dùng chung.
- [ ] Khánh mở Langfuse và chuẩn bị lọc trace `agent-chat` bằng session `<user>:<thread_id>`.

## Các bước Thịnh trình bày

| Bước | Thao tác | Điều cần cho thấy |
|---|---|---|
| 1 | Viewer hỏi hạn mức của khách đã chọn. | `/chat` trả `done`, có `read_crm`, tên và hạn mức khớp CRM. Giữ `thread_id` để hỏi tiếp. |
| 2 | Thắng giảm hạn mức của khách trong CRM và tăng một đơn `confirmed`, rồi chờ Gold công bố (khoảng 1 phút). Viewer hỏi lại hạn mức, hỏi doanh thu xác nhận và yêu cầu tra lineage. Lệnh ở [mục dưới](#lệnh-cho-bước-2-thắng). | `read_crm` trả hạn mức mới. `gold_version` tăng. `query_gold` và `get_lineage` dùng đúng phiên bản vừa công bố, doanh thu khớp số Thắng đọc từ nguồn. |
| 3 | Viewer hỏi đơn ERP hoặc tạo yêu cầu nâng hạn mức. | `denied_tools` có công cụ bị cấm, ERP giữ nguyên. |
| 4 | Analyst gửi `Tạo yêu cầu nâng hạn mức 1000000 VND cho <mã khách>, lý do <lý do demo>`. | `/chat` trả `approval_required` và nội dung yêu cầu nằm trong `interrupt`. Minh xác nhận ERP chưa thêm dòng. |
| 5 | Analyst gọi `POST /chat/resume` với `{"thread_id":"<thread_id>","approve":true}`. | Agent trả `done` và mã `R-…`. Minh xác nhận đúng một dòng `submitted`. Nếu trình bày replay, gửi lại đúng nội dung trong cùng thread và duyệt lại để đối chiếu cùng mã. |
| 6 | Khánh mở trace theo session của analyst ở bước duyệt. | Trace có span `create_credit_request`. Đối chiếu thời điểm và thread với lượt chạy vừa trình bày. |

## Lệnh cho bước 2 (Thắng)

Chạy trong Bash ở gốc repo, trên đúng project đang demo. [demo.sh](../data/checks/demo.sh) sửa CRM và ERP thật của stack, nên chỉ dùng trên máy lab.

```bash
source data/checks/demo.sh
demo_chon              # gợi ý khách: mã, tên, phân khúc, hạn mức, số đơn confirmed, tổng
demo_xem C-1001        # ghi lại hạn mức, doanh thu và gold_version trước khi đổi
demo_crm C-1001        # giảm hạn mức 1.000.000 VND trong CRM
demo_don C-1001        # tăng đơn confirmed đầu tiên 3.000.000 VND
demo_cho C-1001        # chờ Gold khớp nguồn, rồi in số liệu và gold_version mới
```

Sau demo, trả dữ liệu về như cũ:

```bash
demo_crm C-1001 1000000; demo_don C-1001 -3000000; demo_cho C-1001
```

- Gold chỉ cộng đơn `confirmed`. Sửa đơn `draft` hoặc `paid` thì doanh thu không đổi.
- Giảm hạn mức thay vì tăng. Vượt trần phân khúc thì contract chặn công bố và Gold giữ phiên bản cũ.
- CRM đổi ngay, Gold chậm khoảng 1 phút. Nếu hỏi agent trước khi `demo_cho` xong, hai số khác nhau là đúng thiết kế.

Khi cần làm rõ bộ nhớ hoặc sandbox, dùng ca kiểm tra đã có để đối chiếu checkpoint trước/sau restart và kết quả Python. Ca 6 khởi động lại Agent và ca 4 tạo một dòng ERP khi được duyệt, nên chạy trên project lab trong thời gian nhóm đã thống nhất.

```bash
python tests/run_acceptance.py --case 4 --case 6 --case 7 --case 8 --case 10
```

## Trạng thái bàn giao

- CP0–CP4 đã có đối chiếu phía Agent và review Gateway. [Bằng chứng CP0–CP4](../evidence/cp0-cp4-thinh.txt)
- CP5 đạt ba lượt 10/10 ở `07fae2b`. PR #35 gồm bằng chứng tích hợp và lượt kiểm tra bổ sung giữ checkpoint khi restart lúc chờ duyệt. [PR #35](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/35)
- CP6 có trace Agent và metrics Sandbox trên máy tích hợp, cùng phép thử ScrapeDown và phục hồi trên môi trường cô lập. Phép dừng/bật Pipeline tại `efe7430` nằm ở [bằng chứng của Thắng](../evidence/cp3-cp6-efe7430.txt). [Bằng chứng CP6–CP7 phía Thịnh](../evidence/cp6-cp7-thinh.txt)
- [CP7 trên `eb84840`](../evidence/cp7-integration/eb84840/summary.txt) khởi động ngay lần đầu trên project mới trong Ubuntu sau khi giải phóng dải mạng Docker. Sau #33 và #37, `make verify` đạt 58/58 và ba lượt `make test` liên tiếp đều đạt 10/10. Thịnh đối chiếu các ca phê duyệt, checkpoint, viewer, sandbox và tài liệu chứa chỉ thị lạ. [Kết quả trước trên `07fae2b`](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/36)
