#!/bin/zsh
cd "${0:A:h}" || exit 1
if [[ "${1:-}" != "--no-open" ]]; then exec ../打开分层工作台.command "$@"; fi
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
umask 077
mkdir -p .cache
url=http://127.0.0.1:8196
layerlab_precision_ready() { curl --max-time 2 -fsS "$url/api/health" 2>/dev/null | grep -q '"LayerLab"'; }
if ! layerlab_precision_ready; then
  if [[ ! -x .venv/bin/python || ! -f node_modules/ag-psd/package.json || ! -f node_modules/@napi-rs/canvas/package.json ]]; then
    echo '精修服务缺少依赖。请先按 LayerLab/README.md 中的「配置精修服务」安装 Python 和 Node.js 依赖。'
    exit 1
  fi
  if [[ ! -f models/sam2/model.safetensors || ! -f models/sam2/config.json || ! -f models/lama_fp32.onnx ]]; then
    echo '请先按 LayerLab/README.md 中的「下载精修模型」准备 SAM 2.1 和 LaMa。'
    exit 1
  fi
  echo '正在启动精修服务。首次启动需要加载模型并生成示例，请稍候。'
  launchctl submit -l local.layerlab.studio.8196 -o "$PWD/.cache/service.log" -e "$PWD/.cache/errors.log" -- "$PWD/.venv/bin/python" "$PWD/server.py"
  deadline=$((SECONDS + 240))
  while (( SECONDS < deadline )); do
    layerlab_precision_ready && exit 0
    sleep 0.5
  done
fi
if ! layerlab_precision_ready; then
  echo "启动失败，请检查 .cache/errors.log 和本地端口 8196。"
  exit 1
fi
