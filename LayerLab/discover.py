"""Class-agnostic mask proposals on an evenly spaced prompt grid, plus local visual labels."""
from workspace import photo, path, store, segment, repair
from imaging import sam, Image, np, MODELS, ndi, lru_cache, hashlib, json

def proposals(pic, density=16):
    import torch
    p,model=sam()
    w,h=pic.rgb.size
    grid=[[[int((i+.5)*w/density),int((j+.5)*h/density)]] for j in range(density) for i in range(density)]
    with torch.inference_mode():
        for start in range(0,len(grid),12):
            prompts=grid[start:start+12]
            data=p(images=pic.rgb,input_points=[prompts],input_labels=[[[1]]*len(prompts)],return_tensors='pt')
            if pic.embedding is None:pic.embedding=model.get_image_embeddings(data.pixel_values)
            y=model(image_embeddings=pic.embedding,input_points=data.input_points,input_labels=data.input_labels,multimask_output=True)
            for logits,score in zip(y.pred_masks[0].flatten(0,1).numpy(),y.iou_scores[0].flatten().numpy()):
                if score<.56:continue
                mask=logits>0
                area=mask.mean()
                if not .002<area<.77:continue
                stable=(logits>1).sum()/max(1,(logits>-1).sum())
                if stable<.56:continue
                yield mask,float(score),float(stable)

def shortlist(pic):
    # The blocker pass and the semantic scan share one immutable source.
    # Keep proposals only for the lifetime of this Photo.
    if not hasattr(pic, '_proposals'):
        pic._proposals = tuple(_shortlist(pic))
    return pic._proposals


def _shortlist(pic):
    hits=[]
    for m,score,stable in proposals(pic):
        rect=Image.fromarray(m).getbbox()
        l,t,r,b=rect
        if min(r-l,b-t)<6:continue
        borders=sum([l<=1,t<=1,r>=255,b>=255])
        q=.55*score+.45*stable
        hits.append((q,borders,rect,m,int(m.sum())))
    kept=[]
    for q,borders,rect,m,n in sorted(hits,key=lambda z:-z[0]):
        if any((m&prev).sum()>.81*min(n,size) and min(n,size)>.52*max(n,size) for _,_,_,prev,size in kept):continue
        kept.append((q,borders,rect,m,n))
    return kept

VOCAB="""台灯|a table lamp
灯罩|a lamp shade
灯柱|a lamp stand
花瓶|a flower vase
鲜花|a flower
绿植|a potted plant
书|books
相框|a framed picture
画作|a painting
摆件|a ceramic figurine
猫摆件|a cat figurine
猫|a cat
狗|a dog
鸟|a bird
动物|an animal
人物|a person
人脸|a face
手|a hand
头发|hair
衣服|clothing
鞋|a shoe
包|a bag
眼镜|eyeglasses
帽子|a hat
手表|a watch
首饰|jewelry
汽车|a car
自行车|a bicycle
船|a boat
飞机|an airplane
建筑|a building
树木|trees
树叶|a leaf
云|a cloud
天空|the sky
海面|the ocean
沙滩|a beach
山|a mountain
石头|a rock
植物|a plant
瓶子|a bottle
香水|a perfume bottle
化妆品|cosmetics
杯子|a cup
盘子|a plate
食物|food
水果|fruit
玩具|a toy
盒子|a box
包装|product packaging
手机|a smartphone
电脑|a computer
屏幕|a screen
相机|a camera
耳机|headphones
椅子|a chair
沙发|a sofa
枕头|a pillow
桌子|a table
柜子|a cabinet
抽屉|a drawer
窗户|a window
门|a door
墙面|a wall
地面|floor
窗帘|curtains
文字|text and typography
标志|a logo
图标|an icon
插画|an illustrated cartoon character
局部|part of an object
背景|a plain background""".splitlines()

def unit(v):
    return v/np.maximum(np.linalg.norm(v,axis=1,keepdims=True),1e-8)

# Xenova/clip-vit-base-patch32 at 6b7c523703ae26e39be4b03774966f8571c7f523.
# Keep the published LFS hashes here so a new install needs no separate API call.
_CLIP_SHA256 = {
    "text": "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a",
    "vision": "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299",
}

def _clip_path(root, kind):
    name = kind + '_model_quantized.onnx'
    # Earlier installations flattened the Hub's onnx directory.
    file = root/name
    if not file.is_file():
        file = root/'onnx'/name
    if not file.is_file():
        raise ValueError('缺少 CLIP 识别模型，请按精修服务配置下载完整文件')
    expected = _CLIP_SHA256[kind]
    with file.open('rb') as fd:
        actual = hashlib.file_digest(fd, 'sha256').hexdigest()
    if actual != expected:
        # Preserve support for an explicitly installed alternate local revision.
        meta = root/'source.json'
        entries = json.loads(meta.read_text()).get('siblings', []) if meta.is_file() else []
        if not any(f.get('rfilename')=='onnx/'+name and f.get('lfs',{}).get('sha256')==actual
                   for f in entries):
            raise ValueError('识别模型校验失败')
    return file

@lru_cache(1)
def _clip_models():
    import onnxruntime as ort
    root=MODELS/'clip'
    if not (root/'tokenizer.json').is_file():
        raise ValueError('缺少 CLIP 分词文件，请按精修服务配置下载 tokenizer.json')
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=4
    def make(kind):
        file=_clip_path(root,kind)
        return ort.InferenceSession(str(file),opts,providers=['CPUExecutionProvider'])
    return make('vision'),make('text'),root

@lru_cache(2)
def clip(extra=()):
    from tokenizers import Tokenizer
    vision,text,root=_clip_models()
    tok=Tokenizer.from_file(str(root/'tokenizer.json'))
    tok.enable_padding(pad_id=49407,pad_token='<|endoftext|>')
    vocab=VOCAB+list(extra)
    words=[w.split('|')[1] for w in vocab]
    vectors=[]
    for prompt in ('a photo of {}','{} on a plain background'):
        ids=np.array([t.ids for t in tok.encode_batch([prompt.format(w) for w in words])],dtype=np.int64)
        vectors.append(unit(text.run(None,{'input_ids':ids})[0]))
    return vision,unit(sum(vectors)),[w.split('|')[0] for w in vocab]

def classify(pic,items,extra=()):
    if not items:return []
    model,vec,names=clip(extra) if extra else clip()
    samples=[]
    w,h=pic.rgb.size
    for _,_,rect,mask,_ in items:
        box=tuple(round(a*k/256) for a,k in zip(rect,(w,h,w,h)))
        crop=pic.rgb.crop(box)
        alpha=Image.fromarray(mask).crop(rect).convert('L').resize(crop.size)
        side=round(max(crop.size)*1.14)
        tile=Image.new('RGB',(side,side),(235,235,235))
        tile.paste(crop,((side-crop.width)//2,(side-crop.height)//2),alpha)
        samples.append(np.asarray(tile.resize((224,224),Image.Resampling.BICUBIC)))
    x=((np.array(samples)/255.-[.48145466,.4578275,.40821073])/[.26862954,.26130258,.27577711]).astype('float32').transpose(0,3,1,2)
    scores=unit(np.concatenate([model.run(None,{'pixel_values':np.ascontiguousarray(x[i:i+6])})[0] for i in range(0,len(x),6)]))@vec.T
    return [[(names[j],round(float(row[j]),4)) for j in row.argsort()[:-4:-1]] for row in scores]

def combine(items,labels):
    """Group visually adjacent parts. Never use filenames or image-specific coordinates."""
    rows=[]
    for (q,b,rect,mask,n),pred in zip(items,labels):
        name,score=pred[0]
        rows.append(dict(mask=mask,rect=rect,n=n,q=q,edges=b,name=name,score=score,
                         grouped=False,taken=False))
    def join(a,c,title):
        m=a['mask']|c['mask']
        a.update(mask=m,n=int(m.sum()),rect=Image.fromarray(m).getbbox(),name=title,grouped=True)
        c['taken']=True
    # Adjacent, vertically aligned components. A common base or aligned stack
    # is one useful candidate, whereas isolated objects stay independent.
    for a in rows:
        if a['taken'] or a['edges']:continue
        for c in rows:
            if c is a or c['taken'] or c['edges']:continue
            x,y,r,b=a['rect']; u,v,s,t=c['rect']
            aw,ah,cw,ch=r-x,b-y,s-u,t-v
            if min(r,s)-max(x,u)<.65*min(aw,cw):continue
            if (c['mask']&a['mask']).sum()>.16*min(a['n'],c['n']):continue
            if a['name']=='灯罩' and abs(v-b)<4 and ch>ah*.65 and cw<aw and abs(u+s-r-x)<aw*.35:
                join(a,c,'台灯')
            elif a['name']=='鲜花' and c['name'] in ('香水','瓶子','花瓶','绿植') and -ah<v-b<ah*.6 and ch>ah:
                join(a,c,'花瓶与花')
            elif (a['name'] in ('书','盒子','局部','堆叠物') and c['name'] in ('书','盒子','局部')
                  and min(aw,cw)>max(aw,cw)*.85 and min(aw/ah,cw/ch)>1.38 and min(abs(b-v),abs(t-y))<max(ah,ch)*.65
                  and abs(x+r-u-s)<min(aw,cw)*.2):
                join(a,c,'堆叠物')
    return [o for o in rows if not o['taken']]

@lru_cache(4)
def scan(src):
    pic=photo(src)
    w,h=pic.rgb.size
    items=sorted(shortlist(pic),key=lambda v:v[0]-.055*v[1])[:36]
    if not items:return []
    rows=combine(items,classify(pic,items))
    groups=[(r['q'],0,r['rect'],r['mask'],r['n']) for r in rows if r['name']=='堆叠物']
    classes=iter(classify(pic,groups))
    for a in rows:
        if a['name']=='堆叠物':
            top=next(classes)
            if '书' in [k for k,v in top]: a['name']='书'
        if not a['grouped'] and a['score']<.295:a['name']='局部'
    ordered=sorted(rows,key=lambda a:(a['grouped'],not a['edges'],a['q']+min(a['n']/6000,.14)),reverse=True)
    picked=[]
    for a in ordered:
        if a['q']<.70 or a['n']<145:continue
        if any((a['mask']&c['mask']).sum()>.53*min(a['n'],c['n']) for c in picked):continue
        if a['edges'] and (a['name'] in ('局部','背景') or a['score']<.3) and a['n']<5000:continue
        picked.append(a)
        if len(picked)>=12:break
    def foreground(a):
        return (not a['edges'] and a['n']<23000 and (a['grouped'] or
                (a['q']>.8 and a['name'] not in ('背景','局部','地面','墙面','窗户','天空','海面','沙滩') and a['score']>.302)))
    # A mask occupying the overlap of two boxes usually occludes the other one.
    for a in picked:
        depth=0
        for b in picked:
            if b is a:continue
            l,t,r,d=b['rect']
            x,y,u,v=a['rect']
            section=np.s_[max(t,y):min(v,d),max(l,x):min(u,r)]
            if a['mask'][section].sum()>b['mask'][section].sum()+8:depth+=1
        a['depth']=depth
    picked.sort(key=lambda a:(foreground(a),a['depth'],a['q']),reverse=True)
    result=[]
    for i,a in enumerate(picked):
        x,y,r,b=a['rect']
        box=[max(0,int(x*w/256)-2),max(0,int(y*h/256)-2),min(w,round(r*w/256)+3),min(h,round(b*h/256)+3)]
        if min(box[2]-box[0],box[3]-box[1])<5:continue
        thumbnail=pic.original.crop(box)
        thumbnail.thumbnail((220,175))
        alpha=Image.fromarray(a['mask']).convert('L').resize((w,h)).crop(box).resize(thumbnail.size)
        thumbnail.putalpha(alpha)
        name=a['name'] if a['name']!='局部' else '区域 '+str(i+1)
        result.append(dict(name=name,box=box,thumb=store(thumbnail),checked=bool(foreground(a) and i<8)))
    return result

def editor_masks(items):
    """Keep good neighbours when just one overlap would invalidate the set."""
    from instances import visible_masks
    masks = visible_masks([a['mask'] for a in items])
    if masks:
        return items, masks
    # Prefer the more specific, smaller silhouette for ambiguous pixels.
    # Only reverse ownership when the larger mask can afford the loss.
    kept, parts = [], []
    for item in items:
        mask = item['mask']
        remaining = mask.copy()
        changes = {}
        for j, part in enumerate(parts):
            common = remaining & part
            if not common.any():
                continue
            before = kept[j]['mask'].sum()
            if (mask.sum() < before and
                    part.sum()-common.sum() >= max(64, .84*before)):
                changes[j] = part & ~common
            else:
                remaining &= ~common
        if remaining.sum() < max(64, .84*mask.sum()):
            continue
        for j, part in changes.items():
            parts[j] = part
        kept.append(item)
        parts.append(remaining)
    return (kept, parts) if len(kept)>=2 else ([], [])


@lru_cache(4)
def object_choices(src, *, expanded=False):
    """Use the same whole-object candidates in the editor as in guided splits."""
    from instances import locate
    pic=photo(src)
    thumb=pic.original.copy()
    thumb.thumbnail((1280,1280),Image.Resampling.LANCZOS)
    key=src if thumb.size==pic.original.size else store(thumb)
    _,items=locate(key,8,editor=expanded)
    if not items:
        return scan(src)
    if expanded:
        items,masks=editor_masks(items)
    else:
        from instances import visible_masks
        masks=visible_masks([a['mask'] for a in items])
    if not masks:
        return scan(src)
    w,h=pic.rgb.size
    rows=[]
    for i,(item,m) in enumerate(zip(items,masks),1):
        matte=Image.fromarray(m).convert('L')
        box=matte.getbbox()
        tile=thumb.crop(box)
        tile.putalpha(matte.crop(box))
        tile.thumbnail((220,175))
        full=[round(c*scale) for c,scale in zip(box,(w/thumb.width,h/thumb.height)*2)]
        rows.append(dict(name=f"{item['name']} {i}",box=full,checked=not item.get('standby'),
                         thumb=store(tile),instance=store(matte)))
    # Keep unrelated objects available for manual selection, but don't
    # offer an ear, face or leg as another default subject.
    combined=np.logical_or.reduce(masks)
    for row in scan(src):
        l,t,r,b=[round(c*scale) for c,scale in zip(row['box'],(thumb.width/w,thumb.height/h)*2)]
        zone=combined[t:b,l:r]
        if zone.size and zone.mean()<.12 and len(rows)<12:
            rows.append(dict(row,checked=False))
    return rows


def extract_instances(src,rows,selected):
    """Cut once from the source and fill the union. Protect unselected neighbours."""
    from workspace import coverage,fill
    pic=photo(src)
    union=np.zeros(pic.rgb.size[::-1],bool)
    protect=np.zeros_like(union)
    front=[]
    for i,row in enumerate(rows):
        if not row.get('instance'):
            continue
        with Image.open(path(row['instance'])) as im:
            mask=np.asarray(im.getchannel('R').resize(pic.rgb.size,Image.Resampling.NEAREST))>=128
        if i not in selected:
            protect|=mask
            continue
        cut,x,y,method=pic.extract(mask)
        union|=mask
        front.insert(0,dict(name=row['name'],x=x,y=y,ox=x,oy=y,w=cut.width,h=cut.height,
                            id=store(cut),fromId=src,method=method,base=False,hidden=False))
    alpha=Image.fromarray(union).convert('L')
    bg=fill(pic.original,alpha,margin=max(4,round(min(pic.rgb.size)*.019)))
    if protect.any():
        bg.paste(pic.original,mask=Image.fromarray(protect).convert('L'))
    return dict(back=dict(id=store(bg),covered=coverage(alpha)),front=front)


@lru_cache(12)
def _extracted(src, candidates, selected):
    rows = [dict(name=name, instance=mask) for name, mask in candidates]
    return extract_instances(src, rows, selected)


def reuse_extraction(src, rows, indices):
    # Include unselected masks too: they protect neighbours during inpainting.
    candidates = tuple((row['name'], row.get('instance')) for row in rows)
    selection = frozenset(indices)
    result = _extracted(src, candidates, selection)
    ids = [result['back']['id'], result['back']['covered']]
    ids.extend(layer['id'] for layer in result['front'])
    try:
        for key in ids:
            path(key)
    except ValueError:
        _extracted.cache_clear()
        result = _extracted(src, candidates, selection)
    return dict(back=result['back'].copy(), front=[o.copy() for o in result['front']])


def batch(src,source,covered,indices,*,whole=False,expanded=False,expected=None):
    rows=object_choices(src,expanded=expanded) if whole else scan(src)
    if not 1<=len(indices)<=8 or not all(type(i)==int and 0<=i<len(rows) for i in indices):
        raise ValueError('请勾选 1 至 8 个候选')
    # A resumed ticket still refers to the exact candidates the user saw.
    if expected is not None and expected != [rows[i]['thumb'] for i in indices]:
        raise ValueError('物件列表已变化，请重新识别后再提取')
    if (whole and src==source and not covered and
            all(rows[i].get('instance') for i in indices)):
        return reuse_extraction(src,rows,indices)
    back=dict(id=src,covered=covered)
    front=[]
    for i in sorted(set(indices)):
        rec=rows[i]
        l,t,r,b=rec['box']
        obj=segment(back['id'],box=rec['box'],source=source,covered=back['covered'],name=rec['name'])
        if obj['w']*obj['h']>2.5*(r-l)*(b-t):
            raise ValueError('「'+obj['name']+'」的范围变化过大，请取消此项，用框选单独提取')
        back=repair(back['id'],obj,margin=max(4,min(16,round(min(r-l,b-t)*.09))),track=True,covered=back['covered'])
        front.insert(0,dict(obj,ox=obj['x'],oy=obj['y']))
    return dict(back=back,front=front)
