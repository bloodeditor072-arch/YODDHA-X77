#!/bin/zsh
set -euo pipefail

PROJECT="$HOME/Desktop/YODDHA-X77"
cd "$PROJECT"

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

mkdir -p logs .state
exec >> "$PROJECT/logs/daily-$(date +%F).log" 2>&1

echo "===== YODDHA DAILY RUN $(date) ====="

OLLAMA_BIN="$(command -v ollama || true)"
if [ -z "$OLLAMA_BIN" ]; then
  echo "ERROR: Ollama command not found"
  exit 1
fi

if ! curl -fsS --max-time 3 http://localhost:11434/api/tags >/dev/null; then
  echo "Starting Ollama..."
  nohup "$OLLAMA_BIN" serve >> "$PROJECT/logs/ollama.log" 2>&1 </dev/null &
fi

for i in {1..90}; do
  if curl -fsS --max-time 3 http://localhost:11434/api/tags >/dev/null; then
    break
  fi
  sleep 2
done

if ! curl -fsS --max-time 3 http://localhost:11434/api/tags >/dev/null; then
  echo "ERROR: Ollama did not start"
  exit 1
fi

echo "Ollama READY"
exec "$PROJECT/.venv/bin/python" -m yoddha
