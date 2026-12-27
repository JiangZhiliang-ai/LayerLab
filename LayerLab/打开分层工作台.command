#!/bin/zsh
cd "${0:A:h}" || exit 1
if [[ "${1:-}" != "--no-open" ]]; then exec ../打开分层工作台.command "$@"; fi
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
umask 077
mkdir -p .cache
url=http://127.0.0.1:8196
is_ready() { curl --max-time 2 -fsS "$url/api/health" 2>/dev/null | grep -q '"LayerLab"'; }
if ! is_ready; then
  launchctl submit -l local.layerlab.studio.8196 -o "$PWD/.cache/service.log" -e "$PWD/.cache/errors.log" -- "$PWD/.venv/bin/python" "$PWD/server.py"
  for i in {1..100}; do is_ready && break; sleep 0.3; done
fi
if ! is_ready; then
  echo "启动失败，请检查 .cache/errors.log 和本地端口 8196。"
  exit 1
fi
