"""Optional offline adapters for SegRefiner-LR and COCOA PCNet-M/C."""
from functools import lru_cache
import hashlib
import time

import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from imaging import BASE, MODELS

CHECKPOINTS = {
    'seg': (MODELS/'segrefiner/segrefiner_lr_latest.pth',
            'd5806a41a4bff6f1e313d1a9dcf18d11dab28e3a8e1497871a156214cd8fe07a'),
    'm': (BASE/'bench/models/pc/m.pt',
          '3740e8f709f824068dd36be46bd44ffd18105c4f606c099789c93f3ae4b860f7'),
    'c': (BASE/'bench/models/pc/c.pt',
          'd9fd8fb1b1dbedb06e81d8d06532250b5ca4a22bfb42f65ce1ac4c494934b648'),
}


def available():
    return {'segRefiner': CHECKPOINTS['seg'][0].is_file(),
            'pcNet': all(CHECKPOINTS[k][0].is_file() for k in ('m', 'c'))}


@lru_cache(maxsize=3)
def network(key):
    import torch
    file, digest = CHECKPOINTS[key]
    if not file.is_file():
        raise ValueError("缺少所选精修模型，请先使用常规模式")
    with file.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise ValueError("精修模型校验不通过，原图未修改")
        stream.seek(0)
        raw = torch.load(stream, weights_only=True, map_location='cpu')
    if key == 'seg':
        from segrefiner_net import DenoiseUNet
        net = DenoiseUNet(in_channels=4, out_channels=1, model_channels=128,
                          num_res_blocks=2, num_heads=4, attention_strides=(16,32),
                          channel_mult=(1,1,2,2,4,4), learn_time_embd=True)
        # The other two checkpoint tensors are for a training loss only.
        state = {k.removeprefix('denoise_model.'):v for k,v in raw.items()
                 if k.startswith('denoise_model.')}
    else:
        from pcnet_net import UNet, PConvUNet
        net = UNet(in_channels=2, w=2, n_classes=2) if key=='m' else PConvUNet(input_channels=4)
        state = {k.removeprefix('module.'):v for k,v in raw['state_dict'].items()}
    net.load_state_dict(state, strict=True)
    net.eval()
    if key=='seg' and torch.backends.mps.is_available():
        net.to('mps')
    return net


def guard_detail(mask, proposed):
    # This stage edits the contour, not the identity of the selected object.
    # Restore a lost limb/island when its end lies far past the model contour.
    # Keep normal sub-pixel boundary adjustments on either side.
    l,t,r,b = Image.fromarray(mask | proposed).getbbox()
    limit = max(3,min(12,round(max(r-l,b-t)*.01)))
    lost = mask & ~proposed
    far = lost & ~ndi.maximum_filter(proposed,2*limit+1)
    if not far.any():
        return proposed
    restore = lost & ndi.maximum_filter(far,2*limit+5)
    return proposed | restore


def refine_mask(rgb, mask):
    """SegRefiner COCO inference, adapted from segrefiner_{base,instance}.py.

    Use the upstream six-step schedule and 20 px context. Keep a request-local
    fixed noise stream so toggling options never changes an unrelated layer.
    """
    import torch
    from torch.nn import functional as F
    if int(mask.sum()) < 512:
        raise ValueError("选区不足 512 像素，SegRefiner 会跳过该物件，请使用常规修边")
    start = time.monotonic()
    net = network('seg')
    device = next(net.parameters()).device
    l,t,r,b = Image.fromarray(mask).getbbox()
    l,t,r,b = max(0,l-20),max(0,t-20),min(rgb.width,r+20),min(rgb.height,b+20)
    patch = np.array(rgb.crop((l,t,r,b)), dtype=np.float32)
    patch -= np.array([123.675,116.28,103.53],dtype=np.float32)
    patch /= np.array([58.395,57.12,57.375],dtype=np.float32)
    def resize(x, size=(256,256)):
        return F.interpolate(x,size=size,mode='bilinear',align_corners=False)
    with torch.inference_mode():
        img = resize(torch.from_numpy(patch).permute(2,0,1)[None]).to(device)
        rough = torch.tensor(mask[t:b,l:r],dtype=torch.float32)[None,None]
        original = (resize(rough) >= .5).float().to(device)
        x = original
        prob = torch.zeros_like(x)
        gen = torch.Generator(device='cpu').manual_seed(42)
        schedule = [1.,.8,.64,.48,.32,.16,0.]
        for i in reversed(range(6)):
            logits = net(torch.cat([img,x],dim=1),torch.tensor([i],device=device))
            pred = logits.sigmoid()
            if not i:
                break
            confident = 2*(pred-.5).abs()
            jump = confident*(schedule[i]-schedule[i+1])/(1-confident*schedule[i+1])
            prob = prob+(1-prob)*jump
            use = torch.rand(x.shape,generator=gen).to(device) < prob
            x = torch.where(use,(logits>=0).float(),original)
        pred = pred.cpu()
        if not torch.isfinite(pred).all():
            raise ValueError('SegRefiner 返回异常，已保留原选区')
        result = np.zeros_like(mask, dtype=bool)
        result[t:b,l:r] = resize(pred,(b-t,r-l))[0,0].numpy() >= .5
    if not result.any():
        raise ValueError('SegRefiner 未保留物体，请切回原选区')
    raw_count = int(result.sum())
    result = guard_detail(mask,result)
    return result, dict(restored=int(result.sum())-raw_count,model='SegRefiner-LR', steps=6, device=device.type, seed=42,
                        added=int((result & ~mask).sum()), removed=int((mask & ~result).sum()),
                        seconds=round(time.monotonic()-start,3))


def _square(mask):
    l,t,r,b = Image.fromarray(mask).getbbox()
    w,h = r-l,b-t
    size = max((3*w*h)**.5,1.1*w,1.1*h)
    x,y = int((l+r-size)/2),int((t+b-size)/2)
    return x,y,x+int(size),y+int(size)


def _patch(mask, box):
    import torch
    a = Image.fromarray(mask).crop(box).resize((256,256), Image.Resampling.NEAREST)
    return torch.from_numpy(np.array(a, dtype=np.float32))[None,None]


def _paste(tile, box, size, mode):
    result = Image.new(tile.mode, size)
    result.paste(tile.resize((box[2]-box[0], box[3]-box[1]),mode),box[:2])
    return np.asarray(result)


def occluded_region(visible, occluder):
    """Bidirectional PCNet-M test. An area vote suggests an order, never overrides a user."""
    import torch
    with torch.inference_mode():
        boxes = [_square(visible),_square(occluder)]
        pairs = [(visible, occluder),(occluder, visible)]
        x = torch.cat([torch.cat((_patch(a,box),_patch(b,box)),1)
                       for (a,b),box in zip(pairs,boxes)],0)
        # The original author's guidance for predicted masks (issue #14).
        # Close small gaps for inference only. Outputs are clipped to the
        # original occluder, never to the expanded conditioning region.
        expanded = torch.nn.functional.max_pool2d(x[:,1:2],7,stride=1,padding=3)
        inputs = torch.cat((x[:,:1]*(1-expanded),expanded),1)
        probs = network('m')(inputs).softmax(1)[:,1]
        if not torch.isfinite(probs).all():
            raise ValueError('PCNet-M 轮廓估计异常，请重新框选')
        adds = (probs>.5) & (x[:,1]>.5) & (x[:,0]<.5)
        votes = [round(float(m.sum())*((box[2]-box[0])/256)**2,1)
                 for m,box in zip(adds,boxes)]
        raw = _paste(Image.fromarray(adds[0].numpy()),boxes[0],
                     visible.shape[::-1],Image.Resampling.NEAREST) & occluder
    # Isolated new islands have no visible evidence of belonging to this object.
    labels, n = ndi.label(raw,structure=np.ones((3,3)))
    ids = np.unique(labels[ndi.maximum_filter(visible, 7)])
    connected = raw & np.isin(labels,ids[ids>0]) if n else raw
    order = 'unclear' if max(votes)<8 or min(votes)>=.85*max(votes) else (
        'front' if votes[0]>votes[1] else 'reverse')
    return connected, dict(order=order,votes=votes,kernel=7,proposed=int(raw.sum()),
                           hidden=int(connected.sum()),device='cpu')


def complete_pixels(rgb, visible, hidden, cover):
    import torch
    box = _square(visible)
    mean = np.array([.485,.456,.406],np.float32)
    std = np.array([.229,.224,.225],np.float32)
    with torch.inference_mode():
        patch = np.array(rgb.crop(box).resize((256,256),Image.Resampling.BILINEAR),np.float32)/255
        im = torch.from_numpy((patch-mean)/std).permute(2,0,1)[None]
        # Keep the occluder out of the PCNet-C conditioning image, including
        # antialias bleed introduced by resizing the crop.
        known = 1-torch.nn.functional.max_pool2d(_patch(cover,box),5,stride=1,padding=2)
        content = torch.cat((im*known,_patch(visible,box)),1)
        out,_ = network('c')(content,known.repeat(1,4,1,1))
        if not torch.isfinite(out).all():
            raise ValueError('PCNet-C 颜色估计异常，请切换到可见部分')
        colors = out[0].permute(1,2,0).numpy()*std+mean
        tile = Image.fromarray((colors*255).round().clip(0,255).astype('uint8'))
    # Paint only pixels under the explicitly selected foreground.
    layer = np.array(rgb)
    region = _paste(tile,box,rgb.size,Image.Resampling.BILINEAR)
    layer[hidden] = region[hidden]
    return Image.fromarray(layer)


def alpha_of(src, layer, size):
    from workspace import path
    if layer.get('fromId') != src:
        raise ValueError('底图已变更，请重新框选')
    x,y = int(layer['x']),int(layer['y'])
    a = Image.new('L',size)
    with Image.open(path(layer['id'])) as obj:
        if x<0 or y<0 or x+obj.width>size[0] or y+obj.height>size[1]:
            raise ValueError('选区超出底图')
        a.paste(obj.getchannel('A'),(x,y))
    if layer.get('footprint') and not layer.get('maskOriginal'):
        from PIL import ImageChops
        with Image.open(path(layer['footprint'])) as outline:
            if outline.size!=size:
                raise ValueError('物件尺寸不匹配')
            a = ImageChops.lighter(a,outline.getchannel('R'))
    return a


def behind(src, front, box, mode, *, separate=False, bridge=False):
    """Return a detached rear asset; the real canvas is changed only on commit."""
    from workspace import photo, store, repair, segment
    if mode not in ('visible','seg','pc','both','sequential','hybrid','restore'):
        raise ValueError('请先选择后层处理方式')
    pic = photo(src)
    alpha = alpha_of(src, front, pic.rgb.size)
    cover = np.asarray(alpha) >= 128
    if not cover.any():
        raise ValueError('前层过于透明，无法确定遮挡区域')
    if mode=='sequential':
        # Original two-pass workflow: remove front, segment the repaired plate.
        back = repair(src,front,track=True)
        draft = segment(back['id'],box=box,source=src,covered=back['covered'])
        draft.update(fromId=src,name='后方物体',method='LaMa → SAM 2',pairMode=mode)
        return draft
    mask,_ = pic.predict(box=box)
    visible = mask & ~cover
    if visible.sum()<16:
        raise ValueError('后方物体可见部分太少，请框选露出的部分')
    details = {}
    method = ['SAM 2']
    if mode in ('seg','both','hybrid','restore'):
        visible, details['segRefiner'] = refine_mask(pic.rgb,visible)
        visible &= ~cover
        if not visible.any():
            raise ValueError('精修后没有可见物体，请切换常规模式')
        method.append('SegRefiner')
    hidden = np.zeros_like(visible)
    colors = pic.rgb
    prior = None
    if mode in ('pc','both','hybrid','restore'):
        start = time.monotonic()
        hidden, info = occluded_region(visible, cover)
        method.append('PCNet-M')
        if hidden.any():
            colors = complete_pixels(pic.rgb,visible,hidden,cover)
            if mode=='restore' and not separate:
                # Retain only the occluded prediction. Later geometric passes
                # can overwrite useful parts of a non-planar object.
                prior = colors, hidden.copy()
            method.append('PCNet-C')
        info.update(content=bool(hidden.any()), seconds=round(time.monotonic()-start,3))
        details['pcNet'] = info
    if mode in ('hybrid','restore'):
        # The first pass can recover straight edges lost by PCNet. Never use
        # repaired pixels outside the original front layer or transfer them to
        # a different object when the two segmentations disagree.
        back = repair(src,front,track=True)
        plate = photo(back['id'])
        ref,_ = plate.predict(box=box)
        alignment = int((visible & ref).sum())/max(1,int((visible | (ref & ~cover)).sum()))
        details['agreement'] = round(alignment,3)
        if alignment < .5:
            raise ValueError('两次选中的后层不一致，请缩小框选范围或切换单项模式')
        if mode=='restore':
            from material_restore import reject_slivers
            if separate:
                from accessories import recover_visible
                extended = recover_visible(visible,cover,ref,pic.rgb,plate.rgb)
                details['recovered'] = int((extended & ~visible).sum())
                visible = extended
            accepted = reject_slivers(visible,cover,ref,pic.rgb,plate.rgb)
            details['excludedSliver'] = int((visible & ~accepted).sum())
            visible = accepted
        # Close a narrow transparent seam between two independent selections.
        # Only add pixels supported by the re-segmented plate, never repaint
        # a visible rear pixel. Always keep the source image untouched.
        band = max(2,min(5,round(min(cover.shape)*.005)))
        seam = ndi.maximum_filter(cover,size=2*band+1) & ref & ~visible & ~cover
        seam &= ndi.maximum_filter(visible,size=2*band+1)
        supported = (ref & cover) | seam
        # Only allow completions connected to the visible object. The selected
        # plate provides colour where available, PCNet fills other gaps.
        labels, _ = ndi.label(visible | supported | hidden, structure=np.ones((3,3)))
        ids = np.unique(labels[visible])
        supported &= np.isin(labels, ids)
        px = np.array(colors)
        px[supported] = np.asarray(plate.rgb)[supported]
        colors = Image.fromarray(px)
        details['seam'] = int((supported & seam).sum())
        details['platePixels'] = int((supported & cover).sum())
        details['pcOnly'] = int((hidden & ~supported).sum())
        hidden |= supported
        details['visibleRef'] = store(Image.fromarray(visible).convert('L'))
        details['combined'] = int(hidden.sum())
        method.append('LaMa + SAM 2')
        if mode=='restore':
            from material_restore import restore_rear
            details['detailFront'] = [front.get(k) for k in ('id','x','y','footprint','maskOriginal')]
            colors, hidden, details['restoration'] = restore_rear(
                pic.rgb, visible, hidden, supported, colors, cover, plate.rgb)
            if separate:
                from accessories import clean_rear
                visible, hidden, colors, details['ownership'] = clean_rear(
                    visible, hidden, cover, ref, pic.rgb, colors)
                details['visibleRef'] = store(Image.fromarray(visible).convert('L'))
            method.append('材质续接')
            if bridge:
                from surface_bridge import reconstruct
                colors,hidden,details['bridge'] = reconstruct(
                    pic.rgb,visible,hidden,cover,colors,ref,plate.rgb)
                if details['bridge']['changed']:
                    method[-1]='结构与材质续接'
            details['combined'] = int(hidden.sum())
    matte = Image.fromarray(visible | hidden)
    box_out = matte.getbbox()
    obj = colors.crop(box_out).convert('RGBA')
    if prior and obj.width*obj.height<=2400000 and max(obj.size)<=3072:
        inferred = prior[0].crop(box_out).convert('RGBA')
        gate = Image.fromarray(prior[1]).crop(box_out)
        prediction = Image.new('RGBA',obj.size)
        prediction.paste(inferred,mask=gate)
        details['shapePrior'] = store(prediction)
    # No compositing or recolouring outside the inferred portion of the rear layer.
    obj.putalpha(Image.composite(pic.original.getchannel('A').crop(box_out),
                                 Image.new('L',obj.size),matte.crop(box_out)))
    return dict(id=store(obj),x=box_out[0],y=box_out[1],w=obj.width,h=obj.height,
                fromId=src,method=' → '.join(method),name='后方物体',
                pairMode=mode,variants=1,hidden=False,base=False,**details)


def remove_pair(src,front,rear,margin,texture,engine,contact=True):
    from workspace import photo,store,coverage
    from PIL import ImageChops
    from imaging import fill
    original = photo(src).original
    mask = ImageChops.lighter(alpha_of(src,front,original.size),alpha_of(src,rear,original.size))
    info = {}
    selection = mask
    if contact and rear.get('pairMode') in ('restore','parts'):
        from material_restore import contact_mask
        mask, info['contact'] = contact_mask(original,mask)
    clean = fill(original,mask,margin,texture=texture,engine=engine)
    if rear.get('pairMode') in ('restore','parts'):
        from material_restore import finish_background
        clean, detail = finish_background(original,clean,mask,selection,margin)
        info.update(detail)
    return dict(id=store(clean),covered=coverage(mask),**info)
