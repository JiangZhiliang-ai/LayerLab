"""Run with python3 tests/multiphoto.py and local 8188. Only project storage is isolated."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image
from io import BytesIO
from urllib.parse import urlsplit
import uuid, os, json, base64

root=Path(__file__).resolve().parents[1]
web=root.parent/'app/web'
out=root/'results/多图拆解'
out.mkdir(parents=True,exist_ok=True)
project=dict(id=uuid.uuid4().hex,name="多图测试",revision=0,document={"objects":[],"frames":[]})
assets={}
retry=os.getenv('TEST_RETRY')=='1'
failed_once=False
def route(r):
    global failed_once
    req=r.request
    url=urlsplit(req.url).path
    if os.getenv("SAM_REPLAY")=="1" and url.startswith("/precision/"):
        group=[o for o in old if o.get('sourceName')=='room-study.png']
        if url=='/precision/api/upload':return r.fulfill(json={"source":"sample"})
        if url.startswith("/precision/asset/"):
            return r.fulfill(body=assets[url.split('/')[-1]],content_type="image/png")
        if url=='/precision/api/scan':
            return r.fulfill(json=[dict(checked=True,name=o['name'],thumb=o['asset']) for o in group[1:]])
        if url=='/precision/api/batch':
            return r.fulfill(json=dict(back=dict(id=group[0]['asset']),front=[
                dict(id=o['asset'],name=o['name'],x=o['x']-group[0]['x'],y=o['y']-group[0]['y'])
                for o in group[1:]]))
        return r.abort()
    if retry and url.endswith('/api/batch') and not failed_once:
        failed_once=True
        return r.fulfill(status=422,json={'error':'模拟单图处理失败'})
    if url.startswith('/studio/canvases'):
        if req.method=='PUT':
            project.update(req.post_data_json)
            project['revision']+=1
        return r.fulfill(json=[project] if url.endswith('canvases') else project)
    if url=='/studio/assets':
        buf=req.post_data_buffer
        im=Image.open(BytesIO(buf))
        key=uuid.uuid4().hex
        assets[key]=buf
        return r.fulfill(json=dict(id=key,url=url+'/'+key,width=im.width,height=im.height))
    if url.startswith('/studio/assets/'):
        return r.fulfill(body=assets[url.split('/')[-1]],content_type='image/png')
    if req.method!='GET' and not url.startswith('/precision/'):return r.abort()
    r.continue_()

with sync_playwright() as pw:
    browser=pw.chromium.launch()
    pg=browser.new_page(viewport={'width':1390,'height':900})
    errors=[]
    pg.on('pageerror',lambda e:(errors.append(str(e)),print("ERROR",e)))
    pg.on('response',lambda r:print(r.status,r.url) if r.status>=400 or 'precision/api' in r.url else None)
    pg.add_init_script("""const realFetch=window.fetch.bind(window);
      window.fetch=async(url,opts)=>url==='/studio/assets'&&opts?.body instanceof FormData
        ?realFetch(url,{method:'POST',body:await opts.body.get('image').arrayBuffer()})
        :realFetch(url,opts)""")
    pg.route('**/*',route)
    cache=root/'.cache/multiphoto-fixture.json'
    if os.getenv('REPLAY_EDIT')=='1' or os.getenv('RETEST_ORIGINAL')=='1':
        obj=json.loads(cache.read_text())
        project.update(obj['project'])
        assets.update({k:base64.b64decode(v) for k,v in obj['assets'].items()})
        pg.goto("http://127.0.0.1:8188/")
        pg.click("#precision-step")
        pg.wait_for_timeout(500)
    else:
        pg.goto("http://127.0.0.1:8188/")
        pg.wait_for_selector('#empty',timeout=8000)
        pg.set_input_files('#file',[web/'room-study.png',web/'sample/shoreline.jpg'])
        pg.wait_for_function("document.getElementById('total').textContent.includes('2 / 2')",timeout=9000)
        pg.click('#split-step')
        pg.wait_for_selector('#photos[open]',timeout=4000)
        assert pg.locator('#photos-layers option').count()==32
        pg.click('#photos-objects')
        print(pg.inner_text('#photos'))
        assert pg.locator('#photos-list article.picked').count()==2
        def wait():
            pg.wait_for_selector('#split-tasks:not(.running)',timeout=420000)
            pg.click('#split-tasks')
            print(pg.inner_text('#photos'))
        if not retry:
            pg.click('#photos-scan')
            wait()
            pg.screenshot(path=out/'逐图勾选.png')
        pg.click('#photos-run')
        wait()
        if retry:
            assert failed_once and pg.locator('#photos-list article.failed').count()==1
            assert pg.locator('#photos-list article.picked').count()==1
            assert "已拆出 2 个物件" in pg.inner_text("#photos-list")
            pg.click('#photos-run')
            wait()
            assert not pg.locator('#photos-list article.failed').count()
        pg.screenshot(path=out/'批量结果.png')
        pg.click('#photos-view')
        pg.wait_for_timeout(700)
        print([(o['name'],o.get('crop'),o.get('sourceGroup')) for o in project['document']['objects']])
        pg.screenshot(path=out/'工作台.png')
        assert pg.locator('#r-groups>div').count()==2
        assert len(project['document']['objects'])==8
        for i in range(2):
            with pg.expect_download(timeout=30000) as event:
                pg.locator('#r-groups>div').nth(i).locator('button').last.click()
            dl=event.value
            dl.save_as(out/dl.suggested_filename)
            print(dl.suggested_filename)
        cache.write_text(json.dumps(dict(project=project,assets={k:base64.b64encode(v).decode() for k,v in assets.items()})))
    if os.getenv('RETEST_ORIGINAL')=='1':
        old=project['document']['objects']
        pg.click('#r-multi')
        pg.click('#photos-objects')
        pg.click('#photos-none')
        pg.locator('#photos-list article>label input').first.check()
        pg.click('#photos-scan')
        pg.wait_for_selector('#split-tasks:not(.running)',timeout=90000)
        pg.click('#split-tasks')
        assert "猫摆件" in pg.inner_text('#photos')
        pg.click('#photos-run')
        pg.wait_for_selector('#split-tasks:not(.running)',timeout=150000)
        pg.click('#split-tasks')
        print(pg.inner_text('#photos'))
        pg.click('#photos-view')
        pg.wait_for_timeout(600)
        layers=project['document']['objects']
        assert all(o in layers for o in old)
        added=[x for x in layers if x not in old]
        assert len(added)==5 and any(x['name']=='猫摆件' for x in added)
        assert all(o['originalSrc']==old[0]['originalSrc'] for o in added)
        assert added[0]['sourceGroup']!=old[0]['sourceGroup']
        print('original used, old layers preserved',len(old),len(added))
        assert not errors
        browser.close()
        raise SystemExit(0)
    def current():
        pg.wait_for_timeout(500)
        return project['document']['objects']
    def cat():
        return next(o for o in current() if o['name']=='猫摆件')
    def shadows():
        return [o for o in current() if o.get('shadowOf')]
    original=cat()
    pg.click('#r-targets button[title="猫摆件"]',timeout=5000)
    pg.click('#r-mask',timeout=5000)
    pg.wait_for_selector('#mask-editor[open]',timeout=5000)
    pg.locator('#mask-canvas').click()
    pg.click('#mask-undo')
    pg.locator('#mask-canvas').click()
    pg.click('#mask-apply')
    pg.wait_for_selector('#mask-editor[open]',state="hidden",timeout=5000)
    erased=cat()
    assert erased['src']!=original['src'] and erased.get('maskOriginal')
    pg.click('#r-mask')
    pg.wait_for_selector('#mask-editor[open]',timeout=5000)
    pg.click('#mask-restore')
    pg.locator('#mask-canvas').click()
    pg.click('#mask-apply')
    pg.wait_for_selector('#mask-editor[open]',state='hidden',timeout=5000)
    clean=cat()
    def pixels(o):
        return Image.open(BytesIO(assets[o['asset']])).convert("RGBA").tobytes()
    assert pixels(erased)!=pixels(original)
    assert pixels(clean)==pixels(original)
    print('mask restored')
    def drag(x,y,dx,dy):
        pg.mouse.move(x,y)
        pg.mouse.down()
        pg.mouse.move(x+dx,y+dy,steps=12)
        pg.mouse.up()
    drag(418,540,322,-42)
    print('cat moved',cat()['x']-clean['x'])
    assert cat()['x']-clean['x']>700
    pg.click('#r-focus details summary')
    def light():
        with pg.expect_response("**/precision/api/light",timeout=12000) as res:
            pg.click('#r-light',timeout=5000)
        assert res.value.ok
        pg.wait_for_function("!document.getElementById('r-light').disabled",timeout=5000)
        pg.wait_for_timeout(600)
    light()
    assert len(shadows())==1
    first=cat()
    light()
    assert len(shadows())==1 and pixels(first)==pixels(cat())
    old=shadows()[0]
    pg.screenshot(path=out/'跨图光影.png')
    drag(740,498,52,-8)
    new=shadows()[0]
    dx=cat()['x']-first['x']
    print("linked move",dx,new['x']-old['x'])
    assert dx>50 and abs(new['x']-old['x']-dx)<.01
    pg.locator('#r-alpha').fill("0")
    light()
    assert not shadows()
    pg.click('#r-unlight',timeout=5000)
    assert cat()['src']==clean['src']
    print("lighting restored")
    assert not errors,errors
    browser.close()
