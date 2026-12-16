#!/bin/sh
# Only ephemeral test data. No host ports, no group services, no paid API calls.
set -eu
cd "$(dirname "$0")/.."
project="minh-test-$(openssl rand -hex 6)"
export LITELLM_KEY_AGENT=""
export LITELLM_MASTER_KEY=""
tmp_prom=""
export TEST_PROMETHEUS=""
export TEST_PROM_DIR="$PWD/../observability/prometheus"
export COMPOSE_PROFILES=gateway
# Exercise the Compose default against the tester's pipeline network alias.
unset PIPELINE_URL
for key in JWT_SECRET APP_DB_PASSWORD TEST_DB_PASSWORD PIPELINE_TOKEN QDRANT_API_KEY \
           APPROVAL_SECRET A2A_TOKEN LITELLM_DB_PASSWORD \
           ANALYST_PASSWORD VIEWER_PASSWORD AGENT_DB_PASSWORD SANDBOX_TOKEN
do
    export "$key=$(openssl rand -hex 32)"
done
for key in LITELLM_KEY_KNOWLEDGE LITELLM_KEY_RESEARCH LITELLM_KEY_PIPELINE; do
    export "$key=sk-$(openssl rand -hex 16)"
done
for flag in "$@"; do
    case "$flag" in
        --proxy)
            COMPOSE_PROFILES="$COMPOSE_PROFILES,proxy"
            LITELLM_MASTER_KEY="sk-$(openssl rand -hex 32)"
            LITELLM_KEY_AGENT="sk-$(openssl rand -hex 16)"
            docker build --quiet --build-context gateway_auth=./auth -t day28-minh-agent:local ../agent/api
            docker run --rm --network none -v "$PWD/../agent/api/test_local.py:/app/test_local.py:ro" \
                day28-minh-agent:local python -m unittest test_local
            ;;
        --prometheus)
            COMPOSE_PROFILES="$COMPOSE_PROFILES,prometheus"
            TEST_PROMETHEUS=1
            ;;
        *) echo "Usage: $0 [--proxy] [--prometheus]" >&2; exit 2 ;;
    esac
done
compose_test() {
    docker compose --env-file /dev/null -p "$project" -f compose.yaml \
        -f tests/compose.test.yaml "$@"
}
docker build --quiet --tag day28-minh-gateway:local .
cleanup() {
    compose_test down --volumes
    if [ -n "${tmp_prom:-}" ]; then
        rm -f "$tmp_prom/prometheus.yml" "$tmp_prom/slo.yaml"
        rmdir "$tmp_prom"
    fi
}
trap cleanup EXIT
if [ -n "$TEST_PROMETHEUS" ] && [ ! -f "$TEST_PROM_DIR/prometheus.yml" ]; then
    tmp_prom=$(mktemp -d)
    TEST_PROM_DIR=$tmp_prom
    chmod 755 "$tmp_prom"
    for file in prometheus.yml slo.yaml; do
        git show "origin/khanh:observability/prometheus/$file" > "$tmp_prom/$file"
    done
    echo "Prometheus config from origin/khanh $(git rev-parse --short origin/khanh)"
fi
compose_test up --no-build --wait --wait-timeout 90
if [ -n "$LITELLM_KEY_AGENT" ]; then
    # Reproduce an existing CP1 deployment where the agent key predates MCP.
    compose_test run --rm --no-deps --entrypoint python bootstrap -c '
import sys
sys.path.insert(0, "/")
import bootstrap
var, alias, models, budget = bootstrap.KEYS[0]
status, _ = bootstrap.call("POST", "/key/generate", {
    "key": bootstrap.env(var), "key_alias": alias, "models": models,
    "max_budget": budget, "metadata": {"service": alias},
})
assert status == 200, status
'
    compose_test run --rm --no-deps bootstrap
    compose_test run --rm --no-deps bootstrap
fi
compose_test run --rm --no-deps --use-aliases tester
