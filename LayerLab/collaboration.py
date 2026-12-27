"""Local proposal, relative depth ordering and conservative background repair for Ming."""
from functools import lru_cache
import hashlib
import json
from uuid import UUID
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from workspace import BASE, MODELS, photo, store, path, fill
from discover import scan, classify
from clean_layers import DATA, evidence

@lru_cache(1)
def depth_session():
    import onnxruntime as ort
    model = MODELS/'depth/dav2-small-int8.onnx'
    with model.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!='fcf51f1b230362b28690bb9d1809bf0431f29cad20534e3f589bd7285547f20d':
            raise ValueError('深度模型校验失败')
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=4
    return ort.InferenceSession(str(model),opts,providers=['CPUExecutionProvider'])

def depth_map(rgb):
    # Preserve aspect ratio and the network's patch stride.
    w,h=rgb.size
    size=tuple(max(56,round(v*37/max(w,h))*14) for v in (w,h))
    im=rgb.resize(size,Image.Resampling.BICUBIC)
    x=(np.asarray(im)/255.-[.485,.456,.406])/[.229,.224,.225]
    model=depth_session()
    z=model.run(None,{model.get_inputs()[0].name:x.transpose(2,0,1)[None].astype('float32')})[0].squeeze()
    if not np.isfinite(z).all() or z.ndim!=2:raise ValueError('深度图异常')
    lo,hi=np.percentile(z,[2,98])
    return np.asarray(Image.fromarray(((z-lo)/max(.00001,hi-lo)).astype('float32')).resize((w,h),Image.Resampling.BILINEAR))

def source_key(job):
    if not isinstance(job,str) or len(job)!=36 or str(UUID(job))!=job:raise ValueError('无效任务')
    with Image.open(DATA/'input/studio'/(job+'.png')) as im:
        im.thumbnail((1280,1280),Image.Resampling.LANCZOS)
        return store(im)

def join_parts(pic,proposals):
    """Test a vertically adjacent weak fragment as part of a stronger object.
    Keep independent foreground items separate and ask CLIP about the union.
    """
    pairs=[];samples=[]
    for a in proposals:
        if not a['checked']:continue
        l,t,r,b=a['box']
        for c in proposals:
            if c['checked'] or abs(a['z']-c['z'])>.18:continue
            x,y,u,v=c['box']
            if t>=y or b>=v or not -.3*max(v-y,b-t)<=y-b<=.06*max(v-y,b-t):continue
            if min(r,u)-max(l,x)<.58*min(r-l,u-x) or abs(x+u-l-r)>.7*max(r-l,u-x):continue
            if (a['mask']&c['mask']).mean()>.08*min(a['area'],c['area']):continue
            mask=a['mask']|c['mask']
            small=np.asarray(Image.fromarray(mask).resize((256,256)))
            samples.append((0,0,Image.fromarray(small).getbbox(),small,int(small.sum())))
            pairs.append((a,c,mask))
    ranked=sorted(zip(pairs,classify(pic,samples)),key=lambda v:-v[1][0][1])
    for (a,c,mask),labels in ranked:
        label,confidence=labels[0]
        if a.get('joined') or c.get('merged') or confidence<.32:continue
        if label in ('局部','背景','天空','海面','植物','树木','树叶','地面','墙面'):continue
        area=float(mask.mean())
        a.update(mask=mask,box=Image.fromarray(mask).getbbox(),area=area,name=label,joined=True,
                 score=max(a['score'],area**.5+.13+.15*np.clip(a['z'],0,1)))
        c['merged']=True

def recover_foreground(pic, proposals, depth, limit, selected=()):
    """Check remaining slots without replacing an already selected instance."""
    w,h=pic.rgb.size
    thumb=pic.rgb.copy()
    thumb.thumbnail((256,256))
    sw,sh=thumb.size
    rgb=np.asarray(thumb,dtype=np.float32)
    chroma=rgb-rgb.mean(axis=2,keepdims=True)
    delta=np.linalg.norm(chroma-np.median(chroma,axis=(0,1)),axis=2)
    regions,_=ndi.label(ndi.binary_closing(delta>42,iterations=2))
    pool=[a for a in proposals if a['name'].startswith('区域 ') and not a.get('merged')]
    for ys,xs in sorted(ndi.find_objects(regions),key=lambda s:-delta[s].size)[:10]:
        if not .009<delta[ys,xs].size/delta.size<.28:continue
        if min(xs.start,ys.start,sw-xs.stop,sh-ys.stop)<=2:continue
        box=[round(v*k) for v,k in zip((xs.start,ys.start,xs.stop,ys.stop),(w/sw,h/sh)*2)]
        if any(all(abs(i-j)<.025*max(w,h) for i,j in zip(box,a['box'])) for a in pool):continue
        if any((a['mask'][box[1]:box[3],box[0]:box[2]]).mean()>.45 for a in selected):continue
        try:mask,_=pic.predict(box=box)
        except ValueError:continue
        if not .008<mask.mean()<.25:continue
        z=float(np.median(depth[mask])) if depth is not None else .5
        pool.append(dict(name='候选主体',mask=mask,box=Image.fromarray(mask).getbbox(),
                         area=float(mask.mean()),z=z,checked=False))
    ranked=[]
    for a in pool:
        l,t,r,b=a['box']
        if min(l,t,w-r,h-b)<3 or not .008<a['area']<.25:continue
        if a['area']*w*h<.47*(r-l)*(b-t):continue
        m=np.asarray(Image.fromarray(a['mask']).resize(thumb.size))
        ring=ndi.binary_dilation(m,iterations=4)&~m
        if not ring.any() or not m.any():continue
        contrast=np.linalg.norm(rgb[m].mean(0)-rgb[ring].mean(0))
        # A second pass must not turn low-contrast surface markings into layers.
        # Accept a neutral object only with strong luminance and SAM support.
        if contrast<52 or (np.mean(delta[m]>42)<.42 and
                           not (contrast>115 and a['name'].startswith('区域 ') and a['area']>.014)):continue
        if selected and contrast<70:continue
        # Textured foliage and surf often look like compact colourful objects
        # in a thumbnail. Confirm there is a coherent interior at source scale.
        inside=ndi.binary_erosion(a['mask'][t:b,l:r],iterations=2)
        if not inside.any():continue
        crop=np.asarray(pic.rgb.crop((l,t,r,b)),dtype=np.float32)
        residual=np.abs(crop-ndi.gaussian_filter(crop,(1.1,1.1,0))).mean(axis=2)
        if np.median(residual[inside])>10:continue
        ranked.append(dict(a,score=float(a['area']**.5*min(contrast,150))))
    keep=list(selected)
    for a in sorted(ranked,key=lambda x:-x['score']):
        if any((a['mask']&b['mask']).mean()>.45*min(a['area'],b['area']) for b in keep):continue
        if len(keep)>=limit:break
        keep.append(dict(a,supplement=True))
    return keep

def separate_neighbors(keep, proposals, limit):
    """Replace a broad fallback mask only when two independent SAM masks explain it."""
    from itertools import combinations
    result=[]
    spare=limit-len(keep)
    for parent in keep:
        pair=None
        # Keep deliberately joined subparts (lamp, bouquet, stack) together.
        if spare>0 and not parent.get('joined') and parent['name'] not in (
                '台灯','组合物件','花瓶与花','堆叠物','人物','人脸','动物','猫','狗','鸟'):
            mask=parent['mask']
            parts=[]
            for a in proposals:
                if a.get('merged') or a.get('joined'):continue
                if not (a['name'].startswith('区域 ') or a.get('checked')):continue
                if not .17< a['area']/parent['area'] <.83:continue
                if (mask&a['mask']).mean()<.88*a['area']:continue
                x,y,r,b=a['box']
                if a['mask'].sum()<.47*(r-x)*(b-y):continue
                if any((a['mask']&k['mask']).mean()>.45*min(a['area'],k['area']) for k in keep if k is not parent):continue
                parts.append(a)
            best=.84
            for a,b in combinations(parts,2):
                if (a['mask']&b['mask']).mean()>.1*min(a['area'],b['area']):continue
                x,y,r,d=a['box'];u,v,s,t=b['box']
                if min(r,s)-max(x,u)>.28*min(r-x,s-u) and min(d,t)-max(y,v)>.28*min(d-y,t-v):continue
                if parent.get('checked') and not (a.get('checked') and b.get('checked')):continue
                union=a['mask']|b['mask']
                fit=(mask&union).sum()/(mask|union).sum()
                if fit>best:best,pair=fit,(a,b)
        if pair:
            for part in pair:
                part['separated']=True
                result.append(part)
            spare-=1
        else:result.append(parent)
    return result


def select(pic,rows,depth,limit,auto=False):
    w,h=pic.rgb.size
    proposals=[]
    for row in rows:
        try:mask,_=pic.predict(box=row['box'])
        except ValueError:continue
        area=float(mask.mean())
        if not .001<area<.64:continue
        box=Image.fromarray(mask).getbbox()
        l,t,r,b=box
        if min(r-l,b-t)<5:continue
        edges=sum((l<2,t<2,r>w-2,b>h-2))
        if edges>=2:continue
        z=float(np.median(depth[mask])) if depth is not None else .5
        bg=row['name'] in ('云','天空','海面','沙滩','地面','墙面','窗户','背景')
        score=area**.5+.15*np.clip(z,0,1)+.09*row['checked']-.19*edges-.2*bg
        proposals.append(dict(name=row['name'],checked=row['checked'],box=box,mask=mask,z=z,score=float(score),area=area))
    join_parts(pic,proposals)
    # A stack may arrive as several horizontal strips. Merge only aligned
    # adjacent strips at similar depths, then re-evaluate the union box.
    for a in sorted(proposals,key=lambda x:-x['score']):
        if a.get('merged'):continue
        for b in proposals:
            if a is b or b.get('merged') or abs(a['z']-b['z'])>.10:continue
            x,y,u,v=a['box'];l,t,r,d=b['box']
            if min((u-x)/(v-y),(r-l)/(d-t))<1.45:continue
            if min(u,r)-max(x,l)<.72*max(u-x,r-l):continue
            if min(abs(y-d),abs(v-t))>.32*max(v-y,d-t):continue
            if (a['mask']&b['mask']).mean()>.35*min(a['area'],b['area']):continue
            a['mask']=a['mask']|b['mask']
            a['box']=Image.fromarray(a['mask']).getbbox()
            a['area']=float(a['mask'].mean())
            a['score']+=.04
            a['name']='组合物件'
            b['merged']=True
    selected=[]
    for a in sorted(proposals,key=lambda x:-x['score']):
        if a.get('merged'):continue
        # Unlabelled, moderately salient texture fragments should not create
        # extra layers automatically. In fixed-count mode keep more candidates.
        threshold=.16
        if auto:
            threshold=.25 if a['checked'] else (.37 if a['name'].startswith('区域 ') else .32)
        if a['score']<threshold:continue
        if any((a['mask']&b['mask']).mean()>.50*min(a['area'],b['area']) for b in selected):continue
        selected.append(a)
        if len(selected)==limit:break
    # Prefer distinct components before using the remaining budget for new objects.
    selected=separate_neighbors(selected,proposals,limit)
    if len(selected)<limit:
        selected=recover_foreground(pic,proposals,depth,limit,selected)
        selected=separate_neighbors(selected,proposals,limit)
    # Each intersection constrains this pair only. Winning an overlap
    # against the distant background must not promote an item over its neighbour.
    predecessors=[set() for _ in selected]
    for i,a in enumerate(selected):
        for j,b in enumerate(selected):
            if i==j:continue
            l,t,r,d=a['box'];x,y,u,v=b['box']
            zone=np.s_[max(y,t):min(v,d),max(x,l):min(u,r)]
            ma,mb=a['mask'][zone],b['mask'][zone]
            if ma.size<.003*w*h:continue
            if ma.mean()-mb.mean()>.32 and a['z']>=b['z']-.38:
                predecessors[j].add(i)
    ordered=[]
    remaining=list(range(len(selected)))
    while remaining:
        ready=[i for i in remaining if not predecessors[i].intersection(remaining)]
        # Resolve cycles deterministically by estimated depth.
        winner=max(ready or remaining,key=lambda i:selected[i]['z'])
        ordered.append(selected[winner])
        remaining.remove(winner)
    return ordered

def plan(job,count,auto):
    from instances import locate
    key=source_key(job)
    pic=photo(key)
    w,h=pic.rgb.size
    budget=8 if auto else min(8,count-1)
    depth,instances=locate(key,budget)
    items=instances[:budget]
    detected=bool(items)
    if not items:
        items=select(pic,scan(key),depth,budget,auto)
    if auto:
        count=len(items)+1 if items else count
    boxes=[];lines=[]
    for a in items:
        box=Image.fromarray(a['mask']).getbbox() if detected else a['box']
        coords=[max(0,min(999,round(x*999/n))) for x,n in zip(box,(w,h,w,h))]
        lines.append(f'The foreground element at bbox {coords} (normalized 0-999 coordinates on a 1000x1000 scale, xyxy).')
        boxes.append(dict(name=a['name'],box=list(box),depth=round(a['z'],4) if depth is not None else None,
                          mask=store(Image.fromarray(a['mask']).convert('L'))))
    if lines:
        lines+=['Another distinct remaining element, without repeating earlier elements.']*(count-1-len(lines))
        lines.append('The remaining background with both foreground elements removed.' if count==3 and len(items)==2
                     else 'The remaining background with all foreground elements removed.')
    return dict(detected=detected,layers=count,plan=lines,objects=boxes,depth=depth is not None,source=key,
                instanceCount=len(instances),
                supplemented=sum(bool(a.get('supplement')) for a in items),
                separated=sum(bool(a.get('separated')) for a in items))

@lru_cache(12)
def inspect_result(job):
    """Check subject pixels. Never overwrite the original Ming files."""
    if not isinstance(job,str) or len(job)!=36 or str(UUID(job))!=job:raise ValueError('无效任务')
    info=json.loads((DATA/'user/studio-jobs'/(job+'.json')).read_text())
    files=sorted((DATA/'output/ming'/job).glob('layer_*.png'))
    return check_stack(info,files)

def structure_similarity(ref,background,mask):
    # A pale foreground may have the same colour as the beach or a wall.
    # Require its signed edges to survive too, not just a colour match.
    rect=Image.fromarray(mask).getbbox()
    if not rect:return 0.
    x,y,r,b=rect
    roi=np.s_[max(0,y-5):b+5,max(0,x-5):r+5]
    def gradients(rgb):
        smooth=ndi.gaussian_filter(rgb[roi].astype('float32'),(1.2,1.2,0))
        return np.stack(np.gradient(smooth,axis=(0,1)),axis=3)[mask[roi]]
    f,g=gradients(ref),gradients(background[:,:,:3])
    return float((f*g).sum()/max(1.,np.sqrt((f*f).sum()*(g*g).sum())))

def duplicate_layers(foreground,reference,scores):
    """Conservative suppression. A survivor must match each removed layer directly."""
    similar=[]
    remove={}
    ranked=[]
    for i,visible,rgba in foreground:
        # Prefer the copy tied to its requested mask, then the most faithful one.
        aligned=scores[i][i] if i<len(scores[i]) else 0
        error=np.abs(rgba[visible,:3].astype(np.int16)-reference[visible]).mean()
        ranked.append(((-aligned,error,i),i,visible,rgba))
    kept=[]
    for _,i,m,rgba in sorted(ranked,key=lambda row:row[0]):
        area=m.sum()
        for j,n,prior in kept:
            size=n.sum()
            if min(size,area)<.8*max(size,area):continue
            both=m&n
            overlap=both.sum()/(size+area-both.sum())
            if overlap<.80:continue
            diff=np.abs(rgba[both].astype(np.int16)-prior[both])
            if diff[:,:3].mean()>=24:continue
            similar.append(sorted([i+1,j+1]))
            if overlap<.96 or diff[:,:3].mean()>12 or diff[:,3].mean()>12:continue
            # Keep a copy with a distinct source subject or an extra island.
            if any(a>.55 and b<.4 for a,b in zip(scores[i],scores[j])):continue
            extra=(rgba[:,:,3]>32)&(prior[:,:,3]<=32)
            if extra.sum()>.035*area or ndi.binary_erosion(extra,iterations=2).any():continue
            remove[i]=j
            break
        else:kept.append((i,m,rgba))
    return similar,remove

def extract_original(pic,obj,size):
    with Image.open(path(obj['mask'])) as mask:
        binary=np.array(mask.getchannel('R'))>=128
    cut,x,y,_=pic.extract(binary,refine=True)
    full=Image.new('RGBA',pic.original.size)
    full.paste(cut,(x,y))
    return full.resize(size,Image.Resampling.LANCZOS)

def split_joined(rgba, left, right):
    """Assign a fused layer's existing pixels once, without inventing hidden content."""
    visible=rgba[:,:,3]>96
    union=left|right
    if min(left.sum(),right.sum())<32:return None
    if (left&right).sum()>.05*min(left.sum(),right.sum()):return None
    if (union&visible).sum()<.92*(union|visible).sum():return None
    choose=ndi.distance_transform_edt(~left)<=ndi.distance_transform_edt(~right)
    a=rgba.copy()
    b=rgba.copy()
    a[~choose]=0
    b[choose]=0
    return Image.fromarray(a),Image.fromarray(b)

def check_stack(info,files):
    conf=info['cooperation']
    if len(files)!=info['layers']:raise ValueError('图层未完成')
    size=(info['width'],info['height'])
    empty=[]
    masks=[]
    for obj in conf['objects']:
        with Image.open(path(obj['mask'])) as image:
            masks.append(np.array(image.getchannel('R').resize(size,Image.Resampling.NEAREST))>=128)
    pic=photo(conf['source'])
    reference=np.asarray(pic.rgb.resize(size,Image.Resampling.LANCZOS))
    scores=[]
    foreground=[]
    for i,f in enumerate(files):
        with Image.open(f) as im:
            if im.mode!='RGBA' or im.size!=size:raise ValueError('图层尺寸有误')
            layer=np.asarray(im)
        if layer[:,:,3].max()<=32:empty.append(i+1)
        if i<len(files)-1:
            visible=layer[:,:,3]>96
            if visible.any():
                foreground.append((i,visible,layer))
        scores.append([round(float(evidence(reference,m,layer)),4) if m.any() else 0 for m in masks])
    if masks and 2 <= len(files)-1 <= 8 and conf.get('instanceCount',len(files)-1)==len(files)-1:
        from instances import locate, reconstruct
        if conf.get('detected') and 'instanceCount' in conf:
            # Current tasks already carry the exact source-resolution masks.
            instances=[dict(name=o['name'],mask=np.asarray(photo(o['mask']).rgb)[:,:,0]>=128)
                       for o in conf['objects']]
        else:
            # Old fixed-count tasks can have boxes around a head or leg only.
            _,instances=locate(conf['source'],len(files)-1)
        if len(instances)==len(files)-1:
            restored=reconstruct(pic,instances,foreground,reference,layer,info.get('id'))
            if restored:
                restored['scores']=scores
                return restored
    duplicates,remove=duplicate_layers(foreground,reference,scores)
    notes=[]
    if not masks:notes.append('未找到可靠主体，已用普通 Ming 拆图')
    else:notes.append('定位 '+str(len(masks))+' 个主体 · '+('深度排序' if conf['depth'] else '仅按重叠排序'))
    if conf.get('supplemented'):notes.append(f"补识别 {conf['supplemented']} 个主体")
    if conf.get('separated'):notes.append(f"已为 {conf['separated']} 个相邻物件分别定位")
    uncertain=[pair for pair in duplicates if not any(j-1 in remove for j in pair)]
    if uncertain:notes.append(f"疑似重复前景 {uncertain}，已保留")
    if empty:notes.append('近透明层 '+str(empty))
    area=np.zeros(size[::-1],bool)
    faults=[];owners={};similarity={}
    for i,m in enumerate(masks):
        best=max((j for j in range(len(scores)-1) if j not in remove),key=lambda j:scores[j][i])
        if scores[best][i]<.46:
            faults.append(i+1)
            continue
        owners.setdefault(best,[]).append(i)
        # Do not inpaint a background-only subject. Require high similarity
        # in both layers and visible texture to avoid matching flat colour.
        if scores[-1][i]>.55 and scores[best][i]>.6 and reference[m].std(axis=0).mean()>15:
            likeness=structure_similarity(reference,layer,m)
            similarity[str(i+1)]=round(likeness,4)
            if likeness>.48:
                area|=m
                # A visible mask has holes where other instances cover it.
                # Include only their overlap within this object's bounds.
                l,t,r,b=Image.fromarray(m).getbbox()
                if m[t:b,l:r].mean()>.45:
                    for other in masks:
                        area[t:b,l:r]|=other[t:b,l:r]
    # A duplicate can occupy a missing subject's slot just like a blank.
    # Only restore subjects that are independently confirmed in the background.
    rescued={}
    opaque=layer[:,:,3].min()>=240 and pic.original.getchannel('A').getextrema()[0]==255
    vacant={i-1 for i in empty}|set(remove)
    if opaque and len(masks)==len(files)-1:
        for subject in faults:
            i=subject-1
            m=masks[i]
            if i not in vacant or not 0<m.mean()<.20 or scores[-1][i]<=.70:continue
            if structure_similarity(reference,layer,m)<=.48:continue
            try:restored=extract_original(pic,conf['objects'][i],size)
            except ValueError:continue
            if evidence(reference,m,np.asarray(restored))>.60:
                rescued[i]=restored
                area|=m
    separated={}
    for j,indices in owners.items():
        if len(indices)<2:continue
        # Reuse only a neighbouring vacant slot, preserving depth and requested count.
        if (len(indices)==2 and indices[1]==indices[0]+1 and j in indices
                and all(i==j or i in vacant for i in indices)
                and min(scores[j][i] for i in indices)>.75):
            with Image.open(files[j]) as im:
                parts=split_joined(np.asarray(im),*(masks[i] for i in indices))
            if parts:
                separated.update(zip(indices,parts))
                notes.append(f'已分开主体 {indices[0]+1} 和 {indices[1]+1} 的可见部分')
                continue
        notes.append('疑似合层，请复核主体 '+str([i+1 for i in indices]))
    report=dict(applied=False,scores=scores,duplicates=duplicates,empty=empty,review=faults,
                structure=similarity,recovered=[],split=[i+1 for i in separated])
    replacement=None
    if area.any():
        region=area.copy()
        if rescued:
            # In a failed stack, small neighbours can leave partial copies.
            # Restrict the extra pass to well-aligned objects with residual pixels.
            for j,other in enumerate(masks):
                if other.mean()<.10 and scores[j][j]>.8 and scores[-1][j]>.18:
                    region|=other
        if region.mean()>.45 or not opaque:
            notes.append('背景疑似重复，请局部修复')
        else:
            margin=max(3,round(min(size)*(.031 if rescued else .02)))
            patch=fill(Image.fromarray(layer),Image.fromarray(region).convert('L'),margin=margin)
            if (evidence(reference,area,np.asarray(patch))<.38 and
                all(evidence(reference,masks[i],np.asarray(patch))<.38 for i in rescued)):
                replacement=patch
                notes.append('LaMa 已修补背景')
            else:notes.append('修补后仍疑似重复，保留原背景')
    elif not faults and masks:notes.append('未检出明显背景重复')
    if replacement is None:rescued.clear()
    report['removed']=[j+1 for j in sorted(remove)]
    if remove:notes.append(f'已去除 {len(remove)} 个重复前景')
    if remove or separated or replacement is not None:
        images=[]
        for j,(name,file) in enumerate(zip(info['names'],files)):
            if j in separated:
                images.append(dict(name=f'主体 {j+1} · 分离',id=store(separated[j])))
            elif j in rescued:
                images.append(dict(name=f'主体 {j+1} · 原图提取',id=store(rescued[j])))
                report['recovered'].append(j+1)
                faults.remove(j+1)
                notes.append(f'已从原图提取主体 {j+1} 补回空层' if j+1 in empty else f'已补回主体 {j+1}')
            elif j==len(files)-1 and replacement is not None:
                images.append(dict(name='背景 · 局部修复',id=store(replacement)))
            elif j not in remove:
                with Image.open(file) as im:images.append(dict(name=name,id=store(im)))
        report.update(applied=True,images=images)
        notes.append('原版保留')
    if faults:notes.append('请复核主体 '+str(faults))
    report['message']=' · '.join(notes)
    if conf.get('detected'):
        from attachments import recover
        try:recover(info,files,report)
        except Exception:
            import logging
            logging.exception('Attachment pass failed')
            report['message']+=' · 附件检查失败，保留原结果'
    return report
