"""Object-local repairs. Input / output images stay in the job's pixel coordinates."""
from uuid import UUID
from functools import lru_cache
import json
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

from clean_layers import DATA, evidence
from workspace import Photo, store, fill
from occlusion import recover
from detail_repair import contours, texture


def identity(value):
    if not isinstance(value,str) or len(value)!=36 or str(UUID(value))!=value:
        raise ValueError('无效的图层标识')
    return value


@lru_cache(1)
def source(job):
    src=DATA/'input/studio'/(job+'.png')
    if not src.is_file():
        raise ValueError('找不到任务原图，请用画笔精修')
    with Image.open(src) as raw:
        raw.thumbnail((2048,2048),Image.Resampling.LANCZOS)
        return Photo(raw)


def layer_image(job, ref, size):
    if 'asset' in ref:
        file=DATA/'input/canvas-assets'/(identity(ref['asset'])+'.png')
    else:
        i=ref.get('layer')
        if type(i)!=int or not 1<=i<=32:
            raise ValueError('无法定位原始图层')
        file=DATA/'output/ming'/job/f'layer_{i:02}.png'
    if not file.is_file():
        raise ValueError('图层文件已不可用')
    with Image.open(file) as im:
        if im.size!=size or im.mode!='RGBA':
            raise ValueError('图层坐标已改变，请用画笔精修')
        return im.copy()


def cutout(pic, size, selection):
    # Map from normalized original coordinates, even if the user moved a layer.
    w,h=pic.rgb.size
    values=selection.get('box') or selection.get('point')
    if not isinstance(values,list) or len(values) not in (2,4) or not all(
            isinstance(v,(int,float)) and 0<=v<=1 for v in values):
        raise ValueError('请在原图点选或框选物件')
    coords=[round(v*(h if i%2 else w)) for i,v in enumerate(values)]
    if len(coords)==4:
        mask,_=pic.predict(box=coords)
    else:
        x,y=coords
        mask,_=pic.predict(points=[[min(x,w-1),min(y,h-1),1]],variant=int(selection.get('variant',0)))
    if mask.mean()>.80:
        raise ValueError('选区过大，请框住需要修复的物件')
    piece,x,y,_=pic.extract(mask,True)
    full=Image.new('RGBA',(w,h))
    full.paste(piece,(x,y))
    full=full.resize(size,Image.Resampling.LANCZOS)
    if not full.getchannel('A').point(lambda a:255 if a>32 else 0).getbbox():
        raise ValueError('没有可用物件，请换个位置重新选择')
    return full


def _isolate(image,gate):
    # Resizing a masked crop for LaMa otherwise leaks the occluder's color
    # across the border. Only known pixels may contribute to the initial fill.
    y,x=ndi.find_objects(gate.astype('uint8'))[0]
    box=(max(0,x.start-20),max(0,y.start-20),
         min(image.width,x.stop+20),min(image.height,y.stop+20))
    area=gate[box[1]:box[3],box[0]:box[2]]
    nearest=ndi.distance_transform_edt(area,return_distances=False,return_indices=True)
    a=np.array(image.crop(box))
    safe=ndi.gaussian_filter(a[tuple(nearest)],(5,5,0) if a.ndim==3 else 5)
    a[area]=safe[area]
    image.paste(Image.fromarray(a),box[:2])
    return image


def remove(im, gate):
    # Reconstruct both opacity and color. A full-opacity RGB fill would put a
    # solid patch into transparent layers. A simple eraser would punch holes.
    a=np.array(im.getchannel('A'))
    nearby=ndi.maximum_filter(gate,size=9) & ~gate
    if not np.any(a[nearby]>32):
        out=im.copy()
        out.paste((0,0,0,0),(0,0,*im.size),Image.fromarray(gate))
        return out
    hole=Image.fromarray(gate).convert('L')
    # Match the local lightness without copying the removed object's colors
    # through the transparent parts of the layer.
    samples=np.asarray(im.convert('L'))[nearby & (a>160)]
    tone=int(np.clip(np.median(samples),24,230)) if samples.size else 128
    context=Image.new('RGB',im.size,(tone,)*3)
    context.paste(im,mask=im.getchannel('A'))
    colors=fill(_isolate(context,gate).convert('RGBA'),hole,0)
    if np.all(a[nearby]>245):
        a[gate]=255
    else:
        gray=_isolate(im.getchannel('A'),gate).convert('RGBA')
        opacity=np.asarray(fill(gray,hole,0).getchannel('R'),dtype=float)
        a[gate]=np.clip((opacity[gate]-40)*255/175,0,255).round().astype('uint8')
    colors.putalpha(Image.fromarray(a))
    return Image.composite(colors,im,hole)


def reconstruction(im,gate,plain):
    repaired,extended,kind=recover(im,plain,gate)
    result=dict(patch=store(repaired))
    if kind:result.update(plain=store(plain),structure=kind)
    curved,arcs=contours(im,repaired,gate)
    if arcs:result.update(curve=store(curved),arcs=arcs)
    textured,areas=texture(im,curved,gate)
    if areas:result.update(texture=store(textured),areas=areas)
    if extended is not None:
        extra=(np.asarray(extended)!=np.asarray(repaired)).any(axis=2)&~gate
        if extra.any():
            highlight=Image.new('RGBA',im.size,(255,168,0,0))
            highlight.putalpha(Image.fromarray(extra).convert('L'))
            result.update(shadow=store(extended),
                          extra=store(highlight))
    return result


def repair_stack(job,refs,size,indices,pad):
    """Use original layer coordinates, in front-to-back order.

    A hidden pixel is inferred once per target, against all covering objects.
    Never feed an inferred color or a repaired silhouette into another layer.
    """
    if (not isinstance(indices,list) or not 1<=len(indices)<=8 or
        any(type(i)!=int or not 0<i<len(refs) for i in indices) or
        len(set(indices))!=len(indices)):
        raise ValueError('请选择 1 到 8 个前景图层')
    union=np.zeros(size[::-1],bool)
    candidates=[]
    for i in sorted(indices,reverse=True)+[0]:
        current=layer_image(job,refs[i],size)
        visible=np.asarray(current.getchannel('A'))>32
        if union.any():
            gate=ndi.maximum_filter(union,2*pad+1)
            if gate.mean()>.87:raise ValueError('遮挡范围太大，请减少选中的前景')
            # Disregard remote components on a transparent layer. A cut-out
            # may have no overlap, so test the contact band as well.
            groups,_=ndi.label(gate)
            adjacent=ndi.maximum_filter(visible,7)
            ids=np.unique(groups[adjacent & gate])
            gate=np.isin(groups,ids)
            if gate.any() and (visible & ~gate).sum()>32:
                filled=remove(current,gate)
                if not np.array_equal(np.asarray(current),np.asarray(filled)):
                    row=reconstruction(current,gate,filled)
                    row['gate']=store(Image.fromarray(gate).convert('RGBA'))
                    if i:
                        candidates.append(dict(index=i,**row))
                    else:
                        mark=Image.new('RGBA',size,(0,0,0,0))
                        mark.paste(source(job).original.resize(size),(0,0),Image.fromarray(union))
                        return dict(selection=store(mark),matches=candidates,**row)
        union|=visible
    raise ValueError('当前层没有可修补的交界，或将被完全覆盖。请换一层或减少选区。')


def repair_object(d):
    job=identity(d['job'])
    refs=d['layers']
    mode=d['mode']
    if mode not in ('restore','erase','split','stack') or not isinstance(refs,list) or not 1<=len(refs)<=32:
        raise ValueError('请选择需要修复的图层')
    info=json.loads((DATA/'user/studio-jobs'/(job+'.json')).read_text())
    size=(info['width'],info['height'])
    # A restored stack can now use source pixels. Accept only the exact
    # source grid or original model grid; layer_image checks every peer.
    if 'asset' in refs[0]:
        file=DATA/'input/canvas-assets'/(identity(refs[0]['asset'])+'.png')
        with Image.open(file) as first:
            if first.size != size and first.size == source(job).original.size:
                size=first.size
    pad=min(16,max(0,int(d.get('margin',3))))
    if mode=='stack':
        return repair_stack(job,refs,size,d.get('front'),pad)
    pic=source(job)
    target=layer_image(job,refs[0],size)
    obj=cutout(pic,size,d['selection'])
    mask=np.asarray(obj.getchannel('A'))>32
    gate=ndi.maximum_filter(mask,size=pad*2+1)
    if gate.mean()>.87:
        raise ValueError('修复范围过大，请减小外扩或重新框选')
    if not np.any((np.asarray(target.getchannel('A'))>32)&gate):
        raise ValueError('选中的物件与当前图层不相交，请换层或重新框选')
    if mode=='restore':
        original=np.asarray(target.getchannel('A'))>32
        # Avoid replacing a piece of the backdrop or a larger object by accident.
        if np.count_nonzero(original & gate)<.20*original.sum():
            raise ValueError('所选物件只占当前层的一小部分，请选中缺损的主体层，或使用「拆成新层」')
        patch=Image.composite(obj,target,Image.fromarray(gate))
    else:
        patch=remove(target,gate)
        if patch.getchannel('A').getextrema()[1]<=32:
            raise ValueError('这会清空当前层，请直接隐藏该层，或改用「补全物件」')
    variant=dict(patch=store(patch)) if mode=='restore' else reconstruction(target,gate,patch)
    result=dict(selection=store(obj),gate=store(Image.fromarray(gate).convert('RGBA')),
                **variant,matches=[])
    if mode=='restore':
        reference=np.asarray(pic.rgb.resize(size,Image.Resampling.BILINEAR))
        for i,ref in enumerate(refs[1:],1):
            other=layer_image(job,ref,size)
            if evidence(reference,mask,np.asarray(other))<.54:
                continue
            candidate=remove(other,gate)
            if candidate.getchannel('A').getextrema()[1]<=32:
                result['matches'].append(dict(index=i,hide=True))
            else:
                result['matches'].append(dict(index=i,**reconstruction(other,gate,candidate)))
    return result
