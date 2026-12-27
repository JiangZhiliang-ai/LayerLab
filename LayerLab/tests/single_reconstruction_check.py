"""Safety and provenance checks for deep single-picture reconstruction."""
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

import single_reconstruction as deep
import texture_detail
import texture_detail_check as fixture


class SinglePhotoTests(unittest.TestCase):
    # Reuse the exact, small original/rear/front assets used by the baseline.
    def setUp(self):
        fixture.DetailTests.setUp(self)
        # A known textured material is required to exercise the model path.
        yy, xx = np.indices(self.full.shape)
        self.rgb = (self.rgb.astype(int) + np.where(
            ((xx // 4 + yy // 4) % 2)[:, :, None], 23, -23)).clip(0, 255).astype('uint8')
        self.data = self.fixture()

    put = staticmethod(fixture.DetailTests.put)
    get = staticmethod(fixture.DetailTests.get)
    fixture = fixture.DetailTests.fixture

    def test_no_foreground_or_extra_source_in_model_input(self):
        tiles = []
        def predict(tile, hole):
            tiles.append((tile.tobytes(), hole.tobytes()))
            return Image.new('RGB', tile.size, 0 if len(tiles) % 2 else 'white')
        with patch('imaging.predict_patch', side_effect=predict):
            a = texture_detail.refine(dict(self.data, deep=True))
            b = texture_detail.refine(dict(self.fixture((0, 252, 192)), deep=True))
        self.assertEqual(len(tiles), 4)
        self.assertNotEqual(tiles[0], tiles[1])
        self.assertEqual(tiles[:2], tiles[2:])
        np.testing.assert_array_equal(self.get(a['id']), self.get(b['id']))
        self.assertEqual(a['detail']['views'], 2)
        self.assertEqual(a['detail']['kind'], 'deep')
        self.assertGreater(a['detail']['disputed'], 0)

    def test_colour_map_is_separate_and_visible_rgba_is_locked(self):
        data = self.fixture(transparent=True)
        with patch('imaging.predict_patch', side_effect=[
                Image.new('RGB', (512, 512), 'navy'), Image.new('RGB', (512, 512), 'orange')]):
            out = texture_detail.refine(dict(data, deep=True))
        layer = self.get(out['id'])
        original = self.get(data['layer']['id'])
        overlay = self.get(out['detail']['mapId'])
        locked = self.visible & (self.alpha == 0)
        np.testing.assert_array_equal(layer[locked], original[locked])
        np.testing.assert_array_equal(layer[locked], overlay[locked])
        np.testing.assert_array_equal(layer[:, :, 3], original[:, :, 3])
        np.testing.assert_array_equal(layer[:, :, 3], overlay[:, :, 3])
        self.assertFalse(np.any(layer[~self.full]))
        marked = (overlay[:, :, :3] == (231, 55, 99)).all(2)
        self.assertEqual(marked.sum(), out['detail']['disputed'])
        self.assertTrue((layer[marked] != overlay[marked]).any())
        self.assertEqual(out['detail']['predicted'], out['combined'])

    def test_smooth_surface_is_not_repainted(self):
        photo = np.full((58, 70, 3), 130, np.uint8)
        mask = np.zeros(photo.shape[:2], bool)
        mask[19:45, 9:55] = True
        with patch('imaging.predict_patch') as model:
            result, valid, info, conflicts = deep.refine(
                photo, ~mask, mask, mask * 255, photo.astype('f'), None, {})
            model.assert_not_called()
        self.assertEqual(info['protected'], 'smooth')
        np.testing.assert_array_equal(valid, mask)
        np.testing.assert_array_equal(result, photo)
        self.assertIsNone(conflicts)

    def test_reference_or_processed_layer_is_rejected(self):
        with self.assertRaises(ValueError):
            texture_detail.refine(dict(self.data, deep=True, reference=self.donor))
        with self.assertRaises(ValueError):
            texture_detail.refine(dict(self.data, deep='true'))
        older = texture_detail.refine(self.data)
        with self.assertRaises(ValueError):
            texture_detail.refine(dict(self.data, deep=True, layer=older))

    def test_overhang_preserves_bridge_and_thin_edges(self):
        visible = np.zeros((150, 220), bool)
        visible[21:111, 10:58] = visible[21:111, 162:210] = True
        current = np.zeros_like(visible)
        current[21:111, 58:162] = True
        prior = np.zeros((*current.shape, 4), np.uint8)
        prior[:, :, 3] = current * 255
        prior[21:111, 98:120, 3] = 0
        self.assertFalse(deep._overhang(visible, current, current, prior).any())
        prior[:, :, 3] = current * 255
        prior[21:29, 58:162, 3] = 0
        self.assertFalse(deep._overhang(visible, current, current, prior).any())
        prior[21:44, 58:162, 3] = 0
        # Both sides are still measured. An apparent lobe may be a shoulder.
        self.assertFalse(deep._overhang(visible, current, current, prior).any())
        visible[:, 162:] = False
        trimmed = deep._overhang(visible, current, current, prior)
        self.assertTrue(trimmed.any())
        self.assertFalse((trimmed & ~current).any())
        self.assertEqual(ndi.label((visible | current) & ~trimmed)[1], 1)

    def test_corner_clipping_requires_two_measured_edges(self):
        # The missing top left corner of a solid panel. The two outer
        # extensions meet at (16, 22); the rectangular crop itself is not
        # part of the panel. A smaller prior also omits part of the panel.
        panel = np.zeros((125, 174), bool)
        panel[16:108, 22:158] = True
        cover = np.zeros_like(panel)
        cover[:55, :84] = True
        measured = panel & ~cover
        suspect = cover.copy()
        suspect[36:, 42:] = False
        outside = cover & ~panel
        for k in range(4):
            rotate = lambda a: np.rot90(a, k)
            trimmed = deep._corner_exterior(rotate(measured), rotate(cover),
                                             rotate(cover), rotate(suspect))
            np.testing.assert_array_equal(trimmed, rotate(outside))
        one_edge = measured.copy()
        one_edge[55:, :84] = False
        self.assertFalse(deep._corner_exterior(one_edge, cover, cover, suspect).any())
        broken = measured.copy()
        broken[16:28, 85:158:2] = False
        self.assertFalse(deep._corner_exterior(broken, cover, cover, suspect).any())

    def test_cut_touching_a_crop_edge_has_no_confirmed_exterior(self):
        current = np.zeros((125, 200), bool)
        current[:90, 50:150] = True
        visible = np.zeros_like(current)
        visible[:90, 10:50] = True
        prior = np.zeros((*current.shape, 4), np.uint8)
        prior[22:90, 50:150, 3] = 255
        for k in range(4):
            report = {}
            trim = deep._overhang(np.rot90(visible, k), np.rot90(current, k),
                                  np.rot90(current, k), np.rot90(prior, k), report)
            self.assertFalse(trim.any())
            self.assertTrue(report['cropProtected'])

    def test_local_tone_uses_only_measured_pixels_preserving_inner_contrast(self):
        hole = np.zeros((80, 104), bool)
        hole[26:55, 27:78] = True
        photo = np.full((*hole.shape, 3), [178, 136, 75], np.uint8)
        photo[hole] = [22, 210, 5]
        photo[:12] = [30, 42, 18]
        proposal = photo.astype(np.float32)
        proposal[hole] = [148, 111, 65]
        proposal[34:43, 45:56] += 13.
        out, used = deep._surface_tone(photo, ~hole, hole, proposal)
        self.assertTrue(used)
        np.testing.assert_array_equal(out[~hole], proposal[~hole])
        self.assertGreater(out[40, 40, 0], proposal[40, 40, 0])
        np.testing.assert_allclose(out[40, 50] - out[40, 40], 13., atol=.0001)
        photo[hole] = 255
        again, _ = deep._surface_tone(photo, ~hole, hole, proposal)
        np.testing.assert_array_equal(out, again)

    def test_local_tone_rejects_one_sided_or_conflicting_support(self):
        hole = np.zeros((80, 104), bool)
        hole[26:55, 27:78] = True
        photo = np.full((*hole.shape, 3), 155, np.uint8)
        proposal = np.full(photo.shape, 130., np.float32)
        strip = np.zeros_like(hole)
        strip[:26, 35:69] = True
        self.assertFalse(deep._surface_tone(photo, strip, hole, proposal)[1])
        photo[:, 52:] = [88, 44, 38]
        self.assertFalse(deep._surface_tone(photo, ~hole, hole, proposal)[1])

    def test_distinct_materials_and_grey_shading(self):
        y, x = np.indices((120, 92))
        hidden = (y >= 31) & (y <= 87) & (x > 10) & (x < 79)
        for flip in [False, True]:
            hole = hidden.T if flip else hidden
            ramp = (np.clip(((y.T if flip else y) - 31) / 56., 0, 1)
                    .astype('f')[:, :, None])
            top = np.array([18, 100, 224], 'f')
            bottom = np.array([6, 9, 31], 'f')
            smooth = top + ramp * (bottom - top)
            image = np.where(ramp > .5, bottom, top)
            result, report = deep._separate(image, ~hole, hole, smooth, smooth)
            self.assertTrue(report['dual'])
            np.testing.assert_array_equal(result[~hole], smooth[~hole])
            self.assertLess(abs(result[hole] - image[hole]).mean(),
                            abs(smooth[hole] - image[hole]).mean())
            grey = np.repeat(18 + 200 * ramp, 3, axis=2)
            out, report = deep._separate(grey, ~hole, hole, grey, grey)
            self.assertFalse(report)
            np.testing.assert_array_equal(out, grey)

    def test_mask_for_saved_layer_is_identical_to_detected_conflicts(self):
        with patch('imaging.predict_patch', side_effect=[
                Image.new('RGB', (512, 512), 'red'), Image.new('RGB', (512, 512), 'cyan')]):
            out = texture_detail.refine(dict(self.data, deep=True, includeMask=True))
        meta = out['detail']
        mask = self.get(meta['maskId'])[:, :, 0] > 0
        self.assertGreater(meta['disputed'], 0)
        self.assertEqual(mask.sum(), meta['disputed'])
        self.assertFalse(mask[self.alpha == 0].any())
        np.testing.assert_array_equal(self.get(meta['mapId'])[mask, :3],
                                      np.tile([231, 55, 99], (mask.sum(), 1)))

    def test_repeated_baseline_does_not_invoke_extra_model(self):
        with patch('imaging.predict_patch') as predict:
            a = texture_detail.refine(self.data)
            b = texture_detail.refine(dict(self.data, deep=False))
            predict.assert_not_called()
        self.assertEqual(a, b)
        self.assertEqual(a['detail']['kind'], 'single')

    def test_planar_gap_requires_opaque_cover_and_visible_sides(self):
        panel = np.zeros((102, 158), bool)
        panel[8:94, 10:148] = True
        cover = np.zeros_like(panel)
        cover[:50, 51:109] = True
        known, partial = panel & ~cover, panel & cover
        partial[:29] = False
        gap = deep._planar_gap(known, partial, cover.astype('uint8') * 255)
        self.assertTrue(gap.any())
        self.assertFalse((gap & (~panel | ~cover | partial | known)).any())
        self.assertFalse(deep._planar_gap(known, partial, cover * 254).any())
        # A visible channel connecting to the outside is not a missing face.
        open_notch = cover.copy()
        open_notch[:19] = False
        self.assertFalse(deep._planar_gap(known, partial, open_notch * 255).any())
        # A ring with a genuine through-hole must not become a solid plate.
        rim = known.copy()
        rim[8:13, 51:109] = True
        inset = cover.copy()
        inset[:13] = False
        self.assertFalse(deep._planar_gap(rim, partial, inset * 255).any())

    def test_narrow_lighting_shift_is_limited_without_flattening_detail(self):
        patch = np.zeros((96, 120), bool)
        patch[5:19, 18:98] = True
        baseline = np.full((*patch.shape, 3), 140, dtype='f')
        changed = baseline.copy()
        changed[patch] -= 35
        changed[7:11, 25:35] += 12
        result, limited = deep._small_shift(baseline, changed, patch)
        self.assertTrue(limited)
        self.assertGreater(np.ptp(result[patch]), 0.)
        self.assertLessEqual(np.abs(np.mean(result[patch]-baseline[patch])), 4.01)
        np.testing.assert_array_equal(baseline[~patch], result[~patch])
        untouched, limited = deep._small_shift(baseline, changed, ~patch)
        self.assertFalse(limited)
        self.assertIs(untouched, changed)

    def test_corner_windows_cover_the_whole_gap(self):
        for h, w in [(81, 20), (20, 81), (892, 232), (600, 720), (9, 5)]:
            for row, col in [(0, 0), (h-5, w-5), (h//3, w//3)]:
                hole = np.zeros((h, w), bool)
                hole[row:row+6, col:col+6] = True
                x, y, side = deep._window(hole)
                ys, xs = np.where(hole)
                self.assertTrue(x <= xs.min() <= xs.max() < x + side)
                self.assertTrue(y <= ys.min() <= ys.max() < y + side)


if __name__ == '__main__':
    unittest.main()
