#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p data
if [[ -f bot.lock ]]; then
  echo "WARN: bot.lock — возможно бот уже запущен"
fi
if command -v ollama >/dev/null 2>&1; then
  if ! curl -sf --max-time 1 http://127.0.0.1:11434/api/tags >/dev/null; then
    ollama serve >/tmp/ollama-autoreply.log 2>&1 &
    sleep 1
  fi
fi
exec python3 bot.py
