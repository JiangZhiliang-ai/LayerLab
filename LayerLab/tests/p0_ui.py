"""Isolate canvas saves. Run fresh balloons or replay the original duplicate basketball assignment. QA, storage and PSD are live."""
import json,uuid,time,sys
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
base=Path(__file__).resolve().parents[1]
out=base/'results/P0'
mode=sys.argv[1]
assert mode in ('balloons','duplicate')
case=mode
folder=out/case;folder.mkdir(exist_ok=True)
old=mode=='duplicate'
ref='新图实测/154651' if old else '相邻分离/150760'
prior=json.loads((base/'results'/ref/'job.json').read_text())
source=base.parent/'app/data/input/studio'/(prior['id']+'.png')
src='/test-coop.png'
w,h=(900,587) if old else (900,1350)
item=dict(id=str(uuid.uuid4()),x=0,y=0,w=w,h=h,src=src,name=source.name)
project=dict(id=str(uuid.uuid4()),revision=0,name='协同拆图 · 验证',document=dict(objects=[item],frames=[],settings=dict(count=6,resolution=512)))
def route(r):
    req=r.request
    url=urlsplit(req.url).path
    if url.startswith('/studio/canvases'):
        if req.method=='PUT':
            project.update(req.post_data_json);project['revision']+=1
        return r.fulfill(json=[project] if url.endswith('canvases') else project)
    if old and url=='/studio/jobs' and req.method=='POST':
        return r.fulfill(status=202,json=prior)
    if url==src:return r.fulfill(path=str(source),content_type='image/png')
    r.continue_()
with sync_playwright() as pw:
    b=pw.chromium.launch(headless=True)
    pg=b.new_page(viewport=dict(width=1200,height=830),accept_downloads=True)
    errors=[]
    pg.on('pageerror',lambda e:(errors.append(str(e)),print(e)))
    pg.on('response',lambda res:print('HTTP',res.status,res.url) if res.status>=400 else None)
    pg.set_default_timeout(9000)
    # Match the fixed seed used for earlier runs. No hints, boxes or masks supplied.
    pg.add_init_script("""const send=window.fetch.bind(window);window.fetch=(url,opts)=>{
      if(url==='/studio/jobs'&&opts?.method==='POST')opts.body.set('seed','42')
      return send(url,opts)}""")
    pg.route('**/*',route)
    try:
        pg.goto('http://127.0.0.1:8188/')
        pg.click('#precision-step')
        pg.click('#r-multi')
        pg.click('#photos-cooperate')
        assert pg.input_value('#photos-layers')=='auto'
        assert not pg.is_visible('#photos-clean')
        pg.click('#photos-objects')
        assert pg.is_visible('#photos-scan') and not pg.is_visible('#photos-settings')
        pg.click('#photos-ming')
        assert pg.locator('#photos-layers option').count()==32 and pg.is_visible('#photos-clean')
        pg.click('#photos-cooperate')

        pg.select_option('#photos-speed','fast')
        pg.screenshot(path=folder/'协同设置.png')
        print(pg.inner_text('#photos'))
        assert not (folder/'job.json').exists()
        start=time.monotonic()
        with pg.expect_response(lambda r:r.url.endswith('/studio/jobs') and r.request.method=='POST',timeout=210000) as promise:
            pg.click('#photos-run')
            pg.wait_for_selector('#split-tasks.running')
            assert not pg.is_visible('#photos')
            pg.click('#edit-step')
            pg.click('#split-tasks')
            pg.screenshot(path=folder/'后台运行.png')
            pg.keyboard.press('Escape')
            assert not pg.is_visible('#photos')
        job=promise.value.json()
        print('job',job)
        assert job['cooperation'] and job['seed']==42
        job['start']=start
        (folder/'job.json').write_text(json.dumps(job,indent=2,ensure_ascii=False))
        pg.wait_for_selector('#split-tasks:not(.running)',timeout=600000)
        pg.click('#split-tasks')
        print(pg.inner_text('#photos'))
        pg.screenshot(path=folder/'质检.png')
        pg.click('#photos-view')
        pg.wait_for_timeout(1200)
        pg.screenshot(path=folder/'分层结果.png')
        objects=project['document']['objects']
        (folder/'画布.json').write_text(json.dumps(project,indent=2,ensure_ascii=False))
        if old:
            assert len(objects)==2 and all(o.get('cleaned') for o in objects)
        assert any(o.get('cooperative') for o in objects) and not any(o.get('pending') for o in objects)
        with pg.expect_download(timeout=30000) as dl:
            pg.locator('#r-groups button').filter(has_text='PSD').first.click()
        dl.value.save_as(folder/'协同图层.psd')
        print('PASS',len(objects),errors)
        assert not errors
    finally:
        if not pg.is_closed():pg.screenshot(path=folder/'UI.png')
        b.close()
