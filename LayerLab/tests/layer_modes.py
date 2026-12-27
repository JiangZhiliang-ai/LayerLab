"""Headless UI regression. Only replay saved Ming outputs, never submit a Ming job."""
import json,uuid,base64,os
from pathlib import Path
from PIL import Image
from io import BytesIO
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
out=root/'results/多图拆解'
fixture=json.loads((root/'.cache/multiphoto-fixture.json').read_text())
project=fixture['project']
objects=project['document']['objects']
originals=[o['originalSrc'] for o in objects if o.get('base')]
assert len(originals)==2
# Reply with existing completed job records for two separate 4-layer images.
jobs=[f.stem for f in (root.parent/'app/data/user/studio-jobs').glob('*.json')
      if json.loads(f.read_text())['layers']==4 and (root.parent/'app/data/output/ming'/f.stem).is_dir()]
def rgb(data):
    return Image.open(data).convert('RGB').tobytes()
jobs=[next(j for j in jobs if rgb(root.parent/'app/data/input/studio'/(j+'.png'))==
    rgb(BytesIO(base64.b64decode(fixture['assets'][src.split('/')[-1]])))) for src in originals]
print('replay input order',jobs)
scenario=os.getenv('BATCH_CASE','normal')
secondary=dict(name='另一个画布',id=str(uuid.uuid4()),revision=0,document={'objects':[],'frames':[]})
seen=[]
hold=True
def route(r):
    req=r.request
    url=urlsplit(req.url).path
    if url.startswith('/studio/canvases'):
        target=secondary if url.endswith(secondary['id']) or req.method=='POST' else project
        if req.method=='PUT':
            target.update(req.post_data_json)
            target['revision']+=1
        return r.fulfill(json=[project,secondary] if req.method=='GET' and url.endswith('canvases') else target)
    if url.startswith('/studio/jobs/') and hold:
        return r.fulfill(json={'state':'running'})
    if url=='/studio/jobs' and req.method=='POST':
        fields=req.post_data_json
        seen.append(fields)
        return r.fulfill(json={'id':jobs[len(seen)-1],'state':'queued'})
    if url.startswith('/studio/assets/'):
        return r.fulfill(body=base64.b64decode(fixture['assets'][url.split('/')[-1]]),content_type='image/png')
    if req.method!='GET':return r.abort()
    r.continue_()
with sync_playwright() as pw:
    b=pw.chromium.launch()
    pg=b.new_page(viewport=dict(width=1126,height=816))
    errors=[]
    pg.on('pageerror',lambda e:(errors.append(str(e)),print(e)))
    pg.set_default_timeout(8000)
    pg.add_init_script("""const originalFetch=window.fetch.bind(window);
    window.fetch=(url,opts)=>url==='/studio/jobs'&&opts?.method==='POST'
      ?originalFetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(Object.fromEntries(opts.body))}):originalFetch(url,opts)""")
    pg.route('**/*',route)
    pg.goto('http://127.0.0.1:8188/')
    pg.click('#precision-step')
    pg.click('#r-multi')
    pg.click('#photos-all')
    assert pg.locator('#photos-layers option').count()==32
    assert pg.locator('#photos-list article>label img').evaluate_all('imgs=>imgs.map(i=>i.getAttribute("src"))')==originals
    pg.select_option('#photos-layers','4')
    pg.select_option('#photos-resolution','1024')
    pg.screenshot(path=out/'层数设置.png')
    pg.click('#photos-objects')
    assert pg.is_visible('#photos-scan') and not pg.is_visible('#photos-settings')
    pg.click('#photos-ming')
    pg.click('#photos-run')
    pg.wait_for_selector('#split-tasks.running')
    assert not pg.is_visible('#photos')
    pg.click('#edit-step')
    pg.click('#split-tasks')
    pg.click('#photos-close')
    pg.click('#split-tasks')
    pg.keyboard.press("Escape")
    pg.click('#precision-step')
    pg.click('#r-targets button[title="猫摆件"]')
    pg.screenshot(path=out/'后台拆图.png')
    assert pg.is_visible('#split-tasks.running')
    if scenario=="stop":
        pg.click('#split-tasks')
        pg.click('#photos-stop')
        pg.click('#photos-hide')
        assert not pg.is_visible('#photos')
    if scenario=="switch":
        pg.click('#new-canvas')
        pg.fill('#name',secondary['name'])
        pg.press('#name','Enter')
        pg.wait_for_selector('#empty')
    hold=False
    pg.wait_for_selector('#split-tasks:not(.running)',timeout=30000)
    if scenario=="switch":
        assert not secondary['document']['objects']
        assert len(seen)==2
        pg.click('#canvas-button')
        pg.locator('#recent-canvases button').filter(has_text=project['name']).first.click()
        pg.wait_for_timeout(4200)
        assert len([o for o in project['document']['objects'] if o.get('job')==jobs[0]])==4
        assert not any(o.get('pending') for o in project['document']['objects'])
        assert not errors
        print('switch: origin updated, new canvas clean')
        b.close()
        raise SystemExit(0)
    assert pg.locator('#r-name').input_value()=='猫摆件'
    if scenario=="stop":
        assert len(seen)==1
        assert not errors
        print('stop: current finished, next not submitted')
        b.close()
        raise SystemExit(0)
    pg.click('#split-tasks')
    print(pg.inner_text('#photos'))
    print("replayed",seen)
    assert len(seen)==2 and all(s['layers']=='4' and s['resolution']=='1024' for s in seen)
    assert '累计拆分 1 张' in pg.inner_text('#photos')
    assert '没有得到有效前景' in pg.inner_text('#photos')
    assert pg.locator('#photos-list article.failed').count()==1
    assert pg.locator('#photos-list article.picked').count()==1
    pg.click('#photos-view')
    pg.wait_for_timeout(600)
    now=project['document']['objects']
    assert all(o in now for o in objects)
    assert len([o for o in now if o.get('job')==jobs[0]])==4
    assert not any(o.get('job')==jobs[1] for o in now)
    assert any(o['src']==originals[1] and not o.get('crop') for o in now)
    assert not errors
    print('previous layers preserved',len(objects),'total',len(now))
    b.close()
