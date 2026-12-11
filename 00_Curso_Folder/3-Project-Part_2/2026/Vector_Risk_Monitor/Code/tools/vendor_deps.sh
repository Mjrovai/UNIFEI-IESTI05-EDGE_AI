#!/bin/bash
# Installs the Python dependencies into python/vendor, so the App Lab container
# does not need internet access (the board's own network is enough to run this once).
set -e
cd "$(dirname "$0")/.."
PIP=${PIP:-$HOME/venv-llm/bin/pip}
[ -x "$PIP" ] || { python3 -m venv "$HOME/venv-llm"; PIP=$HOME/venv-llm/bin/pip; }
rm -rf python/vendor
"$PIP" install --target python/vendor --platform manylinux2014_aarch64 \
  --python-version 3.13 --only-binary=:all: -r python/deps.txt
echo "Vendored into python/vendor:"; ls python/vendor
