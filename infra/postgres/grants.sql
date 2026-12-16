-- Cấp quyền cần bảng đã tồn tại. Idempotent; chạy lại sau khi data/sql/10-schema.sql tạo bảng
-- (scripts/bootstrap.sh làm việc này). Chạy trong DB capstone bằng vai trò admin.
-- agent_app chỉ INSERT erp.credit_requests (không UPDATE/DELETE): không bao giờ sửa/xóa yêu cầu.
DO $$
BEGIN
  IF to_regclass('erp.credit_requests') IS NOT NULL THEN
    GRANT INSERT ON erp.credit_requests TO agent_app;
  END IF;
  -- Bảng tạo trước khi có default privileges (nếu có) vẫn đủ quyền đọc
  GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp TO cdc, agent_app;
  GRANT SELECT ON ALL TABLES IN SCHEMA serving TO agent_app;
  GRANT ALL    ON ALL TABLES IN SCHEMA serving TO ingest;
END $$;
