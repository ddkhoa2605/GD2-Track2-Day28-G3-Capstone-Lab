# Chạy lại các phép thử CP5 cô lập

Các báo cáo JSON trong thư mục này thuộc lượt thử tại `07fae2b`. Agent chạy qua HTTP với PostgreSQL và MCP thật. Relay chuyển HTTP tới model và các MCP cục bộ. Lượt này dùng bộ `Cases` của repo. Kết quả CP5 đầy đủ, gồm trace Langfuse, nằm trong [bằng chứng tích hợp](../cp5-agent.txt).

| Tệp | Phạm vi |
|---|---|
| `cp5-local-result.json` | Ca 8 và 10 đạt. Giữ các lỗi kết nối PostgreSQL bất đồng bộ trên Windows của lượt đầu. |
| `cp5-local-20261217T103810Z.json` | Ca 1, 4, 6 và 7 đạt sau khi dùng selector event loop trên Windows. Ca 4 thêm một dòng ERP. |
| `cp5-local-20261217T104121Z.json` | Ca 2 đạt với pipeline và lake cục bộ. |
| `cp5-local-20261217T122902Z.json` | Ca 4 bổ sung. Restart lúc chờ duyệt giữ checkpoint và lần duyệt lại giữ cùng mã yêu cầu. |

Từ gốc repo, dùng PowerShell, Python 3.11 trở lên và Docker Linux containers. Các lệnh cài đặt dưới đây áp dụng cho venv mới. Docker dùng cổng loopback ngẫu nhiên và container tạm của lượt thử.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r agent/api/requirements.txt -r agent/sandbox/requirements.txt ./gateway/auth
.\.venv\Scripts\python.exe -m pip install duckdb==2.0.1 deltalake==1.7.0 pyarrow==26.0.1 confluent-kafka==2.16.2 PyYAML==6.0.5
docker pull python:3.12-slim
.\evidence\cp5-local\run.ps1 -Cases 4 -RestartPending
```

Ca 4 dùng mẫu lệnh tường minh và chạy độc lập không cần key model. Tùy chọn `-RestartPending` khởi động lại Agent sau khi chờ duyệt và trước khi analyst gửi quyết định. Báo cáo mới trong `.work/cp5-local-*.json` ghi checkpoint đã khôi phục và mã yêu cầu trong cả hai lần duyệt. Lượt thử chỉ ghi vào ERP tạm.

Chọn thêm `-Cases '1,2,6,7,8'` khi có model nhóm. Với OpenAI, relay lấy tên model từ `.env` và key từ `.llm.env`. Với Ollama trên localhost, đặt `CP5_OLLAMA_MODEL` theo tên do `ollama list` hiển thị. Harness chỉ chạy ca 10 qua Ollama cục bộ. Harness không nạp cả kho tài liệu hoặc gửi tài liệu đi tạo embedding.
