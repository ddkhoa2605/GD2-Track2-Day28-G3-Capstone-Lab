-- Schema nguồn (CRM/ERP) và serving trong DB capstone. Chạy lại an toàn.
-- Trần hạn mức theo phân khúc KHÔNG đặt ở đây: data contract phải là nơi phát hiện và chặn publish.
CREATE SCHEMA IF NOT EXISTS crm;
CREATE SCHEMA IF NOT EXISTS erp;
CREATE SCHEMA IF NOT EXISTS serving;

CREATE TABLE IF NOT EXISTS crm.accounts (
    id           text PRIMARY KEY,
    display_name text        NOT NULL,
    region       text        NOT NULL,
    segment      text        NOT NULL CHECK (segment IN ('sme', 'mid', 'enterprise')),
    status       text        NOT NULL CHECK (status IN ('active', 'paused', 'pending')),
    credit_vnd   bigint      NOT NULL CHECK (credit_vnd >= 0),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS erp.orders (
    id         text PRIMARY KEY,
    account_id text        NOT NULL REFERENCES crm.accounts (id),
    amount_vnd bigint      NOT NULL CHECK (amount_vnd >= 0),
    status     text        NOT NULL CHECK (status IN ('draft', 'confirmed', 'paid')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orders_account_idx ON erp.orders (account_id, status);

CREATE TABLE IF NOT EXISTS erp.credit_requests (
    id              text PRIMARY KEY,
    account_id      text        NOT NULL REFERENCES crm.accounts (id),
    requested_vnd   bigint      NOT NULL CHECK (requested_vnd > 0),
    reason          text        NOT NULL,
    status          text        NOT NULL DEFAULT 'submitted'
                    CHECK (status IN ('submitted', 'approved', 'rejected')),
    idempotency_key text        NOT NULL UNIQUE,
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS credit_requests_account_idx ON erp.credit_requests (account_id, status);

-- Bản Gold đã công bố, pipeline (vai trò ingest) ghi ở bước publish.
CREATE TABLE IF NOT EXISTS serving.account_features (
    account_id           text PRIMARY KEY,
    display_name         text        NOT NULL,
    region               text        NOT NULL,
    segment              text        NOT NULL,
    status               text        NOT NULL,
    credit_vnd           bigint      NOT NULL,
    confirmed_orders     bigint      NOT NULL,
    confirmed_total_vnd  bigint      NOT NULL,
    open_credit_requests bigint      NOT NULL,
    gold_version         bigint      NOT NULL,
    published_at         timestamptz NOT NULL
);

-- Sửa tay bằng SQL mà quên updated_at thì vẫn có mốc thời gian đúng.
CREATE OR REPLACE FUNCTION crm.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.updated_at = OLD.updated_at THEN
        NEW.updated_at := now();
    END IF;
    RETURN NEW;
END $$;

CREATE OR REPLACE TRIGGER touch_updated_at BEFORE UPDATE ON crm.accounts
    FOR EACH ROW EXECUTE FUNCTION crm.touch_updated_at();
CREATE OR REPLACE TRIGGER touch_updated_at BEFORE UPDATE ON erp.orders
    FOR EACH ROW EXECUTE FUNCTION crm.touch_updated_at();
CREATE OR REPLACE TRIGGER touch_updated_at BEFORE UPDATE ON erp.credit_requests
    FOR EACH ROW EXECUTE FUNCTION crm.touch_updated_at();
