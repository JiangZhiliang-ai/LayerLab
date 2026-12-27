"""Per-request prediction reuse and displaced-layer diagnostics."""
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image
import imaging
import retouch
from psd_displacement import exposed_color


class PatchReuseTests(unittest.TestCase):
    def test_exact_inputs_only_and_no_leak(self):
        rgb = Image.new('RGB', (12, 12), 'white')
        mask = Image.new('L', rgb.size, 0)
        with patch.object(imaging, '_predict_patch', side_effect=lambda im, m: im.copy()) as call:
            with imaging.share_predictions() as stats:
                a = imaging.predict_patch(rgb, mask)
                a.putpixel((1, 2), (0, 0, 0))
                self.assertEqual(imaging.predict_patch(rgb.copy(), mask).getpixel((1, 2)), (255, 255, 255))
                mask.putpixel((2, 2), 255)
                imaging.predict_patch(rgb, mask)
                rgb.putpixel((2, 4), (1, 1, 1))
                imaging.predict_patch(rgb, mask)
                self.assertEqual((stats['computed'], stats['reused']), (3, 1))
            self.assertFalse(stats['cache'])
            imaging.predict_patch(rgb, mask)
            self.assertEqual(call.call_count, 4)

    def test_duplicate_options(self):
        items = [dict(id='a', label='plain'), dict(id='b', label='rotate'), dict(id='a', label='guide')]
        with patch.object(retouch, '_retouch', return_value=dict(items=items)):
            values = retouch.retouch({})['items']
        self.assertEqual([v['id'] for v in values], ['a', 'b'])
        self.assertEqual(values[0]['label'], 'plain / guide')

    def test_displacement(self):
        m = np.zeros((60, 91), dtype='uint8')
        m[12:42, 25:65] = 255
        plate = np.full((*m.shape, 3), 255, dtype='uint8')
        obj = np.zeros_like(plate)
        self.assertIsNone(exposed_color(m, plate, plate, -4))
        for dx in (-4, 4):
            self.assertEqual(exposed_color(m, obj, plate, dx), 0)
        plate[m > 0] = 0
        for dx in (-4, 4):
            self.assertEqual(exposed_color(m, obj, plate, dx), 1)


if __name__ == '__main__':
    unittest.main()
