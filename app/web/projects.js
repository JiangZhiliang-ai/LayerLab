export async function request(url, options = {}, onHeaders) {
  const response = await fetch(url, { cache: "no-store", ...options })
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const message = response.status === 413 && url.startsWith("/studio/canvases")
      ? "画布数据过大，尚未保存。请从画布菜单下载本机备份。"
      : data?.error ||
      (response.status === 404
        ? "This item is unavailable in this studio."
        : "The studio could not complete the request.")
    throw Object.assign(new Error(message), { status: response.status })
  }
  onHeaders?.(response.headers)
  return data
}

// Most edits only send the open journal block. A full backup or a conflict
// copy can exceed the studio's 64 MiB request limit even on a small canvas.
async function writeProject(url, method, fields) {
  let body = JSON.stringify(fields), type = "application/json"
  if (body.length >= 16 * 1024 * 1024 && typeof CompressionStream === "function") {
    const stream = new Blob([body]).stream().pipeThrough(new CompressionStream("gzip"))
    body = await new Response(stream).blob()
    type = "application/gzip"
  }
  return request(url, { method, headers: { "Content-Type": type }, body })
}
export function createProject(name) {
  return request("/studio/canvases", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  })
}

// A single request publishes the complete copy or nothing. Never create a
// placeholder on an older server that only understands empty canvas creation.
export async function copyProject(name, document) {
  const project = await writeProject("/studio/canvases/copy", "POST", { name, document })
  return { ...project, document }
}

// Serialize saves so a slow request cannot overwrite a later drag or a completed split.
export class CanvasStore {
  constructor(onError) {
    this.onError = onError
    this.generation = 0
    this.saved = 0
  }
  get dirty() {
    return this.generation !== this.saved
  }
  attach(project) {
    clearTimeout(this.timer)
    this.writing = null
    this.project = project
    this.generation = this.saved = 0
    this.blocked = null
    this.failed = false
  }
  changed() {
    if (!this.project) return
    ++this.generation
    clearTimeout(this.timer)
    if (this.blocked?.status === 409) return
    this.blocked = null
    this.timer = setTimeout(() => this.flush().catch(() => {}), 280)
  }
  async flush() {
    clearTimeout(this.timer)
    if (this.writing) return this.writing
    if (!this.dirty) return
    if (this.project.temporary) {
      const message = "临时画布尚未保存。请下载本机备份，或在存储恢复后另存副本。"
      this.onError(message, true)
      throw new Error(message)
    }
    if (this.blocked) throw this.blocked
    const project = this.project
    this.writing = this.commit()
      .then(() => {
        if (this.project !== project) return
        if (this.failed) this.onError("画布已重新保存。", false)
        this.failed = false
      })
      .catch((err) => {
        if (this.project !== project) throw err
        this.failed = true
        const permanent = err.status >= 400 && err.status < 500 && ![408, 425, 429].includes(err.status)
        if (permanent) {
          if (err.status === 409) err.message = "画布版本冲突，当前编辑尚未保存。请从画布菜单另存副本。"
          this.blocked = err
          this.onError(err.message, true)
        } else {
          this.onError("画布保存失败，正在重试…", true)
          this.timer = setTimeout(() => this.flush().catch(() => {}), 3000)
        }
        throw err
      })
      .finally(() => {
        if (this.project === project) this.writing = null
      })
    return this.writing
  }
  async commit() {
    while (this.dirty) {
      const project = this.project,
        version = this.generation
      const { name, revision, document, historyOffset } = project
      // Undo keeps the same append-only journal. Never omit an event until
      // the server has acknowledged its immutable block at this revision.
      const delta = historyOffset > 0 && document.materialHistory?.length >= historyOffset
      const payload = delta
        ? { name, revision, historyOffset,
            edit: { ...document, materialHistory: document.materialHistory.slice(historyOffset) } }
        : { name, revision, document }
      const result = await writeProject("/studio/canvases/" + project.id, "PUT", payload)
      if (project !== this.project) return
      project.revision = result.revision
      project.historyOffset = result.historyOffset || 0
      this.saved = version
    }
  }
}
