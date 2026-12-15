# Makefile bắt buộc theo docs/SERVICES.md: models | up | test | verify | stop | status
# Chạy trong WSL2/Linux/macOS (cần Docker Compose v2.20+, Python 3.11+).
# Mặc định bật đủ mọi profile; dev có thể ghi đè: COMPOSE_PROFILES=core,models make up
export COMPOSE_PROFILES ?= core,models,data,gateway,agents,observability
PY ?= python3

.PHONY: models up test verify stop status env

env:                       ## sinh .env (secret ngẫu nhiên) và .llm.env nếu chưa có
	@bash scripts/init-env.sh

models:                    ## tải mô hình embedding vào ./models (một lần)
	@test -f infra/embedding/download_model.py || { echo "THIẾU infra/embedding/download_model.py (Khoa, N1 17h)"; exit 1; }
	$(PY) infra/embedding/download_model.py

up: env                    ## dựng toàn bộ, chờ sẵn sàng; chạy lại an toàn (không xóa volume)
	docker compose up -d --build
	$(PY) scripts/wait_ready.py
	@if docker compose ps --services --status running | grep -qx minio; then bash infra/minio/init-buckets.sh; fi
	@if docker compose ps --services --status running | grep -qx litellm; then $(PY) infra/litellm/bootstrap.py; fi
	@if docker compose ps --services --status running | grep -qx airflow-scheduler; then $(PY) data/checks/wait_data.py; fi

status:                    ## trạng thái container
	docker compose ps -a

verify:                    ## kiểm từng chặng CP1..CP6
	@test -f scripts/verify.py || { echo "THIẾU scripts/verify.py (Khoa, N2 17h)"; exit 1; }
	$(PY) scripts/verify.py

test:                      ## bộ chấp nhận 10 case; giữ mã lỗi của runner
	@test -f tests/run_acceptance.py || { echo "THIẾU tests/run_acceptance.py (Khánh, N1 11h)"; exit 1; }
	$(PY) tests/run_acceptance.py

stop:                      ## dừng container, giữ dữ liệu (không dùng -v)
	docker compose stop
