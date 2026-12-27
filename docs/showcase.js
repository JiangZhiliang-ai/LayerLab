"use strict";
const el = id => document.getElementById(id);
const cat = el("cat"), scene = el("scene"), shadow = el("shadow");
const toggles = document.querySelectorAll("[data-item]");
const slider = el("opacity");
let x = 0, y = 0, drag;

// A browser can display a local PNG in the current tab instead of downloading it.
// The unzipped project already contains the original file beside the demo.
if (location.protocol === "file:") {
  const subject = document.querySelector('[data-dl="subject"]');
  subject.removeAttribute("download");
  subject.target = "_blank";
  subject.rel = "noopener noreferrer";
  subject.textContent = "查看透明 PNG";
  subject.title = "文件位于 showcase/cat.png";
}

// Coordinates are in the original PSD's pixels, independent of the viewport.
function move(dx, dy) {
  x = Math.max(-298, Math.min(583 - 298 - 78, dx));
  y = Math.max(-212, Math.min(388 - 212 - 114, dy));
  cat.style.left = (298 + x) / 583 * 100 + "%";
  cat.style.top = (212 + y) / 388 * 100 + "%";
  shadow.style.left = (281 + x) / 583 * 100 + "%";
  shadow.style.top = (310 + y) / 388 * 100 + "%";
}
function update() {
  for (const box of toggles) el(box.dataset.item).hidden = !box.checked;
  slider.disabled = shadow.hidden;
  el("percent").textContent = slider.value + "%";
  shadow.style.opacity = String(Number(slider.value) / 100);
}
for (const ui of toggles) ui.onchange = update;
slider.oninput = update;
el("reset").onclick = () => {
  drag = null;
  for (const ui of toggles) ui.checked = true;
  slider.value = 100;
  move(0, 0);
  update();
};
cat.onpointerdown = event => {
  if (event.button !== 0 || !event.isPrimary) return;
  event.preventDefault();
  const rect = scene.getBoundingClientRect();
  drag = { id: event.pointerId, x, y, px: event.clientX, py: event.clientY, w: rect.width, h: rect.height };
  cat.setPointerCapture(event.pointerId);
};
cat.onpointermove = event => {
  if (!drag || drag.id !== event.pointerId) return;
  move(drag.x + (event.clientX - drag.px) / drag.w * 583,
       drag.y + (event.clientY - drag.py) / drag.h * 388);
};
cat.onlostpointercapture = () => { drag = null; };
cat.onkeydown = event => {
  const delta = { ArrowLeft: [-1,0], ArrowRight: [1,0], ArrowUp: [0,-1], ArrowDown: [0,1] }[event.key];
  if (!delta) return;
  event.preventDefault();
  const step = event.shiftKey ? 10 : 1;
  move(x + delta[0] * step, y + delta[1] * step);
};
update();

const clips = {
  select: "在「图层精修」中点选摆件。确认选区后，把摆件提为独立图层，让模型补绘它挡住的部分。",
  flow: "在同一张无限画布上，把猫摆件从木柜拖到沙滩。两张图都能接着改。",
  light: "选择「光影融合」，让摆件的颜色贴近海岸的光线。新生成的投影会单独占一层。",
  journey: "打开「素材关系」，从流转记录中恢复提取时的版本。摆件回到木柜上，其他素材保持原样。"
};
const buttons = document.querySelectorAll("[data-clip]");
const film = el("movie"), play = el("again");
const cache = new Map();
let active = "flow", turn = 0, objectURL;
async function show(key) {
  active = key;
  const request = ++turn;
  for (const button of buttons) button.setAttribute("aria-pressed", String(button.dataset.clip === key));
  el("instruction").textContent = clips[key];
  film.alt = clips[key];
  play.textContent = "加载中…";
  const path = "showcase/" + key + ".gif";
  try {
    if (location.protocol === "file:") {
      film.src = path + "?play=" + request;
    } else {
      if (!cache.has(key)) {
        const response = await fetch(path);
        if (!response.ok) throw Error("clip unavailable");
        cache.set(key, await response.blob());
      }
      if (turn !== request) return;
      if (objectURL) URL.revokeObjectURL(objectURL);
      objectURL = URL.createObjectURL(cache.get(key));
      film.src = objectURL;
    }
    await film.decode();
    if (turn === request) play.textContent = "重播动图";
  } catch {
    if (turn !== request) return;
    cache.delete(key);
    film.src = "showcase/opening.png";
    film.alt = "工作台画布";
    el("instruction").textContent = "动图加载失败，请检查网络后重试。";
    play.textContent = "重新加载";
  }
}
for (const button of buttons) button.onclick = () => show(button.dataset.clip);
play.onclick = () => show(active);
if (!matchMedia("(prefers-reduced-motion: reduce)").matches && "IntersectionObserver" in window) {
  const observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) {
      observer.disconnect();
      if (turn === 0) show("flow");
    }
  }, { threshold: 0.23 });
  observer.observe(film);
}
let report = false;
el("toggleproof").onclick = () => {
  report = !report;
  el("batchshot").src = report ? "showcase/queue.png" : "showcase/batch.png";
  el("batchtxt").textContent = report ? "按物件提取，两张图都已完成。" : "查看右侧图层面板中的两组素材。";
  el("batchshot").alt = el("batchtxt").textContent;
  el("toggleproof").textContent = report ? "查看拆分结果" : "查看批量记录";
};
