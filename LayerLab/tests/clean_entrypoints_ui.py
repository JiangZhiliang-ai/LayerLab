"""Replay a finished basketball job in the live studio with isolated canvas storage.

From LayerLab: python3 tests/clean_entrypoints_ui.py (headless Chromium)
"""
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import json
import time

from playwright.sync_api import sync_playwright


studio = 'http://127.0.0.1:8188'
base = Path(__file__).resolve().parents[1]
job = json.loads((base / 'results/新图实测/154651/job.json').read_text())['id']
src = '/view?type=input&subfolder=studio&filename='+job+'.png'
source = dict(id=str(uuid4()), src=src, name='篮球', x=0, y=0, w=640, h=416,
              pending=job, started=int(time.time()*1000))
project = dict(id=str(uuid4()), name='篮球去重回归', revision=1,
               document=dict(objects=[source], frames=[]))
assets = {}


def isolate(route):
    req = route.request
    path = urlsplit(req.url).path
    if path.startswith('/studio/canvases'):
        if req.method == 'PUT':
            assert req.post_data_json['revision'] == project['revision']
            project.update(req.post_data_json)
            project['revision'] += 1
        return route.fulfill(json=[project] if path == '/studio/canvases' else project)
    if path == '/studio/assets' and req.method == 'POST':
        body = b'Content-Type: ' + req.headers['content-type'].encode() + b'\r\n\r\n' + req.post_data_buffer
        png = BytesParser().parsebytes(body).get_payload()[0].get_payload(decode=True)
        assert png.startswith(b'\x89PNG\r\n\x1a\n')
        key = str(uuid4())
        assets[key] = png
        return route.fulfill(json=dict(id=key, url='/studio/assets/'+key))
    if path.startswith('/studio/assets/'):
        return route.fulfill(content_type='image/png', body=assets[path.rsplit('/',1)[1]])
    if req.method != 'GET' and path != '/precision/api/clean':
        return route.abort()
    route.continue_()


def saved(count):
    for _ in range(80):
        objects = project['document']['objects']
        if len(objects) == count:
            return objects
        page.wait_for_timeout(100)
    raise AssertionError((count, project['document']['objects']))


def wait_cleanup():
    return page.expect_response(lambda r: r.url.endswith('/precision/api/clean'), timeout=60000)


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    page = browser.new_page(viewport={'width':1380,'height':860})
    page.set_default_timeout(10000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/*', isolate)
    with wait_cleanup() as auto:
        page.goto(studio + '/?canvas=' + project['id'])
    result = auto.value.json()
    assert auto.value.ok and result['applied'] and len(result['removed']) == 1, result
    first = saved(2)
    assert all(o.get('cleaned') for o in first)
    page.click('#precision-step')
    groups = page.locator('#r-groups')
    groups.get_by_text('原版',exact=True).first.click()
    original = saved(5)
    assert len([o for o in original if not o.get('cleaned')]) == 3
    page.reload()
    page.click('#precision-step')
    with wait_cleanup() as manual:
        groups.get_by_text('去重',exact=True).first.click()
    assert manual.value.ok and manual.value.json() == result, manual.value.json()
    final = saved(7)
    assert [o['id'] for o in final[:5]] == [o['id'] for o in original]
    assert [assets[o['asset']] for o in final[-2:]] == [assets[o['asset']] for o in first]
    assert not errors, errors
    print('PASS auto 2, restored 3, reloaded, manual 2. Identical PNGs. No canvas writes.')
    browser.close()
