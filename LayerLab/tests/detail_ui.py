"""Exercise the live repair endpoint through Chromium, with isolated canvas saves."""
import json,uuid
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from io import BytesIO
from copy import deepcopy
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]/'results'
out=root/'复杂遮挡'
out.mkdir(exist_ok=True)
url='http://127.0.0.1:8188'
project=json.loads((root/'拆图去重/fast-canvas.json').read_text())
project.update(id=uuid.uuid4().hex,revision=0,name='遮挡修复')
def route(r):
    path=urlsplit(r.request.url).path
    if path.startswith('/studio/canvases'):
        if r.request.method=='PUT':
            project.update(r.request.post_data_json)
            project['revision']+=1
        return r.fulfill(json=[project] if path.endswith('canvases') else project)
    if path=='/sample-edge.png':return r.fulfill(path=out/'wave1.png',content_type='image/png')
    if path=='/sample-pattern.png':return r.fulfill(path=out/'repeat1.png',content_type='image/png')
    if r.request.method!='GET' and path not in ('/studio/assets','/precision/api/repair','/precision/api/upload','/precision/api/psd','/precision/api/touch'):
        return r.abort()
    r.continue_()
def read(src):return np.array(Image.open(BytesIO(urlopen(url+src).read())).convert('RGBA'))
def layers():return deepcopy(project['document']['objects'])

with sync_playwright() as pw:
    browser=pw.chromium.launch()
    page=browser.new_page(viewport={'width':1380,'height':946})
    page.route('**/*',route)
    errors=[];results=[]
    page.on('pageerror',lambda e:(errors.append(str(e)),print(e)))
    page.on('response',lambda r:results.append(r.json()) if r.url.endswith(('/precision/api/repair','/precision/api/touch')) else None)
    page.set_default_timeout(35000)
    def brush(pts):
        b=page.locator('#lrpic').bounding_box()
        w,h=page.locator('#lrpic').evaluate('el=>[el.width,el.height]')
        for i,(x,y) in enumerate(pts):
            page.mouse.move(b['x']+x/w*b['width'],b['y']+y/h*b['height'],steps=6 if i else 1)
            if not i:page.mouse.down()
        page.mouse.up()
    try:
        page.goto(url)
        before=layers()
        page.click('#precision-step')
        page.click('#r-targets [aria-label="修补背景"]')
        page.click('#r-patch')
        page.click('[data-patch="stack"]')
        for name in ['台灯','花瓶与花']:
            page.locator('#patch-front label').filter(has_text=name).locator('input').check()
        page.click('#patch-joint')
        page.wait_for_selector('#patch-save:enabled',timeout=90000)
        assert page.locator('#patch-matches input').count()==1, results[-1]
        assert not page.is_checked('#patch-matches input')
        page.select_option('#patch-view','away')
        page.locator('#patch-layer').screenshot(path=out/'联合修补.png')
        page.check('#patch-matches input')
        page.locator('#patch-layer').screenshot(path=out/'中间层.png')
        page.click('#patch-save')
        page.wait_for_selector('#patch-layer',state='detached')
        page.wait_for_timeout(900)
        after=layers()
        assert after[2:]==before[2:]
        for i,row in enumerate([results[-1],results[-1]['matches'][0]]):
            gate=read('/precision/asset/'+row['gate'])[:,:,0]>0
            diff=(read(before[i]['src'])!=read(after[i]['src'])).any(2)
            print('changed',after[i]['name'],diff.sum(),'outside',diff[~gate].sum())
            assert diff.any() and not diff[~gate].any()
        with page.expect_download() as dl:
            page.locator('#r-groups').get_by_text('PSD',exact=True).first.click()
        dl.value.save_as(out/'联合修补.psd')
        page.click('#undo');page.wait_for_timeout(950)
        assert [o['src'] for o in layers()]==[o['src'] for o in before]
        print('PASS multi-layer, export, undo')
        page.click('#precision-step')
        page.click('#r-targets [aria-label="台灯"]')
        page.click('#r-local')
        page.wait_for_selector('#lrpic')
        assert page.locator('#lrpic').evaluate('el=>el.width===576&&el.height===416')
        brush([(153,152),(189,152)])
        page.click('#lrdetail')
        page.wait_for_selector('#lrchoices button')
        page.click('#lrapply')
        page.wait_for_selector('#lr',state='detached')
        page.wait_for_timeout(900)
        assert layers()[1]['patchSize']=='576x416'
        page.click('#r-targets [aria-label="台灯"]')
        page.click('#r-patch')
        page.click('[data-patch="stack"]')
        assert page.locator('#patch-front label').filter(has_text='花瓶与花').count()==1
        page.click('#patch-cancel')
        print('PASS brush preserves full-frame alignment for next stack repair')
        project['document']=dict(objects=[dict(id='pattern',name='纹理',src='/sample-pattern.png',x=0,y=0,w=312,h=208,base=True)],frames=[])
        page.reload()
        page.click('#precision-step')
        page.click('#r-targets [aria-label="纹理"]')
        page.click('#r-local')
        page.wait_for_selector('#lrpic')
        brush([(100,63),(165,63),(165,88),(100,88),(100,113),(165,113),(165,129),(100,129)])
        page.click('#lrdetail')
        page.wait_for_selector('#lrchoices button')
        print('texture',results[-1])
        page.locator('#lrchoices button').filter(has_text='纹理衔接').click()
        page.locator('#lr').screenshot(path=out/'纹理精修.png')
        page.click('#lrexit')
        project['document']=dict(objects=[dict(id='sea',name='沙滩',src='/sample-edge.png',x=0,y=0,w=488,h=288,base=True)],frames=[])
        page.reload()
        page.click('#precision-step')
        page.click('#r-targets [aria-label="沙滩"]')
        page.click('#r-local')
        page.wait_for_selector('#lrpic')
        page.locator('#lrsize').fill('20')
        brush([(292,86),(313,116),(367,129),(384,151)])
        page.click('[data-m="guide"]')
        brush([(250,81),(295,88),(307,98),(312,117),(325,124),(361,129),(377,136),(387,155),(420,161)])
        page.locator('#lr').screenshot(path=out/'曲线标记.png')
        page.click('#lrdetail')
        page.wait_for_selector('#lrchoices button')
        print('guide',results[-1])
        page.locator('#lrchoices button').filter(has_text='曲线引导').click()
        page.locator('#lr').screenshot(path=out/'曲线精修.png')
        page.click('#lrapply')
        page.wait_for_selector('#lr',state='detached')
        page.wait_for_timeout(900)
        assert layers()[0]['src']!='/sample-edge.png'
        assert not errors,errors
        print('PASS brush, guides, apply')
    except Exception:
        print(page.locator('body').inner_text()[-900:],results[-1:] )
        page.screenshot(path=out/'error.png')
        raise
    finally:browser.close()
