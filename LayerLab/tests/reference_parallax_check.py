"""No weights or network required. Check the residual warp and its safety gates."""
import unittest

import numpy as np
from scipy import ndimage as ndi

from reference_parallax import measured_join, trim_extension, verified_warp


def identity(params, points):
    return points


class ParallaxTest(unittest.TestCase):
    def setUp(self):
        self.shape = (252, 302)
        y, x = np.indices(self.shape)
        self.measured = (y < 108) | (y > 146)
        self.distance = np.full(self.shape, 8., dtype='f')
        rng = np.random.default_rng(939)
        signal = ndi.gaussian_filter(rng.normal(size=self.shape), .85)
        gray = 125 + 33 * signal / signal.std()
        self.target = np.repeat(gray[:, :, None], 3, axis=2).astype('f')
        # Small residual motion over a surface at varying depths.
        self.offset = 2.3 * np.sin(y / 49.) + .48 * np.sin(x / 31.)
        self.other = np.repeat(ndi.map_coordinates(gray, (y, x - self.offset),
                                                   order=1)[:, :, None], 3, axis=2).astype('f')

    def match(self, other):
        return verified_warp(self.target, self.measured, other, self.distance, identity, None, 1.)

    def test_recovers_displacement_outside_training_blocks(self):
        warp, _, note = self.match(self.other)
        ys, xs = np.nonzero(self.measured)
        v, u = warp(None, (ys, xs))
        self.assertGreaterEqual(note['localMatches'], 24)
        self.assertLess(np.mean(abs(u-xs-self.offset[ys,xs])), .45)
        self.assertLess(np.mean(abs(v-ys)), .25)
        self.assertGreater(note['localCorrelation'], .88)

    def test_unknown_pixels_do_not_drive_alignment(self):
        points = np.nonzero(self.measured)
        a = self.match(self.other)[0](None, points)
        self.target[~self.measured] = 234
        b = self.match(self.other)[0](None, points)
        np.testing.assert_array_equal(a, b)

    def test_unrelated_donor_and_ambiguous_texture(self):
        self.assertIsNone(self.match(np.flip(self.other, 0)))
        self.assertIsNone(self.match(np.full_like(self.other, 149)))
        self.assertIsNone(self.match(self.target))
        self.measured[:] = False
        self.assertIsNone(self.match(self.other))

    def test_rejects_inconsistent_holdout(self):
        # Outside the local anchor selection, the supposed donor is different.
        y,x = np.indices(self.shape)
        checker = (y//20 + 2*(x//20)) % 5 == 0
        bad = self.other.copy()
        bad[checker] = 255-bad[checker]
        self.assertIsNone(self.match(bad))

    def test_thin_join_requires_source_and_both_sides(self):
        y,x = np.indices(self.shape)
        visible = (x<61) & (y>100)
        guide = (x>63) & (y>100)
        near = (x>=61) & (x<=63) & (y>=99) & (y<=107)
        def run(v, g, photo):
            return measured_join(near,v,g,identity,None,self.distance,1.,photo,
                                 self.target,np.zeros(3))
        linked = run(visible,guide,self.target)
        np.testing.assert_array_equal(linked,near)
        self.assertFalse(run(visible,guide,np.full_like(self.target, 255)).any())
        self.assertFalse(run(np.zeros_like(visible),guide,self.target).any())
        self.assertFalse(run(visible,np.zeros_like(guide),self.target).any())

    def test_overhang_does_not_shave_guides_or_open_internal_holes(self):
        y,x = np.indices(self.shape)
        visible = (y<51)
        hidden = (x>30) & (x<240) & (y>=51) & (y<195)
        hole = (x>70) & (x<96) & (y>90) & (y<120)
        guide = (x<49)
        outside = (x<68) | (x>218) | hole
        trim = trim_extension(visible,hidden,hidden,outside,guide)
        self.assertFalse((trim & (guide|visible|hole)).any())
        self.assertTrue(trim[80,231])

    def test_overhang_cannot_split_measured_regions(self):
        y,x = np.indices(self.shape)
        band = (x>30)&(x<230)
        visible = band & ((y<50)|(y>165))
        hidden = band & ~visible
        outside = (y>100)&(y<121)
        self.assertFalse(trim_extension(visible,hidden,hidden,outside,
                                        np.zeros_like(visible)).any())


if __name__ == '__main__':
    unittest.main()
