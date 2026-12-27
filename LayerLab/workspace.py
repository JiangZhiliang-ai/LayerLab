from imaging import *
import re, subprocess, shutil, uuid
from PIL import ImageChops

STORE=BASE/'.cache/assets'
STORE.mkdir(parents=True,exist_ok=True)
def store(im):
    im=im.convert('RGBA')
    key=hashlib.sha256(str(im.size).encode()+im.tobytes()).hexdigest()
    target=STORE/(key+'.png')
    if not target.exists():
        tmp=STORE/(uuid.uuid4().hex+'.tmp')
        im.save(tmp,format='PNG',compress_level=3)
        tmp.replace(target)
    return key

def path(key):
    if not isinstance(key,str) or not re.fullmatch('[0-9a-f]{64}',key): raise ValueError('图层标识无效')
    f=STORE/(key+'.png')
    if not f.is_file(): raise ValueError('素材不存在，请重新导入')
    return f

@lru_cache(2)
def photo(key):
    return Photo(Image.open(path(key)))

def document(im,name):
    key=store(im)
    return dict(source=key,title=name[:70],width=im.width,height=im.height,layers=[
        dict(id=key,x=0,y=0,name='原图',base=True,hidden=False,w=im.width,h=im.height)])

def segment(src,box=None,points=None,variant=0,refine=True,name='选中素材',source=None,covered=None,seg_refiner=False):
    pic=photo(src)
    m,count=pic.predict(box,points,variant)
    parts={}
    if seg_refiner:
        from precision_models import refine_mask
        m,parts["segRefiner"]=refine_mask(pic.rgb,m)
    obj,x,y,method=pic.extract(m,refine)
    if seg_refiner:method='SegRefiner → '+method
    # Transparent colour and the footprint to clear have distinct meanings.
    if refine in ('glass','glass-detail'):
        parts['footprint']=store(Image.fromarray(m).convert('L'))
    if source and source!=src and covered:
        rect=(x,y,x+obj.width,y+obj.height)
        with Image.open(path(source)) as raw, Image.open(path(covered)) as prior:
            if raw.size!=pic.original.size or prior.size!=raw.size: raise ValueError('原图尺寸不一致')
            # Keep a two-pixel guard for antialiased edges of earlier objects.
            hidden=np.array(prior.getchannel('A').filter(ImageFilter.MaxFilter(5)).crop(rect))>0
            pixels=np.array(obj)
            visible=(~hidden)&(pixels[:,:,3]==255)
            reference=np.array(raw.crop(rect))
            # Carry the local colour offset inward on the inferred side only.
            # Never sample the covered object as a colour reference.
            if hidden.any() and visible.any():
                transition=hidden & (pixels[:,:,3]==255)
                # A wider low-frequency correction avoids a bright ring at the
                # edge of the mask. Limit propagation far from reference pixels.
                box=Image.fromarray(transition).getbbox()
                if box:
                    l,t,r,b=box
                    roi=np.s_[max(0,t-56):b+56,max(0,l-56):r+56]
                    known=visible[roi].astype('float32')
                    target=transition[roi]
                    shifts={}
                    for sigma in (14,3):
                        weight=ndi.gaussian_filter(known,sigma)[target]
                        for channel in range(3):
                            plane=pixels[roi][:,:,channel]
                            delta=(reference[roi][:,:,channel].astype('float32')-plane)*known
                            correction=ndi.gaussian_filter(delta,sigma)[target]/np.maximum(weight,.025)
                            if sigma==14:
                                shifts[channel]=correction
                            else:
                                blend=np.clip(weight*4,0,1)
                                correction=blend*correction+(1-blend)*shifts[channel]
                                plane[target]=np.clip(np.rint(plane[target]+correction),0,255)
            pixels[visible]=reference[visible]
            obj=Image.fromarray(pixels)
            if (hidden & (pixels[:,:,3]>0)).any():
                parts['parts']={}
                for label,keep in [('visible',~hidden),('inferred',hidden)]:
                    part=pixels.copy()
                    part[~keep]=0
                    parts['parts'][label]=store(Image.fromarray(part))
    return dict(**parts,id=store(obj),x=x,y=y,w=obj.width,h=obj.height,method=method,variants=count,
                name=name,hidden=False,base=False,fromId=src)

def coverage(mask,previous=None):
    if previous:
        with Image.open(path(previous)) as prev:
            mask=ImageChops.lighter(mask,prev.getchannel('A'))
    out=Image.new('RGBA',mask.size)
    out.putalpha(mask)
    return store(out)

def repair(src,layer,margin=10,*,track=False,covered=None,texture=False,engine="auto"):
    orig=photo(src).original
    if layer['fromId']!=src:raise ValueError('底图已改变，请重新点选')
    a=Image.new('L',orig.size)
    obj=Image.open(path(layer['id']))
    a.paste(obj.getchannel('A'),(int(layer['x']),int(layer['y'])))
    if layer.get('footprint') and not layer.get('maskOriginal'):
        with Image.open(path(layer['footprint'])) as footprint:
            if footprint.size!=orig.size:raise ValueError('物件轮廓尺寸不匹配')
            a=ImageChops.lighter(a,footprint.getchannel('R'))
    report={}
    key=store(fill(orig,a,margin,texture=texture,engine=engine,report=report))
    if track:return dict(id=key,covered=coverage(a,covered),**report)
    return key

def export(doc):
    layers=doc['layers']
    if not 1<=len(layers)<=64: raise ValueError('PSD 支持 1 到 64 个图层')
    with Image.open(path(doc['source'])) as im: w,h=im.size
    data=dict(width=w,height=h,layers=[])
    for i,o in enumerate(layers):
        x,y=int(o['x']),int(o['y'])
        if max(abs(x),abs(y))>30000:raise ValueError('图层位置超出范围')
        data['layers'].append(dict(file=str(path(o['id'])),base=i==0,hidden=bool(o.get('hidden')),name=str(o['name'])[:90],x=x,y=y))
    node=shutil.which('node') or '/usr/local/bin/node'
    result=subprocess.run([node,str(BASE/'export.cjs')],input=json.dumps(data).encode(),capture_output=True,timeout=150,check=False)
    if result.returncode or not result.stdout.startswith(b'8BPS'):
        logging.error('%s',result.stderr[:1200])
        raise ValueError('PSD 写入失败，请检查 Node 和依赖')
    return result.stdout

def history():
    root=BASE.parent/'app/data'
    jobs=[]
    for job in (root/'output/ming').glob('*'):
        if not re.fullmatch('[a-f0-9-]{36}',job.name):continue
        try:
            jobs.append((job.stat().st_mtime,job))
        except OSError:
            continue
    for _,job in sorted(jobs,reverse=True):
        f=root/'input/studio'/(job.name+'.png')
        try:
            if not f.is_file():continue
            with Image.open(f) as im:
                w,h=im.size
                im.verify()
            layers=[]
            for png in sorted(job.glob('layer_*.png')):
                with Image.open(png) as layer:
                    alpha=layer.convert('RGBA').getchannel('A')
                    rect=alpha.point(lambda a:255 if a>32 else 0).getbbox()
                    box=[round(v*s/t) for v,s,t in zip(rect,[w,h,w,h],layer.size*2)] if rect else None
                    layers.append(dict(label=png.stem,box=box,peak=alpha.getextrema()[1]))
        except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError) as exc:
            logging.warning("LayerLab skipped unreadable history %s (%s)",job.name,type(exc).__name__)
            continue
        if layers:yield dict(job=job.name,w=w,h=h,layers=layers)
