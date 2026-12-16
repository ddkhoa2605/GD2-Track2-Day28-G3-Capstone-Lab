-- Publication cho Debezium. FULL để sự kiện update/delete có đủ ảnh "before".
ALTER TABLE crm.accounts        REPLICA IDENTITY FULL;
ALTER TABLE erp.orders          REPLICA IDENTITY FULL;
ALTER TABLE erp.credit_requests REPLICA IDENTITY FULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_publication WHERE pubname = 'day28_publication') THEN
        CREATE PUBLICATION day28_publication;
    END IF;
END $$;
ALTER PUBLICATION day28_publication SET TABLE crm.accounts, erp.orders, erp.credit_requests;
