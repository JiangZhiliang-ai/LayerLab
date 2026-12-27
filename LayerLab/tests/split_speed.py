"""Exercise real local Ming jobs with isolated canvas storage. Run explicitly with --run."""
import json
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
clean = '--clean' in sys.argv
out = root / 'results' / ('拆图去重' if clean else '工作台模式实测')
url = 'http://127.0.0.1:8188'

def exercise(browser, speed, steps, batch):
    project = dict(id=uuid.uuid4().hex, name='拆图速度验证', revision=0, document=dict(objects=[],frames=[]))
    def isolate(route):
        req = route.request
        path = urlsplit(req.url).path
        if path.startswith('/studio/canvases'):
            if req.method == 'PUT':
                project.update(req.post_data_json)
                project['revision'] += 1
            return route.fulfill(json=[project] if path.endswith('canvases') else project)
        if req.method != 'GET' and path not in ('/studio/jobs','/precision/api/clean','/studio/assets'):
            return route.abort()
        route.continue_()

    page = browser.new_page(viewport={'width':1320,'height':830})
    page.set_default_timeout(8000)
    page.route('**/*', isolate)
    errors = []
    page.on('pageerror',lambda e: (print(str(e)),errors.append(str(e))))
    try:
        page.goto(url)
        page.click('#example')
        page.wait_for_selector('#speed')
        assert page.input_value('#speed')=='exact'
        assert page.locator('#speed option').all_text_contents()==['标准 · 12 步','快速 · 8 步']
        if batch:
            page.click('#split-multi')
            page.click('#photos-objects')
            assert not page.is_visible('#photos-speed')
            page.click('#photos-ming')
            page.select_option('#photos-layers','5')
            page.select_option('#photos-speed',speed)
            page.set_checked('#photos-clean', clean)
            page.locator('#photos').screenshot(path=out/'批量拆图.png')
            button='#photos-run'
        else:
            page.select_option('#count','5')
            page.select_option('#speed',speed)
            page.set_checked('#split-clean', clean)
            page.locator('#inspector').screenshot(path=out/'单图拆图.png')
            button='#enter'
        start=time.monotonic()
        with page.expect_response(lambda r:r.url==url+'/studio/jobs' and r.request.method=='POST') as created:
            page.click(button)
        job=created.value.json()
        print('job',job,flush=True)
        assert job['speed']==speed and job['steps']==steps and job['layers']==5 and job['seed']==42
        assert (job['width'],job['height'])==(576,416)
        (out/(speed+'.json')).write_text(json.dumps(job))
        if batch:
            page.wait_for_selector('#photos',state='hidden')
            page.click('#split-tasks')
            assert page.is_disabled('#photos-speed') and page.input_value('#photos-speed')==speed
            page.click('#photos-hide')
            page.wait_for_selector('#photos',state='hidden')
        while time.monotonic()-start < 500:
            page.wait_for_timeout(1500)
            state=page.request.get(url+'/studio/jobs/'+job['id']).json()
            if state['state']=='done':
                break
            assert state['state'] in ('queued','running','pending','unknown'),state
        else:
            raise TimeoutError(job)
        print('done',speed,time.monotonic()-start,flush=True)
        for _ in range(150):
            page.wait_for_timeout(500)
            layers=[o for o in project['document']['objects'] if o.get('job')==job['id']]
            if layers:break
        print('canvas',len(layers),flush=True)
        if clean:
            print('clean',time.monotonic()-start,[o['name'] for o in layers],flush=True)
            (out/(speed+'-canvas.json')).write_text(json.dumps(project,ensure_ascii=False))
            assert job['cleanup'] and len(layers)==5 and all(o.get('cleaned') for o in layers)
        if batch:
            page.click('#split-tasks')
            print(page.inner_text('#photos-list'),flush=True)
            page.locator('#photos').screenshot(path=out/'批量完成.png')
        assert not errors and len(layers)>1
        (out/(speed+'.json')).write_text(json.dumps(dict(**state,visibleLayers=len(layers)),indent=2))
    except Exception:
        page.screenshot(path=out/(speed+'-error.png'))
        print(page.locator('body').inner_text()[-650:])
        raise
    finally:
        page.close()

if __name__=='__main__' and '--run' in sys.argv:
    out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        for speed,steps,batch in [('fast',8,True),('exact',12,False)]:
            if '--only' not in sys.argv or speed in sys.argv:
                exercise(browser,speed,steps,batch)
        browser.close()
