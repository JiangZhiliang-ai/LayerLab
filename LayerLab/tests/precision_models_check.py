"""Regression checks for the optional rear-layer controls, without weights."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
from PIL import Image
import torch
import precision_models as models


class PrecisionTests(unittest.TestCase):
    def test_preserve_toe_but_allow_contour_shift(self):
        old = np.zeros((80, 80), bool)
        old[8:50, 10:60] = True
        new = old.copy()
        old[50:70, 30:32] = True
        old[2, 71] = True
        new[8, 12:30] = False
        saved = models.guard_detail(old, new)
        self.assertTrue(saved[50:70, 30:32].all() and saved[2, 71])
        self.assertFalse(saved[8, 12:30].any())

    def test_reject_stale_source(self):
        with self.assertRaisesRegex(ValueError, "底图"):
            models.alpha_of('b', dict(fromId='a'), (20, 20))

    def test_small_selection(self):
        with self.assertRaisesRegex(ValueError, "512"):
            models.refine_mask(None, np.ones((4, 5), bool))

    def test_expansion_is_only_conditioning(self):
        visible = np.zeros((100, 100), bool)
        visible[10:90, 10:38] = True
        cover = np.zeros_like(visible)
        cover[20:70, 39:50] = True
        cover[22:33, 55:60] = True
        def predict(x):
            logits = torch.zeros_like(x)
            logits[0, 1] = 5
            return logits
        with patch.object(models, 'network', return_value=predict):
            hidden, info = models.occluded_region(visible, cover)
        self.assertEqual(info['order'], 'front')
        self.assertTrue(hidden.any())
        self.assertFalse((hidden & ~cover).any())
        self.assertFalse(hidden[:, 55:].any())

    def test_inconsistent_objects(self):
        mask = np.zeros((40,40), bool)
        mask[2:20,2:20] = True
        def pic(key):
            return SimpleNamespace(rgb=Image.new('RGB', (40,40)),
                                   predict=lambda **kw:(mask if key=='a' else ~mask, None))
        fg = Image.new('L', (40,40))
        fg.paste(255, (20, 0, 24, 40))
        with patch('workspace.photo', side_effect=pic), patch.object(models, 'alpha_of', return_value=fg), \
             patch('workspace.repair', return_value={'id':'b'}), \
             patch.object(models, 'refine_mask', return_value=(mask,{})), \
             patch.object(models, 'occluded_region', return_value=(np.zeros_like(mask),{})):
            with self.assertRaisesRegex(ValueError, '不一致'):
                models.behind('a',{},[0,0,40,40],'hybrid')

    def test_pair_repair_uses_both_masks(self):
        a, b = [Image.new('L', (8, 8)) for _ in range(2)]
        a.putpixel((0,0),255)
        b.putpixel((7,7),190)
        with patch('workspace.photo', return_value=SimpleNamespace(original=Image.new('RGBA',(8,8)))), \
             patch.object(models,'alpha_of',side_effect=[a,b]), patch('imaging.fill') as fill, \
             patch('workspace.store'), patch('workspace.coverage'):
            models.remove_pair('x',{}, {}, 5, False, 'lama')
            self.assertEqual(int(np.array(fill.call_args.args[1]).sum()),445)


if __name__=='__main__':
    unittest.main()
