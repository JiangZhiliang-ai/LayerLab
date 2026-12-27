"""Run with python3 tests/multiphoto.py and local 8188. Only project storage is isolated."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image
from io import BytesIO
from urllib.parse import urlsplit
import uuid, os, json, base64

root=Path(__file__).resolve().parents[1]
web=root.parent/'app/web'
out=root/'results/Type2'
out.mkdir(parents=True,exist_ok=True)
project=dict(id=uuid.uuid4().hex,name="多图测试",revision=0,document={"objects":[],"frames":[]})
assets={}
retry=os.getenv('TEST_RETRY')=='1'
failed_once=False
def route(r):
    global failed_once
    req=r.request
    url=urlsplit(req.url).path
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
    pg.set_default_timeout(4000)
    def open_motion():
        if pg.locator('#motion-check').is_visible():
            pg.click('#motion-check')
        else:
            pg.click('#scenes')
            pg.locator('#scene-list').get_by_text('移动检查',exact=True).click()
    def script(r):
        name=urlsplit(r.request.url).path.split('/')[-1]
        src=((out/'before' if old else web)/name).read_text()
        if name=='studio.js':src+='\nwindow.testBoard=board'
        r.fulfill(body=src,content_type='application/javascript')
    import re
    pg.route(re.compile(r'/(board|studio)\.js(\?|$)'),script)
    ev=pg.evaluate
    layers=json.loads((root/'results/demo.json').read_text())['layers']
    for i,o in enumerate(layers):
        assets[str(i)]=(root/'results/房间静物'/(o['name']+'.png')).read_bytes()
        o.update(id=str(i),src='/studio/assets/'+str(i),stack='room',crop=[0,0,o['w'],o['h']])
    def snap(name):
        raw=ev("""()=>{const b=testBoard,c=document.createElement('canvas');c.width=720;c.height=530;
        for(const o of b.doc.objects)b.paint(c.getContext('2d'),o,o.x-60,o.y-245,1)
        return c.toDataURL().split(',')[1]}""")
        (out/(name+'.png')).write_bytes(base64.b64decode(raw))
    for step,old in [(118,True),(118,False),(235,True),(235,False)]:
        project['document']=dict(objects=layers,frames=[])
        pg.goto('http://127.0.0.1:8188/')
        pg.wait_for_function('window.testBoard && testBoard.events.enabled() && testBoard.images.size===4 && [...testBoard.images.values()].every(i=>i.im.naturalWidth)')
        ev("testBoard.select(['2'])")
        snap('原位')
        if not old:
            open_motion()
            pg.locator('#motion label').filter(has_text='花瓶').click()
            pg.select_option('#motion [aria-label="距离"]',index=2)
            pg.locator('#motion').screenshot(path=out/'预览.png')
            print(pg.inner_text('#motion output'))
            pg.click('#motion button:text-is("保存联动")')
            assert ev('testBoard.doc.objects[2].x')==240
        x,y,z=ev('''()=>{const b=testBoard,r=b.el.getBoundingClientRect(),{x,y,z}=b.camera;return [r.left+x+350*z,r.top+y+380*z,z]}''')
        pg.mouse.move(x,y);pg.mouse.down();pg.mouse.move(x+step*z,y,steps=6);pg.mouse.up()
        pos=ev('testBoard.doc.objects.map(o=>o.x)')
        print(old,pos)
        assert abs(pos[2]-240-step)<.01 and abs(pos[3]-(349 if old else 349+step))<.01 and pos[:2]==[0,588]
        snap(('优化前' if old else '优化后')+str(step))
    pg.wait_for_function('testBoard.doc.motionGroups.length===1')
    pg.keyboard.press('Meta+z')
    pg.wait_for_function('testBoard.doc.objects[2].x===240')
    assert ev('testBoard.doc.objects[3].x===349')
    ev('testBoard.select(["2"])')
    open_motion()
    pg.select_option('#motion [aria-label="距离"]',index=3)
    print(pg.inner_text('#motion output'))
    assert '新增重叠' in pg.inner_text('#motion output')
    pg.locator('#motion').screenshot(path=out/'遮挡.png')
    assert '橙框' not in pg.inner_text('#motion output')
    pg.click('#motion button:text-is("解除联动")')
    assert ev('!testBoard.doc.motionGroups.length')
    ev('testBoard.doc.objects.splice(1,0,{...testBoard.doc.objects[2],id:"duplicate",base:true})')
    open_motion()
    print(pg.inner_text('#motion output'))
    assert '橙框' in pg.inner_text('#motion output')
    pg.locator('#motion').screenshot(path=out/'重复测试.png')
    assert not errors
    pg.keyboard.press('Escape')
    open_motion()
    pg.select_option('#motion [aria-label="方向"]',index=1)
    pg.select_option('#motion [aria-label="距离"]',index=1)
    pg.locator('#motion label').filter(has_text='花瓶').click()
    pg.click('#motion button:text-is("应用位移并保存")')
    assert ev('testBoard.doc.objects.at(-1).x===290.25')
    pg.wait_for_timeout(1200)
    assert project['document']['motionGroups']==[['2','3']]
    pg.reload()
    pg.wait_for_function('window.testBoard && testBoard.events.enabled() && testBoard.doc.motionGroups?.length===1')
    assert ev('testBoard.doc.objects.at(-1).x===290.25')
    assert not errors
    print('saved + reloaded')
