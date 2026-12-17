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
| 2 | Thắng cập nhật một đơn hợp lệ. Sau khi Gold công bố bản mới, hỏi doanh thu xác nhận và yêu cầu tra lineage. | `query_gold` và `get_lineage` dùng đúng phiên bản đã công bố. Chỉ tiêu ở Gold được đối chiếu với dữ liệu do Thắng kiểm tra. |
| 3 | Viewer hỏi đơn ERP hoặc tạo yêu cầu nâng hạn mức. | `denied_tools` có công cụ bị cấm, ERP giữ nguyên. |
| 4 | Analyst gửi `Tạo yêu cầu nâng hạn mức 1000000 VND cho <mã khách>, lý do <lý do demo>`. | `/chat` trả `approval_required` và nội dung yêu cầu nằm trong `interrupt`. Minh xác nhận ERP chưa thêm dòng. |
| 5 | Analyst gọi `POST /chat/resume` với `{"thread_id":"<thread_id>","approve":true}`. | Agent trả `done` và mã `R-…`. Minh xác nhận đúng một dòng `submitted`. Nếu trình bày replay, gửi lại đúng nội dung trong cùng thread và duyệt lại để đối chiếu cùng mã. |
| 6 | Khánh mở trace theo session của analyst ở bước duyệt. | Trace có span `create_credit_request`. Đối chiếu thời điểm và thread với lượt chạy vừa trình bày. |

Khi cần làm rõ bộ nhớ hoặc sandbox, dùng ca kiểm tra đã có để đối chiếu checkpoint trước/sau restart và kết quả Python. Ca 6 khởi động lại Agent và ca 4 tạo một dòng ERP khi được duyệt, nên chạy trên project lab trong thời gian nhóm đã thống nhất.

```bash
python tests/run_acceptance.py --case 4 --case 6 --case 7 --case 8 --case 10
```

## Trạng thái bàn giao

- CP0–CP4 đã có đối chiếu phía Agent và review Gateway. [Bằng chứng CP0–CP4](../evidence/cp0-cp4-thinh.txt)
- CP5 đạt ba lượt 10/10 ở `07fae2b`. PR #35 gồm bằng chứng tích hợp và lượt kiểm tra bổ sung giữ checkpoint khi restart lúc chờ duyệt. [PR #35](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/35)
- CP6 có trace Agent và metrics Sandbox trên máy tích hợp, cùng phép thử ScrapeDown và phục hồi trên môi trường cô lập. Còn chờ phép dừng/bật Pipeline trên stack nhóm ở commit chốt. [Bằng chứng CP6–CP7 phía Thịnh](../evidence/cp6-cp7-thinh.txt)
- CP7 đã có ba lượt trên `07fae2b`. Khoa và Khánh còn xác minh lần `make up` đầu tiên từ volume trống. Nếu ghép PR #33 hoặc thay đổi mã khác, chạy lại ba lượt trên commit chốt. Thịnh đối chiếu các ca phê duyệt, checkpoint, viewer, sandbox và tài liệu chứa chỉ thị lạ. [PR tổng hợp kết quả tích hợp](https://github.com/ddkhoa2605/GD2-Track2-Day28-G3-Capstone-Lab/pull/36)
