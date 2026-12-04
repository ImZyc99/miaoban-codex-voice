#!/bin/zsh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
OUT="$(python3 "$DIR/setup.py" "$@")"
echo "$OUT"
URL="$(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); print(d.get("url",""))' "$OUT" 2>/dev/null || true)"
if [ -n "$URL" ]; then
  echo ""
  echo "✅ 喵伴监测台已就绪：$URL"
  open "$URL" >/dev/null 2>&1 || true
fi
