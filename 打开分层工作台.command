#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
umask 077
url=http://127.0.0.1:8188
if [[ ! -x app/env/bin/python || ! -f app/.ready ]]; then
  if ! curl -fsS --max-time 3 "$url/studio/health" >/dev/null 2>&1; then
    echo '主工作台尚未安装完成。请先按 README.md 中的「安装与使用」完成主引擎和模型安装。'
    exit 1
  fi
fi
./LayerLab/打开分层工作台.command --no-open
if ! curl -fsS --max-time 3 "$url/studio/health" >/dev/null 2>&1; then
  echo '正在启动主工作台，请稍候。'
  mkdir -p app/data/user
  launchctl submit -l local.layerlab.studio.8188 -o "$PWD/app/data/user/studio.log" -e "$PWD/app/data/user/studio.log" -- "$PWD/app/env/bin/python" "$PWD/app/serve.py" --port 8188
fi
deadline=$((SECONDS + 240))
while (( SECONDS < deadline )); do
  if curl -fsS --max-time 2 "$url/precision/api/health" 2>/dev/null | grep -q LayerLab; then
    if [[ "${1:-}" != "--no-open" ]]; then open -a 'Google Chrome' "$url/" || open "$url/"; fi
    exit 0
  fi
  sleep 0.5
done
echo '工作台启动失败，请查看 app/data/user/studio.log'
exit 1
