"""Local LayerLab. Loopback only. No file paths from the browser."""
import threading, io, sys, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from workspace import *
import precision_models
from discover import object_choices, batch
from lighting import lighting, flatten_effects

lock=threading.Lock()
PORT=8196
HOST=f'127.0.0.1:{PORT}'

def room_demo():
    # Only the legacy editor requests this example. Serialize generation with
    # inference and recheck the cache after waiting for another tab.
    with lock:
        filename=RESULTS/'demo.json'
        if filename.is_file():
            try:
                doc=json.loads(filename.read_text())
                path(doc['source'])
                for layer in doc['layers']:
                    path(layer['id'])
                return doc
            except (OSError, ValueError, KeyError, TypeError):
                # A cleared asset cache or interrupted write needs a new demo.
                pass
        required=('sam2/model.safetensors','sam2/config.json','lama_fp32.onnx')
        if not all((MODELS/name).is_file() for name in required):
            raise ValueError('首次打开房间示例需要 SAM 2.1 和 LaMa，请按精修服务说明下载模型。')
        from demo import make_demo
        make_demo()
        return json.loads(filename.read_text())

def run(route,d):
    if route=='/api/cooperate':
        from collaboration import plan
        count=d['layers']
        if type(count)!=int or not 2<=count<=32: raise ValueError('协同拆图至少需要两层')
        return plan(d['job'],count,d.get('auto') is True)
    if route=='/api/clean':
        from clean_layers import clean
        return clean(d['job'], d.get('separateCopy') is True)
    if route=='/api/scan':
        expanded = d.get('expanded') is True
        rows = object_choices(d['src'], expanded=expanded)
        return [dict(row, expanded=True) for row in rows] if expanded else rows
    if route=='/api/batch':
        return batch(d['src'],d['source'],d.get('covered'),d['indices'],whole=True,
                     expanded=d.get('expanded') is True, expected=d.get('expected'))
    if route=='/api/light':return lighting(d['src'],d['layer'],d.get('amount',65),d.get('opacity',55),d.get('direction','auto'))
    if route=='/api/segment' and d.get('action')=='saved_pairs':
        from saved_rear import rank_pairs
        return rank_pairs(d)
    if route=='/api/segment' and d.get('action')=='saved_swatch':
        from saved_rear import resample
        return resample(d)
    if route=='/api/segment' and d.get('action')=='saved_rear':
        from saved_rear import preview
        return preview(d)
    if route=='/api/segment' and d.get('action')=='material_detail':
        from texture_detail import refine
        return refine(d)
    if route=='/api/segment' and d.get('action')=='behind':
        if d['pairMode']=='parts':
            from accessories import split
            return split(d['src'],d['front'],d['box'],d.get('accessoryBox'),bridge=d.get('bridge') is True)
        return precision_models.behind(d['src'],d['front'],d['box'],d['pairMode'],bridge=d.get('bridge') is True)
    if route=='/api/repair' and d.get('action')=='pair':
        return precision_models.remove_pair(d['src'],d['front'],d['layer'],d.get('margin',10),
                                           d.get('texture') is True,d.get('engine','lama'),
                                           contact=d.get('contact', True) is True)
    if route=='/api/segment':
        mode=d.get('matte') or ('fine' if d.get('fine') else 'standard')
        if mode not in ('standard','fine','glass','detail','glass-detail'):
            raise ValueError('未知修边方式')
        refine=bool(d.get('refine',True)) if mode=='standard' else mode
        return segment(d['src'],d.get('box'),d.get('points'),d.get('variant',0),refine,
                       source=d.get('source'),covered=d.get('covered'),seg_refiner=d.get('segRefiner') is True)
    if route=='/api/repair' and d.get('action')=='object_patch':
        from object_patch import repair_object
        return repair_object(d)
    if route=='/api/repair':
        return repair(d['src'],d['layer'],d.get('margin',10),track=True,covered=d.get('covered'),texture=d.get('texture') is True,engine=d.get('engine','auto'))
    if route=='/api/touch' and d.get('action')=='retouch':
        from retouch import retouch
        return retouch(d)
    if route=='/api/touch':
        orig=photo(d['src']).original
        mask=Image.new('L',orig.size)
        pen=ImageDraw.Draw(mask)
        rad=max(2,min(300,int(d['radius'])))
        pts=[(int(x),int(y)) for x,y in d['stroke'][:5000] if 0<=x<orig.width and 0<=y<orig.height]
        if not pts: raise ValueError('请在图片内涂抹')
        if len(pts)>1: pen.line(pts,fill=255,width=2*rad,joint='curve')
        for x,y in pts: pen.ellipse((x-rad,y-rad,x+rad,y+rad),255)
        report={}
        key=store(fill(orig,mask,3,engine=d.get('engine','lama'),report=report))
        return {'id':key,'covered':coverage(mask,d.get('covered')),**report}
    if route=='/api/psd':return export(flatten_effects(d))
    if route=='/api/history':
        for row in history():
            if row['job']==d['job']:
                f=BASE.parent/'app/data/input/studio'/(row['job']+'.png')
                return document(Image.open(f),'原图 · '+row['job'][:6])
        raise ValueError('没有找到对应原图')
    raise ValueError('无此操作')

class Handler(BaseHTTPRequestHandler):
    def send(self,data,mime='application/json',code=200):
        if mime=='application/json':data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)
    def allowed(self):
        return self.headers.get('Host')==HOST and self.headers.get('Origin','http://'+HOST)=='http://'+HOST
    def do_GET(self):
        if not self.allowed():return self.send({},code=403)
        try:
            route=self.path.split('?')[0]
            if route=='/api/health':
                detail=MODELS/'vitmatte-d646'
                ready=all((detail/f).is_file() for f in ('config.json','model.safetensors'))
                return self.send({'app':'LayerLab','version':3,'detailMatte':ready,**precision_models.available()})
            if route in ('/api/auto-example','/api/light-example'):
                return self.send(json.loads((RESULTS/(route[5:]+'.json')).read_text()))
            if route=='/api/demo':
                try:
                    doc=room_demo()
                except ValueError as exc:
                    return self.send({'error':str(exc)[:200]},code=503)
                except Exception:
                    traceback.print_exc()
                    return self.send({'error':'无法生成房间示例，请检查精修依赖、模型和 Node.js。'},code=503)
                return self.send(doc)
            if route=='/api/history':return self.send(list(history()))
            if route.startswith('/asset/'):return self.send(path(route[7:]).read_bytes(),'image/png')
            if route=='/local-repair.js':return self.send((BASE.parent/'app/web/local-repair.js').read_bytes(),'text/javascript; charset=utf-8')
            if route in ('/','/main.js','/style.css'):
                f=BASE/'web'/('index.html' if route=='/' else route[1:])
                return self.send(f.read_bytes(),{'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8'}[f.suffix])
            self.send({},code=404)
        except (ValueError,OSError):self.send({'error':'资源不存在'},code=404)
    def do_POST(self):
        if not self.allowed() or self.headers.get('X-LayerLab')!='local':return self.send({},code=403)
        try:
            n=int(self.headers.get('Content-Length',0))
            if not 0<n<=(50000000 if self.path=='/api/upload' else 1000000):
                raise ValueError('文件过大或为空')
            body=self.rfile.read(n)
            with lock:
                if self.path=='/api/upload':
                    with Image.open(io.BytesIO(body)) as im:result=document(validate_image(im),'新图片')
                else:result=run(self.path,json.loads(body))
            return self.send(result,'application/octet-stream' if isinstance(result,bytes) else 'application/json')
        except (ValueError,KeyError,TypeError,Image.UnidentifiedImageError) as e:
            self.send({'error':str(e)[:200]},code=400)
        except Exception:
            traceback.print_exc()
            self.send({'error':'操作未完成，原图仍保留。请换选区或重试。'},code=500)

if __name__=='__main__':
    os.umask(0o077)
    http=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    print('http://'+HOST,flush=True)
    http.serve_forever()
