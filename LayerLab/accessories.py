"""Select one carried item before removing the foreground for rear reconstruction."""
from PIL import Image
import numpy as np
from scipy import ndimage as ndi

EXTRA = ('头盔|a motorcycle helmet', '头盔|a sports helmet', '背包|a backpack',
         '手提包|a handbag', '篮球|a basketball', '球|a sports ball',
         '雨伞|an umbrella', '行李箱|a suitcase', '摩托车|a motorcycle',
         '车座|a motorcycle seat', '外套|a jacket', '裤子|pants', '手臂|an arm')
CARRIED = {'头盔','背包','手提包','篮球','球','雨伞','行李箱','包','手机','相机','瓶子','杯子'}


def suggest(pic, front):
    from discover import shortlist, classify
    # Keep nested masks that a normal whole-object scan would suppress.
    small = Image.fromarray(front).resize((256,256),Image.Resampling.NEAREST)
    region = small.getbbox()
    if not region:
        raise ValueError('前景太小，请手动框选配件')
    fg = np.asarray(small)
    near = ndi.maximum_filter(fg,9)
    l,t,r,b = region
    area = int(fg.sum())
    choices = []
    for item in shortlist(pic):
        quality, edges, rect, mask, size = item
        if edges or quality < .66 or not .005*area <= size <= .45*area:
            continue
        if mask[t:b,l:r].sum() < .6*size or (mask & near).sum() < .12*size:
            continue
        choices.append(item)
    scores = classify(pic,choices,EXTRA)
    ranked = []
    for item,labels in zip(choices,scores):
        name,score = labels[0]
        if name in CARRIED and score >= .265:
            ranked.append((score+.05*item[0],name,score,item))
    if not ranked:
        raise ValueError('未识别到可信配件，请框选配件，或改用「纹理续接」')
    _,name,score,(_,_,rect,mask,_) = max(ranked,key=lambda e:e[0])
    w,h = pic.rgb.size
    box = [max(0,round(coord*k/256)-3) if i<2 else min(k,round(coord*k/256)+3)
           for i,(coord,k) in enumerate(zip(rect,(w,h,w,h)))]
    return box,name,score,np.asarray(Image.fromarray(mask).resize((w,h),Image.Resampling.NEAREST))


def strap_mask(rgb, mask, front):
    """Trace narrow dark hanging straps, avoiding hands and nearby clothing."""
    l,t,r,b = Image.fromarray(mask).getbbox()
    size = min(r-l,b-t)
    added = np.zeros_like(mask)
    if size<48 or b+size*.2>=len(mask):
        return added
    span = min(25,2*round(size*.065)+1)
    roi = np.s_[b-1:b+int(size*.6),l:r]
    tone = np.asarray(rgb)[roi].mean(2)
    contrast = ndi.grey_closing(tone,size=(1,span))-tone
    clear = ~ndi.maximum_filter(front[roi],span)
    narrow = ndi.binary_closing((contrast>52)&clear,structure=np.ones((3,1)))
    ids,_ = ndi.label(narrow,np.ones((3,3)))
    ends = []
    for i,(y,x) in enumerate(ndi.find_objects(ids),1):
        h,w = y.stop-y.start,x.stop-x.start
        if y.start>size*.05 or w>.2*size:
            continue
        if not mask[b-round(.13*size):b,l+x.start:l+x.stop].any():
            continue
        if h<size*.17 or h<2*w:
            if h>=.08*size and w<=1.25*h:
                ends.append(i)
            continue
        trail = (ids==i)
        if trail.sum()/h>span*.58:
            continue
        added[roi] |= trail
        # Extend the attachment only a short distance back toward the rim.
        head = np.where(trail[y.start:y.start+3].any(0))[0]+l
        if head.size:
            start = b-round(.075*size)
            added[start:b+y.start,head] = True
    if added.any() and ends:
        # A short matching fastener is credible only beside a confirmed strap.
        added[roi] |= np.isin(ids,ends)
    return added & ~mask & ~front


def split(src, front, box, accessory_box=None, *, bridge=False):
    from workspace import photo,store,path
    from precision_models import alpha_of,behind
    pic = photo(src)
    size = pic.rgb.size
    fg = np.asarray(alpha_of(src,front,size))
    if not (fg>=128).any():
        raise ValueError('前景太小，请重新选取')
    if accessory_box is None:
        bounds,name,score,proposal = suggest(pic,fg>=128)
    else:
        bounds,name,score,proposal = accessory_box,'配件',None,None
    mask,_ = pic.predict(box=bounds)
    if proposal is not None and (mask & proposal).sum() < .55*(mask | proposal).sum():
        raise ValueError('配件边界不明确，请手动框选配件')
    if mask.sum()<16 or ((fg>=128)&~mask).sum()<.25*(fg>=128).sum():
        raise ValueError('请缩小配件选框，保留前景主体')
    straps = strap_mask(pic.rgb,mask,fg>16) if name in ('头盔','背包','手提包','包') else np.zeros_like(mask)
    obj,x,y,method = pic.extract(mask | straps)
    part = dict(id=store(obj),x=x,y=y,w=obj.width,h=obj.height,fromId=src,
                method=method,name=name,box=bounds,score=score,strap=int(straps.sum()))
    alpha = np.asarray(alpha_of(src,part,size))
    # Shared clear mask is for inpainting only. Never expose it as an editable layer.
    union = np.maximum(fg,alpha)
    if straps.any():
        union[ndi.maximum_filter(straps,5)] = 255
    cut = Image.new('RGBA',size)
    cut.putalpha(Image.fromarray(union))
    combined = dict(id=store(cut),x=0,y=0,fromId=src)
    person = dict(front)
    with Image.open(path(front['id'])) as raw:
        pixels = np.array(raw)
    u,v = int(front['x']),int(front['y'])
    local = alpha[v:v+pixels.shape[0],u:u+pixels.shape[1]]
    pixels[:,:,3][local>=128] = 0
    person['id'] = store(Image.fromarray(pixels))
    person.pop('maskOriginal',None)
    person.pop('footprint',None)
    rear = behind(src,combined,box,'restore',separate=True,bridge=bridge)
    rear.update(pairMode='parts',accessory=part,person=person,combinedFront=combined)
    return rear


def recover_visible(visible, cover, reference, source, plate):
    """Recover missed details touching both objects, using only unchanged source pixels."""
    if not visible.any():
        return visible
    radius = max(4,min(60,round(.075*min(visible.shape))))
    exposed = reference & ~visible & ~cover
    exposed &= ndi.maximum_filter(cover,radius*2+1)
    diff = np.abs(np.asarray(source)[exposed].astype(np.int16)-np.asarray(plate)[exposed])
    exposed[exposed] = diff.mean(1)<24
    ids,n = ndi.label(exposed,np.ones((3,3)))
    counts = np.bincount(ids.ravel())
    beside = np.bincount(ids[ndi.maximum_filter(visible,9)],minlength=n+1)
    touching = np.bincount(ids[ndi.maximum_filter(cover,13)],minlength=n+1)
    ok = (counts>20) & (counts<visible.sum()*.085) & (beside>6) & (touching>6)
    ok[0] = False
    return visible | ok[ids]


def clean_rear(visible, hidden, cover, reference, source, colors):
    """Suppress small islands along the front contour and exposed ground in narrow gaps."""
    size = int(visible.sum())
    connected = np.ones((3,3))
    labels,count = ndi.label(visible | hidden,connected)
    counts = np.bincount(labels.ravel())
    near = ndi.maximum_filter(cover,11)
    close = np.bincount(labels[near],minlength=count+1)
    supported = np.bincount(labels[reference],minlength=count+1)
    detached = (counts < size*.002) & (supported < .5*counts)
    detached[0] = False
    detached &= close > 0
    remove = detached[labels]
    rgb = np.asarray(source)
    labels,_ = ndi.label(visible,connected)
    counts = np.bincount(labels.ravel())
    for i,sl in enumerate(ndi.find_objects(labels),1):
        y,x = sl
        w,h = x.stop-x.start,y.stop-y.start
        if not (20<=counts[i]<.012*size and h>3*w and w>=3):
            continue
        if min(cover[y,max(0,x.start-w):x.start].any(1).mean(),
               cover[y,x.stop:x.stop+w].any(1).mean())<.65:
            continue
        island = labels[sl]==i
        tone = rgb[sl].mean(2)
        upper = tone[:h//2][island[:h//2]]
        lower = rgb[sl][h*3//4:][island[h*3//4:]]
        if len(lower)<8 or not len(upper):
            continue
        ground = np.median(lower,axis=0)
        if ground.mean()<np.median(upper)+70:
            continue
        rows = slice(y.start+h*3//4,y.stop)
        outside = rgb[rows][~(cover|visible|reference)[rows]]
        if len(outside)<40 or (np.abs(outside-ground).mean(1)<30).mean()<.1:
            continue
        bright = island & (tone>ground.mean()-40)
        hits = np.flatnonzero(bright.sum(1)>.45*island.sum(1))
        if not len(hits) or hits[0]<h*.4:
            continue
        start = y.start+int(hits[0])
        span = np.s_[start:y.stop+w,max(0,x.start-w):x.stop+w]
        remove[span] |= (labels[span]==i) | hidden[span]
    kept = visible & ~remove
    inferred = hidden & ~remove
    colors, inferred, bridged = continue_edge(kept,inferred,cover,source,colors)
    # Trimming the edge can leave an isolated patch of predicted colour.
    ids,n = ndi.label(kept | inferred,connected)
    inferred &= np.bincount(ids[kept],minlength=n+1)[ids]>0
    return kept,inferred,colors,dict(islands=int((visible & remove).sum()),edge=bridged)


def continue_edge(visible,hidden,cover,source,colors):
    """Constrain a broken upper edge only between two substantial aligned spans."""
    rect = Image.fromarray(visible).getbbox()
    if not rect:
        raise ValueError('后层没有可靠的可见区域，请重新框选')
    l,t,r,b = rect
    height,width = b-t,r-l
    if width<height*1.2 or min(width,height)<80 or width*height>2400000:
        return colors,hidden,0
    # Find the near side of each solid span. Ignore holes and tiny protrusions.
    solid = ndi.minimum_filter1d(visible.sum(0),size=7)>.39*height
    gaps = ndi.find_objects(ndi.label(~solid)[0])
    result = np.array(colors)
    repaired = hidden.copy()
    total = 0
    top = visible.argmax(0)
    for (gap,) in gaps:
        a,z = gap.start-1,gap.stop
        margin = min(24,max(8,round(width*.018)))
        if a<l+margin+6 or z>r-margin-6 or not .08*width<z-a<.42*width:
            continue
        # Step past ragged ends until the edge is supported on both sides.
        left = int(np.median(top[a-margin:a+1]))
        right = int(np.median(top[z:z+margin+1]))
        if not (t<=left<b-5 and t<=right<b-5):
            continue
        while a>gap.start-margin and top[a]>left+.018*height:
            a-=1
        while z<gap.stop+margin and top[z]>right+.018*height:
            z+=1
        left,right = int(np.median(top[a-5:a+1])),int(np.median(top[z:z+6]))
        if not (t<=left<b-5 and t<=right<b-5):
            continue
        if abs(left-right)>.14*height:
            continue
        xs = np.arange(a+1,z)
        ratio = (xs-a)/(z-a)
        slopes = np.clip([(left-top[a-5])/5,(top[z+5]-right)/5],-.16,.16)
        curve = ratio*(1-ratio)*(slopes[0]*(1-ratio)-slopes[1]*ratio)
        ys = np.rint(left+(right-left)*ratio+curve*min(z-a,height*.5)).astype(int)
        if ys.min()<0 or ys.max()+4>=len(visible):
            continue
        if cover[ys,xs].mean()<.7 or hidden[ys+4,xs].mean()<.6:
            continue
        # Only bridge a narrow seam around the foreground, never overwrite
        # measured rear pixels or extrapolate across open space.
        strip = np.arange(visible.shape[0])[:,None]-ys
        patch = repaired[:,xs]
        patch[strip<0] = False
        depth = min(70,round(height*.11))
        near = (strip>=0)&(strip<depth)
        edge = ndi.maximum_filter(cover[:,xs],size=min(31,2*margin+1))
        patch |= near & edge & ~visible[:,xs]
        # Transport texture from both nearby edges. Restrict the blend to a
        # narrow band and let the predicted material take over further down.
        y,i = np.where(near & patch)
        offset = y-ys[i]
        drift = min(24,a-3,len(top)-4-z)
        drift = np.minimum(drift,np.rint(.2*np.minimum(xs[i]-a,z-xs[i])).astype(int))
        lx,rx = a-3-drift,z+3+drift
        ly,ry = top[lx]+offset,top[rx]+offset
        valid = (ly<len(visible)) & (ry<len(visible))
        ly,ry = np.minimum(ly,len(visible)-1),np.minimum(ry,len(visible)-1)
        valid &= visible[ly,lx] & visible[ry,rx]
        src = np.asarray(source)
        blend = np.clip((ratio[i]-.22)/.45,0,1)
        blend = (blend*blend*(3-2*blend))[:,None]
        def sample(row,col,side):
            # Use an aligned neighbourhood to avoid copying a buckle, stray
            # mark or edge pixel along an entire interpolated scanline.
            xx = (col[:,None]+side*np.arange(0,25,3)).clip(0,len(top)-1)
            yy = (top[xx]+offset[:,None]).clip(0,len(visible)-1)
            center = src[row,col]
            samples = np.where(visible[yy,xx,None],src[yy,xx],center[:,None])
            median = np.median(samples,axis=1)
            return np.where(abs(center-median).mean(1)[:,None]>30,median,center)
        donor = sample(ly,lx,-1)*(1-blend)+sample(ry,rx,1)*blend
        added = ~hidden[y,xs[i]]
        patch[y[added & ~valid],i[added & ~valid]] = False
        repaired[:,xs] = patch
        weight = (valid*np.where(added,1,np.clip(1-offset/depth,0,1)**1.2))[:,None]
        result[y,xs[i]] = (donor*weight+result[y,xs[i]]*(1-weight)).round().astype(np.uint8)
        total += int(valid.sum())
    return Image.fromarray(result),repaired,total
