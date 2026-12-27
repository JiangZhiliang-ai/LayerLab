// A photo can produce several independent editable groups. Its job, source
// URL and name identify the input, not which layers belong in a group PSD.
export function sameSourceGroup(a, b) {
  const left = a.sourceGroup || a.stack, right = b.sourceGroup || b.stack
  if (left && right) return left === right
  return a === b || (!!a.originalSrc && a.originalSrc === b.originalSrc)
}

export function sourceGroups(objects) {
  const groups = new Map()
  for (const o of objects) {
    const key = o.sourceGroup || o.stack
    if (!key) continue
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(o)
  }
  return groups
}

export function groupSelection(objects, ids, frame) {
  const selected = new Set(ids)
  const whole = []
  for (const [key, layers] of sourceGroups(objects)) {
    if (!layers.some(o => selected.has(o.id))) continue
    // Board.select excludes hidden layers, but a whole photo copy needs them
    // for later reveal/export. A frame retains only its own members.
    if (layers.every(o => selected.has(o.id) || (!frame && o.hidden))) {
      whole.push(key)
      for (const o of layers) selected.add(o.id)
    }
  }
  return { selected, whole }
}

export function remapCopies(packet, objects, uid) {
  const copies = new Map(packet.objects.map((o, i) => [o.id, objects[i].id]))
  const groups = new Map(), stacks = new Map()
  // SAM keeps the source layer's id. Ming replaces the source, so its key
  // usually has no entry in copies. Allocate once per group, on every paste.
  for (const key of packet.whole || []) groups.set(key, copies.get(key) || uid())
  for (const o of objects) {
    if (!o.base || !o.sourceGroup || groups.has(o.sourceGroup)) continue
    groups.set(o.sourceGroup, o.id)
  }
  for (const o of objects) {
    if (o.shadowOf) o.shadowOf = copies.get(o.shadowOf)
    const group = groups.get(o.sourceGroup || o.stack) || copies.get(o.sourceGroup)
    if (group) o.sourceGroup = group
    if (o.stack) {
      if (!stacks.has(o.stack)) stacks.set(o.stack, uid())
      o.stack = stacks.get(o.stack)
    } else if (o.crop) o.stack = null
  }
}

// Recognise intact copies made by older releases only when the original
// base and the copy relationships still establish an unambiguous match.
export function separateLegacyCopies(objects) {
  for (const layers of sourceGroups(objects).values()) {
    const bases = layers.filter(o => o.base && o.stack)
    if (bases.length < 2) continue
    const byId = new Map(layers.map(o => [o.id, o]))
    for (const base of bases) {
      const parent = byId.get(base.copiedFrom)
      if (!parent?.base || !parent.stack || parent.stack === base.stack) continue
      const stack = layers.filter(o => o.stack === base.stack)
      if (stack.length !== layers.filter(o => o.stack === parent.stack).length) continue
      if (new Set(stack.map(o => o.copiedFrom)).size !== stack.length) continue
      if (!stack.every(o => byId.get(o.copiedFrom)?.stack === parent.stack)) continue
      for (const o of stack) o.sourceGroup = base.id
    }
  }
}
