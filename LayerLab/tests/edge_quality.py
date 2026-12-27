"""Run with python3 tests/multiphoto.py and local 8188. Only project storage is isolated."""
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image
from io import BytesIO
from urllib.parse import urlsplit
import uuid, os, json, base64

root=Path(__file__).resolve().parents[1]
web=root.parent/'app/web'
out=root/'results/Type2E'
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
        src=((out/'before' if old and name in ("motion.js","surface.js","scene-light.js") else web)/name).read_text()
        if name=='studio.js':src+='\nwindow.testBoard=board'
        r.fulfill(body=src,content_type='application/javascript')
    import re
    pg.route(re.compile(r'/(motion|surface|scene-light|studio)\.js(\?|$)'),script)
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
    for name,old in [('优化前',True),('优化后',False)]:
        project['document']=dict(objects=layers,frames=[])
        pg.goto('http://127.0.0.1:8188/')
        pg.wait_for_function('window.testBoard && testBoard.events.enabled() && testBoard.images.size===4 && [...testBoard.images.values()].every(i=>i.im.naturalWidth)')
        ev("testBoard.select(['2'])")
        open_motion()
        pg.locator('#motion label').filter(has_text='花瓶').click()
        if not old:
            assert "移动素材在前" in pg.inner_text("#placement")
        print(pg.inner_text('#avoid'))
        pg.click('#avoid')
        pg.check('#contact')
        pg.check('#lift')
        pg.check('#grain')
        pg.check('#fringe')
        if name=='优化后':
            pg.check('#reviewRims')
            pg.select_option('#lightSide',index=2)
            assert '影向左' in pg.inner_text('#placement')
            pg.select_option('#lightSide',index=0)
            pg.check('#lift')
            assert '青框' in pg.inner_text('#placement') and '已补局部纹理' in pg.inner_text('#placement')
            assert '左亮' in pg.inner_text('#placement')
            assert ev("testBoard.doc.objects[0].src==='/studio/assets/0'")
            pg.locator('#motion').screenshot(path=out/'预览.png')
        assert '新增重叠' not in pg.inner_text('#motion output')
        pg.click('#motion button:text-is("应用位移并保存")')
        pg.wait_for_selector('#motion',state='hidden')
        snap(name)
        result=ev("""()=>{const b=testBoard,os=b.doc.objects,c=document.createElement('canvas');c.width=1200;c.height=896
        const g=c.getContext('2d',{willReadFrequently:true})
        function mask(ids){g.clearRect(0,0,1200,896);for(const o of os)if(ids.includes(o.id))b.paint(g,o,o.x,o.y,1);return g.getImageData(0,0,1200,896).data}
        const a=mask(['2','3']),d=mask(['1']);let n=0
        for(let i=3;i<a.length;i+=4)if(a[i]>128&&d[i]>128)n++
        return [n,os.find(o=>o.id==='2').x-240,os.length]}""")
        print(name,result)
        assert result[:2]==[0,130]
        assert result[2]==6
        if name=='优化后':
            key=ev("testBoard.doc.objects[0].src.split('/').pop()")
            assert key!='0'
            (out/'修补后.png').write_bytes(assets[key])
            for i in ['2','3']:
                k=ev("testBoard.doc.objects.find(o=>o.id==='"+i+"').src.split('/').pop()")
                (out/(i+'.png')).write_bytes(assets[k])
                a=Image.open(BytesIO(assets[i]))
                b=Image.open(BytesIO(assets[k]))
                assert a.getchannel('A').tobytes()==b.getchannel('A').tobytes()
            pg.keyboard.press('Meta+z')
            pg.wait_for_function("testBoard.doc.objects[0].src==='/studio/assets/0' && testBoard.doc.objects.length===4")
            pg.wait_for_function('testBoard.events.enabled()')
            pg.keyboard.press('Meta+Shift+z')
            pg.wait_for_function("testBoard.doc.objects.length===6")
    pg.wait_for_timeout(1200)
    pg.reload()
    pg.wait_for_function('window.testBoard && testBoard.events.enabled() && testBoard.doc.objects.length===6 && [...testBoard.images.values()].every(i=>i.im.naturalWidth)')
    snap('重载')
    assert (out/'重载.png').read_bytes()==(out/'优化后.png').read_bytes()
    positions='testBoard.doc.objects.map(o=>[o.x,o.y])'
    before=ev(positions)
    x,y,z=ev('''()=>{const b=testBoard,r=b.el.getBoundingClientRect(),{x,y,z}=b.camera;return [r.left+x+(b.doc.objects.find(o=>o.id==='2').x+110)*z,r.top+y+380*z,z]}''')
    pg.mouse.move(x,y);pg.mouse.down();pg.mouse.move(x-45*z,y+5,steps=5);pg.mouse.up()
    for i,(x,y) in enumerate(ev(positions)):
        assert abs(x-before[i][0]+(45 if i>=2 else 0))<.01 and y==before[i][1]
    assert not errors
    print('shadow follow, reload, baseline OK')
    pg.route('**/previous.js',lambda r:r.fulfill(body=(out/'before/surface.js').read_text(),content_type='application/javascript'))
    for file in ['711867','793f95','46b4b2']:
        assets[file]=(root/'results/过程对照'/(file+'-cutout.png')).read_bytes()
        metrics=ev("""async key=>{
          const prev=await import('/previous.js')
          const {defringe}=await import('/surface.js')
          const im=new Image();im.src='/studio/assets/'+key;await im.decode()
          const w=im.width,h=im.height
          const c=document.createElement('canvas');c.width=w;c.height=h
          const g=c.getContext('2d',{willReadFrequently:true})
          g.drawImage(im,0,0)
          const truth=g.getImageData(0,0,w,h).data
          const run=async (tint,strength=1)=>{
            const data=g.getImageData(0,0,w,h)
            data.data.set(truth)
            for(let i=0;i<truth.length;i+=4){
              const a=truth[i+3]/255
              if(tint!==null&&a>0&&a<1)for(let k=i;k<i+3;k++)data.data[k]=truth[k]+(tint-truth[k])*(1-a)*strength
            }
            g.putImageData(data,0,0)
            const input=new Image();input.src=c.toDataURL();await input.decode()
            const last=prev.defringe({images:new Map([['src',{im:input}]])},{src:'src',crop:[0,0,w,h]})
            const result=defringe({images:new Map([['src',{im:input}]])},{src:'src',crop:[0,0,w,h]})
            const before=g.getImageData(0,0,w,h).data
            const after=result?.canvas.getContext('2d').getImageData(0,0,w,h).data||before
            const old=last?.canvas.getContext('2d').getImageData(0,0,w,h).data||before
            let pre=0,post=0,prior=0,n=0
            for(let i=0;i<truth.length;i+=4){
              const a=truth[i+3]
              if(a!==after[i+3])throw Error('alpha')
              if(a===255||a===0)continue
              n++
              for(let k=i;k<i+3;k++){
                pre+=Math.abs(before[k]-truth[k])*a/255
                prior+=Math.abs(old[k]-truth[k])*a/255
                post+=Math.abs(after[k]-truth[k])*a/255
              }
            }
            return [n,result?.count||0,pre/(3*n),prior/(3*n),post/(3*n),result?.model, strength===1&&tint!==null?[last?.canvas||c,result?.canvas||c].map(a=>a.toDataURL().split(",")[1]):[]]
          }
          return [await run(null),await run(255),await run(0),await run(255,.6),await run(0,.6)]
        }""",file)
        for idx,m in enumerate(metrics):
            for k,png in enumerate(m.pop()): (out/f'{file}-{idx}-{k}.png').write_bytes(base64.b64decode(png))
        assert metrics[0][5] is None and metrics[0][4]<metrics[0][3]
        assert all(m[4]<m[3] for m in metrics[1:])
        print(file,metrics)
        (out/(file+'.json')).write_text(json.dumps(metrics))
    assert not errors
