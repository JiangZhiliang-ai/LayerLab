import { scenes,isMaterial } from "./scenes.js"
import { layerBounds } from "./layer-geometry.js"

// Older canvases kept the job or sample URL and the crop, but no stack ID.
// Match each distinct output to a base at the same original image position.
export function restoreLayerStacks(objects) {
  const runs = new Map()
  for (const layer of objects) {
    if (!layer.crop || layer.stack !== undefined) continue
    const run = layer.job || (/^\/sample\/layer_\d+\.png$/.test(layer.src) && "room-study")
    if (!run) continue
    if (!runs.has(run)) runs.set(run, [])
    runs.get(run).push(layer)
  }
  function origin(layer) {
    return [layer.x - layer.crop[0] * layer.w / layer.crop[2],
      layer.y - layer.crop[1] * layer.h / layer.crop[3]]
  }
  for (const layers of runs.values()) {
    const bases = layers.filter(layer => layer.base)
    if (!bases.length) {
      // Without a base there is no reliable way to pair repeated copies.
      const unique = new Set(layers.map(layer => layer.src)).size === layers.length
      for (const layer of layers) layer.stack = unique ? layers[0].id : layer.id
      continue
    }
    const candidates = []
    for (const base of bases) {
      base.stack = base.id
      const [bx, by] = origin(base)
      const taken = new Set([base.src])
      for (const layer of layers) {
        if (layer.base) continue
        const [x, y] = origin(layer)
        candidates.push({ layer, base, taken, distance: Math.hypot(x - bx, y - by) })
      }
    }
    for (const { layer, base, taken } of candidates.sort((a, b) => a.distance - b.distance)) {
      if (layer.stack !== undefined || taken.has(layer.src)) continue
      layer.stack = base.id
      taken.add(layer.src)
    }
    for (const layer of layers) if (layer.stack === undefined) layer.stack = null
  }
}

export class LayerPicker {
  constructor(board, badges, panel) {
    this.board = board
    this.badges = badges
    this.panel = panel
    this.buttons = new Map()
    this.open = null
    this.panelKey = ""
  }
  close() {
    this.open = null
    this.panel.hidden = true
    this.panelKey = ""
  }
  toggle(id) {
    if (!this.board.events.enabled()) return
    const opening = this.open !== id
    this.board.events.dismiss()
    if (opening) this.open = id
    this.board.draw()
    if (opening) {
      const first = this.panel.querySelector('[aria-pressed="true"]') || this.panel.firstElementChild
      first?.focus({ preventScroll: true })
    }
  }
  fill(layers) {
    const key = JSON.stringify(layers.map(layer => [
      layer.id, layer.src, layer.crop, layer.name, layer.w, layer.h, layer.angle, layer.flipX, layer.flipY,
      !!this.board.images.get(layer.src)?.im.complete,
    ]))
    if (key !== this.panelKey) {
      this.panelKey = key
      this.panel.replaceChildren(...layers.map(layer => {
        const button = document.createElement("button")
        button.type = "button"
        button.dataset.layer = layer.id
        const thumb = document.createElement("canvas")
        thumb.width = 108
        thumb.height = 80
        thumb.setAttribute("aria-hidden", "true")
        const im = this.board.images.get(layer.src)?.im
        if (im?.naturalWidth) {
          const box = layerBounds(layer)
          const scale = Math.min(100 / box.w, 72 / box.h)
          this.board.paint(thumb.getContext("2d"), layer,
            (108 - layer.w * scale) / 2, (80 - layer.h * scale) / 2, scale)
        }
        const name = document.createElement("span")
        name.textContent = layer.name
        button.title = layer.name
        button.append(thumb, name)
        button.onclick = (e) => {
          if (!this.board.events.enabled() || this.board.secondaryClick(e)) return
          if (e.shiftKey || this.board.selectionModifier(e)) {
            this.board.toggleSelection(layer.id)
            return
          }
          this.close()
          this.board.select([layer.id])
          this.board.pickedLayer = layer.id
          this.board.el.focus({ preventScroll: true })
        }
        return button
      }))
    }
    for (const button of this.panel.children)
      button.setAttribute("aria-pressed", String(this.board.selected.includes(button.dataset.layer)))
  }
  render(ready) {
    const { board, buttons, panel } = this
    const groups = new Map()
    const {labels,groups:all}=scenes(board.doc.objects)
    if (ready) for (const [base,layers] of all) {
      // A matching frame title already labels its only picture. In a
      // comparison sheet a second badge would cover the pixels under review.
      if (layers.length === 1 && !base.stack && board.doc.frames.some(f =>
        f.name === base.name && f.members?.length === 1 && f.members[0] === base.id &&
        f.x <= base.x && f.y <= base.y &&
        f.x + f.w >= base.x + base.w && f.y + f.h >= base.y + base.h)) continue
      if (!base.hidden && (!isMaterial(base)||base.stack)) groups.set(base.id, layers)
    }
    if (!groups.has(this.open)) this.close()
    for (const [id, button] of buttons) {
      if (groups.has(id)) continue
      button.remove()
      buttons.delete(id)
    }
    const { w, h } = board.size
    const minTop = (board.insetTop || 0) + 4
    const placed = []
    for (const [id, layers] of groups) {
      const anchor = layers.find(layer => layer.id===id)
      const box = layerBounds(anchor), p = board.screen(box)
      const right = p.x + box.w * board.camera.z
      const bottom = p.y + box.h * board.camera.z
      let button = buttons.get(id)
      if (!button) {
        button = document.createElement("button")
        button.type = "button"
        button.setAttribute("aria-controls", panel.id)
        button.onclick = () => this.toggle(id)
        this.badges.append(button)
        buttons.set(id, button)
      }
      const count = layers.length + " 层"
      const widthPx = Math.round(Math.min(w,right)-Math.max(0,p.x))
      const title = labels.get(anchor)
      const size = Math.round(anchor.w)+" × "+Math.round(anchor.h)
      const key = JSON.stringify([title,count,size,widthPx>=245,widthPx>=130])
      if (button.dataset.label!==key) {
        button.dataset.label=key
        button.innerHTML='<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2" ry="2"></rect><circle cx="9" cy="9" r="2"></circle><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"></path></svg><strong></strong><span></span><small></small>'
        button.children[1].textContent=widthPx>=130?title:""
        button.children[2].textContent=count
        button.children[3].textContent=widthPx>=245?size:""
      }
      button.style.width=Math.max(78,Math.min(w-8,widthPx))+"px"
      button.setAttribute("aria-label", count + " · 选择图层")
      button.hidden = widthPx<50 || p.x > w || p.y > h || right < 0 || bottom < minTop
      if (button.hidden && this.open === id) this.close()
      button.setAttribute("aria-expanded", String(id === this.open))
      if (button.hidden) continue
      const width = button.offsetWidth, height = button.offsetHeight
      const left = Math.max(4, Math.min(w - width - 4, p.x))
      let top = Math.max(minTop, p.y - height - 6)
      // Also allow the frame name directly above a framed stack to be clicked.
      if (board.doc.frames.some(f => Math.abs(f.y - box.y) * board.camera.z < 22 &&
        Math.abs(f.x - box.x) * board.camera.z < width)) top = Math.max(minTop, p.y + 5)
      for (const rect of placed)
        if (left < rect.right && left + width > rect.left && top < rect.bottom && top + height > rect.top)
          top = rect.bottom + 3
      placed.push({ left, right: left + width, top, bottom: top + height })
      button.style.transform = `translate(${left}px,${top}px)`
      if (this.open !== id) continue
      this.fill([...layers].reverse().filter(o=>!o.hidden))
      panel.hidden = false
      panel.style.left = Math.max(4, Math.min(w - panel.offsetWidth - 4, left)) + "px"
      const below = top + height + 4
      panel.style.top = (below + panel.offsetHeight <= h - 4 ? below : Math.max(minTop, top - panel.offsetHeight - 4)) + "px"
    }
  }
}
