"""Invariants for material mattes. No weights or user documents required."""
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path

import numpy as np
from PIL import Image

import imaging
import workspace


class MaterialTests(unittest.TestCase):
    def test_fine_band_fits_small_objects(self):
        mask = np.zeros((112, 156), dtype=bool)
        mask[14:98, 61:68] = True
        inside, outside, trimap = imaging.material_trimap(mask, 50, False)
        self.assertTrue(inside[55, 64])
        self.assertFalse(outside[0, 0])
        self.assertEqual(set(np.unique(trimap)), {0, 128, 255})
        self.assertTrue(np.all(inside <= mask))
        self.assertTrue(np.all(mask <= outside))

    def test_glass_unknown_interior(self):
        mask = np.zeros((100, 120), dtype=bool)
        mask[11:92, 19:99] = True
        inside, _, trimap = imaging.material_trimap(mask, 30, True)
        self.assertFalse(inside.any())
        self.assertEqual(trimap[44, 52], 128)
        self.assertEqual(trimap[1, 1], 0)

    def test_label_and_clear_body_are_distinct(self):
        mask = np.zeros((100, 120), dtype=bool)
        mask[11:92, 19:99] = True
        plate = Image.new('RGBA', (120, 100), (175, 175, 175, 255))
        pixels = np.array(plate)
        pixels[55:85, 22:89, :3] = (210, 16, 10)
        pixels[65:70, 45:50, :3] = 175
        with patch.object(imaging, 'fill', return_value=plate):
            zone, lower, anchors, _ = imaging.transmission_constraints(pixels, mask, 36)
        self.assertTrue(anchors[67, 47])
        self.assertTrue(lower[61, 55] > .8)
        self.assertEqual(lower[32, 50], 0)
        self.assertFalse(anchors[32, 50])
        self.assertFalse(zone[2, 1])

    def test_transparent_footprint_and_user_edit(self):
        with TemporaryDirectory() as tmp, patch.object(workspace, 'STORE', Path(tmp)):
            src = workspace.store(Image.new('RGBA', (30, 30), 'white'))
            cut = workspace.store(Image.new('RGBA', (18, 18), (65, 80, 37, 14)))
            mask = Image.new('L', (30, 30))
            mask.paste(255, (6, 6, 24, 24))
            layer = dict(id=cut, x=6, y=6, fromId=src, footprint=workspace.store(mask))
            with patch.object(workspace, 'fill', side_effect=lambda im, *args, **kw: im) as fill:
                for edited, expected in ((False, 255), (True, 14)):
                    workspace.repair(src, dict(layer, maskOriginal=cut if edited else None))
                    clear = fill.call_args.args[1]
                    self.assertEqual(clear.getpixel((13, 13)), expected)
                    self.assertEqual(clear.getpixel((1, 2)), 0)
            workspace.photo.cache_clear()


if __name__ == '__main__':
    unittest.main()
