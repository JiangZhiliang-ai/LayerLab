"""Checks for the optional rear-layer refinement. No model weights required."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import material_context
import reference_match
import texture_detail
import workspace


class DetailTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = patch.object(workspace, 'STORE', Path(tmp.name))
        store.start()
        self.addCleanup(store.stop)
        y,x = np.mgrid[:140,:164]
        self.full = ((x-80)/68)**2+((y-69)/59)**2 < 1
        self.alpha = np.where((y>=55)&(y<=82),255,np.where(y==54,72,0)).astype('uint8')
        self.visible = self.full & (self.alpha<128)
        self.rgb = np.stack([110+48*np.cos(x*.12),119+35*np.sin(y*.22),
                             55+45*np.cos(y*.09+x*.11)],2).astype('uint8')
        self.rgba = np.dstack((self.rgb,self.full.astype('uint8')*255))
        self.donor = self.put(self.rgba)
        self.data = self.fixture()

    @staticmethod
    def put(a):
        return workspace.store(Image.fromarray(a))

    @staticmethod
    def get(key):
        with Image.open(workspace.path(key)) as im:
            return np.array(im)

    def fixture(self, colour=(211,11,15), transparent=False):
        original = self.rgb.copy()
        original[self.alpha>0] = colour
        a = np.full(self.full.shape,255,'uint8')
        if transparent:
            a[20:31] = 145
        src = self.put(np.dstack((original,a)))
        matte = Image.new('RGB',(164,140),'white')
        matte.paste(Image.fromarray(original),mask=Image.fromarray(a))
        img = np.array(matte)
        img[~self.visible] = 111
        rear = self.put(np.dstack((img,np.where(self.full,a,0))))
        front = self.put(np.dstack((np.zeros_like(img),self.alpha)))
        return dict(src=src,front=dict(fromId=src,id=front,x=0,y=0),
                    layer=dict(id=rear,fromId=src,x=0,y=0,w=164,h=140,
                               visibleRef=self.put(self.visible.astype('uint8')*255),
                               detailFront=[front,0,0,None,None],
                               method='test',pairMode='restore'))

    def test_reference_keeps_visible_and_recovers_hidden(self):
        result=texture_detail.refine(dict(self.data,reference=self.donor))
        self.assertGreater(result['detail']['used'],2300)
        observed=self.visible&(self.alpha==0)
        output=self.get(result['id'])
        np.testing.assert_array_equal(output[observed],self.rgba[observed])
        zone=np.s_[61:76,36:115]
        self.assertLess(abs(output[zone][:,:,:3].astype(float)-self.rgb[zone]).mean(),3.)
        evidence=self.get(result['detail']['mapId'])
        self.assertNotEqual(result['id'],result['detail']['mapId'])
        self.assertTrue((evidence[zone][:,:,:3]==[20,193,165]).all())
        np.testing.assert_array_equal(output[:,:,3],evidence[:,:,3])

    def test_occluder_colour_cannot_seed_texture(self):
        for ref in (None,self.donor):
            a=texture_detail.refine(dict(self.data,reference=ref))
            b=texture_detail.refine(dict(self.fixture((19,190,249)),reference=ref))
            self.assertEqual(a['id'],b['id'])
            self.assertEqual(a['detail']['fringe'],int((self.full&(self.alpha==72)).sum()))

    def test_alpha_and_provenance(self):
        data=self.fixture(transparent=True)
        result=texture_detail.refine(data)
        original=self.get(data['layer']['id'])
        actual=self.get(result['id'])
        np.testing.assert_array_equal(actual[:,:,3],original[:,:,3])
        locked=self.visible&(self.alpha==0)
        np.testing.assert_array_equal(actual[locked],original[locked])
        self.assertTrue((actual[~self.full]==0).all())
        self.assertEqual(result['detail']['observed'],int(locked.sum()))

    def test_reference_hole_is_not_a_cut(self):
        partial=self.rgba.copy()
        partial[61:74,69:91,3]=0
        result=texture_detail.refine(dict(self.data,reference=self.put(partial)))
        self.assertEqual(self.get(result['id'])[67,79,3],255)
        self.assertTupleEqual(tuple(self.get(result['detail']['mapId'])[67,79,:3]),(242,151,59))

    def test_recovered_selection_uses_source_pixels_only(self):
        # A missed highlight outside the front mask is eligible only if the
        # original photo supports it. A similar nearby cutout is not evidence.
        missing = np.zeros_like(self.full)
        missing[30:40, 60:74] = True
        self.visible[missing] = False
        data = self.fixture()
        rear = self.get(data['layer']['id'])
        rear[missing] = 0
        data['layer']['id'] = self.put(rear)
        donor = self.rgba.copy()
        donor[missing, :3] += 3
        result = texture_detail.refine(dict(data, reference=self.put(donor)))
        self.assertEqual(result['detail']['measured'], int(missing.sum()))
        for key in (result['id'], result['detail']['mapId']):
            np.testing.assert_array_equal(self.get(key)[missing], self.rgba[missing])
        donor[missing, :3] = 255
        blocked = texture_detail.refine(dict(data, reference=self.put(donor)))
        self.assertEqual(blocked['detail']['measured'], 0)
        self.assertFalse(self.get(blocked['id'])[missing].any())

    def test_outline_checks_only_unobserved_thick_exterior(self):
        cover = np.zeros((160, 160), bool)
        cover[40:120] = True
        subject = np.zeros_like(cover)
        subject[10:146, 25:115] = True
        visible = subject & ~cover
        prediction = subject & cover
        hidden = prediction.copy()
        hidden[56:100, 115:136] = True   # unsupported exterior
        hidden[45:116, 23:25] = True    # fine edge stays
        hidden[90:120, 64:73] = False   # notch flanked on both sides
        trim, extra = material_context.reconcile(visible, hidden, cover, prediction)
        self.assertTrue(trim[72, 128])
        self.assertFalse(trim[:, :25].any())
        self.assertTrue(extra[100, 68])
        self.assertFalse(((extra | trim) & visible).any())
        # A markedly different prior cannot replace this preview.
        prediction[:, 50:] = False
        trim, extra = material_context.reconcile(visible, hidden, cover, prediction)
        self.assertFalse((trim | extra).any())

    def test_outline_cannot_split_a_connected_foreground(self):
        visible = np.zeros((140, 140), bool)
        visible[:20, 20:120] = visible[120:, 20:120] = True
        hidden = np.zeros_like(visible)
        hidden[20:120, 20:120] = True
        prior = hidden.copy()
        prior[60:79] = False
        trim, _ = material_context.reconcile(visible, hidden, ~visible, prior)
        self.assertFalse(trim.any())

    def test_stochastic_material_does_not_repeat_a_regular_tile(self):
        rng = np.random.default_rng(19)
        y,x = np.mgrid[:166,:188]
        image = (126 + rng.normal(0, 9, size=(166, 188, 3))).astype('f')
        hidden = (y >= 45) & (y < 118) & (x >= 10) & (x < 178)
        seed = image.copy()
        seed[hidden] = 126
        samples = []
        for _ in range(2):
            result = seed.copy()
            count = material_context._grain(image, ~hidden, hidden, result)
            self.assertGreater(count, 0.9*hidden.sum())
            np.testing.assert_array_equal(result[~hidden], seed[~hidden])
            samples.append(result)
        np.testing.assert_array_equal(*samples)
        area = samples[0][53:110, 20:163].mean(2)
        self.assertGreater(float(area.std()), 1.)
        for period in range(3, 11):
            for a in (area, area.T):
                score = np.corrcoef(a[period:].ravel(), a[:-period].ravel())[0, 1]
                self.assertLess(abs(score), .15)

    def test_linear_structure_requires_support_on_both_sides(self):
        y, x = np.mgrid[:164, :188]
        middle = (x >= 45) & (x < 147)
        def mono(value):
            return np.repeat(value[:, :, None], 3, axis=2).astype('f')
        parallel = mono(128 + 70*np.sin((y+x*.08)*.52))
        crossing = mono(128 + 70*np.sin((x-y*.08)*.52))
        grain = mono(np.random.default_rng(33).normal(95, 42, size=x.shape))
        check = material_context._aligned_structure
        self.assertTrue(check(parallel, ~middle, middle, parallel))
        self.assertFalse(check(parallel, ~middle, middle, crossing))
        self.assertFalse(check(grain, ~middle, middle, parallel))
        self.assertFalse(check(parallel, ~middle, middle, grain))
        self.assertFalse(check(grain, ~middle, middle, grain))

    def test_reference_does_not_create_a_disconnected_object(self):
        # Exercise the confirmation rule separately from image registration.
        full = np.zeros((80, 80), dtype=bool)
        full[9:60, 9:42] = True
        exposed = ~full
        exposed[15:30, 42:50] = False
        photo = np.full((80, 80, 4), 128, dtype='uint8')
        donor = np.full((80, 80, 3), 128, dtype='f')
        support = full.copy()
        support[15:51, 42:48] = True
        support[61:73, 60:72] = True
        added = reference_match._measured_misses(
            photo, exposed, full, donor, lambda p, xy: xy, None,
            reference_match._signed(support), 1., np.zeros(3))
        self.assertTrue(added[40, 44])
        self.assertFalse(added[61:, 60:].any())
        self.assertFalse(added[~exposed].any())

    def test_wrong_image_and_invalid_layer_rejected(self):
        wrong=self.rgba.copy()
        wrong[:,:,:3]=255-self.rgb
        for reference in (self.put(wrong),self.put(self.rgb),self.put(np.zeros_like(self.rgba)),self.data['src']):
            with self.assertRaises(ValueError):
                texture_detail.refine(dict(self.data,reference=reference))
        for override in (dict(x=-1),dict(x=0.1),dict(fromId='x'),dict(detail={}),
                         dict(pairMode='pc'),dict(w=1),dict(detailFront=[])):
            with self.assertRaises(ValueError):
                texture_detail.refine(dict(self.data,layer=dict(self.data['layer'],**override)))
        self.assertNotIn('detail',self.data['layer'])

    def test_affine_registration(self):
        shifted=np.roll(self.rgba,(5,-6),axis=(0,1))
        image=Image.fromarray(shifted).rotate(5.,resample=Image.Resampling.BILINEAR,expand=True)
        result=texture_detail.refine(dict(self.data,reference=workspace.store(image)))
        centre=np.s_[63:74,48:135]
        restored=self.get(result['id'])[centre][:,:,:3]
        self.assertLess(abs(restored.astype(float)-self.rgb[centre]).mean(),5)

    def test_incomplete_plane_and_outlier(self):
        mask=np.zeros((200,150),bool)
        mask[14:189,17:138]=True
        mask[160:,88:]=False
        mask[60,6:18]=True
        quad=reference_match._corners(mask)
        np.testing.assert_allclose(quad,[[14,17],[188,17],[14,137],[188,137]],atol=1)
        self.assertIsNone(reference_match._corners(self.full))

    def test_periodic_texture_and_flat_fallback(self):
        y,x=np.mgrid[:144,:144]
        wave=(np.sin(x*2*np.pi/14)+np.cos(y*2*np.pi/16))*20
        source=np.repeat((120.+wave)[:,:,None],3,axis=2).astype('f')
        hidden=(x>51)&(x<86)
        estimate=source.copy()
        estimate[hidden]=120
        out,count=texture_detail.single(source,~hidden,hidden,estimate)
        self.assertGreater(count,0)
        self.assertLess(abs(out[hidden]-source[hidden]).mean(),abs(estimate[hidden]-source[hidden]).mean())
        np.testing.assert_array_equal(out[~hidden],source[~hidden])
        flat=np.full_like(source,118)
        out,count=texture_detail.single(flat,~hidden,hidden,flat)
        np.testing.assert_allclose(out,flat,atol=.01)
        self.assertEqual(count,0)
        self.assertEqual(material_context.natural(flat,~hidden,hidden,flat,False),0)

    def test_thin_and_oversized_layers(self):
        with self.assertRaises(ValueError):
            texture_detail._layer_bounds(dict(x=0,y=0,w=2000,h=2000),(2000,2000))
        src=np.zeros((40,1,3),'f')
        m=np.zeros((40,1),bool)
        out,count=texture_detail.single(src,m,~m,src)
        self.assertEqual(count,0)
        np.testing.assert_array_equal(out,src)


if __name__=='__main__':
    unittest.main()
