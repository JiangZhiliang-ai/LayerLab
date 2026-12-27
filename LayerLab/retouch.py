"""Brush masks are in document pixels. All writes are clipped after inference."""
from PIL import Image, ImageChops
from workspace import path,store,coverage
from imaging import fill, share_predictions
import numpy as np

def retouch(d):
    with share_predictions() as stats:
        result = _retouch(d)
    unique = {}
    for item in result['items']:
        if item['id'] in unique:
            unique[item['id']]['label'] += ' / ' + item['label']
        else:
            unique[item['id']] = item
    result['items'] = list(unique.values())
    result['patches'] = dict(computed=stats['computed'], reused=stats['reused'])
    return result

def _retouch(d):
    with Image.open(path(d['src'])) as im:
        base=im.convert('RGBA')
    with Image.open(path(d['mask'])) as mask:
        if mask.size!=base.size:raise ValueError('选区与图片尺寸不一致')
        paint,lock,restore,_=mask.split()
    hard=lock.point(lambda x:255 if x else 0)
    restore=ImageChops.subtract(restore,hard)
    paint=ImageChops.subtract(paint,ImageChops.lighter(hard,restore.point(lambda x:255 if x else 0)))
    if not (paint.getbbox() or restore.getbbox()):raise ValueError('请在保护区外涂抹重补或恢复区域')
    if restore.getbbox():
        with Image.open(path(d['original'])) as orig:
            if orig.size!=base.size:raise ValueError('原图和当前底图未对齐')
            base.paste(orig,(0,0),restore)
    bounds=ImageChops.lighter(paint,restore).getbbox()
    items=[]
    covered=d.get('covered')
    if covered and restore.getbbox():
        with Image.open(path(covered)) as previous:
            covered=coverage(ImageChops.subtract(previous.getchannel('A'),restore))
    if not paint.getbbox():
        items.append(dict(id=store(base),label='原图恢复'))
    elif d.get('detail') is True:
        from object_patch import remove
        from detail_repair import contours, texture, guide_curves
        covered=coverage(paint,covered)
        hole=np.asarray(paint)>0
        plain=remove(base,hole)
        def offer(v,label):
            key=store(Image.composite(v,base,paint))
            if all(row['id']!=key for row in items):
                items.append(dict(id=key,label=label))
        offer(plain,'常规补绘')
        curved,count=contours(base,plain,hole)
        if count:offer(curved,'弧形轮廓')
        if d.get('guides'):
            curved=guide_curves(base,curved,hole,d['guides'])
            offer(curved,'曲线引导')
        textured,count=texture(base,curved,hole,np.asarray(hard)>0)
        if count:offer(textured,'纹理衔接')
        # An explicit guide wins. A repeated surface is a separate candidate
        # so the older repair can always be selected in the comparison bar.
        if not d.get('guides') and d.get('pattern',True) is True:
            from surface_pattern import apply
            excluded=(np.asarray(hard)>0)|(np.asarray(restore)>0)
            pattern,info=apply(np.asarray(base),np.asarray(textured),hole,excluded)
            if info:
                prior=len(items)
                offer(Image.fromarray(pattern),'同图纹理 · 备选' if info['reviewOnly'] else '同图纹理')
                if info['reviewOnly'] and len(items)>prior:
                    # The comparison bar selects the last candidate. Keep
                    # the prior estimate selected when the join is uncertain.
                    items.insert(prior-1,items.pop())
    else:
        covered=coverage(paint,covered)
        gate=paint.point(lambda a:255 if a else 0)
        for label,turn,engine in [('常规',False,'lama'),('换向',True,'lama'),('结构',False,'structure')]:
            op=Image.Transpose.ROTATE_90
            result=fill(base.transpose(op) if turn else base,gate.transpose(op) if turn else gate,0,engine=engine)
            if turn:result=result.transpose(Image.Transpose.ROTATE_270)
            result.putalpha(base.getchannel('A'))
            final=Image.composite(result,base,paint)
            items.append(dict(id=store(final),label=label))
    return dict(items=items,bounds=bounds,covered=covered)
