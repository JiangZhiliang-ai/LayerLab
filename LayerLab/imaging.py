"""Original-resolution cutouts. Input coordinates always refer to the original image."""
from pathlib import Path
import os, time, math, json, hashlib, logging
os.environ.setdefault("HF_HUB_OFFLINE","1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS","1")
os.environ.setdefault("NUMBA_NUM_THREADS","4")
import numpy as np
from PIL import Image, ImageFilter, ImageOps, ImageDraw
from scipy import ndimage as ndi
from functools import lru_cache
from contextlib import contextmanager
from contextvars import ContextVar

BASE=Path(__file__).resolve().parent
MODELS=BASE/'models'
RESULTS=BASE/'results'
SAMPLE=BASE.parent/'app/web/room-study.png'
HASHES={'vitmatte-d646/model.safetensors':'7bbe217ec9d6945679b6191ccd071006a3975675326312df1ecb5518488049a8',
        'vitmatte/model.safetensors':'bda9289db1bb6762d978b42d1c62ae3f34daf7497171a347a1d09657efd788cb',
        'sam2/model.safetensors':'48c14467e5cf9e51870511feb72c89688e82dd74523142c0538b663e193ac2a7',
        'lama_fp32.onnx':'1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6'}
def verify(file):
    with (MODELS/file).open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=HASHES[file]:
            raise ValueError('模型文件不完整，请核对校验值')

def validate_image(im):
    if im.format not in ('PNG','JPEG','WEBP') or min(im.size)<16 or im.width*im.height>24000000 or max(im.size)>12000:
        raise ValueError('支持 16 像素以上、2400 万像素以内、最长边 12000 像素的 JPEG、PNG 或 WebP')
    return ImageOps.exif_transpose(im).convert('RGBA')

@lru_cache(1)
def sam():
    verify('sam2/model.safetensors')
    import torch
    from transformers import Sam2Processor,Sam2Model
    torch.set_num_threads(6)
    local=MODELS/'sam2'
    return (Sam2Processor.from_pretrained(local,local_files_only=True),
            Sam2Model.from_pretrained(local,local_files_only=True).eval())

class Photo:
    def __init__(self,im):
        self.original=im.convert('RGBA')
        self.rgb=Image.new('RGB',im.size,'white')
        self.rgb.paste(self.original,mask=self.original.getchannel('A'))
        self.embedding=None

    def predict(self,box=None,points=None,variant=0):
        import torch
        p,model=sam()
        args={}
        w,h=self.rgb.size
        if box:
            l,t,r,b=map(int,box)
            if not (0<=l<r<=w and 0<=t<b<=h): raise ValueError('请在图片内画框')
            args['input_boxes']=[[[l,t,r,b]]]
        if points:
            if len(points)>100 or not all(0<=x<w and 0<=y<h and label in (0,1) for x,y,label in points):
                raise ValueError('点选范围不正确')
            args['input_points']=[[[[x,y] for x,y,label in points]]]
            args['input_labels']=[[[label for x,y,label in points]]]
        if not box and not any(q[2] for q in (points or [])): raise ValueError('请先点选主体或框选')
        with torch.inference_mode():
            x=p(images=self.rgb,**args,return_tensors='pt')
            if self.embedding is None: self.embedding=model.get_image_embeddings(x.pixel_values)
            y=model(image_embeddings=self.embedding,
                    **{k:v for k,v in x.items() if k in ('input_points','input_boxes','input_labels')},
                    multimask_output=not box and len(points)==1)
            idx=y.iou_scores[0,0].argsort(descending=True)
            k=int(idx[int(variant)%len(idx)])
            mask=p.post_process_masks(y.pred_masks[:,:,k:k+1],x.original_sizes)[0][0,0].numpy()
            if not mask.any(): raise ValueError('没有找到物体，请缩小选框或补一个正选点')
            return mask, len(idx)

    def extract(self,mask,refine=True):
        # Process only a padded bounding region. Matte estimation is local to a boundary band.
        w,h=self.rgb.size
        raw=Image.fromarray(mask)
        if raw.getbbox() is None: raise ValueError('选区为空')
        x,y,r,b=raw.getbbox()
        band=max(12,min(64,round(min(w,h)*.06))) if refine in ('fine','glass','detail','glass-detail') else 0
        pad=max(16,band+16)
        roi=max(0,x-pad),max(0,y-pad),min(w,r+pad),min(h,b+pad)
        fg=np.array(self.original.crop(roi))
        m=mask[roi[1]:roi[3],roi[0]:roi[2]]
        a=m.astype(float)
        method='原始轮廓'
        if band:
            a,method=fine_alpha(fg,m,band,refine)
        elif refine:
            # The interior cannot be recoloured by the matting solver.
            band=max(2,min(6,round(min(w,h)*.003)))
            a,method=refine_edges(fg,m,band)
        fg[:,:,3]=np.rint(a*fg[:,:,3]).astype('uint8')
        out=Image.fromarray(fg)
        bound=out.getbbox()
        if not bound or fg[:,:,3].max()<=32: raise ValueError('选中区域几乎透明，请重新选择')
        return out.crop(bound),roi[0]+bound[0],roi[1]+bound[1],method

@lru_cache(2)
def vit_model(detail=False):
    from transformers import VitMatteForImageMatting
    folder='vitmatte-d646' if detail else 'vitmatte'
    if not (MODELS/folder/'model.safetensors').is_file():
        raise ValueError('本机没有该精修权重，请选择其他修边方式')
    verify(folder+'/model.safetensors')
    return VitMatteForImageMatting.from_pretrained(
        MODELS/folder,local_files_only=True,use_safetensors=True).eval()

def material_trimap(m,band,glass):
    # Based on hustvl/Matte-Anything, matte_anything.py:136-144, 227-249
    # (MIT, app/licenses/Matte-Anything-MIT.txt). Apply convert_pixels only
    # to the selected object, not every foreground within a detector box.
    # A wide fixed trimap loses small limbs and forces neighbouring colours
    # into the result. Size the band to the actual silhouette.
    x,y,r,b=Image.fromarray(m).getbbox()
    radius=max(2,min(band,round(.024*min(r-x,b-y)),14))
    inner=ndi.minimum_filter(m,size=2*radius+1)
    while radius>1 and not inner.any():
        radius//=2
        inner=ndi.minimum_filter(m,size=2*radius+1)
    outer=ndi.maximum_filter(m,size=2*radius+1)
    if not inner.any() or outer.all():
        raise ValueError('选区太窄，请使用常规修边或调整选区')
    if glass:
        inner=np.zeros_like(m,dtype=bool)
    return inner,outer,np.where(inner,255,np.where(outer,128,0)).astype('uint8')



def transmission_constraints(fg,m,band):
    """Use the local background plate to bound feasible opacity in RGB.

    C = a F + (1-a) B, 0 <= F <= 255. This gives a lower bound on a
    for each channel, not proof of optical transmission or refraction.
    """
    x,y,r,b=Image.fromarray(m).getbbox()
    k=max(2,min(22,round(min(r-x,b-y)*.08)))
    # Include narrow gaps inside glass (straw, stem); never expand outer edges.
    zone=ndi.minimum_filter(ndi.maximum_filter(m,2*k+1),2*k+1)
    zone &= ndi.maximum_filter(m,2*k+1)
    if zone.mean()>.89:raise ValueError('请给透光物件留出周围背景')
    plate=fill(Image.fromarray(fg),Image.fromarray(zone).convert('L'),margin=max(4,band//5))
    back=np.asarray(plate)[:,:,:3].astype(np.float32)
    c=fg[:,:,:3].astype(np.float32)
    delta=c-back
    lower=np.max(np.maximum((delta-7)/np.maximum(255-back,1),(-delta-7)/np.maximum(back,1)),axis=2)
    lower=np.where(zone,np.clip(lower,0,1),0)
    # Keep printed islands including neutral letters inside coloured strokes.
    strong=lower>.70
    solid=ndi.binary_fill_holes(ndi.minimum_filter(ndi.maximum_filter(strong,7),7))
    core=ndi.minimum_filter(zone,5)
    anchors=core & (solid | (ndi.uniform_filter(strong.astype(np.float32),2*k+1)>.38))
    return zone,lower,anchors,back

def fine_alpha(fg,m,band,mode='fine'):
    """Predict mixed pixels only. Keep definite foreground RGB and original alpha."""
    import torch
    from pymatting import estimate_foreground_ml
    h,w=m.shape
    glass=mode in ('glass','glass-detail')
    detail=mode in ('detail','glass-detail')
    if glass:
        m,lower,anchors,back=transmission_constraints(fg,m,band)
    inner,outer,tri=material_trimap(m,band,glass)
    if glass:
        inner |= anchors
        tri[inner]=255
    scale=min(1.,1024/max(w,h))
    shape=tuple(max(1,round(i*scale)) for i in (w,h))
    rgb=Image.fromarray(fg[:,:,:3]).resize(shape,Image.Resampling.LANCZOS)
    inp=np.zeros((1,4,math.ceil(shape[1]/32)*32,math.ceil(shape[0]/32)*32),np.float32)
    inp[0,:3,:shape[1],:shape[0]]=np.asarray(rgb).transpose(2,0,1)/127.5-1
    inp[0,3,:shape[1],:shape[0]]=np.asarray(Image.fromarray(tri).resize(shape,Image.Resampling.NEAREST))/255.
    with torch.inference_mode():
        pred=vit_model(detail)(pixel_values=torch.from_numpy(inp)).alphas[0,0,:shape[1],:shape[0]].numpy()
    if not np.isfinite(pred).all():raise ValueError('精修失败，请切回常规修边')
    a=np.array(Image.fromarray(pred).resize((w,h),Image.Resampling.BILINEAR))
    if glass:
        a=np.maximum(a,lower)
    else:
        # The user's selection owns the centres of narrow structures too.
        inner |= ndi.minimum_filter(m,size=5)
    a[inner|(a>.995)]=1
    a[(~outer)|(a<.005)]=0
    # Bound the memory used for foreground colour decontamination.
    original_rgb=fg[:,:,:3].copy()
    for y in range(0,h,768):
        for x in range(0,w,768):
            dst=np.s_[y:y+768,x:x+768]
            mixed=(a[dst]>0)&(a[dst]<1)
            if not mixed.any():continue
            top,left=max(0,y-32),max(0,x-32)
            roi=np.s_[top:y+800,left:x+800]
            rgb=np.asarray(original_rgb[roi],dtype=float)/255.
            clean=estimate_foreground_ml(rgb,a[roi].astype(float))
            core=clean[y-top:y-top+768,x-left:x-left+768]
            fg[dst][mixed,:3]=np.rint(np.clip(core[mixed],0,1)*255).astype('uint8')
    if glass:
        # Only adjust mixed material within the silhouette. Never recolour
        # opaque text or apply a second alpha to already-transparent sources.
        mixed=(a>0)&(a<1)&m
        alpha=a[mixed,None]
        straight=(original_rgb[mixed]-(1-alpha)*back[mixed])/np.maximum(alpha,1/255.)
        fg[mixed,:3]=np.rint(np.clip(straight,0,255)).astype('uint8')
    return a,{'fine':'ViTMatte','glass':'MatAny','detail':'ViTMatte D646',
              'glass-detail':'MatAny D646'}[mode]

def smooth_contour(a,mask,unknown):
    """Denoise along a single well-defined contour, never across a strand."""
    uncertain=(a>.04)&(a<.96)
    if not uncertain.any(): return a
    y,x=np.nonzero(unknown)
    if not len(y): return a
    field=ndi.gaussian_filter(mask.astype('float32'),3)
    gy,gx=np.gradient(field)
    nx,ny=gx[y,x],gy[y,x]
    mag=np.hypot(nx,ny)
    # Preserve crisp corners and boundaries that have no mixed pixels.
    keep=(mag>.092)&(ndi.uniform_filter(uncertain.astype("float32"),5)[y,x]>.09)
    if not keep.any(): return a
    y,x=y[keep],x[keep]
    tx,ty=-ny[keep]/mag[keep],nx[keep]/mag[keep]
    # Skip ambiguous masks and fine branches without solid anchors on both sides.
    def sample(dx,dy):
        return ndi.map_coordinates(a,[y+dy,x+dx],order=1,mode='nearest')
    strong=(sample(4*ty,-4*tx)>.94)&(sample(-4*ty,4*tx)<.06)
    mean=2*a[y,x]
    for offset in (1,2,3):
        weight=(4-offset)/2
        mean+=weight*(sample(offset*tx,offset*ty)+sample(-offset*tx,-offset*ty))
    mean/=8
    # Compensate for interpolation without turning soft boundaries into a binary cut.
    smooth=np.clip(mean+(mean-.5)*.15,0,1)
    a[y,x]=np.where(strong,.12*a[y,x]+.88*smooth,a[y,x])
    return a

def refine_edges(fg,m,band):
    from pymatting import estimate_alpha_cf, estimate_foreground_ml
    # Only solve tiles containing a boundary. Discard the context halo.
    h,w=m.shape
    tiled=m.size>3200000
    source=fg.copy() if tiled else fg
    step=768 if tiled else max(w,h)
    halo=64
    alpha=m.astype('float32')
    failures=solved=0
    for y in range(0,h,step):
        for x in range(0,w,step):
            t,l=max(0,y-halo),max(0,x-halo)
            region=np.s_[t:y+step+halo,l:x+step+halo]
            block=m[region]
            if block.all() or not block.any(): continue
            inner=ndi.minimum_filter(block,size=2*band+1)
            outer=ndi.maximum_filter(block,size=2*band+1)
            dst=np.s_[y:y+step,x:x+step]
            core=np.s_[y-t:y-t+step,x-l:x-l+step]
            if np.array_equal(inner[core],outer[core]): continue
            try:
                if not inner.any() or outer.all(): raise ValueError('insufficient anchors')
                tri=np.where(inner,1.,np.where(outer,.5,0.))
                rgb=source[region][:,:,:3].astype(float)/255.
                a=estimate_alpha_cf(rgb,tri,cg_kwargs={'maxiter':500})
                if not np.isfinite(a).all(): raise ValueError('nonfinite')
                a=smooth_contour(a,block,tri==.5)
                a[a<.012]=0
                a[a>.988]=1
                clean=estimate_foreground_ml(rgb,a)
                edge=(a[core]>0)&(a[core]<1)
                fg[dst][edge,:3]=np.rint(np.clip(clean[core][edge],0,1)*255).astype('uint8')
                solved+=1
            except (ValueError,RuntimeError,ArithmeticError,np.linalg.LinAlgError):
                failures+=1
                a=ndi.gaussian_filter(block.astype(float),.65)
            alpha[dst]=a[core]
    label='分块精修' if tiled else 'PyMatting'
    if failures: label='局部羽化' if solved else '轻羽化'
    return alpha,label

@lru_cache(1)
def lama():
    import onnxruntime as ort
    verify('lama_fp32.onnx')
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=5
    opts.inter_op_num_threads=1
    return ort.InferenceSession(str(MODELS/'lama_fp32.onnx'),sess_options=opts,providers=['CPUExecutionProvider'])

def fill(original,alpha,margin=6,*,texture=False,engine="lama",report=None):
    if engine=="structure":
        from structure import find_edge,continue_edge
        margin=max(0,min(int(margin),40))
        gate=alpha.point(lambda a:255 if a>16 else 0)
        excluded=Image.fromarray(ndi.maximum_filter(np.asarray(gate),size=margin*2+1))
        guide=find_edge(original,excluded)
        result=fill(original,alpha,margin,texture=texture,engine="multi")
        if guide:
            try:
                restored=continue_edge(original,result,excluded,guide)
                if restored is result:guide=None
                result=restored
            except ValueError:
                guide=None
        if report is not None:
            report["structure"]=("已延续一条直边" if guide else "无需续接或直边不明确，已保留四向融合结果")
        return result
    if engine not in ("auto","lama","multi"):raise ValueError("未知补绘模型")
    # Only the area under the source cutout is changed, never the whole image.
    margin=max(0,min(int(margin),40))
    gate=alpha.point(lambda a:255 if a>16 else 0)
    if not gate.getbbox(): raise ValueError('没有选区可修补')
    w,h=original.size
    if gate.histogram()[255]>.9*w*h: raise ValueError('请保留更多背景作为修补参考')
    # Group nearby holes, but do not squeeze distant brush strokes into one patch.
    if max(gate.getbbox()[2]-gate.getbbox()[0],gate.getbbox()[3]-gate.getbbox()[1])>512:
        groups,n=ndi.label(ndi.maximum_filter(np.asarray(gate),size=2*margin+33)>0)
        if 1<n<=8:
            result=original.copy()
            for k,rect in enumerate(ndi.find_objects(groups),1):
                y,x=rect
                local=Image.new('L',gate.size)
                local.paste(Image.fromarray(np.where(groups[rect]==k,np.asarray(gate)[rect],0)),(x.start,y.start))
                _patch(original,local,margin,result,texture,engine)
            return result
    result=_patch(original,gate,margin,original.copy(),texture,engine)
    if engine!="auto":return result
    l,t,r,b=gate.getbbox()
    span=max(r-l,b-t)
    # Leave narrow brush strokes, large texture repair and native strips alone.
    if min(r-l,b-t)<20 or span+2*margin>=380:return result
    from parallel_edges import detect,refine
    run=detect(original,gate,margin,result)
    if not run:return result
    # Small objects can benefit from a tighter field of view. Require the
    # second prediction to agree on which boundaries terminate in the hole.
    context=max(256,round(3.5*span+2*margin))
    if context<min(512,max(w,h)):
        close=_patch(original,gate,margin,original.copy(),texture,"lama",context=context)
        detail=detect(original,gate,margin,close)
        if (detail and detail.turns==run.turns and np.array_equal(detail.lines,run.lines)
                and max(abs(a-b) for a,b in zip(detail.ends,run.ends))<=span*.16):
            # Keep the regular pass's feathered perimeter unchanged.
            mask=np.rot90(detail.mask,-detail.turns).astype("uint8")*255
            result.paste(close.crop(detail.rect),detail.rect,Image.fromarray(mask))
            run=detail
    if report is not None:report["structure"]="已沿可见直边补绘背景"
    return refine(original,result,run)

def native_strip(src,hole):
    """Overlapping full-density windows for long, narrow occlusions."""
    l,t,r,b=hole.getbbox()
    if min(b-t,r-l)>224 or not 380<=max(b-t,r-l)<=2560: return None
    vertical=b-t>r-l
    if vertical:
        src=src.transpose(Image.Transpose.TRANSPOSE)
        hole=hole.transpose(Image.Transpose.TRANSPOSE)
        l,t,r,b=t,l,b,r
    w,h=src.size
    length=r-l
    if min(w,h)<512:
        return None
    y=min(h-512,max(0,(b+t-512)//2))
    starts=np.unique(np.clip(np.linspace(l-96,r-416,max(2,math.ceil(length/320))).round().astype(int),0,w-512))
    acc=np.zeros((b-t,length,3),np.float32)
    weights=np.zeros(length,np.float32)
    for x in starts:
        x=int(x)
        rect=x,y,x+512,y+512
        tile=src.crop(rect)
        pred=predict_patch(tile,hole.crop(rect))
        left,right=max(x,l),min(x+512,r)
        u=np.arange(left,right)-x
        fade=np.ones(len(u),np.float32)
        if x!=starts[0]: fade*=np.clip((u-32)/96,0,1)
        if x!=starts[-1]: fade*=np.clip((479-u)/96,0,1)
        sl=slice(left-l,right-l)
        weights[sl]+=fade
        acc[:,sl]+=np.asarray(pred)[t-y:b-y,left-x:right-x]*fade[None,:,None]
    if weights.min()<=0:return None
    patch=Image.fromarray(np.rint(acc/weights[None,:,None]).clip(0,255).astype('uint8'))
    if vertical: return patch.transpose(Image.Transpose.TRANSPOSE),(t,l,b,r)
    return patch,(l,t,r,b)

_patch_session = ContextVar('layerlab_patch_session', default=None)

@contextmanager
def share_predictions():
    # Scope is one brush request. Never retain user pixels across requests.
    session = {'cache': {}, 'computed': 0, 'reused': 0}
    token = _patch_session.set(session)
    try:
        yield session
    finally:
        _patch_session.reset(token)
        session['cache'].clear()

def predict_patch(tile,hole):
    session = _patch_session.get()
    if session is not None:
        # Only reuse byte-identical inputs. Rotated patches get separate keys.
        h = hashlib.sha256(tile.tobytes())
        h.update(hole.tobytes())
        key = (tile.mode, tile.size, hole.mode, hole.size, h.digest())
        if key in session['cache']:
            session['reused'] += 1
            return session['cache'][key].copy()
        session['computed'] += 1
    result = _predict_patch(tile,hole)
    if session is not None and len(session['cache']) < 24:
        session['cache'][key] = result.copy()
    return result

def _predict_patch(tile,hole):
    buf=np.asarray(tile,dtype='float32')
    mask=np.asarray(hole)>8
    inp={'image':np.ascontiguousarray(buf.transpose(2,0,1)[None]/255.),'mask':mask[None,None].astype('float32')}
    pred=lama().run(None,inp)[0][0].transpose(1,2,0)
    if not np.isfinite(pred).all(): raise ValueError('修补失败，请缩小选区')
    if pred.max()<=1.5:pred=pred*255.
    return Image.fromarray(np.clip(pred,0,255).round().astype('uint8'))

def broad_detail(tile,hole,coarse):
    """Preserve the global layout. Add native texture from overlapping windows."""
    l,t,r,b=hole.getbbox()
    width,height=r-l,b-t
    if min(width,height)<=224 or max(width,height)<380 or tile.width<=600:
        return coarse
    # Limit to four windows even for very large photos.
    if max(width,height)>3072:return coarse
    scale=min(1.,720/max(width,height))
    boxsize=round(512/scale)
    if boxsize>=tile.width:return coarse
    def starts(a,b):
        if b-a<=boxsize-52:
            return [int(np.clip((a+b-boxsize)//2,0,tile.width-boxsize))]
        return np.unique(np.clip([a-round(52/scale),b-boxsize+round(52/scale)],0,tile.width-boxsize))
    accum=np.zeros((height,width,3),np.float32)
    weight=np.zeros((height,width),np.float32)
    ramp=np.clip((np.minimum(np.arange(512),np.arange(511,-1,-1))-6)/42,0,1)
    window=np.outer(ramp,ramp).astype('float32')
    for y in starts(t,b):
        for x in starts(l,r):
            x,y=int(x),int(y)
            rect=x,y,x+boxsize,y+boxsize
            mask=hole.crop(rect).resize((512,512),Image.Resampling.BILINEAR)
            fraction=np.mean(np.asarray(mask)>8)
            if not .01<fraction<.78:continue
            patch=predict_patch(tile.crop(rect).resize((512,512),Image.Resampling.LANCZOS),mask)
            fine=np.asarray(patch,dtype='float32')

            delta=fine.copy()
            # Suppress invented broad shapes and colour shifts.
            delta-=ndi.gaussian_filter(delta,(3,3,0))
            u,v=max(l,x),max(t,y)
            p,q=min(r,x+boxsize),min(b,y+boxsize)
            dst=np.s_[v-t:q-t,u-l:p-l]
            src=np.s_[v-y:q-y,u-x:p-x]
            def expand(a):
                return np.asarray(Image.fromarray(a).resize((boxsize,boxsize),Image.Resampling.BILINEAR))[src]
            w=expand(window)
            weight[dst]+=w
            for ch in range(3):
                accum[dst][:,:,ch]+=expand(delta[:,:,ch])*w
    base=np.array(coarse.crop((l,t,r,b)),dtype='float32')
    # Never suppress the texture of the global estimate. Cap added detail
    # by the texture energy measured in a ring outside the missing region.
    crop=(max(0,l-22),max(0,t-22),min(tile.width,r+22),min(tile.height,b+22))
    gray=np.asarray(tile.crop(crop).convert('L'),dtype=np.float32)
    region=np.asarray(hole.crop(crop))>0
    inside=np.asarray(hole.crop((l,t,r,b)))>0
    ring=ndi.maximum_filter(region,39)&~ndi.maximum_filter(region,9)
    if not ring.any():return coarse
    target=np.abs(gray-ndi.gaussian_filter(gray,1))[ring].mean()
    def texture(x):
        v=x.mean(-1)
        return np.abs(v-ndi.gaussian_filter(v,1))[inside].mean()
    detail=accum/np.maximum(weight[:,:,None],1.)
    gain=np.clip((target-texture(base))/max(.1,texture(detail)),0,1.15)
    # Include a small amount of the existing coherent structure, so averaging
    # independent local predictions cannot erase global texture.
    high=base-ndi.gaussian_filter(base,(1.1,1.1,0))
    # Reduce mid-scale blotches before reintroducing the fine band.
    low=ndi.gaussian_filter(base,(5,5,0))
    boost=np.clip((target-texture(base))/max(.1,texture(base)),0,.55)
    if target>1.:
        base=.32*base+.68*low+(.98+.6*boost)*high+.34*gain*detail
    else:
        base+=.58*gain*detail
    coarse.paste(Image.fromarray(np.clip(base.round(),0,255).astype('uint8')),(l,t))
    return coarse

def consensus(tile,mask,first):
    """Average only low frequencies; keep local texture from the original pass."""
    estimates=[np.asarray(first,dtype=np.float32)]
    for k in (1,2,3):
        def turn(image):
            return Image.fromarray(np.rot90(np.asarray(image),k).copy())
        pred=predict_patch(turn(tile),turn(mask))
        estimates.append(np.rot90(np.asarray(pred,dtype=np.float32),-k))
    base=estimates[0]
    correction=ndi.gaussian_filter(np.mean(estimates,axis=0)-base,(2.2,2.2,0))
    return Image.fromarray(np.clip(np.rint(base+correction),0,255).astype('uint8'))

def _patch(original,gate,margin,result,texture,engine,*,context=None):
    w,h=original.size
    l,t,r,b=gate.getbbox()
    side=context or int(max(512,max(r-l,b-t)*1.7+margin*2))
    side=min(max(w,h),side)
    x=int(np.clip((l+r-side)//2,min(0,w-side),max(0,w-side)))
    y=int(np.clip((t+b-side)//2,min(0,h-side),max(0,h-side)))
    rect=(x,y,x+side,y+side)
    valid=(max(0,x),max(0,y),min(w,x+side),min(h,y+side))
    padding=((max(0,-y),max(0,y+side-h)),(max(0,-x),max(0,x+side-w)))
    # Reflect the removal mask with the image. Otherwise a foot at a frame
    # edge is mirrored into the context and copied straight back by LaMa.
    area=np.pad(np.asarray(gate.crop(valid)),padding,mode='reflect')
    hole=Image.fromarray(ndi.maximum_filter(area,size=margin*2+1))
    region=np.pad(np.asarray(original.crop(valid).convert('RGB')),padding+((0,0),),mode='reflect')
    tile=Image.fromarray(region)
    small=tile.resize((512,512),Image.Resampling.LANCZOS)
    mask=hole.resize((512,512),Image.Resampling.BILINEAR)
    patch=predict_patch(small,mask)
    if engine=='multi':patch=consensus(small,mask,patch)
    patch=patch.resize((side,side),Image.Resampling.LANCZOS)
    strip=native_strip(tile,hole)
    if strip:
        detail,bounds=strip
        # Match broad tones to the global prediction on textured regions.
        # On flat gradients the local prediction alone is usually sufficient.
        fine=np.asarray(detail,dtype=np.float32)
        coarse=np.asarray(patch.crop(bounds),dtype=np.float32)
        gray=fine.mean(axis=2)
        strength=np.mean(np.abs(gray-ndi.gaussian_filter(gray,1)))
        mix=float(np.clip((strength-2)/4,0,.75))
        if mix:
            fine+=mix*ndi.gaussian_filter(coarse-fine,(2,2,0))
        patch.paste(Image.fromarray(fine.round().clip(0,255).astype('uint8')),bounds)
    elif texture:
        patch=broad_detail(tile,hole,patch)
    blend=hole.filter(ImageFilter.GaussianBlur(min(1.5,margin/3)))
    if engine=="auto":
        # Resampling a large patch can change pixels even outside the hole.
        # Feather on the inside of the requested margin only.
        blend=Image.fromarray(np.minimum(np.asarray(blend),np.asarray(hole)))
    result.paste(patch.convert('RGBA'),(x,y),blend)
    return result
