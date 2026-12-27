"""Additional local inpainting engines. No weight downloads at runtime."""
from functools import lru_cache
import hashlib
from pathlib import Path
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parent/'models/repair'
FILES={
 'migan':{'migan_pipeline_v2.onnx':'6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b'},
 'aotgan':{'aotgan.onnx':'72cd72624fbd64c834d2506f1f4a97da37ac7c6deaa0863ba11a7b6017de113e',
           'aotgan.data':'9b3a773a02c91b71a8e4aff1b54ab29e44f56ae6c3da8d403d0d472648ae6290'}
}
@lru_cache(2)
def model(engine):
    import onnxruntime as ort
    if engine not in FILES:raise ValueError('未知补绘模型')
    for file,digest in FILES[engine].items():
        if not (ROOT/file).is_file() or hashlib.sha256((ROOT/file).read_bytes()).hexdigest()!=digest:
            raise ValueError('补绘模型缺失或不完整，请切回 LaMa')
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=5
    opts.inter_op_num_threads=1
    return ort.InferenceSession(str(ROOT/next(iter(FILES[engine]))),opts,providers=['CPUExecutionProvider'])

def predict(engine,tile,hole):
    a=np.ascontiguousarray(np.asarray(tile).transpose(2,0,1)[None])
    m=(np.asarray(hole)>8)[None,None]
    if engine=='migan':
        mask=(~m).astype(np.uint8)*255
    else:
        a=a.astype('float32')/255.
        mask=m.astype('float32')
    out=model(engine).run(None,{'image':a,'mask':mask})[0]
    if out.shape!=a.shape or not np.isfinite(out).all():raise ValueError('补绘输出异常')
    if engine=='aotgan':out=np.clip(np.rint(out*255),0,255).astype('uint8')
    return Image.fromarray(out[0].transpose(1,2,0))
