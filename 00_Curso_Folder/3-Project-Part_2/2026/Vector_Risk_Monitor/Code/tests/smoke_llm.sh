#!/bin/bash
# Checks llama-server before running the app (run on the board).
URL=${1:-http://127.0.0.1:8081}
echo "== health"; curl -s "$URL/health"; echo
echo "== structured classification"
curl -s "$URL/v1/chat/completions" -H "Content-Type: application/json" -d '{
  "messages":[{"role":"system","content":"Reply ONLY with JSON {\"risk\":\"low|medium|high\",\"reason\":\"...\"}"},
              {"role":"user","content":"temp=31.0C, humidity=85%, pressure=1006hPa, standing water=yes"}],
  "response_format":{"type":"json_object"},"max_tokens":60}' \
  | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['choices'][0]['message']['content']);t=d.get('timings',{});print('prompt',t.get('prompt_per_second'),'tok/s | gen',t.get('predicted_per_second'),'tok/s')"
