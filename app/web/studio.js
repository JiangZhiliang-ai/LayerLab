import {scenes,selectedScene} from "./scenes.js"
import {bindMotion} from "./motion.js"
import {bindRelations} from "./relations.js"
import { bindPrecision } from "./precision.js?v=ming-direct1"
import { bindLayerOrder } from "./layer-order.js"
import { Board, bounds, mac, newDocument, pngSize, uid } from "./board.js"
import { normalizedAngle, resizedLayer } from "./layer-geometry.js"
import { CanvasStore, copyProject, createProject, request } from "./projects.js"
import { layerCountError, requestedLayers, splitCount, Splits } from "./splits.js?v=ming-direct1"
import { LayerPicker } from "./layer-picker.js?v=frame2"
import { groupSelection, remapCopies, separateLegacyCopies } from "./source-groups.js"

const $ = (id) => document.getElementById(id)
const selectionActions = $("selection-actions")
const transformBar = $("layer-transform")
const transformInputs = [...transformBar.querySelectorAll("input")]
const flipButtons = [...$("dock").querySelectorAll("[data-flip]")]
const copyLayerAction = $("layer-copy-action")
const canvasSearch = $("canvas-search")
const recentCanvasLimit = 5
const canvasDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" })
const copyOf = (value) => JSON.parse(JSON.stringify(value))
const store = new CanvasStore((message, error) => {
  $("save-warning").hidden = !error
  $("save-warning").title = message
  status(message, error)
})
let config,
  speeds = ["exact"],
  splits,
  busy = false,
  ready = false,
  menu = false,
  editingLayer = null,
  namingAction,
  previewUrl,
  clipboard,
  pasteTimer,
  canvases = [],
  recentVisits = [],
  listingCanvases
const undo = [],
  redo = []
const idleHint = "拖动空白处平移画布 · 按住 Shift 框选多个对象"
const editable = (target) => target.closest?.("input,textarea,select,[contenteditable=true]")
const enabled = () => ready && !busy
let statusTimer
function status(message, error = false) {
  clearTimeout(statusTimer)
  $("message").hidden = message === idleHint
  if (!error) statusTimer = setTimeout(() => { $("message").hidden = true }, 3500)
  $("message").textContent = message
  $("message").classList.toggle("error", error)
}
function attempt(fn) {
  return async (...args) => {
    if (busy) return
    busy = true
    try {
      await fn(...args)
    } catch (err) {
      status(err.message || "Could not finish the action.", true)
    } finally {
      busy = false
      board.draw()
    }
  }
}
const board = new Board($("board"), {
  enabled,
  layout(doc) { $("inspector").hidden = !doc.objects.length && !doc.frames.length },
  render,
  status,
  checkpoint,
  changed,
  dismiss,
  add: () => $("file").click(),
})
const layerPicker = new LayerPicker(board, $("layer-badges"), $("layer-picker"))
function changed(reason) {
  board.syncShadows?.()
  if (!store.project) return
  board.historyUpdate?.(typeof reason==="string"?reason:"")
  board.doc.view = { ...board.camera }
  board.doc.viewport = { w: board.el.clientWidth, h: board.el.clientHeight }
  store.project.document = board.doc
  store.changed()
  board.draw()
}
function snapshot() {
  return copyOf({ doc: {...board.doc,materialHistory:undefined}, selection: board.selected, frame: board.frame })
}
function checkpoint() {
  undo.push(snapshot())
  if (undo.length > 40) undo.shift()
  redo.length = 0
}
async function restoreHistory(from, to) {
  listKey = ""
  if (!from.length) return
  const next = from.pop()
  to.push(snapshot())
  const camera = board.camera
  // History edits the composition. A submitted engine job keeps its source until it finishes.
  for (const item of next.doc.objects) {
    delete item.pending
    delete item.started
  }
  for (const source of board.doc.objects.filter((o) => o.pending)) {
    const existing = next.doc.objects.find((o) => o.id === source.id)
    if (existing) Object.assign(existing, { pending: source.pending, started: source.started })
    else next.doc.objects.push({ ...source })
  }
  next.doc.materialHistory=board.doc.materialHistory
  await board.load(next.doc)
  board.camera = camera
  board.select(next.selection, next.frame)
  changed(from===undo?"撤销":"重做")
}
function dismiss() {
  layerPicker.close()
  menu = false
  editingLayer = null
  $("query").value = ""
  $("suggestions").hidden = true
}
function defaultCommand() {
  if (board.frame) return "Export PNG"
  if (board.selected.length > 1) return "Create frame"
  const item = board.items[0]
  if (item?.pending) return "Cancel split"
  if (item?.crop) return "Copy layer"
  return item ? "Split into layers" : "Open canvas"
}
const promptField = $("split-prompt")
for (let n = 1; n <= 32; n++)
  $("count").add(new Option(n + " 层", String(n)))

function splitImage() {
  const item = board.selected.length === 1 ? board.items[0] : null
  return !menu && !panelMode && !board.frame && item && !item.pending && (!item.crop || editingLayer === item.id)
    ? item : null
}
function splitDraft(item) {
  return item.split || { count: board.doc.settings.count, resolution: board.doc.settings.resolution, prompt: "" }
}
// Fast is only offered by engines that report it. A canvas saved with Fast falls back to Exact elsewhere.
function splitSpeed(draft) {
  return speeds.includes(draft.speed) ? draft.speed : "exact"
}
function editDraft(values) {
  const item = splitImage()
  if (!item) return
  item.split = { ...splitDraft(item), ...values }
  changed()
}
function openSplit(item) {
  panelMode = ""
  dismiss()
  editingLayer = item.id
  board.draw()
  promptField.focus()
}
const submitSplit = attempt(async () => {
  const item = splitImage()
  if (!item || !promptField.reportValidity()) return
  const draft = splitDraft(item)
  board.el.focus({ preventScroll: true })
  await splits.start(item, { ...draft, speed: splitSpeed(draft) }, config, false)
})
function renderBar() {
  $("zoom").textContent = Math.round(board.camera.z * 100) + "%"
  $("canvas-button").disabled = !ready
  $("undo").disabled = !ready || !undo.length
  $("redo").disabled = !ready || !redo.length
  const name = store.project?.name || "Canvas"
  if ($("canvas-name").textContent !== name) {
    $("canvas-name").textContent = name
    document.title = name + " · LayerLab"
  }
}
function transformValue(item, key) {
  const value = item[key] || 0
  return Number(value.toFixed(2)) || Number(value.toPrecision(3))
}
function renderTransform(item) {
  transformBar.hidden = !item
  if (!item) return
  for (const input of transformInputs) {
    input.disabled = busy
    if (input !== document.activeElement) {
      const value = String(transformValue(item, input.dataset.transform))
      if (input.value !== value) input.value = value
    }
  }
}
function renderCommand(form, image) {
  form.classList.toggle("composing", !!image)
  promptField.hidden = $("split-controls").hidden = !image
  $("query").hidden = !!image
  if (image) {
    const draft = splitDraft(image)
    if (promptField.value !== draft.prompt) promptField.value = draft.prompt
    const count = splitCount(draft)
    $("count").value = String(count)
    $("resolution").value = String(draft.resolution)
    $("speed").value = splitSpeed(draft)
    $("split-clean").disabled = !!image.crop || !!draft.prompt.trim() || count < 2 || (image.example && count === 6)
    $("split-clean").checked = !$("split-clean").disabled && draft.cleanup === true
    promptField.setCustomValidity($("count").value ? "" : layerCountError)
    $("suggestions").hidden = true
  } else promptField.setCustomValidity("")
  $("query").placeholder = menu ? "搜索命令…" : board.transformItem?.crop ? "Search layer actions…" : defaultCommand()
}
let panelMode = "", selectionKey = "", listKey = ""
function changePanel(mode) {
  if (!enabled()) return
  dismiss()
  panelMode = mode
  board.draw()
}
let selectionAnchor, selectingFromList = false
function pickObject(item, event) {
  if (!enabled()) return
  dismiss()
  if (item.hidden) {
    checkpoint()
    delete item.hidden
    changed()
  }
  const additive = event.metaKey || event.ctrlKey
  const anchor = board.selected.includes(selectionAnchor) ? selectionAnchor : board.selected.at(-1)
  if (event.shiftKey && anchor) {
    selectionAnchor = anchor
    const all = listOrder(board.doc.objects).filter(o=>!$("layers").querySelector(`[data-id="${CSS.escape(o.id)}"]`)?.hidden)
    const a = all.findIndex(o => o.id === anchor), b = all.indexOf(item)
    const range = a<0||b<0?[item.id]:all.slice(Math.min(a,b), Math.max(a,b)+1).filter(o => !o.hidden).map(o => o.id)
    board.select(additive ? [...new Set([...board.selected, ...range])] : range)
  } else if (additive) {
    board.toggleSelection(item.id)
    selectionAnchor = board.selected.includes(item.id) ? item.id : board.selected.at(-1)
  } else {
    selectionAnchor = item.id
    board.select([item.id])
    board.pickedLayer = item.id
    const p = board.screen(item)
    if (p.x > board.size.w || p.y > board.size.h ||
        p.x + item.w * board.camera.z < 0 || p.y + item.h * board.camera.z < 0) zoomTo("selection")
  }
  board.el.focus({preventScroll:true})
}
bindLayerOrder($("layers"), () => enabled() && !board.drag, (ids, index) => {
  // Keep paint order within both partitions, independent of selection order.
  const objects = board.doc.objects, moving = new Set(ids)
  const block = objects.filter(o => moving.has(o.id))
  const rest = objects.filter(o => !moving.has(o.id))
  if (block.length !== moving.size || index < 0 || index > rest.length) return
  const visual=listOrder(objects).filter(o=>!moving.has(o.id))
  const {owner}=scenes(objects)
  const source=owner.get(block[0])
  const sameGroup=block.every(o=>owner.get(o)===source)
  const above=visual[index-1], below=visual[index]
  const local=!flat&&sameGroup&&(owner.get(above)===source||owner.get(below)===source)
  let next
  if(local){
    // Preserve the paint slots of every other scene, including interleaved bases.
    const ordered=visual.slice()
    ordered.splice(index,0,...block.slice().reverse())
    const stack=ordered.filter(o=>owner.get(o)===source)
    next=objects.map(o=>owner.get(o)===source?stack.pop():o)
  }else{
    flat=true
    rest.splice(below?rest.indexOf(below)+1:0,0,...block)
    next=rest
  }
  if(next.every((o,i)=>objects[i]===o)){renderList();return}
  checkpoint()
  board.doc.objects = next
  changed()
  $("layers").querySelector(`[data-id="${CSS.escape(block.at(-1).id)}"]`)?.scrollIntoView({block:"nearest"})
  status((block.length > 1 ? block.length + " 个图层" : block[0].name) + (local?" 已调整组内层级":" 已调整全局层级"))
})

let flat=false
const folded=new Set()
function listOrder(objects){
  if(flat)return [...objects].reverse()
  const {owner,groups}=scenes(objects)
  return [...new Set([...objects].reverse().map(o=>owner.get(o)))].flatMap(base=>groups.get(base).slice().reverse())
}
function filterRows(){
  const term=$("layer-search").value.trim().toLowerCase()
  const chosen=$("filter-layer").getAttribute("aria-pressed")==="true"
  let header
  for(const row of $("layers").children){
    if(row.classList.contains("scene-group")){
      header=row
      header.hidden=true
      continue
    }
    const match=(!chosen||board.selected.includes(row.dataset.id))&&row.textContent.toLowerCase().includes(term)
    if(match&&header)header.hidden=false
    row.hidden=!match||(!term&&!chosen&&header&&folded.has(header.dataset.group))
  }
}
let listObjects = []
function renderList() {
  const objects = board.doc.objects
  const {owner,groups,labels}=scenes(objects)
  const key = String(flat)+JSON.stringify(objects.map(o => [owner.get(o).id,o.id, o.name, o.hidden, o.flipX, o.flipY, o.angle,
    o.src, o.crop, o.w, o.h, o.pending, !!board.images.get(o.src)?.im.complete]))
  const list = $("layers")
  if (listKey !== key || objects.some((o,i) => o !== listObjects[i])) {
    listObjects = [...objects]
    listKey = key
    const ordered=listOrder(objects)
    const rows = ordered.map(o => {
      const row = document.createElement("div")
      row.className = "object-row"
      row.dataset.id = o.id
      const pick = document.createElement("button")
      const thumb = document.createElement("canvas")
      thumb.width = 108
      thumb.height = 80
      if (board.images.get(o.src)?.im.naturalWidth) {
        const box = bounds([o])
        const scale = Math.min(102 / box.w, 74 / box.h)
        board.paint(thumb.getContext("2d"), o, (108-o.w*scale)/2, (80-o.h*scale)/2, scale)
      }
      const name = document.createElement("span")
      name.textContent = o.pending ? "拆分中 · " + o.name : o.name.replace(/^Layer (\d+)$/, "图层 $1")
      const grip = document.createElement("i")
      grip.className = "layer-grip"
      grip.setAttribute("aria-hidden", "true")
      pick.title = name.textContent + " · " + (mac ? "⌘" : "Ctrl") + " 多选，Shift 连选，拖动调整层级"
      pick.setAttribute("aria-keyshortcuts", "Alt+ArrowUp Alt+ArrowDown")
      pick.append(grip, thumb, name)
      pick.onclick = e => {
        // Keep the list available for multi-select even for unsplit source images.
        selectingFromList = true
        try { pickObject(o, e) } finally { selectingFromList = false }
      }
      const eye = document.createElement("button")
      eye.title = o.hidden ? "显示图层" : "隐藏图层"
      eye.disabled = !!o.pending
      eye.innerHTML = '<svg viewBox="0 0 24 24"><path d="M2 12Q12 -3 22 12Q12 27 2 12Z"/><circle cx="12" cy="12" r="3"/>' +
        (o.hidden ? '<path d="M3 3l18 18"/>' : '') + '</svg>'
      eye.onclick = () => {
        if (!enabled()) return
        checkpoint()
        o.hidden = !o.hidden
        if (o.hidden && board.selected.includes(o.id)) board.select(board.selected.filter(id => id !== o.id))
        changed()
      }
      row.classList.toggle("invisible", !!o.hidden)
      row.append(pick,eye)
      return row
    })
    // Only visual order changes. Keep the document paint order until a drop.
    let previous
    const children=[]
    for(const [i,row] of rows.entries()){
      const base=owner.get(ordered[i])
      if(!flat&&previous!==base){
        previous=base
        const head=document.createElement("div")
        head.className="scene-group"
        head.dataset.group=base.id
        head.innerHTML='<button><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"></path></svg> <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"></path></svg> <strong></strong><small></small></button><button title="定位整组"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1"></circle><circle cx="19" cy="12" r="1"></circle><circle cx="5" cy="12" r="1"></circle></svg></button>'
        const [toggle,focus]=head.children
        toggle.querySelector("strong").textContent=labels.get(base)
        toggle.querySelector("small").textContent=groups.get(base).length
        toggle.setAttribute("aria-expanded",String(!folded.has(base.id)))
        toggle.onclick=()=>{
          folded.has(base.id)?folded.delete(base.id):folded.add(base.id)
          renderListHeaders()
          filterRows()
        }
        focus.onclick=()=>fitScene(groups.get(base))
        children.push(head)
      }
      children.push(row)
    }
    list.replaceChildren(...children)
  }
  filterRows()
  for (const row of list.querySelectorAll(".object-row")) {
    const active = board.selected.includes(row.dataset.id)
    row.firstElementChild.setAttribute("aria-pressed", String(active))
    if (row.classList.contains("chosen") === active) continue
    row.classList.toggle("chosen",active)
    if (active && board.selected.length === 1) row.scrollIntoView({block:"nearest"})
  }
}
function paintPreview(canvas, items) {
  const ctx = canvas.getContext("2d")
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  const box = bounds(items)
  if (!box) return
  const scale = .92 * Math.min(canvas.width / box.w, canvas.height / box.h)
  for (const o of items) {
    board.paint(ctx, o, (canvas.width - box.w*scale)/2 + (o.x-box.x)*scale,
      (canvas.height - box.h*scale)/2 + (o.y-box.y)*scale, scale)
  }
}
let lastPreview, lastSource
function renderWorkspace(edit, empty, layer) {
  const items = board.items
  const current = items[0] || board.doc.objects.at(-1)
  const src = current?.originalSrc || current?.src
  if (src !== lastSource) {
    lastSource = src
    const url = src && new URL(src, location.href)
    $("ambience").style.backgroundImage = url?.origin === location.origin ? 'url("' + url.href + '")' : ""
  }
  $("stage-info").hidden = empty
  $("modes").hidden = empty && !board.doc.materialHistory?.length
  $("duplicate").disabled=busy||!board.selection
  $("discard").disabled=busy||!board.selection||items.some(o=>o.pending)
  $("trace").disabled=!items.length
  $("edges").hidden=items.length!==1
  const image = board.images.get(current?.src)?.im
  const base = board.doc.objects.find(o => current?.stack && o.stack === current.stack && o.base)
  const size = base || current
  $("dimensions").textContent = !size || (!items.length && board.doc.objects.length > 1) ? "" : Math.round(image?.naturalWidth || size.w) + " × " + Math.round(image?.naturalHeight || size.h) + " px"
  $("top-export").disabled = empty || busy || items.some(o => o.pending)
  $("dock").hidden = empty || !$("refine").hidden
  $("hand").setAttribute("aria-pressed",String(!!board.handTool))
  $("pointer").setAttribute("aria-pressed",String(!board.handTool))
  $("copy-layer").disabled = busy || !board.selection
  $("remove-layer").disabled = busy || !board.selection || items.some(o => o.pending)
  for (const button of flipButtons) {
    button.disabled = busy || !board.transformItem
    button.setAttribute("aria-pressed", String(!!board.transformItem?.[button.dataset.flip]))
  }
  if (!edit || !items.length) return
  const single = layer && (board.transformPreview || layer)
  const preview = single ? [single] : items
  transformBar.hidden = copyLayerAction.hidden = false
  $("split-layer").hidden = !single
  $("multi-note").hidden = !!single
  transformBar.querySelector(".transform-fields").hidden = !single
  $("object-name").textContent = single ? single.name.replace(/^Layer (\d+)$/, "图层 $1") : "已选 " + items.length + " 个图层"
  const key = JSON.stringify(preview.map(o => [o.src,o.crop,o.x,o.y,o.w,o.h,o.flipX,o.flipY,o.angle,
    board.images.get(o.src)?.im.naturalWidth]))
  if (key !== lastPreview) {
    paintPreview($("preview"), preview)
    lastPreview = key
  }
}
$("enlarge").onclick = () => {
  paintPreview($("large-preview"), board.items)
  $("preview-dialog").showModal()
}
$("selection-png").onclick = () => run("export png")
$("remove-layer").onclick = () => run("delete")
$("top-export").onclick = () => changePanel("export")
function handTool(active) {
  board.handTool = active
  board.hovered = null
  board.el.style.cursor = active ? "grab" : "default"
  board.el.focus({preventScroll:true})
  board.draw()
}
$("hand").onclick = () => handTool(true)
$("pointer").onclick = () => handTool(false)
$("precision-step").addEventListener("click", () => handTool(false))

function render() {
  renderBar()
  layerPicker.render(ready)
  const empty = !board.doc.objects.length && !board.doc.frames.length
  const item = !board.frame && board.selected.length === 1 ? board.items[0] : null
  const key = JSON.stringify([store.project?.id,board.selected,board.frame,item?.pending])
  if (selectionKey !== key) {
    if (editingLayer !== item?.id) editingLayer = null
    selectionKey = key
    transformBar.classList.remove("expanded")
    if (panelMode !== "refine" || empty) panelMode = selectingFromList ? "edit" : ""
    if (!board.selected.length) selectionAnchor = null
    $("inspector").scrollTop = 0
  }
  const pending = item?.pending
  const image = panelMode ? null : splitImage()
  const mode = menu ? "commands" : empty ? "empty" : pending || image ? "split" : panelMode || "edit"
  const edit = mode === "edit", exporting = mode === "export"
  const step = empty ? 0 : mode === "split" ? 1 : exporting ? 4 : mode==="refine" ? 3 : 2
  for (const [i,button] of [...$("steps").querySelectorAll(":scope > button")].entries()) {
    button.classList.toggle("current",step === i)
    button.setAttribute("aria-current", step === i ? "step" : "false")
    button.classList.toggle("done",i < step)
    button.disabled = !ready || busy || (i > 0 && empty) ||
      (i===4 && !!pending) || (i===2 && !!pending)
  }
  $("empty").hidden = !ready || !empty || menu
  $("zoom-tools").hidden = empty
  if ($("inspector").dataset.mode !== mode) {
    $("inspector").dataset.mode = mode
    $("inspector").scrollTop = 0
  }
  $("inspector").hidden = mode === "empty"
  $("inspector").classList.toggle("unselected",!board.selection)
  $("panel-title").textContent = {commands:"命令",edit:"图层",split:"拆分图层",export:"导出文件"}[mode] || ""
  $("refine").hidden = mode!=="refine"
  if(mode==="refine"){ $("panel-title").textContent="图层精修"; board.refineRender?.() }
  $("total").hidden = !edit
  $("total").textContent = board.selected.length > 1 ? board.selected.length + " / " + board.doc.objects.length : board.doc.objects.length
  $("locate").hidden = !edit || !board.selection
  $("layers").hidden = !edit
  if (edit) renderList()
  $("split-info").hidden = !image
  $("split-cooperate").hidden = !!image?.crop
  $("progress").hidden = !pending || menu
  if (pending) $("job-state").textContent = board.progress.get(pending) || "正在拆分，可以继续编辑其他图片。"
  const layer = edit && board.transformItem
  renderTransform(layer && (board.transformPreview || layer))
  copyLayerAction.hidden = !layer
  renderWorkspace(edit, empty, layer)
  board.refreshRelations?.()
  $("command").hidden = !image && !menu
  selectionActions.hidden = transformBar.hidden && $("command").hidden
  selectionActions.classList.toggle("transforming",!!board.drag?.transform)
  if (!$("command").hidden) renderCommand($("command"),image)
  const prepared = image?.example && !image.split?.speed && !$("split-prompt").value.trim() && $("count").value==="6" && $("resolution").value==="512"
  $("split-note").textContent = prepared ? "使用预制的 6 个图层。修改参数或填写描述会启动本机模型。" : "Ming · "+(board.mingDevice||"本机")+" · "+(image?.crop?"仅拆当前图层":$("split-clean").checked?"拆图后检查重复与粘连，耗时较长":"直接保留原始分层，可稍后单独去重")+($("speed").value==="fast"?"。快速模式适合预览，可能出现碎片或重叠。":"")
  $("enter").textContent = menu ? "↵" : prepared ? "查看示例拆分结果" :
    $("split-clean").checked ? "开始拆分并去重" : "开始拆分 · Ming"
  $("enter").disabled = busy
  $("enter").setAttribute("aria-label",menu ? "执行命令" : $("enter").textContent)
  $("compare").hidden = !edit || !item?.originalSrc && !item?.job
  $("export-options").hidden = !exporting
  if (exporting) {
    const size = pngSize(board.selection)
    $("save-png").disabled = !size
    $("save-png").textContent = size?.scale < 1 ? "下载缩小版 PNG…" : "下载选中内容 PNG"
    $("png-size").textContent = size ? pngDescription(size) : "请先选中要导出的图层或画框。"
    const scene = selectedScene(board)
    $("scene-export").hidden = !scene
    if (scene) {
      const extent = pngSize(scene.base)
      $("scene-export-name").textContent = "所在画面 · " + scene.name
      $("scene-export-size").textContent = scene.layers.length + " 层，按底图边界导出。" + pngDescription(extent)
      $("scene-png").textContent = extent.scale < 1 ? "画面缩小版 PNG…" : "画面 PNG"
      const fitsPSD = extent.sourceWidth >= 16 && extent.sourceHeight >= 16 &&
        Math.max(extent.sourceWidth, extent.sourceHeight) <= 12000 &&
        extent.sourceWidth * extent.sourceHeight <= 24000000 && scene.layers.length <= 64
      $("scene-psd").disabled = !fitsPSD
      $("scene-psd").title = fitsPSD ? "保留所在画面的全部图层和隐藏状态" : "超出分层 PSD 尺寸或图层上限"
    }
    $("save-psd").textContent = board.currentFrame ? "导出画框 PSD" : "导出画布 PSD"
    $("export-name").textContent = !board.selection ? "全部画布图层" : board.currentFrame?.name || item?.name || "已选择 " + board.selected.length + " 个图层"
    $("original").hidden = !item?.crop
    $("zip-section").hidden = !item?.job && !item?.src.startsWith("/sample/layer_")
  }
  $("next").parentElement.hidden = !exporting && (!edit || !!board.selection)
  $("next").hidden = !exporting
  $("next").disabled = (!board.selection && !exporting) || busy
  $("next").textContent = exporting ? "返回编辑" : "导出文件 →"
  $("panel-tip").textContent = !edit || board.selection ? "" : (mac ? "点击图层编辑 · ⇧ 连选 · ⌘ 多选" : "点击图层编辑 · Shift 连选 · Ctrl 多选")
}
$("import-step").onclick = chooseImage
$("split-step").onclick = () => { if (board.transformItem && !board.transformItem.base) openSplit(board.transformItem); else board.openBatch() }
$("edit-step").onclick = () => changePanel("edit")
$("export-step").onclick = () => changePanel("export")
$("next").onclick = () => changePanel(panelMode === "export" ? "edit" : "export")
$("save-png").onclick = () => run("export png")
$("scene-png").onclick = attempt(async () => {
  const scene = selectedScene(board)
  if (!scene) throw Error("请先选中同一画面内的图层。")
  await savePng(scene.layers, scene.base, scene.name)
})
$("original").onclick = () => run("download original layer")
$("zip").onclick = () => board.items[0]?.job ? run("download layers") : download("/sample/layers.zip","午后家居.zip")
$("cancel-job").onclick = () => run("cancel split")
$("new-canvas").onclick = () => enabled() && createDialog()
$("add-example").onclick = attempt(() => example(true))
$("locate").onclick = () => zoomTo("selection")
$("fit").onclick = () => zoomTo("fit")
$("compare").onclick = () => {
  const item = board.transformItem
  $("source-img").src = item.job ? "/view?" + new URLSearchParams({type:"input",subfolder:"studio",filename:item.job+".png"}) : item.originalSrc
  $("source-dialog").showModal()
}
function showCommands(value = "") {
  if (!ready) return
  layerPicker.close()
  menu = true
  $("query").value = value
  board.draw()
  suggest()
  $("query").focus({ preventScroll: true })
}
const labels = {
  "split into layers": "拆分图层",
  "run live split": "使用本机模型拆分示例",
  "cancel split": "取消拆分",
  "create frame": "创建画框",
  "export png": "导出 PNG",
  "copy layer": "复制图层",
  "duplicate": "创建副本",
  "send to back": "置于底层",
  "bring to front": "置于顶层",
  "download original layer": "下载原始图层",
  "download layers": "下载图层包",
  "new canvas from selection": "从选区新建画布",
  "rename frame": "重命名画框",
  "delete": "删除",
  "paste": "粘贴",
  "add image": "添加图片",
  "new canvas": "新建画布",
  "open canvas": "打开画布",
  "rename canvas": "重命名画布",
  "save a copy": "另存副本",
  "fit canvas": "适应全部",
  "undo": "撤销",
  "redo": "重做",
  "room study": "体验示例",
  "engine status": "引擎状态"
}
function suggest() {
  const text = $("query").value.trim().toLowerCase(),
    container = $("suggestions")
  const choices = actions()
    .filter((a) => a.name.includes(text) || labels[a.name]?.includes(text))
    .slice(0, 16)
  container.replaceChildren(
    ...choices.map((a) => {
      const btn = document.createElement("button")
      btn.type = "button"
      btn.textContent = labels[a.name] || a.name
      btn.onclick = () => run(a.name)
      return btn
    }),
  )
  container.hidden = !menu || !choices.length
}
function updateLocation(project) {
  const url = new URL(location.href)
  url.searchParams.set("canvas", project.id)
  history.replaceState(null, "", url)
}
function recentCanvasIds() {
  try {
    const ids = JSON.parse(localStorage.getItem("ming.recentCanvases"))
    if (Array.isArray(ids)) return ids
  } catch {}
  return recentVisits
}
function rememberCanvas({ id, name, updated }) {
  if (store.project?.temporary && store.project.id === id) return
  const record = { id, name, updated }
  const index = canvases.findIndex((canvas) => canvas.id === id)
  if (index === -1) canvases.unshift(record)
  else canvases[index] = record
  recentVisits = [id, ...recentCanvasIds().filter((canvasId) => canvasId !== id)].slice(0, recentCanvasLimit)
  try {
    localStorage.setItem("ming.recentCanvases", JSON.stringify(recentVisits))
  } catch {}
}
let skippedCanvases = 0
function listCanvases() {
  if (!listingCanvases) {
    listingCanvases = request("/studio/canvases", {}, headers => {
      skippedCanvases = Number(headers.get("X-LayerLab-Skipped")) || 0
    })
      .then((list) => {
        if (!Array.isArray(list)) throw new Error("画布列表暂不可用")
        canvases = list
        return list
      })
      .finally(() => { listingCanvases = null })
  }
  return listingCanvases
}
async function activate(project) {
  ready = false
  listKey = ""
  dismiss()
  undo.length = redo.length = 0
  project.document = { ...newDocument(), ...project.document }
  separateLegacyCopies(project.document.objects)
  // Carry previously saved per-line instructions onto the images already on that canvas.
  const previous = project.document.settings
  if (previous.plan?.trim()) {
    const prompt = previous.plan.split(/\r?\n/).filter((line) => line.trim())
      .map((line, i) => `Layer ${i + 1}: ${line.trim()}`).join("\n")
    for (const item of project.document.objects)
      if (!item.split) item.split = { prompt, count: previous.count, resolution: previous.resolution }
    delete previous.plan
  }
  store.attach(project)
  $("save-warning").hidden = !project.temporary
  $("save-warning").title = project.temporary ? "临时画布，请下载本机备份或另存副本" : ""
  if (!project.temporary) updateLocation(project)
  status(idleHint)
  await board.load(project.document)
  board.historyStart(project)
  board.restoreBatch?.(project.id)
  rememberCanvas(project)
  ready = true
  board.resumePhotos?.(project.id)
  board.draw()
  splits?.poll()
}
async function openProject(id) {
  if (id === store.project.id) return
  await store.flush()
  await activate(await request("/studio/canvases/" + id))
}
const chooseCanvas = attempt(async (id) => {
  await openProject(id)
  $("picker").close()
  board.el.focus({ preventScroll: true })
})
function renderRecentCanvases() {
  const list = $("recent-canvases"), current = store.project
  const byId = new Map(canvases.map((canvas) => [canvas.id, canvas]))
  byId.set(current.id, current)
  const ids = [...new Set([current.id, ...recentCanvasIds(), ...byId.keys()])]
    .filter((id) => byId.has(id)).slice(0, recentCanvasLimit)
  if (ids.length === list.childElementCount && ids.every((id, i) => {
    const button = list.children[i]
    return button.dataset.canvasId === id && button.title === byId.get(id).name
  })) return
  const focusId = list.contains(document.activeElement) ? document.activeElement.dataset.canvasId : null
  list.replaceChildren(...ids.map((id) => {
    const button = document.createElement("button")
    button.type = "button"
    button.dataset.canvasId = id
    button.setAttribute("role", "menuitemradio")
    button.setAttribute("aria-checked", String(id === current.id))
    const name = document.createElement("span")
    name.textContent = button.title = byId.get(id).name
    button.append(name)
    return button
  }))
  if (focusId) {
    const next = [...list.children].find((button) => button.dataset.canvasId === focusId) || list.firstElementChild
    next?.focus({ preventScroll: true })
  }
}
function openRecentCanvases() {
  renderRecentCanvases()
  listCanvases().then(() => {
    if (!$("canvas-menu").hidden) renderRecentCanvases()
  }).catch(() => {})
}
function renderCanvasPicker() {
  const query = canvasSearch.value.trim().toLocaleLowerCase()
  const list = canvases.filter((canvas) => canvas.name.toLocaleLowerCase().includes(query))
  const results = $("projects")
  results.replaceChildren(
    ...list.map((p) => {
      const button = document.createElement("button")
      button.type = "button"
      if (p.id === store.project.id) button.setAttribute("aria-current", "true")
      const details = document.createElement("span")
      const name = document.createElement("span"), edited = document.createElement("time")
      name.className = "project-name"
      name.textContent = p.name
      const updated = new Date(p.updated * 1000)
      edited.dateTime = updated.toISOString()
      edited.textContent = canvasDate.format(updated)
      details.append(name, edited)
      button.append(details)
      button.onclick = () => chooseCanvas(p.id)
      return button
    }),
  )
  results.scrollTop = 0
  results.hidden = !list.length
  $("no-canvas-results").hidden = !!list.length
}
async function openPicker() {
  await listCanvases()
  $("picker-title").textContent = skippedCanvases
    ? "所有画布 · 已跳过 " + skippedCanvases + " 份无法读取的记录"
    : "所有画布"
  canvasSearch.value = ""
  renderCanvasPicker()
  $("picker").showModal()
  canvasSearch.focus({ preventScroll: true })
}
function nameDialog(title, initial, action) {
  $("picker").close()
  $("name-title").textContent = title
  $("name-error").hidden = true
  $("name").value = initial
  namingAction = action
  $("naming").showModal()
  $("name").select()
}
function createDialog(fromSelection = false) {
  const packet = fromSelection ? capture() : null
  nameDialog(fromSelection ? "从选区新建画布" : "新建画布", "", async (name) => {
    await store.flush()
    await activate(await createProject(name))
    if (packet) {
      await place(packet, board.center())
      board.fit(board.selection)
      changed()
    }
  })
}
function saveCopy() {
  nameDialog("另存副本", store.project.name.slice(0, 115) + " 副本", async (name) => {
    // A copy can still preserve this window's edits if the original has a save conflict.
    await store.flush().catch(() => {})
    const generation = store.generation
    const project = await copyProject(name, copyOf(board.doc))
    if (generation !== store.generation) {
      rememberCanvas(project)
      status("副本已保存。原画布有更新，已留在原画布。")
      return
    }
    await activate(project)
    status("已保存并打开独立副本。")
  })
}
function backupCanvas() {
  const name = store.project.name
  const backup = { format: "LayerLab/1", name, document: board.doc }
  const url = URL.createObjectURL(new Blob([JSON.stringify(backup)], { type: "application/json" }))
  download(url, name + ".layerlab.json")
  setTimeout(() => URL.revokeObjectURL(url), 60000)
  status("已下载画布布局和完整历史。恢复时需要保留本机素材库。")
}
$("canvas-backup").onchange = attempt(async (e) => {
  const [file] = e.target.files
  e.target.value = ""
  if (!file) return
  const backup = await file.text().then(JSON.parse).catch(() => null)
  const doc = backup?.document
  if (backup?.format !== "LayerLab/1" || typeof backup.name !== "string" ||
      !Array.isArray(doc?.objects) || !Array.isArray(doc.frames) ||
      !Array.isArray(doc.materialHistory ?? []) ||
      !doc.objects.every(o => typeof o?.id === "string" && typeof o.src === "string" &&
        [o.x, o.y, o.w, o.h].every(Number.isFinite))) {
    throw new Error("请选择由 LayerLab 下载的本机画布备份。")
  }
  await store.flush()
  await activate(await copyProject(backup.name.slice(0, 115) + " 恢复", doc))
  const missing = doc.objects.filter(o => !board.images.has(o.src)).length
  if (missing) status("已恢复布局和历史，有 " + missing + " 层找不到本机图片。", true)
  else status("备份已恢复为新画布。原画布保留。")
})
function addObject(info, at) {
  return { id: uid(), ...info, x: at.x - info.w / 2, y: at.y - info.h / 2 }
}
async function importFiles(files, point) {
  const imported=[], skipped=[]
  let n = 0
  const existing=bounds(board.doc.objects)
  let edge=existing ? existing.x+existing.w+64 : null
  const top=existing?.y ?? point.y
  for (const file of files) {
    let asset
    try {
      const supported = file.type ? ["image/png", "image/jpeg", "image/webp"].includes(file.type)
        : /\.(png|jpe?g|webp)$/i.test(file.name)
      if (!supported) throw new Error("仅支持 PNG、JPEG 或 WebP")
      if (file.size >= 64 * 1024 * 1024) throw new Error("需小于 64 MB")
      const form = new FormData()
      form.set("image", file, file.name || "Pasted image.png")
      status("正在添加图片…")
      asset = await request("/studio/assets", { method: "POST", body: form })
      await board.image(asset.url)
    } catch (err) {
      skipped.push((file.name || "粘贴图片") + "（" + err.message + "）")
      continue
    }
    const empty = !board.doc.objects.length
    checkpoint()
    const obj = addObject(
      {
        name: file.name || "Pasted image",
        src: asset.url,
        asset: asset.id,
        w: asset.width,
        h: asset.height,
      },
      { x: point.x + (n * 24) / board.camera.z, y: point.y + (n * 24) / board.camera.z },
    )
    if(edge!==null && (files.length>1 || !point.drop)){
      obj.x=edge
      obj.y=top
    } else if(files.length>1) obj.y=top
    edge=obj.x+obj.w+64
    board.doc.objects.push(obj)
    board.settle([obj])
    if (empty) {
      board.events.layout(board.doc)
      board.resize()
      board.fit(obj)
    }
    board.select([obj.id])
    changed()
    imported.push(obj.id)
    n++
  }
  if(n>1)board.select(imported)
  if(n>1 || (n && existing && !point.drop)) {board.fit(bounds(board.doc.objects));changed()}
  board.el.focus({ preventScroll: true })
  if (skipped.length) {
    status("已导入 " + n + " 张，跳过 " + skipped.length + " 个文件 · " + skipped.join("、"), true)
    return
  }
  status(n>1 ? "已选中 "+n+" 张图片，点击「拆分图层」批量处理" : "填写拆分要求，或按 Enter 自动拆分")
}
async function example(withBeach = true) {
  const empty = !board.doc.objects.length
  const room = {
    id: uid(),
    name: "午后家居",
    src: "/room-study.png",
    example: true,
    w: 576,
    h: 416,
  }
  const beach = { id: uid(), name: "海岸", src: "/sample/shoreline.jpg", w: 583, h: 388 }
  const existing = bounds(board.doc.objects)
  const c = empty ? { x: 0, y: 0 } : {x: existing.x + existing.w + 110, y: existing.y},
    phone = board.el.clientWidth < 560
  Object.assign(room, { x: c.x, y: c.y })
  Object.assign(beach, { x: c.x + (phone ? 42 : 699), y: c.y + (phone ? 518 : 94) })
  const objects = withBeach ? [beach, room] : [room]
  await Promise.all(objects.map(o => board.image(o.src)))
  checkpoint()
  board.doc.objects.push(...objects)
  board.events.layout(board.doc)
  board.resize()
  board.fit(bounds(board.doc.objects))
  board.select([room.id])
  changed()
  board.el.focus({ preventScroll: true })
  status("点击右侧按钮体验拆分，或按 Enter")
}
function makeFrame() {
  const b = bounds(board.items)
  if (!b) throw new Error("Select the objects to frame.")
  checkpoint()
  const frame = {
    id: uid(),
    name: "Frame " + (board.doc.frames.length + 1),
    members: [...board.selected],
    ...b,
  }
  board.doc.frames.push(frame)
  board.select([...board.selected], frame.id)
  changed()
  status("Double-click the frame name to focus. Enter exports it.")
}
function remove() {
  if (!board.selection) return
  if (!board.frame && board.items.some((o) => o.pending))
    throw new Error("Cancel the split before removing this image.")
  checkpoint()
  if (board.frame) board.doc.frames = board.doc.frames.filter((f) => f.id !== board.frame)
  else board.doc.objects = board.doc.objects.filter((o) => !board.selected.includes(o.id))
  board.select()
  changed()
}
function reorder(front) {
  const selected = board.items
  const others = board.doc.objects.filter((o) => !board.selected.includes(o.id))
  checkpoint()
  board.doc.objects = front ? [...others, ...selected] : [...selected, ...others]
  changed()
}
function capture() {
  if (!board.selection) throw new Error("Select something to copy.")
  const frame = board.currentFrame
  const ids = frame ? board.members(frame).map(o => o.id) : board.selected
  const { selected, whole } = groupSelection(board.doc.objects, ids, frame)
  const partial = new Set(board.doc.objects.filter(o => !selected.has(o.id)).map(o => o.stack))
  const objects = board.doc.objects.filter(o => selected.has(o.id)).map((o) => {
    const item = { ...o, copiedFrom:o.id, historySeed:board.historyFor(o.id) }
    if (item.stack && partial.has(item.stack)) item.stack = null
    delete item.pending
    delete item.started
    return item
  })
  return copyOf({ objects, whole, frame: frame || null, box: board.selection })
}
async function place(packet, at) {
  await Promise.all(packet.objects.map((o) => board.image(o.src, !!o.crop)))
  const dx = at.x - packet.box.x - packet.box.w / 2,
    dy = at.y - packet.box.y - packet.box.h / 2
  const shifted = (o) => ({ ...o, id: uid(), x: o.x + dx, y: o.y + dy })
  checkpoint()
  const objects = packet.objects.map(shifted),
    f = packet.frame && shifted(packet.frame)
  remapCopies(packet, objects, uid)
  board.doc.objects.push(...objects)
  if (f) {
    f.members = objects.map((o) => o.id)
    board.doc.frames.push(f)
  } else board.settle(objects)
  board.select(
    objects.map((o) => o.id),
    f?.id,
  )
  changed()
}
function pastePoint(packet) {
  if (board.last && !packet.objects.some((o) => board.selected.includes(o.id))) return board.last
  return nearSelection()
}
function nearSelection() {
  const b = board.selection
  return b
    ? { x: b.x + b.w / 2 + 20 / board.camera.z, y: b.y + b.h / 2 + 20 / board.camera.z }
    : board.last || board.center()
}
const marker = "LayerLab selection "
function remember() {
  const packet = { id: uid(), ...capture() }
  clipboard = packet
  try {
    localStorage.setItem("ming.clip", JSON.stringify(packet))
  } catch {}
  return packet
}
function remembered() {
  try {
    return JSON.parse(localStorage.getItem("ming.clip")) || clipboard
  } catch {
    return clipboard
  }
}
function selectionName() {
  return board.currentFrame?.name || (board.items.length > 1 ? store.project.name : board.items[0]?.name) || "Selection"
}
function pngDescription({ sourceWidth, sourceHeight, scale, width, height }) {
  return scale < 1
    ? `选区 ${sourceWidth} × ${sourceHeight} 像素，超出原尺寸导出上限。可缩小到 ${width} × ${height} 像素。`
    : `PNG 尺寸　${width} × ${height} 像素`
}
async function savePng(items, selection, name) {
  const size = pngSize(selection)
  if (!size) throw new Error("请先选中图片或画框。")
  const allowDownscale = size.scale < 1
  if (allowDownscale && !window.confirm(pngDescription(size) + "\n要下载缩小版 PNG 吗？")) return
  const url = URL.createObjectURL(await board.bitmap(items, selection, { allowDownscale }))
  download(url, filename(name))
  setTimeout(() => URL.revokeObjectURL(url), 60000)
  status(`已导出 PNG · ${size.width} × ${size.height} 像素`)
}
function download(url, name) {
  const a = document.createElement("a")
  a.href = url
  a.download = name
  document.body.append(a)
  a.click()
  a.remove()
}
function filename(name) {
  return name.replace(/\.[a-z0-9]{2,5}$/i, "").replace(/[^\p{L}\p{N}\s._-]/gu, "_") + ".png"
}
function preview(blob, name) {
  if (previewUrl) URL.revokeObjectURL(previewUrl)
  previewUrl = URL.createObjectURL(blob)
  $("png-name").textContent = name
  $("png-preview").src = previewUrl
  $("png-link").href = previewUrl
  $("png-link").download = filename(name)
  $("png").showModal()
}
function markSystemClipboard(packet) {
  // A native copy event can write text inside launchers that restrict the async image clipboard.
  const mark = (e) => {
    e.preventDefault()
    e.stopImmediatePropagation()
    e.clipboardData?.setData("text/plain", marker + packet.id)
  }
  document.addEventListener("copy", mark, true)
  try {
    document.execCommand("copy")
  } finally {
    document.removeEventListener("copy", mark, true)
  }
}
async function copySelection(showFallback = true, packet = remember(), marked = false) {
  if (!marked) markSystemClipboard(packet)
  const name = selectionName(),
    png = board.bitmap()
  if (navigator.clipboard?.write && window.ClipboardItem) {
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          "image/png": png,
          "text/plain": new Blob([marker + packet.id], { type: "text/plain" }),
        }),
      ])
      status("Copied. Paste on a canvas or into another app.")
      return
    } catch {}
  }
  if (showFallback) preview(await png, name)
  else await png
  status("Copied within the studio.")
}
async function paste() {
  const saved = remembered()
  if (navigator.clipboard?.read) {
    try {
      const entries = await navigator.clipboard.read()
      for (const item of entries) {
        const tag = item.types.includes("text/plain")
          ? await (await item.getType("text/plain")).text()
          : ""
        if (saved && tag === marker + saved.id) {
          await place(saved, pastePoint(saved))
          return
        }
        const type = item.types.find((t) => ["image/png", "image/jpeg", "image/webp"].includes(t))
        if (type) {
          const blob = await item.getType(type)
          await importFiles(
            [new File([blob], "Pasted image", { type })],
            board.last || board.center(),
          )
          return
        }
      }
    } catch {}
  }
  if (saved) {
    await place(saved, pastePoint(saved))
    return
  }
  throw new Error("Use your device’s Paste command or drop an image.")
}
function actions() {
  const list = [],
    add = (name, fn, aliases = []) => list.push({ name, fn, aliases })
  const item = board.items.length === 1 ? board.items[0] : null
  if (item && !board.frame && !item.pending) {
    add("split into layers", () => openSplit(item), [
      "split",
      "separate",
      "separate layers",
    ])
    if (item.example)
      add("run live split", () => {
        const draft = splitDraft(item)
        return splits.start(item, { ...draft, speed: splitSpeed(draft) }, config, true)
      }, [
        "run split",
      ])
  }
  if (item?.pending) add("cancel split", () => splits.cancel(item))
  if (board.selection) {
    if (!board.frame) add("create frame", makeFrame, ["frame"])
    add(
      "export png",
      () => savePng(undefined, board.selection, selectionName()),
      ["export"],
    )
    add("copy layer", copySelection, ["copy", "copy selection"])
    add("duplicate", () => place(capture(), nearSelection()))
    add("send to back", () => reorder(false), ["use as background", "background"])
    add("bring to front", () => reorder(true))
    if (item?.crop) add("download original layer", () => download(item.src, filename(item.name)))
    const jobs = new Set(board.items.map((o) => o.job))
    if (jobs.size === 1 && board.items[0]?.job)
      add(
        "download layers",
        () => download("/studio/jobs/" + board.items[0].job + "/layers.zip", "ming-layers.zip"),
        ["zip"],
      )
    add("new canvas from selection", () => createDialog(true))
    if (board.frame)
      add("rename frame", () => {
        const f = board.currentFrame
        nameDialog("重命名画框", f.name, (name) => {
          checkpoint()
          f.name = name
          changed()
        })
      })
    add("delete", remove, ["remove"])
  }
  add("paste", paste)
  add("add image", () => $("file").click(), ["import"])
  add("new canvas", () => createDialog())
  add("open canvas", openPicker, ["canvases", "switch canvas"])
  add("rename canvas", () =>
    nameDialog("重命名画布", store.project.name, (name) => {
      store.project.name = name
      changed()
    }),
  )
  add("save a copy", saveCopy, ["save copy"])
  add("fit canvas", () => zoomTo("fit"), ["fit", "zoom to fit"])
  if (undo.length) add("undo", () => restoreHistory(undo, redo))
  if (redo.length) add("redo", () => restoreHistory(redo, undo))
  add("room study", example)
  add("engine status", async () => {
    const h = await request("/studio/health")
    status(h.device + (h.memory_profile === "offload" ? " · CPU offload" : " · Local inference"))
  })
  return list
}
const run = attempt(async (value) => {
  const text = (value.trim() || defaultCommand()).toLowerCase()
  const action = actions().find((a) => a.name === text || labels[a.name]?.toLowerCase() === text || a.aliases.includes(text))
  if (!action) {
    showCommands(value)
    throw new Error("Choose a command for the current selection.")
  }
  dismiss()
  board.el.focus({ preventScroll: true })
  await action.fn()
})
$("split-layer").onclick = () => run("split into layers")
$("copy-layer").onclick = () => run("copy layer")
$("command").onsubmit = (e) => {
  e.preventDefault()
  if (splitImage()) submitSplit()
  else run($("query").value)
}
promptField.oninput = () => editDraft({ prompt: promptField.value })
promptField.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    $("command").requestSubmit()
  }
}
$("count").onchange = () => {
  const count = Number($("count").value)
  const prompt = promptField.value
  const mention = requestedLayers(prompt)
  editDraft({ count, prompt: mention
    ? prompt.slice(0, mention.start) + count + prompt.slice(mention.end)
    : prompt })
}
$("resolution").onchange = () => editDraft({ resolution: Number($("resolution").value) })
$("speed").onchange = () => editDraft({ speed: $("speed").value })
$("split-clean").onchange = () => editDraft({ cleanup: $("split-clean").checked })
$("query").onfocus = () => {
  menu = true
  suggest()
}
$("query").oninput = suggest

// Top bar: canvas menu, adding images, history, zoom, commands and the shortcuts sheet.
function zoomTo(target) {
  if (target === "fit") board.fit(bounds([...board.doc.objects, ...board.doc.frames]))
  else if (target === "selection") {
    const selection = board.selection || bounds(board.doc.objects)
    board.fit(selection)
  } else if (target === "actual") board.zoomAt(board.viewCenter(), 1 / board.camera.z)
  else board.zoomAt(board.viewCenter(), target)
  board.draw()
  changed()
}
function chooseImage() {
  if (!enabled()) return
  board.last = board.center()
  $("file").click()
}
const closers = []
function closeMenus() {
  for (const close of closers) close()
}
function menuButton(button, menu, onChoose, onOpen) {
  const itemSelector = "[role=menuitem], [role=menuitemradio]"
  const items = () => [...menu.querySelectorAll(itemSelector)]
  const close = (focus = false) => {
    if (menu.hidden) return
    menu.hidden = true
    button.setAttribute("aria-expanded", "false")
    if (focus) button.focus()
  }
  closers.push(close)
  button.onclick = () => {
    if (!menu.hidden) return close(true)
    if (!enabled()) return
    closeMenus()
    onOpen?.()
    menu.hidden = false
    button.setAttribute("aria-expanded", "true")
    items()[0].focus()
  }
  menu.addEventListener("keydown", (e) => {
    const list = items(),
      i = list.indexOf(document.activeElement)
    if (e.key === "Tab") return close()
    // Keys inside an open menu never reach the canvas shortcuts.
    e.stopPropagation()
    if (e.key === "Escape") close(true)
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault()
      list[(i + (e.key === "ArrowDown" ? 1 : list.length - 1)) % list.length].focus()
    }
  })
  menu.addEventListener("click", (e) => {
    const item = e.target.closest(itemSelector)
    if (!item) return
    close(true)
    if (enabled()) onChoose(item)
  })
}
document.addEventListener("pointerdown", (e) => {
  if (!e.target.closest(".menu-wrap")) closeMenus()
})
menuButton($("canvas-button"), $("canvas-menu"), (item) => {
  const { canvas, canvasId } = item.dataset
  if (canvasId) chooseCanvas(canvasId)
  else if (canvas === "new") createDialog()
  else if (canvas === "all") attempt(openPicker)()
  else if (canvas === "copy") saveCopy()
  else if (canvas === "backup") backupCanvas()
  else if (canvas === "restore") $("canvas-backup").click()
  else
    nameDialog("重命名画布", store.project.name, (name) => {
      store.project.name = name
      rememberCanvas(store.project)
      changed()
    })
}, openRecentCanvases)
menuButton($("zoom-button"), $("zoom-menu"), (item) => zoomTo(item.dataset.zoom))
$("zoom-in").onclick = () => enabled() && zoomTo(1.22)
$("zoom-out").onclick = () => enabled() && zoomTo(1 / 1.22)
$("undo").onclick = attempt(() => restoreHistory(undo, redo))
$("redo").onclick = attempt(() => restoreHistory(redo, undo))
$("help").onclick = () => $("guide").showModal()
// theme.js picks the saved or system theme before paint; this button switches it and remembers the choice.
function renderTheme() {
  const dark = window.layerlabTheme?.get() === "dark"
  const label = dark ? "切换浅色模式" : "切换深色模式"
  $("theme").setAttribute("aria-label", label)
  $("theme").title = label
  $("theme-icon").setAttribute("href", dark ? "#i-sun" : "#i-moon")
}
$("theme").onclick = () =>
  window.layerlabTheme?.set(window.layerlabTheme.get() === "dark" ? "light" : "dark")
window.addEventListener("layerlab-theme", () => {
  board.refreshTheme()
  renderTheme()
  board.draw()
})
renderTheme()
$("commands").onclick = () => showCommands()
$("choose").onclick = chooseImage
for (const key of document.querySelectorAll("kbd[data-mod]"))
  key.textContent = (mac ? "⌘" : "Ctrl+") + key.textContent
for (const key of document.querySelectorAll("kbd[data-alt]")) key.textContent = mac ? "⌥" : "Alt"
$("undo").title = `撤销 (${mac ? "⌘Z" : "Ctrl+Z"})`
$("redo").title = `重做 (${mac ? "⇧⌘Z" : "Ctrl+Shift+Z"})`
$("zoom-in").title = `Zoom in (${mac ? "⌘+" : "Ctrl++"})`
$("zoom-out").title = `Zoom out (${mac ? "⌘−" : "Ctrl+−"})`
for (const button of flipButtons) {
  button.onclick = () => {
    const item = board.transformItem, key = button.dataset.flip
    if (enabled() && item) board.changeTransform(item, { [key]: !item[key] })
  }
}
for (const input of transformInputs) {
  const key = input.dataset.transform
  let editing
  input.onfocus = () => { editing = board.transformItem }
  input.onchange = () => {
    const item = board.transformItem, value = input.valueAsNumber
    if (!item || item !== editing || !enabled()) return
    if (!Number.isFinite(value) || (key !== "angle" && value <= 0)) {
      status(key === "angle" ? "Enter a rotation in degrees." : "Enter a size greater than zero.", true)
    } else if (value !== transformValue(item, key)) {
      const values = key === "angle" ? { angle: normalizedAngle(value) } : resizedLayer(item, value / item[key])
      if (Object.values(values).every(Number.isFinite)) board.changeTransform(item, values)
      else status("Enter a smaller size.", true)
    }
    input.value = transformValue(item, key)
  }
  input.onkeydown = (e) => {
    if (e.key !== "Enter" && e.key !== "Escape") return
    e.preventDefault()
    e.stopPropagation()
    if (e.key === "Escape" && board.transformItem) input.value = transformValue(board.transformItem, key)
    board.el.focus({ preventScroll: true })
  }
}
$("browse").onclick = attempt(openPicker)
$("new-project").onclick = () => createDialog()
canvasSearch.oninput = renderCanvasPicker
canvasSearch.onkeydown = (e) => {
  const results = $("projects")
  if (!results.firstElementChild || e.isComposing) return
  if (e.key === "ArrowDown") {
    e.preventDefault()
    results.firstElementChild.focus()
  } else if (e.key === "Enter" && results.childElementCount === 1) {
    e.preventDefault()
    results.firstElementChild.click()
  }
}
$("example").onclick = attempt(() => example(false))
$("file").onchange = attempt(async (e) => {
  const files = [...e.target.files]
  e.target.value = ""
  await importFiles(files, board.last || board.center())
})
$("name-form").onsubmit = (e) => {
  e.preventDefault()
  const name = $("name").value.trim()
  if (name)
    attempt(async () => {
      $("name-error").hidden = true
      try {
        await namingAction(name)
        $("naming").close()
      } catch (error) {
        $("name-error").textContent = error.message
        $("name-error").hidden = false
        throw error
      }
    })()
}
document
  .querySelectorAll("[data-close]")
  .forEach((b) => (b.onclick = () => b.closest("dialog").close()))
$("studio").ondragover = (e) => {
  if (e.dataTransfer.types.includes("Files")) e.preventDefault()
}
$("studio").ondrop = (e) => {
  e.preventDefault()
  if (enabled()) attempt(importFiles)([...e.dataTransfer.files], {...board.world(board.local(e)),drop:true})
}
document.addEventListener("copy", (e) => {
  if (
    !enabled() ||
    editable(e.target) ||
    document.querySelector("dialog[open]") ||
    !board.selection
  )
    return
  const packet = remember()
  e.clipboardData?.setData("text/plain", marker + packet.id)
  e.preventDefault()
  copySelection(false, packet, true).catch((err) => status(err.message, true))
})
document.addEventListener("paste", (e) => {
  if (!enabled() || editable(e.target) || document.querySelector("dialog[open]")) return
  clearTimeout(pasteTimer)
  const saved = remembered(),
    tag = e.clipboardData?.getData("text/plain"),
    files = [...(e.clipboardData?.files || [])]
  if (saved && tag === marker + saved.id) {
    e.preventDefault()
    attempt(place)(saved, pastePoint(saved))
  } else if (files.length) {
    e.preventDefault()
    attempt(importFiles)(files, board.last || board.center())
  } else if (saved && !tag) {
    e.preventDefault()
    attempt(place)(saved, pastePoint(saved))
  }
})
function nudge(dx, dy) {
  checkpoint()
  for (const o of [...board.items, ...(board.currentFrame ? [board.currentFrame] : [])]) {
    o.x += dx
    o.y += dy
  }
  if (!board.frame) board.settle(board.items)
  changed()
}
document.addEventListener("keydown", (e) => {
  if ($("relations-toggle").getAttribute("aria-checked")==="true") return
  if (!enabled() || e.isComposing || document.querySelector("dialog[open]")) return
  if (board.drag?.transform) {
    if (e.key === "Escape") board.endTransform()
    e.preventDefault()
    return
  }
  if (layerPicker.open && e.key === "Escape") {
    const trigger = layerPicker.buttons.get(layerPicker.open)
    layerPicker.close()
    board.draw()
    trigger?.focus({ preventScroll: true })
    return
  }
  if (e.key === "Escape") {
    dismiss()
    board.el.focus()
    board.select()
    return
  }
  if (editable(e.target) || e.target.closest("#layer-picker, #layer-badges") || (e.target.closest("button") && ["Enter"," "].includes(e.key))) return
  const mod = e.ctrlKey || e.metaKey,
    k = e.key.toLowerCase()
  if (mod) {
    if (k === "c" && board.selection && navigator.clipboard?.write && window.ClipboardItem) {
      e.preventDefault()
      copySelection(false).catch((err) => status(err.message, true))
    }
    if (k === "z") {
      e.preventDefault()
      attempt(restoreHistory)(e.shiftKey ? redo : undo, e.shiftKey ? undo : redo)
    }
    if (k === "d" && board.selection) {
      e.preventDefault()
      run("duplicate")
    }
    if (k === "v" && remembered()) {
      clearTimeout(pasteTimer)
      pasteTimer = setTimeout(() => {
        const packet = remembered()
        if (enabled() && packet) attempt(place)(packet, pastePoint(packet))
      }, 300)
    }
    if (k === "a") {
      e.preventDefault()
      board.select(board.doc.objects.filter(o => !o.hidden).map((o) => o.id))
    }
    if (k === "k") {
      e.preventDefault()
      showCommands()
    }
    const zoom = { "=": 1.22, "+": 1.22, "-": 1 / 1.22, 0: "actual" }[k]
    if (zoom) {
      e.preventDefault()
      zoomTo(zoom)
    }
    return
  }
  if (e.altKey || e.target.closest("#layer-transform")) return
  // On a focused canvas with a selected image, typing starts its split prompt instead.
  if (e.shiftKey && (e.code === "Digit1" || e.code === "Digit2") && !(e.target === board.el && splitImage())) {
    e.preventDefault()
    zoomTo(e.code === "Digit1" ? "fit" : "selection")
    return
  }
  if (k === " " && e.target === board.el) {
    e.preventDefault()
    board.space = true
    return
  }
  if (k === "tab" && e.target === board.el && board.doc.objects.length && !e.shiftKey) {
    const visible = board.doc.objects.filter(o => !o.hidden)
    const index = visible.findIndex((o) => o.id === board.selected.at(-1))
    if (index < visible.length - 1) {
      e.preventDefault()
      board.select([visible[index + 1].id])
    }
    return
  }
  if (k === "enter" && e.target === board.el) {
    e.preventDefault()
    if (splitImage()) submitSplit()
    else if (board.selection) run("")
    else showCommands()
    return
  }
  if (k === "delete" || k === "backspace") {
    if (board.selection) {
      e.preventDefault()
      run("delete")
    }
    return
  }
  const move = { arrowleft: [-1, 0], arrowright: [1, 0], arrowup: [0, -1], arrowdown: [0, 1] }[k]
  if (move && board.selection) {
    e.preventDefault()
    nudge(...move.map((v) => v * (e.shiftKey ? 10 : 1)))
    return
  }
  if (k !== "/" && e.key.length === 1 && e.target === board.el && splitImage()) {
    e.preventDefault()
    promptField.focus()
    promptField.setRangeText(e.key, promptField.value.length, promptField.value.length, "end")
    editDraft({ prompt: promptField.value })
  } else if (k === "/" || (/^[a-z]$/i.test(e.key) && e.target === board.el)) {
    e.preventDefault()
    showCommands(k === "/" ? "" : e.key)
  }
})
window.addEventListener("keyup", (e) => {
  if (e.key === " ") board.space = false
})
window.addEventListener("blur", () => {
  board.space = false
  board.endTransform()
})
window.addEventListener("beforeunload", (e) => {
  if (store.dirty || busy || board.batchBusy) {
    e.preventDefault()
    e.returnValue = ""
  }
})
document.addEventListener("visibilitychange", () => {
  if (document.hidden) store.flush().catch(() => {})
})
async function init() {
  let indexUnavailable = false
  const [presets, projects, health] = await Promise.all([
    request("/presets.json"),
    listCanvases().catch(() => { indexUnavailable = true; return [] }),
    request("/studio/health"),
  ])
  config = presets.example
  board.mingDevice=health.device
  board.runMing=(...args)=>splits.splitForBatch(...args)
  board.projectId=()=>store.project?.id
  board.taskReady=()=>enabled()&&!board.drag
  board.flushBatch=()=>store.flush()
  board.restoreBatch=id=>splits.restoreBatch(id)
  speeds = health.speeds || ["exact"]
  for (const id of ["speed", "photos-speed"]) {
    const select = $(id)
    select.replaceChildren(...speeds.map(speed => {
      const steps = health.speed_steps?.[speed]
      return new Option((speed === "fast" ? "快速" : "标准") + (steps ? " · "+steps+" 步" : ""), speed)
    }))
    select.labels[0].hidden = select.hidden = speeds.length < 2
  }
  const requested = new URLSearchParams(location.search).get("canvas")
  const candidates = new Set(projects.map(p => p.id))
  if (indexUnavailable && /^[0-9a-f-]{36}$/.test(requested)) candidates.add(requested)
  let project, unreadable = 0
  for (const id of new Set([requested, ...candidates])) {
    if (!candidates.has(id)) continue
    try {
      const saved = await request("/studio/canvases/" + id)
      if (!Array.isArray(saved.document?.objects) || !Array.isArray(saved.document.frames))
        throw new Error("画布结构不完整")
      project = saved
      break
    } catch (err) {
      unreadable++
      if (!err.status || err.status >= 500) break
    }
  }
  if (!project && !indexUnavailable && !unreadable && !skippedCanvases) {
    try { project = await createProject("未命名画布") }
    catch { indexUnavailable = true }
  }
  // Keep the requested URL intact for reload. A storage outage must neither
  // overwrite a good canvas nor leave empty copies behind on each retry.
  project ||= { id: "draft-" + uid(), name: "临时画布", document: newDocument(), temporary: true }
  splits = new Splits(board, { active: enabled, changed, checkpoint, status })
  await activate(project)
  if (project.temporary)
    status("画布列表或存储暂不可用，已打开临时画布。请下载本机备份，恢复连接后可另存副本。", true)
  else if (indexUnavailable)
    status("暂时无法读取画布列表，可继续操作或从画布菜单恢复本机备份。", true)
  else if (requested && project.id !== requested)
    status("指定画布暂时无法打开，可从画布菜单切换或恢复本机备份。", true)
  else if (skippedCanvases || unreadable)
    status("跳过了 " + (skippedCanvases + unreadable) + " 份无法读取的画布记录，原文件已保留。", true)
  let last
  try {
    last = JSON.parse(localStorage.getItem("ming.last"))
  } catch {}
  if (!requested && !indexUnavailable && !unreadable && !skippedCanvases && !board.doc.objects.length && last?.id) {
    try {
      const job = await request("/studio/jobs/" + last.id)
      const src =
        "/view?" +
        new URLSearchParams({ type: "input", subfolder: "studio", filename: job.id + ".png" })
      const { im } = await board.image(src),
        s = last.settings || {}
      const obj = {
        id: uid(),
        name: s.fileName || "午后家居",
        src,
        sourceJob: job.id,
        pending: job.id,
        started: last.started,
        w: im.naturalWidth,
        h: im.naturalHeight,
        x: 0,
        y: 0,
      }
      board.doc.objects.push(obj)
      obj.split = {
        count: Number(s.count) || 6,
        resolution: Number(s.resolution) || 512,
        prompt: s.plan || "",
      }
      board.fit(obj)
      board.select([obj.id])
      changed()
      await store.flush()
      localStorage.removeItem("ming.last")
      splits.poll()
    } catch {
      status("The previous run could not be restored. Your saved files remain in the studio.", true)
    }
  }
}
init().catch((err) => status(err.message + " Reopen the studio to retry.", true))

bindPrecision({board, store, status, checkpoint, changed, attempt, download, filename, dismiss, changePanel, enabled})

bindRelations(board)
function fitScene(items){
  board.fit(bounds(items))
  board.draw()
  changed()
}
function renderListHeaders(){
  for(const h of $("layers").querySelectorAll(".scene-group"))
    h.firstChild.setAttribute("aria-expanded",String(!folded.has(h.dataset.group)))
}
menuButton($("scenes"),$("scene-list"),item=>item.action(),()=>{
  const list=$("scene-list")
  list.replaceChildren()
  const add=(name,action)=>{
    const button=document.createElement("button")
    button.role="menuitem"
    button.textContent=name
    button.action=action
    list.append(button)
  }
  add(flat?"按画面分组":"按全局层级排列",()=>{flat=!flat;renderList()})
  add("移动检查",()=>$("motion-check").click())
  add("适应全部画面",()=>zoomTo("fit"))
  const {groups,labels}=scenes(board.doc.objects)
  for(const [base,items] of groups)add(labels.get(base),()=>fitScene(items))
  add("定位选中",()=>zoomTo("selection"))
  if(!$("compare").hidden)add("原图对比",()=>$("compare").click())
})
$("find-layer").onclick=()=>{
  const input=$("layer-search")
  input.hidden=!input.hidden
  input.value=""
  filterRows()
  if(!input.hidden)input.focus()
}
$("layer-search").oninput=filterRows
$("filter-layer").onclick=e=>{
  const b=e.currentTarget
  b.setAttribute("aria-pressed",String(b.getAttribute("aria-pressed")!=="true"))
  filterRows()
}
$("free").onclick=()=>{
  if($("relations-toggle").getAttribute("aria-checked")==="true")$("relations-toggle").click()
}
$("trace").onclick=()=>$("relations-toggle").click()
$("keys").onclick=()=>$("shortcuts").showModal()
$("duplicate").onclick=()=>$("copy-layer").click()
$("discard").onclick=()=>$("remove-layer").click()
$("extra").onclick=()=>transformBar.classList.toggle("expanded")
$("edges").onclick=()=>{
  $("precision-step").click()
  if(!$("r-mask").hidden)$("r-mask").click()
}
for(const id of ["commands","theme","add-example"])$(id).addEventListener("click",()=>closeMenus())
bindMotion(board)
