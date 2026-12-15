#!/bin/sh
# Only ephemeral test data. No host ports, no group services, no paid API calls.
set -eu
cd "$(dirname "$0")/.."
project="minh-test-$(openssl rand -hex 6)"
export TEST_PROXY_KEY=""
export COMPOSE_PROFILES=gateway
if [ "${1:-}" = "--proxy" ]; then
    export COMPOSE_PROFILES=gateway,proxy
    TEST_PROXY_KEY="sk-$(openssl rand -hex 32)"
fi
for key in JWT_SECRET APP_DB_PASSWORD TEST_DB_PASSWORD PIPELINE_TOKEN QDRANT_API_KEY \
           METRICS_TOKEN A2A_TOKEN KNOWLEDGE_LITELLM_KEY RESEARCH_LITELLM_KEY
do
    export "$key=$(openssl rand -hex 32)"
done
compose_test() {
    docker compose --env-file /dev/null -p "$project" -f compose.yaml \
        -f tests/compose.test.yaml "$@"
}
docker build --quiet --tag day28-minh-gateway:local .
trap 'compose_test down --volumes' EXIT
compose_test up --no-build --wait --wait-timeout 90
compose_test run --rm --no-deps --use-aliases tester
