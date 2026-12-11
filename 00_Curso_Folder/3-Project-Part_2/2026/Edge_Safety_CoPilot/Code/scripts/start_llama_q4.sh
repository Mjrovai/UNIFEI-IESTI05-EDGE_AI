#!/bin/bash
set -euo pipefail

MODEL="/home/arduino/models/Qwen_Qwen3.5-0.8B-Q4_K_M.gguf"
BIN="/home/arduino/llama.cpp/build/bin/llama-server"
LOG="/tmp/llama-q4.log"

if curl -sf "http://127.0.0.1:8081/health" >/dev/null 2>&1; then
  echo "llama-server (Q4_K_M :8081) ja esta ativo."
  exit 0
fi

nohup "$BIN" \
  -m "$MODEL" \
  --alias qwen3.5-0.8b \
  --host 0.0.0.0 \
  --port 8081 \
  --threads 4 \
  --parallel 1 \
  --ctx-size 2048 \
  --jinja \
  --reasoning off \
  --reasoning-budget 0 \
  </dev/null >"$LOG" 2>&1 &

for _ in $(seq 1 30); do
  if curl -sf "http://127.0.0.1:8081/health" >/dev/null 2>&1; then
    echo "llama-server (Q4_K_M :8081) iniciado com sucesso."
    exit 0
  fi
  sleep 1
done

echo "Falha ao iniciar llama-server na porta 8081. Veja $LOG" >&2
exit 1
