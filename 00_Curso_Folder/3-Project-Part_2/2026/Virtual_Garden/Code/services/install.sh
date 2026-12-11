#!/usr/bin/env bash
# Install and start the two llama-server services on the UNO Q.
# Run as the user that owns ~/llama.cpp and ~/models:  bash install.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
for f in llama-server llama-embed; do
  sed -e "s|__USER__|$USER|g" -e "s|__HOME__|$HOME|g" "$HERE/$f.service" \
    | sudo tee "/etc/systemd/system/$f.service" > /dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now llama-embed.service llama-server.service
echo "waiting for the servers..."
for port in 8081 8082; do
  until curl -s "localhost:$port/health" | grep -q ok; do sleep 2; done
  echo "port $port ready"
done
