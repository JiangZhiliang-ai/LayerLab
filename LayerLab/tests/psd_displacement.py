"""Inspect a single-object PSD exported by LayerLab, without modifying it.

Derived from SarimDEV/peelstack src/layerengine/qa.py, shift_ghost_score
at 2502d5ddfe91063a0e9918f08963e8a98e3d8fcf (app/licenses/peelstack-MIT.txt).
The horizontal check is mirrored. No reference pixels means no verdict.
Only suitable for a full background with one masked subject in normal mode.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def exposed_color(alpha, rgb, plate, dx):
    solid = alpha > 242
    covered = alpha > 127
    shifted = np.zeros_like(covered)
    if dx > 0:
        shifted[:, dx:] = covered[:, :-dx]
    elif dx < 0:
        shifted[:, :dx] = covered[:, -dx:]
    else:
        return None
    exposed = covered & ~shifted
    if not exposed.any():
        return None
    ring = ndi.maximum_filter(exposed, size=49, mode='constant') & (alpha < 13)
    if not ring.any():
        return None
    nearby = np.median(plate[ring], axis=0)
    subject = np.median(rgb[solid if solid.any() else covered], axis=0)
    patch = plate[exposed].astype(np.float32)
    d_bg = np.abs(patch - nearby).mean()
    d_fg = np.abs(patch - subject).mean()
    if d_fg + d_bg < 1e-6 or np.array_equal(nearby, subject):
        return None
    return round(float(d_bg / (d_bg + d_fg)), 4)


def inspect(psd_file, png_file=None):
    from psd_tools import PSDImage
    doc = PSDImage.open(psd_file)
    if len(doc) != 2 or not doc[1].has_mask() or doc[0].bbox != (0, 0, *doc.size):
        raise ValueError("需要一层全幅背景和一个带蒙版的前景")
    bg, fg = doc
    if any(not layer.is_visible() or layer.opacity != 255 or layer.is_group()
           or layer.blend_mode.value != b'norm' for layer in doc):
        raise ValueError("请使用可见的普通图层，图层不透明度应为 100%")
    mask = fg.mask.topil().convert("L")
    if fg.mask.bbox != fg.bbox or fg.mask.disabled or bg.has_mask():
        raise ValueError("仅支持与素材对齐的前景蒙版")
    if png_file:
        with Image.open(png_file) as png:
            source_alpha = png.getchannel("A")
            if source_alpha.size != mask.size or mask.tobytes() != source_alpha.tobytes():
                raise ValueError('PSD 的蒙版与 PNG 透明度不同')
    alpha = Image.new("L", doc.size)
    alpha.paste(mask, (fg.left, fg.top))
    canvas = Image.new("RGB", doc.size)
    canvas.paste(fg.topil().convert("RGB"), (fg.left, fg.top))
    args = np.array(alpha), np.array(canvas), np.array(bg.topil().convert("RGB"))
    step = max(1, round(doc.width * .05))
    return dict(file=Path(psd_file).name, size=doc.size, foreground=fg.name, layers=len(doc),
                alpha_matches_png=True if png_file else None, shift=step,
                left=exposed_color(*args, -step), right=exposed_color(*args, step))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("psd", type=Path)
    parser.add_argument("--png", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.psd, args.png), ensure_ascii=False))
