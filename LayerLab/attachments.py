"""Trace narrow, contrasting extensions above a vessel, in output pixels."""
import numpy as np
from scipy import ndimage as ndi
from PIL import Image

def straw(rgb,mask):
    bounds=Image.fromarray(mask).getbbox()
    if not bounds:return None
    l,t,r,b=bounds
    w=r-l
    if w<30 or t<8 or b-t<w:return None
    center=(l+r)//2
    start=max(0,t-int(w*1.5))
    stop=t+min(20,(b-t)//5)
    crop=rgb[start:stop,l:r].astype(float)
    side=max(2,w//6)
    bg=np.median(np.concatenate([crop[:,:side],crop[:,-side:]],axis=1),axis=1)
    diff=np.linalg.norm(crop-bg[:,None],axis=2)
    out=np.zeros_like(mask)
    widths=[]
    for y in range(t-4,start-1,-1):
        hits=np.flatnonzero(diff[y-start]>42)
        runs=np.split(hits,np.where(np.diff(hits)>1)[0]+1)
        valid=[a for a in runs if .025*w<=len(a)<=.17*w and abs(l+a.mean()-center)<(.18 if not widths else .045)*w]
        if not valid:break
        a=min(valid,key=lambda a:abs(l+a.mean()-center))
        center=l+a.mean()
        out[y,l+a]=True
        widths.append(len(a))
    if len(widths)<max(7,.12*w) or np.std(widths)>.35*np.mean(widths):return None
    # Continue through the rim only while the same colour remains visible.
    c=np.flatnonzero(out[t-4])
    tone=np.median(rgb[t-4,c],axis=0)
    for y in range(t-3,stop):
        xs=np.arange(max(l,c.min()-2),min(r,c.max()+3))
        c=xs[np.linalg.norm(rgb[y,xs].astype(float)-tone,axis=1)<48]
        if len(c)<.45*np.mean(widths):break
        out[y,c]=True
        if mask[y,c].mean()>.65:return out
    return None

def recover(info,files,report):
    from workspace import photo,store,path
    conf=info['cooperation']
    if not conf.get('detected') or report['applied']:return
    objs=conf['objects']
    names=[o['name'] for o in objs]
    if not ('瓶子' in names or '人物' in names):return
    pic=photo(conf['source'])
    layers=[Image.open(f).convert('RGBA') for f in files]
    size=layers[0].size
    ref=np.array(pic.rgb.resize(size,Image.Resampling.LANCZOS))
    alpha=[np.asarray(im)[:,:,3]>96 for im in layers[:-1]]
    union=np.logical_or.reduce(alpha)
    background=np.array(layers[-1])
    extra=[]
    attached=0
    for i,obj in enumerate(objs):
        if obj['name']!='瓶子' or i>=len(alpha):continue
        mask=np.asarray(Image.open(path(obj['mask'])).getchannel('R').resize(size))>127
        if (mask&alpha[i]).sum()<.72*mask.sum():continue
        part=straw(ref,alpha[i])
        if part is None or (part&union).sum()>.20*part.sum():continue
        a=np.array(layers[i])
        a[part,:3]=ref[part]
        a[part,3]=255
        layers[i]=Image.fromarray(a)
        erase_trace(background,part)
        attached+=1
    if '人物' in names and len(names)>1 and len(layers)<9:
        from detector import detect
        for label,score,box in detect(pic.rgb):
            if score<.92 or label not in ('sports ball','handbag','backpack','umbrella','suitcase','tennis racket'):continue
            x,y,r,b=box
            if not any(o['name']=='人物' and l<(x+r)/2<u and t<(y+b)/2<v for o in objs for l,t,u,v in [o['box']]):continue
            try:m,_=pic.predict(box=box)
            except ValueError:continue
            if not .003<m.mean()<.12 or m[y:b,x:r].sum()<.88*m.sum():continue
            small=np.asarray(Image.fromarray(m).resize(size))
            if not small.any() or (small&union).sum()>.36*small.sum():continue
            if not (ndi.binary_dilation(small,iterations=5)&union).any():continue
            # Do not cover a copy still present in the background.
            if np.abs(np.asarray(layers[-1])[small,:3].astype(float)-ref[small]).mean()<25:continue
            cut=pic.rgb.convert('RGBA')
            cut.putalpha(Image.fromarray(m).convert('L'))
            extra.append(dict(name='随身物件',id=store(cut.resize(size,Image.Resampling.LANCZOS))))
            union|=small
            if len(extra)+len(layers)>=9:break
    if not extra and not attached:return
    if attached:
        layers[-1]=Image.fromarray(background)
    report.update(applied=True,images=extra+[dict(name=n,id=store(im)) for n,im in zip(info['names'],layers)])
    report['message']+=f' · 补齐细长附件 {attached}，独立补回物件 {len(extra)}'

def erase_trace(bg,part):
    """Follow a residual thin line only across a smooth, matching background."""
    ys,xs=np.where(part)
    slope,offset=np.polyfit(ys,xs,1)
    radius=int(np.median(part.sum(1)[np.unique(ys)])*.9)+3
    if abs(slope)>.35:return
    misses=0
    for y in range(ys.min(),len(bg)):
        x=round(offset+slope*y)
        l,r=x-radius,x+radius
        if l<4 or r+4>=bg.shape[1]:break
        a=bg[y,l-3:l,:3].mean(0);b=bg[y,r+1:r+4,:3].mean(0)
        if np.linalg.norm(a-b)>45:break
        mid=bg[y,x-2:x+3,:3].mean(0)
        if y>ys.max() and np.linalg.norm(mid-(a+b)/2)<7:
            misses+=1
            if misses>=4:break
        else:misses=0
        bg[y,l:r+1,:3]=np.linspace(a,b,r-l+1)
