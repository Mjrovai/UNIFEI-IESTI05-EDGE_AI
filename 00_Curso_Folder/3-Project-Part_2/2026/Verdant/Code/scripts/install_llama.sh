#!/usr/bin/env bash
# =============================================================================
#  Install llama.cpp + the SLM on the Arduino UNO Q, and enable it at boot.
#
#  Run ON THE BOARD:
#      bash ~/ArduinoApps/verdant_greenhouse/scripts/install_llama.sh
#
#  Idempotent: safe to re-run. Takes 20-40 min on the board (compilation).
# =============================================================================
set -euo pipefail

# --- adjust these two if your course uses different paths/versions -----------
MODEL_DIR="${HOME}/models"
MODEL_NAME="Qwen3.5-0.8B-Q8_0.gguf"
# Hugging Face path of the quantized model used in the course. Confirm the exact
# repository with the instructor if the download 404s.
MODEL_URL="${MODEL_URL:-https://huggingface.co/Qwen/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q8_0.gguf}"
LLAMA_DIR="${HOME}/llama.cpp"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> 1/5 dependencias de build"
sudo apt-get update -qq
sudo apt-get install -y -qq build-essential cmake git curl libcurl4-openssl-dev

echo "==> 2/5 llama.cpp em ${LLAMA_DIR}"
if [ ! -d "${LLAMA_DIR}/.git" ]; then
  git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "${LLAMA_DIR}"
else
  git -C "${LLAMA_DIR}" pull --ff-only || true
fi
cmake -S "${LLAMA_DIR}" -B "${LLAMA_DIR}/build" -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=ON
cmake --build "${LLAMA_DIR}/build" --target llama-server -j"$(nproc)"

echo "==> 3/5 modelo em ${MODEL_DIR}/${MODEL_NAME}"
mkdir -p "${MODEL_DIR}"
if [ ! -f "${MODEL_DIR}/${MODEL_NAME}" ]; then
  curl -L --fail --progress-bar "${MODEL_URL}" -o "${MODEL_DIR}/${MODEL_NAME}.part"
  mv "${MODEL_DIR}/${MODEL_NAME}.part" "${MODEL_DIR}/${MODEL_NAME}"
else
  echo "    ja existe, pulando download"
fi
ls -lh "${MODEL_DIR}/${MODEL_NAME}"

echo "==> 4/5 servico systemd"
sudo install -m 644 "${APP_DIR}/services/llama-server.service" /etc/systemd/system/llama-server.service
# Make the unit path-proof even if the student installed under a different HOME.
sudo sed -i "s#/home/arduino#${HOME}#g" /etc/systemd/system/llama-server.service
sudo sed -i "s#${HOME}/models/${MODEL_NAME}#${MODEL_DIR}/${MODEL_NAME}#g" /etc/systemd/system/llama-server.service
sudo systemctl daemon-reload
sudo systemctl enable --now llama-server.service
sleep 3

echo "==> 5/5 verificacao"
for attempt in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1; then
    echo "    llama-server respondendo em http://127.0.0.1:8080"
    curl -s http://127.0.0.1:8080/health; echo
    echo
    echo "Pronto. Suba o App:"
    echo "    arduino-app-cli app start ${APP_DIR}"
    exit 0
  fi
  echo "    aguardando o servidor subir (${attempt}/10)..."
  sleep 3
done

echo "O servidor nao respondeu. Diagnostico:"
echo "    systemctl status llama-server --no-pager"
echo "    journalctl -u llama-server -n 80 --no-pager"
exit 1
