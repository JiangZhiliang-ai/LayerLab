"""Exercise repeated surface repair without loading network weights."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

import retouch
import surface_pattern
import workspace


def texture_scene():
    y,x = np.mgrid[:220,:260]
    gap = (x>=76) & (x<172) & (y>65) & (y<165)
    a = (x//14+y//11)%2*190+30
    truth = np.stack((a,245-a,a//2+60,np.full_like(a,255)),axis=2).astype('uint8')
    observed, prior = truth.copy(),truth.copy()
    observed[gap,:3] = [20,80,124]
    prior[gap,:3] = ndi.gaussian_filter(truth,(2,2,0))[gap,:3]
    return truth,observed,prior,gap


class PatternTests(unittest.TestCase):
    def test_regular_phase_and_locks(self):
        truth,src,old,hole = texture_scene()
        protected = np.zeros_like(hole)
        protected[105:115,15:93] = True
        out,info = surface_pattern.apply(src,old,hole,protected)
        self.assertGreater(info['changed'],1000)
        self.assertFalse(info['reviewOnly'])
        active = hole & ~protected
        self.assertTrue(np.array_equal(out[~active],old[~active]))
        self.assertTrue(np.array_equal(out[:,:,3],old[:,:,3]))
        def error(a):
            return np.abs(truth[active,:3].astype('f')-a[active,:3]).mean()
        self.assertLess(error(out),error(old)*.5)

    def test_unknown_colours_and_protected_colours_are_not_donors(self):
        _,src,old,hole = texture_scene()
        lock = np.zeros_like(hole)
        lock[:99,53:67] = True
        src[:15,:,3] = 0
        old[:15,:,3] = 0
        a,detail = surface_pattern.apply(src,old,hole,lock)
        self.assertTrue(detail)
        src[hole|lock|(src[:,:,3]==0),:3] = [243,109,29]
        b,again = surface_pattern.apply(src,old,hole,lock)
        self.assertEqual(detail,again)
        self.assertTrue(np.array_equal(a,b))

    def test_no_synthetic_texture_on_smooth_or_unmeasured_surface(self):
        _,src,old,hole = texture_scene()
        for mode in ('flat','empty','protected','too-small','unstructured'):
            frame,region,lock = src.copy(),hole.copy(),None
            if mode=='flat':
                frame[:,:,:3] = 110
            if mode=='empty':
                frame[:,:,3] = 8
            if mode=='protected':
                lock = np.ones_like(hole)
            if mode=='too-small':
                region[70:] = False
                region[:,:171] = False
            if mode=='unstructured':
                frame[:,:,:3] = np.random.default_rng(116).integers(0,256,frame[:,:,:3].shape)
            out,info = surface_pattern.apply(frame,old,region,lock)
            self.assertFalse(info,mode)
            self.assertTrue(np.array_equal(old,out),mode)

    def test_retouch_paths_and_candidate_order(self):
        truth,src,old,hole = texture_scene()
        with TemporaryDirectory() as tmp,patch.object(workspace,'STORE',Path(tmp)), \
             patch('object_patch.remove',return_value=Image.fromarray(old)), \
             patch('detail_repair.contours',side_effect=lambda a,b,c:(b,0)), \
             patch('detail_repair.texture',side_effect=lambda a,b,c,d:(b,0)), \
             patch('detail_repair.guide_curves',side_effect=lambda a,b,c,d:b), \
             patch('surface_pattern.apply') as propose:
            red = np.zeros_like(src)
            red[hole,0] = 255
            red[73:80,81:91,1] = 255
            red[92:106,120:134,2] = 255
            red[:,:,3] = 255
            data = dict(src=workspace.store(Image.fromarray(src)),mask=workspace.store(Image.fromarray(red)),
                        original=workspace.store(Image.fromarray(old)),detail=True)
            baseline = retouch.retouch(dict(data,pattern=False))['items'][-1]
            retouch.retouch(dict(data,guides=[[(1,1),(111,111)]]))
            propose.assert_not_called()
            for review in (True,False):
                propose.return_value = truth,dict(reviewOnly=review,changed=1)
                items = retouch.retouch(data)['items']
                self.assertEqual(len(items),2)
                self.assertEqual(baseline,items[-1] if review else items[0])
                prop = items[0] if review else items[-1]
                self.assertIn('同图纹理',prop['label'])
                protected = (red[:,:,1]>0)|(red[:,:,2]>0)
                self.assertTrue(np.array_equal(propose.call_args.args[3],protected))
                with Image.open(workspace.path(prop['id'])) as image:
                    locked,restore = red[:,:,1]>0,red[:,:,2]>0
                    self.assertTrue(np.array_equal(np.asarray(image)[locked],src[locked]))
                    self.assertTrue(np.array_equal(np.asarray(image)[restore],old[restore]))


if __name__=='__main__':
    unittest.main()
