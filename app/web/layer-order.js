// Rows run front to back. Report an insertion index in that same order,
// excluding all dragged rows. Only a completed drop changes the document.
export function bindLayerOrder(list, enabled, move) {
  let drag, frame
  const marker = document.createElement("div")
  marker.className = "layer-insertion"
  const ghost = document.createElement("div")
  ghost.className = "layer-ghost"
  ghost.setAttribute("aria-hidden", "true")

  function group(row) {
    return row.classList.contains("chosen") ? [...list.querySelectorAll(".chosen")] : [row]
  }
  function target() {
    const { x, y, moving } = drag
    const box = list.getBoundingClientRect()
    if (x < box.left - 12 || x > box.right + 12 || y < box.top - 16 || y > box.bottom + 16) {
      marker.hidden = true
      return null
    }
    const rows = [...list.querySelectorAll(".object-row")].filter(el => !moving.includes(el))
    const visible=rows.filter(el=>!el.hidden)
    if(!visible.length)return null
    const before = visible.find(el => {
      const rect = el.getBoundingClientRect()
      return y < rect.top + rect.height / 2
    })
    const edge = before ? before.getBoundingClientRect().top : visible.at(-1).getBoundingClientRect().bottom
    marker.hidden = false
    marker.style.top = Math.max(box.top, Math.min(box.bottom, edge)) - 1 + "px"
    marker.style.left = box.left + 12 + "px"
    marker.style.width = box.width - 24 + "px"
    return before ? rows.indexOf(before) : rows.indexOf(visible.at(-1))+1
  }
  function scroll() {
    if (!drag?.active || !drag.row.isConnected) return
    const box = list.getBoundingClientRect()
    const speed = drag.y < box.top + 24 ? -8 : drag.y > box.bottom - 24 ? 8 : 0
    if (speed && !marker.hidden) {
      list.scrollTop += speed
      target()
    }
    frame = requestAnimationFrame(scroll)
  }
  function finish(commit = false) {
    if (!drag) return
    const { row, pointer, active, moving } = drag
    const index = active && commit && enabled() && row.parentElement === list ? target() : null
    drag = null
    cancelAnimationFrame(frame)
    marker.remove()
    ghost.remove()
    moving.forEach(el => el.classList.remove("sorting"))
    if (list.hasPointerCapture(pointer)) list.releasePointerCapture(pointer)
    if (index !== null) move(moving.map(el => el.dataset.id), index)
  }
  list.addEventListener("pointerdown", e => {
    if (!enabled() || drag || !e.isPrimary || e.button !== 0 || list.querySelectorAll(".object-row").length < 2) return
    const row = e.target.closest(".object-row")
    if (!row || row.lastElementChild.contains(e.target)) return
    if (e.pointerType === "touch" && !e.target.closest(".layer-grip")) return
    const moving = group(row)
    if (moving.length === list.querySelectorAll(".object-row").length) return
    drag = { row, moving, pointer: e.pointerId, x: e.clientX, y: e.clientY, active: false }
  })
  window.addEventListener("pointermove", e => {
    if (!drag || drag.pointer !== e.pointerId) return
    if (!drag.row.isConnected || !enabled()) return finish()
    if (!drag.active) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return
      drag.active = true
      // Capture on the container, so release doesn't also click the row or its eye.
      list.setPointerCapture(e.pointerId)
      drag.moving.forEach(el => el.classList.add("sorting"))
      ghost.textContent = drag.moving.length > 1 ? "移动 " + drag.moving.length + " 个图层" : drag.row.firstElementChild.textContent
      document.body.append(ghost, marker)
      frame = requestAnimationFrame(scroll)
    }
    drag.x = e.clientX
    drag.y = e.clientY
    ghost.style.left = Math.max(4, Math.min(innerWidth - ghost.offsetWidth - 8, drag.x + 14)) + "px"
    ghost.style.top = Math.min(innerHeight - ghost.offsetHeight, drag.y + 12) + "px"
    target()
  })
  window.addEventListener("pointerup", e => {
    if (drag?.pointer === e.pointerId) finish(true)
  })
  window.addEventListener("pointercancel", e => {
    if (drag?.pointer === e.pointerId) finish()
  })
  window.addEventListener("blur", () => finish())
  document.addEventListener("keydown", e => {
    if (drag?.active) {
      if (e.key === "Escape") finish()
      e.preventDefault()
      e.stopPropagation()
    }
  }, true)
  list.addEventListener("keydown", e => {
    const row = e.target.closest(".object-row")
    if (!enabled() || !row || !e.altKey || !["ArrowUp", "ArrowDown"].includes(e.key)) return
    e.preventDefault()
    e.stopPropagation()
    const moving = group(row)
    const rows = [...list.querySelectorAll(".object-row")]
    const up = e.key === "ArrowUp"
    const first = rows.indexOf(moving[0])
    const last = rows.indexOf(moving.at(-1))
    const index = up ? first - 1 : last - moving.length + 2
    if (index < 0 || index > rows.length - moving.length) return
    move(moving.map(el => el.dataset.id), index)
    list.querySelectorAll(".object-row")[index + moving.indexOf(row)]?.firstElementChild.focus()
  })
}
