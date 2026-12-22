#!/usr/bin/env bash
# Start everything: passwords, containers, model (if needed), login probe and the copilot.
set -euo pipefail
cd "$(dirname "$0")/.."
compose="docker compose --env-file state/.env -f infra/docker-compose.yml"

[ -f state/.env ] || python -m app.setup_env
$compose up -d --wait --wait-timeout 300
python -m probe.synthetic_login

provider="${LLM_PROVIDER:-auto}"
if [ "${DECIDER:-llm}" = llm ] && { [ "$provider" = ollama ] || { [ "$provider" = auto ] && [ -z "${NVIDIA_API_KEY:-}" ]; }; }; then
  model="${OLLAMA_MODEL:-qwen2.5:7b}"
  docker run -d --name ollama -p 127.0.0.1:11434:11434 -e OLLAMA_KEEP_ALIVE=-1 \
    -e OLLAMA_CONTEXT_LENGTH=4096 ollama/ollama:0.12.3
  timeout 90 sh -c 'until curl -sf localhost:11434/api/tags >/dev/null; do sleep 1; done'
  docker exec ollama ollama pull "$model" >/dev/null 2>&1
  curl -sf localhost:11434/api/generate -d "{\"model\":\"$model\",\"prompt\":\"hi\",\"stream\":false}" >/dev/null
fi

nohup python -m probe.synthetic_login --serve > state/probe.log 2>&1 &
nohup uvicorn app.api:app --host 0.0.0.0 --port 8088 > state/copilot.log 2>&1 &
timeout 120 sh -c 'until curl -sf localhost:8088/health >/dev/null; do sleep 1; done'
echo "Ready. Copilot: http://localhost:8088/docs  Grafana: http://localhost:3000/d/login"
