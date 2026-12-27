"""Run against the local studio. Canvas saves are isolated, model calls and assets are real."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from urllib.parse import urlsplit
from urllib.request import urlopen
from copy import deepcopy
import json,uuid,sys
from PIL import Image
import numpy as np
from io import BytesIO

structure='--structure' in sys.argv
out=Path(__file__).resolve().parents[1]/'results'/('结构还原' if structure else '局部修复')
out.mkdir(exist_ok=True)
url='http://127.0.0.1:8188'
job=json.loads((out.parent/'拆图去重/fast.json').read_text())
def read(src):
    return np.array(Image.open(BytesIO(urlopen(url+src).read())))
objects=[]
for i,l in enumerate(job['images'],1):
    a=read(l['url'])[:,:,3]
    yy,xx=np.where(a>=24)
    x,y=max(0,int(xx.min())-3),max(0,int(yy.min())-3)
    w,h=min(int(xx.max())+4,576)-x,min(int(yy.max())+4,416)-y
    objects.insert(0,dict(id='layer'+str(i),stack='group',sourceGroup='group',job=job['id'],name='图层 '+str(i),src=l['url'],originalSrc='/room-study.png',sourceName='原版',x=x,y=y,w=w,h=h,crop=[x,y,w,h],base=i==5))
project=dict(id=uuid.uuid4().hex,name='局部修复验收',revision=0,document={'objects':objects,'frames':[]})
def route(r):
    req=r.request
    path=urlsplit(req.url).path
    if path.startswith('/studio/canvases'):
        if req.method=='PUT':
            project.update(req.post_data_json);project['revision']+=1
        return r.fulfill(json=[project] if path.endswith('canvases') else project)
    if req.method!='GET' and path not in ('/studio/assets','/precision/api/repair','/precision/api/upload','/precision/api/psd','/precision/api/touch'):
        return r.abort()
    r.continue_()

with sync_playwright() as pw:
    browser=pw.chromium.launch()
    page=browser.new_page(viewport={'width':1330,'height':880})
    page.route('**/*',route)
    errors=[];results=[]
    page.on('pageerror',lambda e:(errors.append(str(e)),print(e)))
    page.on('response',lambda r:results.append(r.json()) if r.url.endswith('/precision/api/repair') else None)
    page.set_default_timeout(17000)
    def layers():
        return deepcopy(project['document']['objects'])
    def select(i):
        page.click('#precision-step')
        page.click(f'#r-targets [aria-label="图层 {i}"]')
        page.click('#r-patch')
        page.wait_for_selector('#patch-input')
    def pick(x,y,end=None):
        b=page.locator('#patch-input').bounding_box()
        page.mouse.move(b['x']+x*b['width'],b['y']+y*b['height'])
        page.mouse.down()
        if end:
            page.mouse.move(b['x']+end[0]*b['width'],b['y']+end[1]*b['height'],steps=10)
        page.mouse.up()
        page.wait_for_selector('#patch-save:enabled',timeout=45000)
    def apply():
        page.click('#patch-save')
        page.wait_for_selector('#patch-layer',state='detached')
        page.wait_for_timeout(850)
    def snap(title):
        page.locator('#patch-layer').screenshot(path=out/(title+'.png'))
    def assertoutside(old,new,key,extra=None):
        gate=read('/precision/asset/'+key)[:,:,0]>0
        if extra:
            more=read('/precision/asset/'+extra)[:,:,3]>0
            assert more.any() and not (more&gate).any()
            gate|=more
        a,b=read(old['src']),read(new['src'])
        diff=np.any(a!=b,axis=2)
        print(old['name'],'changed pixels',diff.sum(),'outside',diff[~gate].sum(),flush=True)
        assert diff.any() and not diff[~gate].any()
    try:
        page.goto(url)
        select(2)
        pick(.56,.69)
        assert page.locator('#patch-matches input').count()==1 and not page.is_checked('#patch-matches input')
        snap('01-发现残影')
        page.check('#patch-matches input')
        if structure:
            assert page.input_value('#patch-structure')=='patch'
            variant=results[-1]['matches'][0]
            assert variant['structure']=='rim'
            previews=[]
            for kind in ['plain','patch','shadow']:
                page.select_option('#patch-structure',kind)
                previews.append(page.locator('#patch-output').evaluate('el=>el.toDataURL()'))
                (out/(kind+'.png')).write_bytes(urlopen(url+'/precision/asset/'+variant[kind]).read())
            assert len(set(previews))==3 and len(results)==1
            assert '橙色' in page.inner_text('#patch-detail')
        snap('02-清除残影')
        page.select_option('#patch-view','solo')
        snap('03-补全猫摆件')
        before=layers()
        apply()
        current=layers()
        print('applied', [o['name'] for o in current if o['src']!=before[current.index(o)]['src']],flush=True)
        for i in (0,1,4):assert before[i]==current[i]
        for i in (2,3):
            assertoutside(before[i],current[i],results[-1]['gate'],variant['extra'] if structure and i==2 else None)
        if structure:
            assert np.array_equal(read(current[2]['src']),np.asarray(Image.open(out/'shadow.png')))
        (out/'修复后.json').write_text(json.dumps(current,ensure_ascii=False))
        page.click('#undo');page.wait_for_timeout(800)
        assert [o['src'] for o in layers()]==[o['src'] for o in before]
        page.click('#redo');page.wait_for_timeout(800)
        assert [o['src'] for o in layers()]==[o['src'] for o in current]
        page.reload()
        select(1)
        page.click('[data-patch="split"]')
        pick(.29,.545,(.386,.76))
        snap('04-拆出花瓶')
        page.select_option('#patch-view','away')
        snap('05-移开花瓶')
        apply()
        after=layers()
        assert len(after)==6 and all(a==b for a,b in zip(after[:4],current[:4]))
        assertoutside(current[4],after[4],results[-1]['gate'])
        (out/'拆出花瓶后.json').write_text(json.dumps(after,ensure_ascii=False))
        page.click('#precision-step')
        with page.expect_download(timeout=35000) as download:
            page.locator('#r-groups').get_by_text('PSD',exact=True).first.click()
        download.value.save_as(out/'局部修复六层.psd')
        select(1)
        page.click('[data-patch="erase"]')
        page.click('#patch-cancel')
        page.wait_for_timeout(700)
        assert after==layers()
        project['document']['objects']=deepcopy(before)
        page.reload()
        select(2)
        pick(.56,.69)
        assert not page.is_checked('#patch-matches input')
        apply()
        one=layers()
        assert all(one[i]==before[i] for i in (0,1,2,4))
        assertoutside(before[3],one[3],results[-1]['gate'])
        select(3)
        page.click('[data-patch="erase"]')
        pick(.56,.69)
        apply()
        two=layers()
        assert all(two[i]==one[i] for i in (0,1,3,4))
        assertoutside(one[2],two[2],results[-1]['gate'])
        print('PASS restore, optional duplicate, split, untouched layers, undo, redo, reload, PSD, cancel, independent erase')
        assert not errors
    except Exception:
        print(page.locator('body').inner_text()[-800:])
        page.screenshot(path=out/'error.png')
        raise
    finally:browser.close()
