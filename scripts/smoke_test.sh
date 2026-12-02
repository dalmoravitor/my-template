#!/usr/bin/env bash
# Smoke test contra uma instância no ar (local, Docker ou Railway).
#
#   API_KEY=... ./scripts/smoke_test.sh https://seu-app.up.railway.app
#
# Verifica: /health, /ready, autenticação, /llm/extract, upload de CSV, treino e previsão.
# Usa o CSV sintético do repositório (scripts/sample_data.csv). Requer curl e python3.
# Atenção: /llm/extract chama o provider configurado (gasta alguns tokens se for real).
set -euo pipefail

BASE_URL="${1:-${BASE_URL:-http://localhost:8000}}"
BASE_URL="${BASE_URL%/}"
API_KEY="${API_KEY:-}"
CSV="$(dirname "$0")/sample_data.csv"
PASS=0

ok()   { echo "  ok   $1"; PASS=$((PASS + 1)); }
fail() { echo "  FAIL $1"; echo "$2" | head -c 600; echo; exit 1; }
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

# call METODO CAMINHO [args do curl...] -> preenche BODY e CODE
call() {
    local method="$1" path="$2"; shift 2
    local out
    out=$(curl -sS -X "$method" "$BASE_URL$path" -H "X-API-Key: $API_KEY" -w $'\n%{http_code}' "$@")
    CODE="${out##*$'\n'}"
    BODY="${out%$'\n'*}"
}

echo "Smoke testing $BASE_URL"

call GET /health
[ "$CODE" = 200 ] && ok "/health" || fail "/health -> $CODE" "$BODY"

call GET /ready
[ "$CODE" = 200 ] && ok "/ready (database reachable)" || fail "/ready -> $CODE" "$BODY"

CODE=$(curl -sS -o /dev/null -w '%{http_code}' -X POST "$BASE_URL/llm/complete" \
    -H 'Content-Type: application/json' -H 'X-API-Key: wrong-key' -d '{"prompt":"x"}')
[ "$CODE" = 401 ] && ok "wrong API key rejected (401)" \
    || echo "  warn wrong API key returned $CODE (expected 401; is APP_API_KEY empty in dev?)"

call POST /llm/extract -H 'Content-Type: application/json' \
    -d '{"text":"Maria Silva (maria@example.com) from Acme.","schema_name":"contact"}'
[ "$CODE" = 200 ] && ok "/llm/extract -> $(echo "$BODY" | json 'd["data"]')" \
    || fail "/llm/extract -> $CODE" "$BODY"

call POST /data/upload -F "file=@$CSV;type=text/csv"
[ "$CODE" = 201 ] || fail "/data/upload -> $CODE" "$BODY"
DATASET_ID=$(echo "$BODY" | json 'd["id"]')
ok "/data/upload -> dataset $DATASET_ID"

call POST /ml/train -H 'Content-Type: application/json' \
    -d "{\"dataset_id\": $DATASET_ID, \"target\": \"churn\"}"
[ "$CODE" = 201 ] || fail "/ml/train -> $CODE" "$BODY"
MODEL_ID=$(echo "$BODY" | json 'd["id"]')
ok "/ml/train -> model $MODEL_ID ($(echo "$BODY" | json 'd["algorithm"]'), f1_macro=$(echo "$BODY" | json 'round(d["metrics"]["models"][d["algorithm"]]["f1_macro"], 3)'))"

call POST /ml/predict -H 'Content-Type: application/json' \
    -d "{\"model_id\": $MODEL_ID, \"records\": [{\"age\": 42, \"income\": 3500, \"plan\": \"basic\", \"region\": \"north\"}]}"
[ "$CODE" = 200 ] && ok "/ml/predict -> $(echo "$BODY" | json 'd["predictions"]')" \
    || fail "/ml/predict -> $CODE" "$BODY"

echo "All $PASS checks passed."
