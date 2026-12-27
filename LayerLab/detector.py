"""Optional TorchVision Faster R-CNN v2, local COCO weights from download.pytorch.org/models/fasterrcnn_resnet50_fpn_v2_coco-dd69338a.pth."""
from functools import lru_cache
from pathlib import Path
import hashlib
from PIL import Image
import torch
from torchvision.models.detection import fasterrcnn_resnet50_fpn_v2,FasterRCNN_ResNet50_FPN_V2_Weights
from torchvision.transforms.functional import to_tensor

@lru_cache(1)
def model():
    p=Path(__file__).parent/'models/detection/det.pth'
    with p.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!='dd69338a24b8d7381807e247652bdc356325bcbaf1cd3e092e00e0a1a58706bf':
            raise ValueError('检测模型校验失败')
    net=fasterrcnn_resnet50_fpn_v2(weights=None,weights_backbone=None,min_size=640,max_size=1024)
    net.load_state_dict(torch.load(p,map_location='cpu',weights_only=True))
    return net.eval()

@torch.inference_mode()
def detect(rgb):
    pred=model()([to_tensor(rgb)])[0]
    labels=FasterRCNN_ResNet50_FPN_V2_Weights.DEFAULT.meta['categories']
    return [(labels[int(i)],round(float(s),3),[round(float(x)) for x in b])
            for i,s,b in zip(pred['labels'],pred['scores'],pred['boxes']) if s>.45]

# Extra labels are for editable selections only. Guided Ming jobs retain the
# original label set and ordering, including when a saved job is checked again.
EDITOR_LABELS = {
    'airplane':'飞机','bus':'公交车','train':'火车','truck':'卡车','boat':'船',
    'traffic light':'信号灯','fire hydrant':'消防栓','stop sign':'停车标志','parking meter':'停车计费器','bench':'长椅',
    'bear':'熊','zebra':'斑马','giraffe':'长颈鹿','backpack':'背包','umbrella':'雨伞','handbag':'手提包',
    'tie':'领带','suitcase':'行李箱','frisbee':'飞盘','skis':'滑雪板','snowboard':'单板滑雪板',
    'sports ball':'球','kite':'风筝','baseball bat':'球棒','baseball glove':'棒球手套',
    'skateboard':'滑板','surfboard':'冲浪板','tennis racket':'球拍','wine glass':'酒杯','cup':'杯子',
    'fork':'叉子','knife':'刀','spoon':'勺子','bowl':'碗','banana':'香蕉','apple':'苹果',
    'sandwich':'三明治','orange':'橙子','broccoli':'西兰花','carrot':'胡萝卜','hot dog':'热狗',
    'pizza':'披萨','donut':'甜甜圈','cake':'蛋糕','chair':'椅子','couch':'沙发','potted plant':'盆栽',
    'bed':'床','dining table':'餐桌','toilet':'马桶','tv':'电视','laptop':'笔记本电脑','mouse':'鼠标',
    'remote':'遥控器','keyboard':'键盘','cell phone':'手机','microwave':'微波炉','oven':'烤箱',
    'toaster':'烤面包机','sink':'水槽','refrigerator':'冰箱','book':'书','clock':'钟','vase':'花瓶',
    'scissors':'剪刀','teddy bear':'玩具熊','hair drier':'吹风机','toothbrush':'牙刷',
}


def subjects(pic,depth,limit,*,editor=False,overflow=None):
    """Optionally retain overflow boxes for a second source of silhouette evidence."""
    import numpy as np
    names={'person':'人物','dog':'狗','cat':'猫','bird':'鸟','bottle':'瓶子','horse':'动物',
           'motorcycle':'摩托车','bicycle':'自行车','car':'汽车','sheep':'羊','cow':'牛','elephant':'大象'}
    if editor: names.update(EDITOR_LABELS)
    w,h=pic.rgb.size
    keep=[]
    detections = detect(pic.rgb)
    if editor:
        # Keep established high-confidence selections ahead of new candidates.
        detections = sorted(detections, key=lambda a: (a[0] in EDITOR_LABELS or a[1]<.9, -a[1]))
    for index,(label,confidence,box) in enumerate(detections):
        x,y,r,b=box
        if label not in names or confidence < (.82 if editor else .9):continue
        if (r-x)*(b-y)<(.018 if editor else .024)*w*h:continue
        try:mask,_=pic.predict(box=box)
        except ValueError:continue
        area=int(mask.sum())
        if not area or area<.012*w*h or mask[y:b,x:r].sum()<.84*area:continue
        # Reject fragments and duplicate instances, including heads inside full bodies.
        u,v,s,t=Image.fromarray(mask).getbbox()
        if (s-u)<.68*(r-x) or (t-v)<.68*(b-y):continue
        if editor and (label in EDITOR_LABELS or confidence < .9):
            # For a new category or borderline score, require the visible
            # silhouette to agree with its own detector box on all four sides.
            if area>.58*w*h or mask[y:b,x:r].sum()<.93*area:continue
            if max(abs(x-u),abs(r-s))>.23*(r-x) or max(abs(y-v),abs(b-t))>.23*(b-y):continue
            if confidence < .9 and area < .018*w*h:continue
        if any((a['mask']&mask).sum()>.42*min(area,a['mask'].sum()) for a in keep):continue
        keep.append(dict(name=names[label],box=box,mask=mask,z=float(np.median(depth[mask])) if depth is not None else .5))
        if len(keep)==limit:
            if editor and overflow is not None:
                overflow.extend((names[k],rect) for k,score,rect in detections[index+1:]
                                if k in names and score>=.9)
            break
    return sorted(keep,key=lambda a:-a['z']) if len(keep)>=2 else []
