"""Regression checks for occlusion and ghost handling. Run with PYTHONPATH=."""
from unittest import TestCase, main
from unittest.mock import patch

import numpy as np
from PIL import Image

import imaging
from instances import evaluate, visible_masks, residual, contextual_mask


class OcclusionChecks(TestCase):
    def setUp(self):
        y,x=np.indices((128,192))
        self.a=(x>=12)&(x<78)&(y>=24)&(y<110)
        self.b=(x>=94)&(x<168)&(y>=10)&(y<108)
        self.ref=np.stack([(x*11+y*3)%179,(x*13)%180,(y*9)%177],2).astype('uint8')
        self.plate=np.full((128,192,4),255,'uint8')

    def layer(self,m):
        rgba=np.dstack([self.ref, m.astype('uint8')*255])
        return (0,m,rgba)

    def test_front_owns_seam_once(self):
        rear=self.b.copy()
        rear[34:70,76:94]=True
        a,b=visible_masks([self.a,rear])
        self.assertFalse((a&b).any())
        self.assertTrue(np.array_equal(a|b,self.a|rear))
        self.assertTrue(np.array_equal(a,self.a))
        self.assertFalse(visible_masks([self.a,self.a.copy()]))

    def test_ignore_inconsistent_context_box(self):
        class Wrong:
            rgb=Image.fromarray(self.ref)
            def predict(_,box):
                return self.a|self.b,1
        self.assertIs(contextual_mask(Wrong(),self.a,self.b),self.a)

    def test_match_by_pixels_not_order(self):
        layers=[self.layer(self.b),self.layer(self.a)]
        self.assertIsNone(evaluate([self.a,self.b],layers,self.ref,self.plate))
        half=self.a.copy()
        half[60:]=False
        issue=evaluate([self.a,self.b],[self.layer(half),layers[0]],self.ref,self.plate)
        self.assertEqual(issue['fragmented'],[1])
        self.assertEqual(issue['backgroundCopies'],[])

    def test_protect_untracked_artwork(self):
        other=self.a.copy()
        other[0:17,100:180]=True
        layers=[self.layer(other), self.layer(self.a)]
        self.assertIsNone(evaluate([self.a,self.b],layers,self.ref,self.plate))

    def test_partial_copy_and_flat_background(self):
        plate=self.plate.copy()
        plate[24:58,12:46,:3]=self.ref[24:58,12:46]
        self.assertTrue(residual(self.ref,plate,self.a).any())
        self.assertFalse(residual(self.ref,plate,self.b).any())
        self.assertFalse(residual(plate[:,:,:3]*0,plate*0,self.a).any())
        self.assertFalse(residual(self.plate[:,:,:3],self.plate,self.a).any())

    def test_mask_is_reflected_with_source_on_all_four_edges(self):
        a=np.zeros((320,512),'uint8')
        a[:42,155:270]=255
        for rotation in range(4):
            mask=Image.fromarray(np.rot90(a,rotation))
            original=mask.convert('RGBA')
            def inspect(tile,hole):
                # A reflected subject must never become known context.
                self.assertTrue(np.array_equal(np.asarray(tile)[:,:,0], np.asarray(hole)))
                return tile
            with patch.object(imaging,'predict_patch',inspect):
                imaging.fill(original,mask,margin=0)

if __name__=='__main__':
    main(verbosity=2)
