// node --test LayerLab/tests/canvas_groups.mjs
import test from "node:test"
import assert from "node:assert/strict"
import { CanvasStore, copyProject } from "../../app/web/projects.js"
import { groupSelection, remapCopies, sameSourceGroup, separateLegacyCopies,
  sourceGroups } from "../../app/web/source-groups.js"

let serial = 0
const uid = () => "new" + ++serial
function photo(key, n, sam = false) {
  return Array.from({ length: n }, (_, i) => ({
    id: sam && !i ? key : key + "-" + i,
    sourceGroup: key, stack: "stack-" + key, base: i === 0,
    src: "/assets/" + i, originalSrc: "/room.png", job: "same-job",
  }))
}

function paste(packet) {
  const copies = packet.objects.map(o => ({ ...o, id: uid(), copiedFrom: o.id }))
  remapCopies(packet, copies, uid)
  return copies
}

test("Ming and SAM groups keep provenance, but every paste has its own group", () => {
  const objects = [...photo("ming", 6), ...photo("sam", 5, true)]
  const { whole } = groupSelection(objects, objects.map(o => o.id))
  const copies = paste({ objects, whole })
  const again = paste({ objects, whole })
  const all = [...objects, ...copies, ...again]
  assert.deepEqual([...sourceGroups(all).values()].map(group => group.length), [6, 5, 6, 5, 6, 5])
  assert.equal(new Set(all.map(o => o.stack)).size, 6)
  assert.equal(copies[6].sourceGroup, copies[6].id)
  assert.equal(copies[1].originalSrc, objects[1].originalSrc)
  assert.equal(copies[1].job, objects[1].job)
  assert.ok(!sameSourceGroup(objects[0], copies[1]))
  assert.ok(sameSourceGroup(copies[0], copies[1]))
})

test("group copies include hidden, detached and shadow layers and keep shadow ownership", () => {
  const objects = photo("ming", 6)
  objects[1].hidden = true
  objects[2].stack = null
  objects[4].shadowOf = objects[3].id
  const { selected, whole } = groupSelection(objects, objects.filter(o => !o.hidden).map(o => o.id))
  assert.equal(selected.size, 6)
  const copy = paste({ objects, whole })
  assert.equal(copy[4].shadowOf, copy[3].id)
  assert.equal(copy[1].hidden, true)
  assert.equal(copy[2].stack, null)
  assert.equal(sourceGroups(copy).size, 1)
  assert.deepEqual(groupSelection(objects, [objects[3].id]).whole, [])
  assert.ok(sameSourceGroup(objects[0], paste({ objects: [objects[3]] })[0]))
})

test("legacy repair separates verified copies and leaves ambiguous stacks alone", () => {
  const objects = photo("old", 6)
  const copy = objects.map(o => ({ ...o, id: uid(), copiedFrom: o.id, stack: "legacy" }))
  const reSplit = objects.map(o => ({ ...o, id: uid(), stack: "nested" }))
  const all = [...objects, ...copy, ...reSplit]
  separateLegacyCopies(all)
  assert.equal(copy[1].sourceGroup, copy[0].id)
  assert.equal(objects[1].sourceGroup, reSplit[1].sourceGroup)
  assert.notEqual(copy[1].sourceGroup, objects[1].sourceGroup)
  const separated = structuredClone(all)
  separateLegacyCopies(all)
  assert.deepEqual(all, separated)
})

const canvas = () => ({ id: uid(), name: "画布", revision: 1, document: {
  objects: [{ id: "asset", x: 1 }], frames: [], materialHistory: Array.from({ length: 256 }, (_, id) => ({ id })),
} })
function mockRequests(t, handler) {
  const requests = []
  t.mock.method(globalThis, "fetch", async (url, options) => {
    requests.push({ url, method: options.method, body: JSON.parse(options.body) })
    return handler(requests.length)
  })
  return requests
}

test("edits made during an outstanding save use the acknowledged revision and journal tail", async t => {
  const project = canvas(), store = new CanvasStore(() => {})
  store.attach(project)
  let release
  const requests = mockRequests(t, n => n === 1
    ? new Promise(resolve => { release = resolve })
    : Response.json({ revision: 3, historyOffset: 256 }))
  store.changed()
  const first = store.flush()
  project.document.objects[0].x = 2
  project.document.materialHistory.push({ id: 256 })
  store.changed()
  release(Response.json({ revision: 2, historyOffset: 256 }))
  await first
  clearTimeout(store.timer)
  assert.equal(requests.length, 2)
  assert.equal(requests[0].body.document.objects[0].x, 1)
  assert.equal(requests[1].body.revision, 2)
  assert.equal(requests[1].body.edit.objects[0].x, 2)
  assert.deepEqual(requests[1].body.edit.materialHistory, [{ id: 256 }])
  assert.equal(store.dirty, false)
})

test("hard failures keep edits, suppress repeated writes and never create an empty placeholder", async t => {
  const project = canvas(), store = new CanvasStore(() => {})
  const calls = mockRequests(t, () => new Response("", { status: 413 }))
  store.attach(project)
  store.changed()
  await assert.rejects(store.flush(), { status: 413 })
  await assert.rejects(store.flush(), { status: 413 })
  assert.equal(store.dirty, true)
  await assert.rejects(copyProject("副本", project.document), { status: 413 })
  assert.equal(calls.length, 2)
  assert.equal(calls[1].url, "/studio/canvases/copy")
  assert.deepEqual(calls[1].body.document, project.document)
})
