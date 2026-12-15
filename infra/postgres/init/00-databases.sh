#!/usr/bin/env bash
# Khởi tạo Postgres (chỉ chạy khi volume rỗng: đổi schema = migration hoặc xóa volume).
# Tạo DB capstone/airflow/litellm/langfuse/agent, vai trò tối thiểu quyền (docs/SERVICES.md),
# extension vector, schema crm/erp/serving. Mật khẩu lấy từ biến môi trường của container.
set -euo pipefail

: "${CDC_PASSWORD:?}" "${INGEST_DB_PASSWORD:?}" "${APP_DB_PASSWORD:?}" "${AIRFLOW_DB_PASSWORD:?}"
: "${LITELLM_DB_PASSWORD:?}" "${LANGFUSE_DB_PASSWORD:?}" "${AGENT_DB_PASSWORD:?}"

psql_admin() { psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" "$@"; }

# --- Vai trò (mật khẩu là hex nên an toàn khi đặt trong dấu nháy đơn) ---
psql_admin --dbname postgres <<SQL
CREATE ROLE cdc         LOGIN REPLICATION PASSWORD '${CDC_PASSWORD}';
CREATE ROLE ingest      LOGIN PASSWORD '${INGEST_DB_PASSWORD}';
CREATE ROLE agent_app   LOGIN PASSWORD '${APP_DB_PASSWORD}';
CREATE ROLE airflow     LOGIN PASSWORD '${AIRFLOW_DB_PASSWORD}';
CREATE ROLE litellm     LOGIN PASSWORD '${LITELLM_DB_PASSWORD}';
CREATE ROLE langfuse    LOGIN PASSWORD '${LANGFUSE_DB_PASSWORD}';
CREATE ROLE agent_state LOGIN PASSWORD '${AGENT_DB_PASSWORD}';

CREATE DATABASE capstone;
CREATE DATABASE airflow  OWNER airflow;
CREATE DATABASE litellm  OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent    OWNER agent_state;

-- Không cho vai trò lạ vào DB nghiệp vụ ngoài những ai được cấp tường minh
REVOKE ALL ON DATABASE capstone FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;
SQL

# --- capstone: extension, schema, quyền mặc định cho bảng do admin tạo sau này ---
psql_admin --dbname capstone <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

-- cdc: đọc nguồn để Debezium snapshot/theo dõi (publication do data/sql/20-publication.sql tạo)
GRANT USAGE ON SCHEMA crm, erp TO cdc;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA crm GRANT SELECT ON TABLES TO cdc;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA erp GRANT SELECT ON TABLES TO cdc;

-- ingest: pipeline ghi serving.*
GRANT USAGE, CREATE ON SCHEMA serving TO ingest;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA serving GRANT ALL ON TABLES TO ingest;

-- agent_app: chỉ đọc CRM/ERP/serving; quyền INSERT erp.credit_requests cấp riêng bằng
-- infra/postgres/grants.sql sau khi bảng tồn tại (default privileges không cấp theo từng bảng)
GRANT USAGE ON SCHEMA crm, erp, serving TO agent_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA crm     GRANT SELECT ON TABLES TO agent_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA erp     GRANT SELECT ON TABLES TO agent_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA serving GRANT SELECT ON TABLES TO agent_app;
SQL
echo "00-databases: xong (5 DB, 7 vai trò, vector, schema crm/erp/serving)"
