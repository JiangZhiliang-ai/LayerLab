#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
umask 077
./LayerLab/打开分层工作台.command --no-open
url=http://127.0.0.1:8188
if ! curl -fsS --max-time 3 "$url/studio/health" >/dev/null 2>&1; then
  mkdir -p app/data/user
  launchctl submit -l local.layerlab.studio.8188 -o "$PWD/app/data/user/studio.log" -e "$PWD/app/data/user/studio.log" -- "$PWD/app/env/bin/python" "$PWD/app/serve.py" --port 8188
fi
for i in {1..100}; do
  if curl -fsS --max-time 2 "$url/precision/api/health" 2>/dev/null | grep -q LayerLab; then
    if [[ "${1:-}" != "--no-open" ]]; then open -a 'Google Chrome' "$url/" || open "$url/"; fi
    exit 0
  fi
  sleep 0.4
done
echo '工作台启动失败，请查看 app/data/user/studio.log'
exit 1
