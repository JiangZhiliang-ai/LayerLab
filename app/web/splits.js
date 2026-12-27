import { uid } from "./board.js"
import { imageMatrix } from "./layer-geometry.js"
import { request } from "./projects.js"

const smallNumbers = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(" ")
const tens = "twenty thirty forty fifty sixty seventy eighty ninety".split(" ")
const numberPhrase = [
  "(?:[+-]?\\d+(?:\\.\\d+)?)",
  `(?:${tens.join("|")})(?:[- ](?:${smallNumbers.slice(1, 10).join("|")}))?`,
  ...smallNumbers,
].join("|")
const layerNumber = new RegExp(
  `(?:\\bnumber of layers\\s*[:=]\\s*(${numberPhrase})\\b|(?<![\\w.])(${numberPhrase})\\s+(?:(?:separate|editable|distinct|transparent)\\s+)?layers?\\b)`, "i",
)

// Match a requested total, not an ordinal ("第 3 层") or a description like "背景单独一层".
const cnNumber = /[+＋\-－]?[0-9０-９]+(?:[.．][0-9０-９]+)?|[零〇一二两三四五六七八九十百千万]+/.source
const cnLabel = /(?:图层数量|图层数|层数)(?:\s*(?:设置为|设为|为|是|[:：=]))?/.source
const cnRequest = /(?:拆分?|分[解割]?|切分?|划分|生成|提取|输出)(?:成|为|出|到)?(?:以下|这)?|需要|想要|给我|按|总共|一共|共需?/.source
const cnUnit = /\s*(?:个\s*)?(?:(?:独立|可编辑|透明|PNG)的?\s*)*(?:图\s*)?层/.source
const cnLayers = new RegExp([
  `${cnLabel}\\s*(${cnNumber})`,
  `(?:${cnRequest})\\s*(${cnNumber})(?=${cnUnit})`,
  `(?:^|[，,。；;：:\\n])[ \\t　]*(${cnNumber})(?=${cnUnit}(?:$|[\\s，,。；;：:、]))`,
].join("|"), "i")

function chineseCount(literal) {
  const value = literal.normalize("NFKC").replace(/两/g, "二").replace(/〇/g, "零")
  const number = Number(value)
  if (!Number.isNaN(number)) return number
  const digits = "零一二三四五六七八九"
  if (value.length === 1 && digits.includes(value)) return digits.indexOf(value)
  const parts = /^([一二三四五六七八九]?)十([一二三四五六七八九]?)$/.exec(value)
  if (!parts) return NaN
  return 10 * digits.indexOf(parts[1] || "一") + digits.indexOf(parts[2] || "零")
}

export function requestedLayers(prompt) {
  const cn = cnLayers.exec(prompt)
  const match = layerNumber.exec(prompt)
  if (cn && (!match || cn.index < match.index)) {
    const literal = cn[1] ?? cn[2] ?? cn[3]
    const end = cn.index + cn[0].length
    return { count: chineseCount(literal), start: end - literal.length, end }
  }
  if (!match) return null
  const literal = match[1] ?? match[2]
  const start = match.index + match[0].indexOf(literal)
  const [first, unit] = literal.toLowerCase().split(/[- ]/)
  const count = Number.isFinite(Number(literal)) ? Number(literal)
    : tens.includes(first) ? (tens.indexOf(first) + 2) * 10 + (unit ? smallNumbers.indexOf(unit) : 0)
    : smallNumbers.indexOf(first)
  return { count, start, end: start + literal.length }
}

export const layerCountError = "图层数量必须是 1 到 32 之间的整数。"
export function splitCount(settings) {
  return requestedLayers(settings.prompt)?.count ?? Number(settings.count)
}

export class Splits {
  constructor(board, events) {
    this.board = board
    this.events = events
    this.client = uid()
    this.started = new Map()
    this.batchErrors = new Map()
    this.openSocket()
    this.interval = setInterval(() => this.poll(), 1800)
  }
  openSocket() {
    if (this.socket?.readyState < 2) return
    const url = new URL("/ws", location.href)
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:"
    url.searchParams.set("clientId", this.client)
    this.socket = new WebSocket(url)
    this.socket.onmessage = (e) => {
      if (typeof e.data !== "string") return
      const { type, data } = JSON.parse(e.data)
      if (!data?.prompt_id || !this.board.doc.objects.some((o) => o.pending === data.prompt_id))
        return
      const stages = {
        49: "准备图片",
        74: "调整尺寸",
        23: "加载文本编码器",
        57: "处理拆分要求",
        1: "加载模型",
        3: "分离图层",
        15: "解码图层",
        16: "保存图层",
      }
      const label =
        type === "progress"
          ? "拆分中 · " + data.value + "/" + data.max
          : type === "executing"
            ? stages[data.node]
            : null
      if (label) {
        this.started.set(data.prompt_id, label)
        this.board.progress.set(data.prompt_id, label)
        this.board.draw()
      }
    }
  }
  // Jobs accepted while another canvas is open belong to their original project.
  // Attach them on return. Never write an inactive canvas over a newer revision.
  restoreBatch(projectId) {
    const key="layerlab.waiting."+projectId
    const raw=sessionStorage.getItem(key)
    if(!raw)return
    const doc=this.board.doc
    for(const entry of JSON.parse(raw)){
      if(doc.objects.some(o=>o.job===entry.pending||o.pending===entry.pending))continue
      const source=doc.objects.find(o=>o.id===entry.id)
      if(source&&!source.pending&&source.src===entry.src){
        Object.assign(source,{pending:entry.pending,started:entry.started})
      }else{
        if(source)entry.id=uid()
        doc.objects.push(entry)
        this.board.image(entry.src).then(()=>this.board.draw()).catch(()=>{})
      }
    }
    this.events.changed()
    sessionStorage.removeItem(key)
  }
  async splitForBatch(source,settings,insert,progress,projectId,ticket,onAccepted) {
    const board=this.board,here=()=>board.projectId()===projectId
    const snapshot={...source}
    const result=ticket?.pending
      ? {id:ticket.pending,cooperation:settings.cooperate,layers:ticket.layers}
      : await this.start(source,settings,null,true,true,ticket?.key)
    const id=result.id, started=ticket?.started||Date.now()
    if(!id)throw Error("未收到拆图任务编号，请重试")
    onAccepted?.({pending:id,started,layers:result.layers})
    const entry={...snapshot,pending:id,started}
    const key="layerlab.waiting."+projectId
    sessionStorage.setItem(key,JSON.stringify([...JSON.parse(sessionStorage.getItem(key)||"[]"),entry]))
    let attached=false
    while(true){
      if(here()&&this.events.active()){
        if(!attached){
          if(insert&&!board.doc.objects.some(o=>o.id===source.id||o.pending===id||o.job===id))insert()
          this.restoreBatch(projectId)
          attached=true
          this.poll()
        }
        const current=board.doc.objects.find(o=>o.pending===id)
        if(!current){
          if(this.batchErrors.has(id)){
            const error=this.batchErrors.get(id);this.batchErrors.delete(id);throw error
          }
          const layers=board.doc.objects.filter(o=>o.job===id)
          if(!layers.length)throw Error("没有得到有效前景，原图已保留。请调整层数或改用物件提取")
          return layers.length
        }
        progress((result.cooperation?"Ming · "+result.layers+" 层 · ":"")+(board.progress.get(id)?.replace(/ · \d+:\d+$/,"")||"等待本机队列"))
      }else if(!here()){
        let data
        try{data=await request("/studio/jobs/"+id)}catch(err){
          if(err.status===404)throw err
          progress("重新连接中…")
        }
        if(data?.state==="done")return null
        if(["error","interrupted"].includes(data?.state))throw Error(data.error||"任务已中断")
        if(data)progress(data.state==="queued"?"排队中":"Ming 后台拆分中")
        await new Promise(resolve=>setTimeout(resolve,1400))
      }
      await new Promise(resolve=>setTimeout(resolve,350))
    }
  }
  async start(source, settings, config, force, submitOnly=false, batchKey) {
    if (!source || source.pending) throw new Error("Select an image to split.")
    const count = splitCount(settings)
    if (!Number.isInteger(count) || count < 1 || count > 32) throw new Error(layerCountError)
    const prepared =
      source.example &&
      !source.split?.speed && settings.speed !== "fast" &&
      !force &&
      count === 6 &&
      settings.resolution === 512 &&
      !settings.prompt.trim()
    if (prepared) {
      const images = config.names.map((name, i) => ({
        name,
        url: "/sample/layer_0" + (i + 1) + ".png",
      }))
      await this.finish(source, { images }, true)
      return
    }
    const form = new FormData()
    form.set("client_id", this.client)
    form.set("layers", count)
    form.set("resolution", settings.resolution)
    form.set("speed", settings.speed || "exact")
    if(settings.cooperate)form.set("cooperate",settings.cooperate)
    if((settings.cleanup===true || settings.cooperate) && !settings.prompt.trim() &&
       !source.crop && count>1 && !(source.example && count===6 && !settings.cooperate))
      form.set("cleanup","1")
    if (settings.prompt.trim()) form.set("prompt", settings.prompt.trim())
    if (source.asset && !source.crop) form.set("asset", source.asset)
    else if (source.example) {
      form.set("example", "room-study")
      form.set("seed", "42")
    } else if (source.sourceJob) form.set("source_job", source.sourceJob)
    else if (source.crop) {
      // Send the source crop. The resulting layers inherit the canvas transform below.
      const [, , w, h] = source.crop
      const crop = { src: source.src, crop: source.crop, x: 0, y: 0, w, h }
      form.set("image", await this.board.bitmap([crop], crop), "canvas-image.png")
    } else {
      form.set("image", await (await fetch(source.src)).blob(), "canvas-image.png")
    }
    this.openSocket()
    const headers = batchKey ? {"X-LayerLab-Batch":batchKey} : {}
    const result = await request("/studio/jobs", { method: "POST", body: form, headers })
    if(settings.cooperate && !result.cooperation)throw Error("工作台服务尚未更新，请重启后重试")
    if(submitOnly)return result
    source.pending = result.id
    source.started = Date.now()
    this.events.changed()
    this.events.status("已提交拆分，可以继续编辑其他图片。")
    this.poll()
  }
  async decodeStack(images) {
    if(!images?.length)throw Error("没有结果图")
    let timer
    try {
      return await Promise.race([
        Promise.all(images.map(async layer => ({
          layer, item: await this.board.image(layer.url, true),
        }))),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(Error("读取超时")), 30000)
        }),
      ])
    } finally {
      clearTimeout(timer)
    }
  }
  async finish(source, result, prepared = false) {
    const doc = this.board.doc
    let notice="",cleanupPending=false,outputs
    if(result.cleanup && result.id && !prepared){
      this.board.progress.set(result.id,result.cooperation?"检查漏拆和重复图层 · 按需修补背景":"检查重复物体 · 分离粘连")
      this.board.draw()
      try {
        const report=await this.board.cleanMing(result.id,false,!!result.cooperation)
        notice=report.message+" · "
        if(report.applied){
          const candidate=await this.decodeStack(report.images)
          const foreground=candidate.slice(0,-1)
          if(!foreground.some(({item})=>item.alpha.some(a=>a>32)) ||
             !candidate.at(-1).item.alpha.some(a=>a>32))throw Error("缺少有效的前景或背景")
          outputs=candidate
          result={...result,images:report.images,cleaned:true}
        }
      } catch {
        cleanupPending=true
        notice="图层检查未完成，已保留 Ming 原版 · "
      }
    }
    // A completed job cannot fix a broken PNG by polling the same job again.
    // Decode the entire stack before changing the document or undo history.
    try {
      outputs ??= await this.decodeStack(result.images)
    } catch (cause) {
      throw Object.assign(Error("结果图无法读取，已保留原图，请单独重试", {cause}), {terminal:true})
    }
    const at = doc.objects.indexOf(source)
    if (doc !== this.board.doc || at < 0 || (!prepared && (!this.events.active() || this.board.drag || source.pending!==result.id))) return
    delete source.pending
    delete source.started
    // Match canvas hit testing. Keep original files available in the job archive.
    const crops = outputs.filter(({item}) => item.alpha.some(a => a > 32))
    if (!crops.length || (outputs.length > 1 && crops.length === 1 && crops[0] === outputs.at(-1))) {
      this.events.changed()
      this.events.status("没有提取到可选前景，已保留原图。点击「图层精修」框选目标。", true)
      return
    }
    this.events.checkpoint()
    const stack = uid()
    const matrix = imageMatrix(source)
    const layers = crops.map(({ layer, item }, i) => {
      const [x, y, w, h] = item.box,
        sx = source.w / item.im.naturalWidth,
        sy = source.h / item.im.naturalHeight
      const center = matrix.transformPoint({ x: (x + w / 2) * sx, y: (y + h / 2) * sy })
      return {
        id: uid(),
        name: prepared ? ["金色猫摆件","雏菊花瓶","书本","植物装饰画","蘑菇台灯","木柜与背景"][i] : layer.name,
        originalSrc: source.src,
        sourceName: source.name,
        sourceGroup: source.sourceGroup||source.id,
        src: layer.url,
        crop: item.box,
        stack,
        x: center.x - w * sx / 2,
        y: center.y - h * sy / 2,
        w: w * sx,
        h: h * sy,
        angle: source.angle,
        flipX: source.flipX,
        flipY: source.flipY,
        base: outputs.length > 1 && layer === outputs.at(-1).layer,
        job: result.id,
        ...(result.cleaned ? {asset:layer.asset,cleaned:true} : {}),
        ...(result.cooperation ? {cooperative:true} : {}),
        ...(notice ? {cleanupNote:notice.slice(0,-3)} : {}),
        ...(cleanupPending ? {cleanupPending:true} : {}),
      }
    })
    const selected = this.board.selected.includes(source.id) && !this.board.frame
    doc.objects.splice(at, 1, ...[...layers].reverse())
    for (const f of doc.frames)
      if (f.members?.includes(source.id))
        f.members = f.members.flatMap((id) => (id === source.id ? layers.map((l) => l.id) : [id]))
    if (selected && this.board.selected.length === 1) this.board.select([layers[0].id])
    else
      this.board.selected = this.board.selected.flatMap((id) =>
        id === source.id ? layers.map((l) => l.id) : [id],
      )
    this.board.reveal(layers.filter((o) => !o.base).map((o) => o.id))
    this.events.changed()
    this.events.status(notice+(outputs.length>crops.length ? "已跳过 "+(outputs.length-crops.length)+" 个近透明层 · " : "") + "已拆出 " + layers.length + " 个图层 · 拖动物体，按住 " +
      (/Mac|iPhone|iPad/.test(navigator.platform) ? "⌥" : "Alt") + " 拖动可复制")
  }
  async poll() {
    if (this.polling || !this.events.active()) return
    const doc = this.board.doc,
      sources = doc.objects.filter((o) => o.pending)
    if (!sources.length) return
    this.polling = true
    try {
      this.openSocket()
      for (const source of sources) {
        const id = source.pending
        try {
          const data = await request("/studio/jobs/" + id)
          if (
            !this.events.active() || this.board.drag ||
            this.board.doc !== doc ||
            !doc.objects.includes(source) ||
            source.pending !== id
          )
            continue
          if (data.state === "done") {
            if(data.id!==id)throw Object.assign(Error("拆图结果编号不符，已保留原图"),{terminal:true})
            try {
              await this.finish(source, data)
            } catch (cause) {
              if (cause.terminal) throw cause
              throw Object.assign(Error("无法载入拆图结果，请单独重试", {cause}), {terminal:true})
            }
            this.started.delete(id)
            this.board.progress.delete(id)
            continue
          }
          if (["error", "interrupted"].includes(data.state))
            throw Object.assign(new Error(data.error || "Split interrupted."), { terminal: true })
          const elapsed = Math.max(
            0,
            Math.floor((Date.now() - (source.started || Date.now())) / 1000),
          )
          const label =
            (this.started.get(id) || (data.state === "queued" ? "排队中" : "正在拆分…")) +
            " · " +
            Math.floor(elapsed / 60) +
            ":" +
            String(elapsed % 60).padStart(2, "0")
          this.board.progress.set(id, label)
          this.board.draw()
        } catch (err) {
          if (this.board.doc !== doc || !doc.objects.includes(source) || source.pending !== id) continue
          if (err.terminal || err.status === 404) {
            if(this.board.batchBusy)this.batchErrors.set(id,err)
            this.started.delete(id)
            this.board.progress.delete(id)
            delete source.pending
            delete source.started
            this.events.changed()
            this.events.status(err.message, true)
          } else {
            this.board.progress.set(id, "重新连接中…")
            this.board.draw()
          }
        }
      }
    } finally {
      this.polling = false
    }
  }
  async cancel(source) {
    await request("/api/jobs/" + source.pending + "/cancel", { method: "POST" })
    this.events.status("已请求取消拆分。")
  }
}
