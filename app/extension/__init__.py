"""LayerLab's local HTTP routes, loaded by its private ComfyUI instance."""
import asyncio
import base64
import gzip
from functools import lru_cache
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
import uuid
import weakref
import zipfile
import zlib
from urllib.parse import urlencode

import aiohttp
from aiohttp import web
import psutil
from PIL import Image, ImageOps, UnidentifiedImageError
import torch

import folder_paths
from server import PromptServer

ROOT = Path(os.environ["MING_STUDIO_ROOT"])
WEB = ROOT / "web"
DATA = ROOT / "data"
JOBS = DATA / "user" / "studio-jobs"
JOBS.mkdir(parents=True, exist_ok=True)
CANVASES = DATA / "user" / "canvases"
ASSETS = DATA / "input" / "canvas-assets"
CANVASES.mkdir(parents=True, exist_ok=True)
ASSETS.mkdir(parents=True, exist_ok=True)
PRESETS = json.loads((WEB / "presets.json").read_text())
SERVER = PromptServer.instance
routes = SERVER.routes
NODE_CLASS_MAPPINGS = {}
MLX = os.environ.get("MING_STUDIO_BACKEND") == "mlx"
# EasyCache settings for speed=fast. On an RTX A4500 (room study, 6 layers, 512) 0.1 skips 6 of 12
# steps and halves sampling. 0.2 skips one more step but visibly shifts alpha edges.
FAST_CACHE = {"reuse_threshold": 0.1, "start_percent": 0.15, "end_percent": 0.95}
if MLX:
    from .mlx_split import MingStudioMLXSplit, SPEED_STEPS
    NODE_CLASS_MAPPINGS["MingStudioMLXSplit"] = MingStudioMLXSplit


@web.middleware
async def studio_frame(request, handler):
    # A user following a canvas link from an offline gallery is navigating
    # from file: to loopback. Serve just the public UI shell for that click.
    # API, image, iframe and background requests retain the engine's policy.
    if (request.method == "GET" and request.path == "/"
            and request.remote in {"127.0.0.1", "::1"}
            and re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?", request.host)
            and request.headers.get("Sec-Fetch-Site") == "cross-site"
            and request.headers.get("Sec-Fetch-Mode") == "navigate"
            and request.headers.get("Sec-Fetch-Dest") == "document"
            and request.headers.get("Sec-Fetch-User") in (None, "?1")
            and not request.headers.get("Origin") and not request.headers.get("Referer")
            and len(request.query) == 1 and canonical_job_id(request.query.get("canvas"))):
        # WebKit may omit the activation header even for a real click. Keep
        # the studio behind a same-origin click on a static, data-free page.
        if "Sec-Fetch-User" not in request.headers:
            return web.FileResponse(WEB / "open-canvas.html", headers={
                "Cache-Control": "no-store",
                "Cross-Origin-Opener-Policy": "same-origin",
                "Content-Security-Policy": ("default-src 'none'; style-src 'unsafe-inline'; "
                                            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
                "Referrer-Policy": "no-referrer",
            })
        return web.FileResponse(WEB / "index.html", headers={
            "Cache-Control": "no-store",
            "Cross-Origin-Opener-Policy": "same-origin",
            "Content-Security-Policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
        })
    # Chromium treats localhost and 127.0.0.1 as different sites. A Pinokio
    # iframe may span them even when its forwarded port is correct.
    if (request.method == "GET" and request.path == "/"
            and request.headers.get("Sec-Fetch-Dest") == "iframe"
            and request.headers.get("Sec-Fetch-Site") == "cross-site"
            and re.fullmatch(r"http://(?:localhost|127\.0\.0\.1)(?::\d+)?(?:/.*)?",
                             request.headers.get("Referer", ""))):
        return web.FileResponse(WEB / "index.html", headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": (
                "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                "frame-ancestors http://localhost:* http://127.0.0.1:*; object-src 'none'; base-uri 'none'"
            ),
        })
    return await handler(request)


SERVER.app.middlewares.insert(0, studio_frame)


def error(message, status=400):
    return web.json_response({"error": str(message)}, status=status)


def canonical_job_id(raw):
    try:
        return raw if str(uuid.UUID(raw)) == raw else None
    except (ValueError, AttributeError, TypeError):
        return None


def load_meta(job):
    path = JOBS / (job + ".json")
    return json.loads(path.read_text()) if path.is_file() else None


def save_image(stream, destination):
    with Image.open(stream) as raw:
        if raw.format not in {"PNG", "JPEG", "WEBP"}:
            raise ValueError("Choose a PNG, JPEG or WebP image.")
        if raw.width * raw.height > 48_000_000:
            raise ValueError("Choose an image under 48 megapixels.")
        normalized = ImageOps.exif_transpose(raw).convert("RGBA")
        normalized.save(destination, format="PNG")
        return normalized.size


def exported_files(job):
    directory = Path(folder_paths.get_output_directory()) / "ming" / job
    return sorted(directory.glob("layer_*.png"))


def check_layer(data, expected):
    # verify checks PNG chunk CRCs. load also checks the compressed pixels.
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG" or image.size != expected:
            raise ValueError("Unexpected layer format or extent")
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        image.load()


@lru_cache(maxsize=1024)
def check_layer_version(file, version, expected):
    # Cache successful checks only. The key changes on replacement or rewrite.
    check_layer(file.read_bytes(), expected)


LAYER_ERRORS = (OSError, ValueError, SyntaxError, EOFError, zlib.error, Image.DecompressionBombError)


HISTORY_BLOCK = 256
MAX_UNPACKED_CANVAS = 256 * 1024 * 1024
canvas_writes = threading.Lock()


def encode_canvas(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def store_canvas(canvas):
    # Keep one atomic file. Only the still-open block changes on ordinary edits.
    # The on-disk archive is private: GET and local backups have the complete journal.
    doc = canvas["document"]
    journal = doc.get("materialHistory", [])
    end = len(journal) // HISTORY_BLOCK * HISTORY_BLOCK
    if end:
        blocks = canvas.setdefault("historyBlocks", [])
        for start in range(0, end, HISTORY_BLOCK):
            raw = encode_canvas(journal[start:start + HISTORY_BLOCK])
            blocks.append(base64.b64encode(gzip.compress(raw, compresslevel=1)).decode("ascii"))
        canvas["historyOffset"] = len(blocks) * HISTORY_BLOCK
        canvas["document"] = {**doc, "materialHistory": journal[end:]}
    path = CANVASES / (canvas["id"] + ".json")
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_bytes(encode_canvas(canvas))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def load_canvas(path):
    canvas = json.loads(path.read_bytes())
    if "historyBlocks" in canvas:
        history = []
        for block in canvas.pop("historyBlocks"):
            history.extend(json.loads(gzip.decompress(base64.b64decode(block))))
        if len(history) != canvas["historyOffset"]:
            raise ValueError("画布历史不完整，未覆盖原文件。")
        history.extend(canvas["document"]["materialHistory"])
        canvas["document"]["materialHistory"] = history
    return canvas


def decode_canvas(raw, compressed):
    try:
        if compressed:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                raw = stream.read(MAX_UNPACKED_CANVAS + 1)
            if len(raw) > MAX_UNPACKED_CANVAS:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_UNPACKED_CANVAS, actual_size=len(raw))
        fields = json.loads(raw)
    except (ValueError, EOFError, gzip.BadGzipFile, zlib.error):
        fields = None
    if not isinstance(fields, dict):
        raise web.HTTPBadRequest(text="画布信息无效。")
    return fields


async def canvas_fields(request):
    # Keep the server's 64 MiB transport limit, with a separate decoded bound.
    return await asyncio.to_thread(decode_canvas, await request.read(), request.content_type == "application/gzip")


def valid_document(doc):
    if not (isinstance(doc, dict) and isinstance(doc.get("objects"), list)
            and isinstance(doc.get("frames"), list) and isinstance(doc.get("materialHistory", []), list)):
        return False
    settings = doc.get("settings", {})
    if not isinstance(settings, dict) or not isinstance(settings.get("plan", ""), str):
        return False
    # A valid outer JSON object can still contain a null layer or a partial
    # frame. Reject it before activating the canvas or replacing a good save.
    for kind in ("objects", "frames"):
        for item in doc[kind]:
            if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("id", "name")):
                return False
            if not all(type(item.get(k)) in (int, float) and -math.inf < item[k] < math.inf
                       for k in ("x", "y", "w", "h")) or min(item["w"], item["h"]) <= 0:
                return False
            if kind == "objects" and not isinstance(item.get("src"), str):
                return False
            if kind == "frames" and not isinstance(item.get("members"), list):
                return False
    return True


def encoded_document(path):
    canvas = load_canvas(path)
    if (not isinstance(canvas, dict) or canvas.get("id") != path.stem
            or not isinstance(canvas.get("name"), str) or not valid_document(canvas.get("document"))):
        raise ValueError("Invalid saved canvas")
    return encode_canvas(canvas)


def canvas_path(request):
    identity = canonical_job_id(request.match_info["id"])
    path = CANVASES / (identity + ".json") if identity else None
    if not path or not path.is_file():
        raise web.HTTPNotFound(text="Canvas not found.")
    return path


def canvas_index():
    result, skipped = [], 0
    for path in CANVASES.glob("*.json"):
        try:
            canvas = json.loads(path.read_bytes())
            if (not isinstance(canvas, dict) or canonical_job_id(canvas.get("id")) != path.stem
                    or not isinstance(canvas.get("name"), str)
                    or type(canvas.get("revision")) is not int
                    or type(canvas.get("updated")) not in (int, float)
                    or not math.isfinite(canvas["updated"])
                    or not valid_document(canvas.get("document"))):
                raise ValueError("invalid canvas metadata")
            # Keep the index cheap. Compressed history is checked on open.
            row = {key: canvas[key] for key in ("id", "name", "updated")}
            encode_canvas(row)
            result.append(row)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError) as exc:
            logging.warning("LayerLab skipped unreadable canvas %s (%s)", path.name, type(exc).__name__)
            skipped += 1
    return sorted(result, key=lambda item: item["updated"], reverse=True), skipped


@routes.get("/studio/canvases")
async def list_canvases(_request):
    result, skipped = await asyncio.to_thread(canvas_index)
    return web.json_response(result, headers={"Cache-Control": "no-store", "X-LayerLab-Skipped": str(skipped)})


@routes.post("/studio/canvases")
async def new_canvas(request):
    fields = await canvas_fields(request)
    name = str(fields.get("name", "")).strip()[:120] or "Untitled canvas"
    canvas = {"id": str(uuid.uuid4()), "name": name, "updated": time.time(), "revision": 1,
              "document": {"objects": [], "frames": []}}
    await asyncio.to_thread(store_canvas, canvas)
    return web.json_response(canvas, status=201)


@routes.post("/studio/canvases/copy")
async def copy_canvas(request):
    fields = await canvas_fields(request)
    doc = fields.get("document")
    if not valid_document(doc):
        return error("画布内容无效，未创建副本。")
    name = str(fields.get("name", "")).strip()[:120] or "画布副本"
    canvas = {"id": str(uuid.uuid4()), "name": name, "updated": time.time(), "revision": 1,
              "document": doc}
    await asyncio.to_thread(store_canvas, canvas)
    # The browser already owns this snapshot. Acknowledge only after the rename.
    return web.json_response({k: canvas[k] for k in ("id", "name", "updated", "revision", "historyOffset")
                              if k in canvas}, status=201)


@routes.get("/studio/canvases/{id}")
async def read_canvas(request):
    path = canvas_path(request)
    try:
        body = await asyncio.to_thread(encoded_document, path)
    except (OSError, ValueError, KeyError, TypeError, EOFError, zlib.error, RecursionError):
        logging.warning("LayerLab could not load saved canvas %s", path.name)
        return error("这张画布无法读取，原文件已保留。可从画布菜单恢复本机备份。", 422)
    return web.Response(body=body, content_type="application/json", headers={"Cache-Control": "no-store"})


def commit_canvas(path, fields):
    # Distinct field names prevent an old server treating a partial journal as a full one.
    incremental = "edit" in fields
    doc = fields.get("edit" if incremental else "document")
    if not valid_document(doc):
        return error("画布内容无效，原文件未变。")
    canvas = json.loads(path.read_bytes())
    if fields.get("revision") != canvas["revision"]:
        return error("其他窗口已保存此画布，请另存副本。", 409)
    if incremental:
        if (not canvas.get("historyOffset") or fields.get("historyOffset") != canvas["historyOffset"]
                or "materialHistory" not in doc):
            return error("画布历史版本不一致，请另存副本。", 409)
    else:
        # Old clients always submit a complete document, including its history.
        canvas.pop("historyBlocks", None)
        canvas.pop("historyOffset", None)
    canvas.update(document=doc, name=str(fields.get("name", "")).strip()[:120] or canvas["name"],
                  revision=canvas["revision"] + 1, updated=time.time())
    store_canvas(canvas)
    return web.json_response({"revision": canvas["revision"], "historyOffset": canvas.get("historyOffset", 0)})


@routes.put("/studio/canvases/{id}")
async def write_canvas(request):
    path = canvas_path(request)
    fields = await canvas_fields(request)
    # Keep the lock inside the worker: a disconnected client must not release
    # it while the revision check and atomic replacement are still in flight.
    def write():
        with canvas_writes:
            return commit_canvas(path, fields)
    return await asyncio.to_thread(write)


@routes.post("/studio/assets")
async def add_asset(request):
    fields = await request.post()
    upload = fields.get("image")
    if getattr(upload, "file", None) is None:
        return error("Choose an image.")
    identity = str(uuid.uuid4())
    path = ASSETS / (identity + ".png")
    try:
        width, height = await asyncio.to_thread(save_image, upload.file, path)
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        path.unlink(missing_ok=True)
        return error(exc)
    return web.json_response({"id": identity, "url": "/studio/assets/" + identity,
                              "width": width, "height": height}, status=201)


@routes.get("/studio/assets/{id}")
async def get_asset(request):
    identity = canonical_job_id(request.match_info["id"])
    path = ASSETS / (identity + ".png") if identity else None
    if not path or not path.is_file():
        return error("Image not found.", 404)
    return web.FileResponse(path, headers={"Content-Type": "image/png"})


@routes.get("/studio/health")
async def health(_request):
    mps = getattr(torch.backends, "mps", None)
    if MLX:
        device = "Apple Metal (MLX)"
        memory = None
    elif torch.cuda.is_available():
        device = torch.cuda.get_device_name()
        memory = torch.cuda.memory_reserved()
    elif mps and mps.is_available():
        device = "Apple Metal"
        memory = torch.mps.driver_allocated_memory()
    else:
        device = "Intel XPU" if hasattr(torch, "xpu") and torch.xpu.is_available() else "CPU"
        memory = None
    return web.json_response({"device": device, "memory_profile": os.environ.get("MING_STUDIO_MEMORY", "auto"), "gpu_bytes": memory,
                              "rss_bytes": psutil.Process().memory_info().rss,
                              "speeds": list(SPEED_STEPS) if MLX else ["exact", "fast"],
                              "speed_steps": SPEED_STEPS if MLX else {}})


# A reload can interrupt the response while the engine is accepting a job.
# Serialize only matching submissions, including the initial detector pass.
_batch_locks = weakref.WeakValueDictionary()


@routes.post("/studio/jobs")
async def create_job(request):
    key = request.headers.get("X-LayerLab-Batch")
    if key is None:
        return await submit_job(request, str(uuid.uuid4()))
    if not re.fullmatch("[0-9a-f]{32}", key):
        return error("无效的批量拆图编号")
    job = str(uuid.uuid5(uuid.NAMESPACE_URL, "layerlab/batch/" + key))
    lock = _batch_locks.setdefault(job, asyncio.Lock())
    async with lock:
        meta = load_meta(job)
        if meta:
            return web.json_response(meta, status=202)
        return await submit_job(request, job)


async def submit_job(request, job):
    input_root = Path(folder_paths.get_input_directory()) / "studio"
    input_root.mkdir(parents=True, exist_ok=True)
    image_path = input_root / (job + ".png")
    meta_path = JOBS / (job + ".json")
    try:
        fields = await request.post()
        layers = int(fields.get("layers", 6))
        resolution = int(fields.get("resolution", 512))
        if not 1 <= layers <= 32 or str(resolution) not in PRESETS["buckets"]:
            raise ValueError("Choose 1–32 layers and a resolution of 512 or 1024.")
        seed_text = str(fields.get("seed", "")).strip()
        seed = int(seed_text) if seed_text else secrets.randbits(32)
        if not 0 <= seed <= 2**53 - 1:
            raise ValueError("Choose a seed from 0 to 9007199254740991.")
        speed = str(fields.get("speed", "")).strip() or "exact"
        if speed not in ("exact", "fast"):
            raise ValueError("Choose a speed of exact or fast.")
        raw_plan = str(fields.get("plan", "")).strip()
        instructions = str(fields.get("prompt", "")).strip()
        if max(len(raw_plan), len(instructions)) > 32000:
            raise ValueError("Shorten the layer instructions to 32,000 characters.")
        if instructions and raw_plan:
            raise ValueError("Supply either a split prompt or a per-layer plan.")
        plan = [line.strip() for line in raw_plan.splitlines() if line.strip()]
        upload = fields.get("image")
        prior = fields.get("source_job")
        example = fields.get("example") == "room-study" and not prior and getattr(upload, "file", None) is None
        if example and not instructions and "plan" not in fields and layers == len(PRESETS["example"]["plan"]):
            plan = PRESETS["example"]["plan"]
        if plan and len(plan) != layers:
            raise ValueError("Enter one instruction per layer, or leave the instructions empty.")
        if getattr(upload, "file", None) is not None:
            width, height = await asyncio.to_thread(save_image, upload.file, image_path)
        elif fields.get("asset"):
            asset = canonical_job_id(fields["asset"])
            if not asset or not (ASSETS / (asset + ".png")).is_file():
                raise ValueError("The saved canvas image is unavailable.")
            await asyncio.to_thread(shutil.copyfile, ASSETS / (asset + ".png"), image_path)
            with Image.open(image_path) as source:
                width, height = source.size
        elif prior:
            previous_id = canonical_job_id(prior)
            if not previous_id or not load_meta(previous_id):
                raise ValueError("The saved source is unavailable. Choose the image again.")
            previous_image = input_root / (previous_id + ".png")
            if not previous_image.is_file():
                raise ValueError("The saved source is unavailable. Choose the image again.")
            await asyncio.to_thread(shutil.copyfile, previous_image, image_path)
            with Image.open(image_path) as source:
                width, height = source.size
        elif example:
            with (WEB / PRESETS["example"]["file"]).open("rb") as src:
                width, height = await asyncio.to_thread(save_image, src, image_path)
        else:
            raise ValueError("Choose an image to separate.")
    except (ValueError, TypeError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        image_path.unlink(missing_ok=True)
        return error(exc)

    collaboration = None
    mode = fields.get("cooperate")
    if mode:
        if mode not in ("auto", "guided") or instructions or raw_plan or layers<2:
            image_path.unlink(missing_ok=True)
            return error("协同拆图需要至少两层，不能同时指定自定义描述。")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=200)) as session:
                async with session.post("http://127.0.0.1:8196/api/cooperate",
                        headers={"X-LayerLab":"local"},allow_redirects=False,
                        json={"job":job,"layers":layers,"auto":mode=="auto"}) as reply:
                    reply.raise_for_status()
                    collaboration = await reply.json()
            layers = collaboration["layers"]
            plan = collaboration["plan"]
            if not 2<=layers<=32 or (plan and len(plan)!=layers):
                raise ValueError("Invalid plan")
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError, TypeError):
            image_path.unlink(missing_ok=True)
            return error("协同识别未完成，请重试或切换到按层数拆图。",503)

    _, output_h, output_w = min(PRESETS["buckets"][str(resolution)],
                                key=lambda entry: abs(entry[0] - height / width))
    prompt = f"Decompose this image into {layers} layers."
    if instructions:
        prompt += "\n\n" + instructions
    elif plan:
        prompt = (f"Decompose this image into {layers} layers with the following specifications:\n\n"
                  f"Number of layers: {layers}\n" +
                  "\n".join(f"Layer {n}: {description}" for n, description in enumerate(plan, 1)))
    if MLX:
        graph = {"3": {"class_type": "MingStudioMLXSplit", "inputs": {
            "job": job, "prompt": prompt, "layers": layers, "resolution": str(resolution), "seed": seed,
            "speed": speed}}}
    else:
        graph = json.loads((WEB / "workflow.json").read_text())
        graph["49"]["inputs"]["image"] = "studio/" + image_path.name
        graph["57"]["inputs"]["prompt"] = prompt
        graph["66"]["inputs"]["layers"] = layers
        graph["75"]["inputs"]["length"] = layers
        graph["74"]["inputs"].update(width=output_w, height=output_h)
        graph["26"]["inputs"]["noise_seed"] = seed
        graph["16"]["inputs"]["filename_prefix"] = f"ming/{job}/layer"
        if speed == "fast":
            # ComfyUI's built-in EasyCache reuses the DiT output on steps where it barely changes.
            graph["80"] = {"class_type": "EasyCache", "inputs": {"model": ["42", 0], **FAST_CACHE, "verbose": False}}
            graph["63"]["inputs"]["model"] = ["80", 0]
    labels = (PRESETS["example"]["names"] if example and plan == PRESETS["example"]["plan"]
              else [f"Layer {i:02d}" for i in range(1, layers + 1)])
    meta = {"id": job, "layers": layers, "width": output_w, "height": output_h,
            "seed": seed, "speed": speed, "names": labels}
    if MLX:
        meta["steps"] = SPEED_STEPS[speed]
    meta["cleanup"] = fields.get("cleanup") == "1" and not (instructions or plan)
    if collaboration is not None:
        meta["cooperation"] = collaboration
        meta["cleanup"] = True
        if plan:
            meta["names"] = ["主体 " + str(i+1) for i in range(layers-1)] + ["背景"]
    meta_path.write_text(json.dumps(meta))
    payload = {"prompt_id": job, "prompt": graph, "client_id": str(fields.get("client_id", job))[:128]}
    # Use the private server's normal validation and queue. Derive its bound port from the socket.
    port = request.transport.get_extra_info("sockname")[1]
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as client:
            async with client.post(f"http://127.0.0.1:{port}/prompt", json=payload) as response:
                answer = await response.json()
                if response.status != 200:
                    details = answer.get("node_errors") or answer.get("error") or answer
                    image_path.unlink(missing_ok=True)
                    meta_path.unlink(missing_ok=True)
                    return error("The engine rejected the workflow. " + json.dumps(details, ensure_ascii=False)[:1600], 422)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        # The engine might already have accepted the request; keep its input and job id.
        return web.json_response({**meta, "state": "unknown", "warning": str(exc)}, status=202)
    return web.json_response({**meta, "state": "queued"}, status=202)


def job_status(job, meta):
    entry = SERVER.prompt_queue.get_history(prompt_id=job).get(job)
    if entry:
        status = entry.get("status", {})
        if status.get("status_str") == "error":
            for event, info in reversed(status.get("messages", [])):
                if event in ("execution_error", "execution_interrupted"):
                    return {"state": "error", "error": str(info.get("exception_message", "Run interrupted."))[:1500]}
            return {"state": "error", "error": "The engine stopped this run."}
        if status.get("completed") and len(exported_files(job)) != meta["layers"]:
            return {"state": "error", "error": "The engine returned an incomplete layer set."}
    else:
        running, pending = SERVER.prompt_queue.get_current_queue_volatile()
        if any(item[1] == job for item in running):
            return {"state": "running"}
        if any(item[1] == job for item in pending):
            return {"state": "queued"}
    files = exported_files(job)
    if len(files) == meta["layers"]:
        layers = []
        for i, file in enumerate(files):
            try:
                stat = file.stat()
                version = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                check_layer_version(file, version, (meta["width"], meta["height"]))
            except LAYER_ERRORS:
                return {"state": "error", "error": f"第 {i + 1} 层 PNG 无法完整读取，已保留原图。请单独重试。"}
            query = urlencode({"filename": file.name, "subfolder": "ming/" + job, "type": "output"})
            layers.append({"name": meta["names"][i], "url": "/view?" + query})
        return {"state": "done", "images": layers, "zip": "/studio/jobs/" + job + "/layers.zip"}
    return {"state": "interrupted", "error": "This run ended before the layers were saved. Start a new run."}


@routes.get("/studio/jobs/{job}")
async def read_job(request):
    job = canonical_job_id(request.match_info["job"])
    meta = load_meta(job) if job else None
    if not meta:
        return error("Run not found in this studio.", 404)
    status = await asyncio.to_thread(job_status, job, meta)
    return web.json_response({**meta, **status}, headers={"Cache-Control": "no-store"})


def layer_zip(files, meta):
    if len(files) != meta["layers"]:
        raise ValueError("Incomplete layer set")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for i, file in enumerate(files, 1):
            # The file may change after the status check. Archive the exact
            # bytes we validated, without reopening it between the two.
            data = file.read_bytes()
            check_layer(data, (meta["width"], meta["height"]))
            archive.writestr(f"layer_{i:02d}.png", data)
    return output.getvalue()


@routes.get("/studio/jobs/{job}/layers.zip")
async def archive_job(request):
    job = canonical_job_id(request.match_info["job"])
    meta = load_meta(job) if job else None
    if not meta:
        return error("Run not found in this studio.", 404)
    status = await asyncio.to_thread(job_status, job, meta)
    if status["state"] != "done":
        return error(status.get("error", "图层尚未就绪。"), 409)
    try:
        body = await asyncio.to_thread(layer_zip, exported_files(job), meta)
    except LAYER_ERRORS:
        return error("图层集不完整，无法打包。请单独重试。", 409)
    return web.Response(body=body, content_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="ming-layers-{job[:8]}.zip"'})

# Same-origin precision editor. Only forward known local operations, never user URLs.
LAB_WEB = ROOT.parent / "LayerLab" / "web"

@routes.get("/precision/{file}")
async def precision_ui(request):
    name = request.match_info["file"]
    if name not in {"index.html", "main.js", "style.css"}:
        raise web.HTTPNotFound()
    return web.FileResponse(LAB_WEB / name, headers={"Cache-Control": "no-store"})


@routes.get("/precision/asset/{key}")
@routes.get("/precision/api/{read}")
@routes.post("/precision/api/{write}")
async def precision_api(request):
    params = request.match_info
    if "key" in params and re.fullmatch("[0-9a-f]{64}", params["key"]):
        path = "asset/" + params["key"]
    elif params.get("read") in {"health", "demo", "history"}:
        path = "api/" + params["read"]
    elif params.get("write") in {"upload", "segment", "repair", "touch", "history", "psd", "scan", "batch", "light", "clean"}:
        if request.headers.get("X-LayerLab") != "local":
            raise web.HTTPForbidden()
        path = "api/" + params["write"]
    else:
        raise web.HTTPNotFound()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=200)) as session:
            async with session.request(request.method, "http://127.0.0.1:8196/" + path,
                    headers={"X-LayerLab": "local"}, data=await request.read(),
                    allow_redirects=False) as result:
                return web.Response(body=await result.read(), status=result.status,
                    content_type=result.content_type, headers={"Cache-Control": "no-store"})
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return web.json_response({"error": "精修服务未响应，请双击「打开分层工作台.command」重新启动。"}, status=503)
