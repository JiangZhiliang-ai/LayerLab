"""Same-surface previews, resampling and historical layer alignment."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image

import saved_rear
import surface_swatch
import workspace


def store(arr):
    return workspace.store(Image.fromarray(arr))


class SwatchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        backing = patch.object(workspace,'STORE',Path(folder.name))
        backing.start()
        self.addCleanup(backing.stop)
        self.src = np.random.default_rng(117).integers(0,255,(95,96,4),dtype='uint8')
        self.src[:,:,3] = 255
        self.src[52:90,10:84,3] = 0
        self.src[51,:,3] = 127
        self.base = self.src.copy()
        self.base[51:90,10:84] = [87,73,55,255]
        self.box = [13,8,50,45]
        self.strict = self.base.copy()
        self.strict[51] = self.src[51]
        self.strict[52:54,10:84] = self.src[52:54,10:84]
        self.layer = dict(w=96,h=95,dx=0,dy=0,id=store(self.strict),joined=store(self.base))
        self.req = dict(rear=store(self.src),layer=self.layer,box=self.box)

    def test_adapted_swatch_and_alpha(self):
        new = surface_swatch.sample(self.src,self.base,self.box)
        valid = self.src[:,:,3]>0
        self.assertTrue(np.array_equal(new[valid],self.base[valid]))
        self.assertTrue(np.array_equal(new[:,:,3],self.base[:,:,3]))
        self.assertGreater(np.abs(new[~valid].astype('f')-self.base[~valid]).mean(),10.)
        half = surface_swatch.sample(self.src,self.base,self.box,strength=.5)
        expected = (new.astype('f')+self.base)/2
        self.assertLessEqual(np.abs(expected-half).max(),1)
        self.assertTrue(np.array_equal(self.base,surface_swatch.sample(self.src,self.base,self.box,strength=0)))

    def test_no_hidden_color_sampling(self):
        suggested = surface_swatch.suggest(self.src,self.src[:,:,3]==0)
        self.assertIsNotNone(suggested)
        a = surface_swatch.sample(self.src,self.base,suggested)
        f = self.src.copy()
        f[f[:,:,3]==0,:3] = [255,0,0]
        self.assertEqual(surface_swatch.suggest(f,f[:,:,3]==0),suggested)
        self.assertTrue(np.array_equal(a,surface_swatch.sample(f,self.base,suggested)))

    def test_print_is_optional_only_for_open_faded_surfaces(self):
        # Matching an enclosed hole to actual neighbours takes precedence
        # over reusing a decorative swatch.
        region = self.src[:,:,3]==0
        self.assertIsNone(surface_swatch.suggest(self.src,region,self.base))
        open_cut = self.src.copy()
        open_cut[85:,10:84,3] = 0
        gap = open_cut[:,:,3]==0
        filled = self.base.copy()
        filled[gap] = [63,54,45,255]
        self.assertIsNotNone(surface_swatch.suggest(open_cut,gap,filled))
        filled[gap,:3] = self.src[gap,:3]
        self.assertIsNone(surface_swatch.suggest(open_cut,gap,filled))

    def test_guard_invalid_inputs(self):
        for box in (None, [], [0,0,1,12], [10,0,120,13], [14,54,40,85],
                    [10,-1,48,33], [0,0,14,True], [1,4,25.6,50]):
            with self.subTest(box=box), self.assertRaises(ValueError):
                surface_swatch.sample(self.src,self.base,box)
        for strength in (1.01,float('nan'),True,'1',-3):
            with self.subTest(strength=strength), self.assertRaises(ValueError):
                surface_swatch.sample(self.src,self.base,self.box,strength=strength)
        flat = self.src.copy()
        flat[:,:,:3] = 64
        self.assertIsNone(surface_swatch.suggest(flat,flat[:,:,3]==0))
        with self.assertRaisesRegex(ValueError,'平滑'):
            surface_swatch.sample(flat,self.base,self.box)
        with self.assertRaisesRegex(ValueError,'未对齐'):
            surface_swatch.sample(flat,self.base[1:],self.box)

    def test_resampling_strict_and_joined_are_independent(self):
        r = saved_rear.resample(self.req)
        self.assertEqual(r,saved_rear.resample(self.req))
        self.assertNotEqual(r['id'],r['joined'])
        for kind,original in [('id',self.strict),('joined',self.base)]:
            with Image.open(workspace.path(r[kind])) as im:
                out = np.asarray(im)
                retain = (self.src[:,:,3]>0)|(original[:,:,3]==0)
                self.assertTrue(np.array_equal(out[retain],original[retain]))
                self.assertTrue(np.array_equal(out[:,:,3],original[:,:,3]))
                self.assertTrue(np.any(out!=original))

    def test_stale_layer_or_changed_seed_rejected(self):
        for override in [dict(w=-3),dict(dx=4),dict(h=100000),dict(dy=0.2),dict(id=self.layer['joined'])]:
            with self.subTest(override=override),self.assertRaises(ValueError):
                saved_rear.resample(dict(self.req,layer=dict(self.layer,**override)))
        wrong = self.src.copy()
        wrong[15,11,1] ^= 255
        with self.assertRaises(ValueError):
            saved_rear.resample(dict(self.req,rear=store(wrong)))

    def test_resume_after_move_and_expand(self):
        cover = np.zeros((145,160),'uint8')
        cover[81:120,40:114] = 255
        expanded = np.pad(self.base,((8,5),(6,12),(0,0)))
        self.assertEqual([6,8],saved_rear._resume(dict(id=store(expanded)),self.src,30,30,cover))
        changed = expanded.copy()
        changed[21,44,:3] ^= 255
        with self.assertRaises(ValueError):
            saved_rear._resume(dict(id=store(changed)),self.src,30,30,cover)
        with self.assertRaises(ValueError):
            saved_rear._resume(dict(id=store(expanded)),self.src,30,30,cover*0)

    def test_preview_cache_checks_layer_identity_and_bounds(self):
        self.addCleanup(saved_rear._previews.clear)
        req = dict(src=store(self.base),rear=dict(id=store(self.src)),materials=True)
        block = dict(id=store(self.strict),x=0,y=0)
        base = dict(id=store(self.base),visibleRef=store(self.src))
        with patch('precision_models.behind',return_value=base) as behind:
            _,token = saved_rear._segmentation(req,block,[1,1,45,25])
            _,reused = saved_rear._segmentation(dict(req,reuse=token),block,[1,1,45,25])
            self.assertEqual(token,reused)
            behind.assert_called_once()
            saved_rear._segmentation(dict(req,reuse=token),block,[1,2,45,25])
            saved_rear._segmentation(dict(req,reuse=token),dict(block,x=3),[1,1,45,25])
            saved_rear._segmentation(dict(req,reuse=token,rear=dict(id=block['id'])),block,[1,1,45,25])
            self.assertEqual(behind.call_count,4)
            for _ in range(9):
                saved_rear._segmentation(req,block,[1,1,45,25])
            self.assertEqual(len(saved_rear._previews),8)
            self.assertNotIn(token,saved_rear._previews)


if __name__=='__main__':
    unittest.main()
