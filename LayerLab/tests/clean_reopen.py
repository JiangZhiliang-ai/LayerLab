"""Check persisted assets, original and cleaned copies, PSD and undo via isolated storage."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from urllib.parse import urlsplit
import json, sys, time
from copy import deepcopy

out=Path(__file__).resolve().parents[1]/'results/拆图去重'
project=json.loads((out/'fast-canvas.json').read_text())
old=deepcopy(project['document']['objects'])
def route(r):
    req=r.request
    path=urlsplit(req.url).path
    if path.startswith('/studio/canvases'):
        if req.method=='PUT':
            project.update(req.post_data_json)
            project['revision']+=1
        return r.fulfill(json=[project] if path.endswith('/canvases') else project)
    if req.method!='GET' and path not in ('/studio/assets','/precision/api/clean','/precision/api/upload','/precision/api/psd'):
        return r.abort()
    r.continue_()
with sync_playwright() as pw:
    browser=pw.chromium.launch()
    page=browser.new_page(viewport={'width':1380,'height':870})
    page.route('**/*',route)
    errors=[]
    page.on('pageerror',lambda e:(errors.append(str(e)),print(e)))
    page.set_default_timeout(24000)
    try:
        if '--replay' in sys.argv:
            job=old[0]['job']
            project['document']={'objects':[dict(id='original',name='午后家居',example=True,
                src='/room-study.png',x=0,y=0,w=576,h=416,pending=job,started=int(time.time()*1000))],'frames':[]}
            start=time.monotonic()
            page.goto('http://127.0.0.1:8188/')
            for _ in range(150):
                page.wait_for_timeout(500)
                if len(project['document']['objects'])==5:break
            old=deepcopy(project['document']['objects'])
            assert len(old)==5 and all(o.get('cleaned') for o in old)
            print('replay cleanup',time.monotonic()-start,flush=True)
            (out/'fast-canvas.json').write_text(json.dumps(project,ensure_ascii=False))
        page.goto('http://127.0.0.1:8188/')
        page.click('#precision-step')
        groups=page.locator('#r-groups')
        groups.get_by_text('原版',exact=True).first.click()
        groups.get_by_text('去重',exact=True).first.wait_for()
        page.wait_for_timeout(600)
        print('original',groups.inner_text(),flush=True)
        assert len(project['document']['objects'])==10
        page.screenshot(path=out/'工作台原版与去重.png')
        groups.get_by_text('去重',exact=True).first.click()
        page.wait_for_function("document.querySelectorAll('#r-groups>div').length===3",timeout=75000)
        page.wait_for_timeout(650)
        current=project['document']['objects']
        assert len(current)==15 and [i['name'] for i in current[-5:]]==[i['name'] for i in old]
        assert [i['src'] for i in current[:5]]==[i['src'] for i in old]
        print('repaired',groups.inner_text(),flush=True)
        with page.expect_download(timeout=45000) as download:
            groups.get_by_text('PSD',exact=True).last.click()
        download.value.save_as(out/'修复后分层.psd')
        page.click('#undo')
        page.wait_for_timeout(1000)
        print('undo',len(project['document']['objects']),flush=True)
        assert len(project['document']['objects'])==10
        assert not errors
    except Exception:
        print(page.locator('body').inner_text()[-650:])
        page.screenshot(path=out/'check-error.png')
        raise
    finally:browser.close()
