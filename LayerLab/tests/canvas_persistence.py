"""app/env/bin/python LayerLab/tests/canvas_persistence.py

Run the production canvas routes against a disposable store. No ML jobs,
ComfyUI server, user canvases or image files are used.
"""
import asyncio
import gzip
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

APP = Path(__file__).resolve().parents[2] / "app"
BASE = "/studio/canvases"


def isolated_app(root, *, limit=64 * 1024 * 1024, source=APP / "extension/__init__.py"):
    (root / "web").mkdir()
    (root / "web/presets.json").write_text("{}")
    server = SimpleNamespace(app=web.Application(client_max_size=limit), routes=web.RouteTableDef())
    modules = {"server": SimpleNamespace(PromptServer=SimpleNamespace(instance=server)),
               "folder_paths": SimpleNamespace(), "torch": SimpleNamespace()}
    spec = importlib.util.spec_from_file_location("test_studio", source)
    studio = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules), patch.dict(os.environ, MING_STUDIO_ROOT=str(root),
                                                     MING_STUDIO_BACKEND="test"):
        spec.loader.exec_module(studio)
    server.app.add_routes([r for r in server.routes if r.path.startswith(BASE)])
    return server.app, studio


def layer(i, name="测试图层"):
    return dict(id=str(i), name=name, src="/room-study.png", x=i, y=0, w=1200, h=896)


class CanvasTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        app, self.studio = isolated_app(Path(self.tmp.name))
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        canvas = await self.api("POST", BASE, {"name": "原图"}, 201)
        self.url = BASE + "/" + canvas["id"]

    async def api(self, method, url, body=None, status=200):
        data = io.BytesIO(self.studio.encode_canvas(body)) if body is not None else None
        async with self.client.request(method, url, data=data, headers={"Content-Type": "application/json"}) as response:
            self.assertEqual(response.status, status, (await response.text())[:160])
            return await response.json()

    async def test_large_tail_reopen_copy_and_legacy(self):
        events = [dict(id=i, detail="版本" * 768) for i in range(2049)]
        doc = dict(objects=[layer(i) for i in range(8)], frames=[], materialHistory=events)
        self.assertGreater(len(self.studio.encode_canvas(doc)), 8 * 1024**2)
        saved = await self.api("PUT", self.url, dict(revision=1, document=doc))
        self.assertEqual(saved["historyOffset"], 2048)
        self.assertEqual((await self.api("GET", self.url))["document"], doc)
        events.extend(dict(id=i) for i in range(2049, 2305))
        doc["objects"][0]["x"] = 123
        edit = dict(doc, materialHistory=events[2048:])
        saved = await self.api("PUT", self.url, dict(saved, edit=edit))
        self.assertEqual(saved["historyOffset"], 2304)
        self.assertEqual((await self.api("GET", self.url))["document"], doc)
        await self.api("PUT", self.url, dict(revision=3, historyOffset=2048, edit=edit), 409)
        copied = await self.api("POST", BASE + "/copy", dict(name="副本", document=doc), 201)
        # An old client sends the entire journal. It must replace, not double, the prefix.
        doc["materialHistory"] = events[:-1]
        await self.api("PUT", self.url, dict(revision=3, document=doc))
        self.assertEqual((await self.api("GET", self.url))["document"], doc)
        other = await self.api("GET", BASE + "/" + copied["id"])
        self.assertEqual(other["document"]["materialHistory"], events)
        self.assertEqual(len(other["document"]["objects"]), 8)
        self.assertEqual(len(await self.api("GET", BASE)), 2)

    async def test_conflict_and_failed_writes(self):
        doc = dict(objects=[layer(0)], frames=[])
        body = dict(revision=1, document=doc)
        results = await asyncio.gather(*(self.client.put(self.url, json=body) for _ in range(2)))
        self.assertEqual(sorted(r.status for r in results), [200, 409])
        for r in results:
            await r.read()
        await self.api("POST", BASE + "/copy", {"document": {"objects": []}}, 400)
        await self.api("PUT", self.url, dict(revision=2, document=dict(doc, materialHistory="bad")), 400)
        await self.api("PUT", self.url, dict(revision=2, document=dict(objects=[{"id": "partial"}], frames=[])), 400)
        original = await self.api("GET", self.url)
        with patch.object(Path, "replace", side_effect=OSError("simulated file failure")):
            with self.assertRaises(OSError):
                await asyncio.to_thread(self.studio.store_canvas, dict(original, id="new"))
            with self.assertRaises(OSError):
                await asyncio.to_thread(self.studio.store_canvas, dict(original, name="changed"))
        self.assertEqual((await self.api("GET", self.url)), original)
        self.assertEqual(len(await self.api("GET", BASE)), 1)
        self.assertFalse(list(self.studio.CANVASES.glob("*.tmp")))

    async def test_compressed_restore_is_bounded_and_atomic(self):
        doc = dict(objects=[layer(0, "历史素材")], frames=[], materialHistory=[{"id": i} for i in range(300)])
        payload = self.studio.encode_canvas(dict(document=doc))
        data = gzip.compress(payload)
        headers = {"Content-Type": "application/gzip"}
        async with self.client.post(BASE + "/copy", data=data, headers=headers) as response:
            self.assertEqual(response.status, 201)
            copied = await response.json()
        self.assertEqual((await self.api("GET", BASE + "/" + copied["id"]))["document"], doc)
        with patch.object(self.studio, "MAX_UNPACKED_CANVAS", len(payload) - 1):
            async with self.client.post(BASE + "/copy", data=data, headers=headers) as response:
                self.assertEqual(response.status, 413)
        async with self.client.post(BASE + "/copy", data=data[:-4], headers=headers) as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(len(await self.api("GET", BASE)), 2)


if __name__ == "__main__":
    unittest.main()
