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
  x = Math.max(-296, Math.min(583 - 296 - 82, dx));
  y = Math.max(-211, Math.min(388 - 211 - 118, dy));
  cat.style.left = (296 + x) / 583 * 100 + "%";
  cat.style.top = (211 + y) / 388 * 100 + "%";
  shadow.style.left = (277 + x) / 583 * 100 + "%";
  shadow.style.top = (309 + y) / 388 * 100 + "%";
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
  select: "只需要透明素材时，在原照片上点选摆件，检查耳尖和尾巴，点击「单层 PNG」。原图保持不变。",
  flow: el("instruction").textContent,
  light: "选中海岸照上的摆件，打开「图层精修 → 光影融合」，点「融合到下方图片」。投影会单独占一层。",
  journey: "打开「素材关系」，从流转记录中恢复提取时的版本。摆件回到木柜上，关联的投影也会一同移除。"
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
  const path = "showcase/" + key + ".webp?v=011";
  try {
    if (location.protocol === "file:") {
      film.src = path + "&play=" + request;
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
    film.src = "showcase/opening.png?v=011";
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
const batchImage = el("batchshot");
const batchCaption = el("batchtxt");
const batchSwitch = el("toggleproof");
const batchViews = [
  { src: batchImage.getAttribute("src"), alt: batchImage.alt,
    caption: batchCaption.textContent, button: batchSwitch.textContent },
  { src: "showcase/queue.png?v=011", alt: "按物件提取的批量记录，木柜和沙滩两张图各拆出两个物件和一层背景",
    caption: "按物件提取，两张图共 4 件素材。", button: "查看拆分结果" }
];
let batchView = 0;
batchSwitch.onclick = async () => {
  if (batchSwitch.disabled) return;
  const next = batchViews[1 - batchView];
  batchSwitch.disabled = true;
  try {
    // Keep the current caption and screenshot together until the next image is ready.
    const preload = new Image();
    preload.src = next.src;
    await preload.decode();
    batchImage.src = next.src;
    batchImage.alt = next.alt;
    batchCaption.textContent = next.caption;
    batchSwitch.textContent = next.button;
    batchView = 1 - batchView;
  } catch {
    batchSwitch.textContent = "加载失败，点击重试";
  } finally {
    batchSwitch.disabled = false;
  }
};

function toggleRoom() {
  const show = el("room-before").hidden;
  el("room-before").hidden = !show;
  el("room-after").hidden = show;
  el("room-toggle").setAttribute("aria-pressed", String(show));
  el("room-state").textContent = show ? "摆件已放回 · 6 个可见图层" : "摆件已移开 · 5 个可见图层";
  el("room-switch").textContent = show ? "移开摆件" : "放回摆件";
}
el("room-switch").onclick = el("room-toggle").onclick = toggleRoom;
