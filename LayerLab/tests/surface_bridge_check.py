"""Geometry and pixel invariants for optional rear surface continuation."""
import unittest
import numpy as np
from PIL import Image
from surface_bridge import reconstruct, _stem, _close_leaks, _span


class Bridges(unittest.TestCase):
    def setUp(self):
        self.visible=np.zeros((180,232),bool)
        self.visible[19:161,8:47]=True
        self.visible[56:124,47:84]=True
        self.visible[56:57,189:195]=True
        self.visible[123:124,189:195]=True
        self.cover=np.zeros_like(self.visible)
        self.cover[40:150,84:195]=True
        self.cover &= ~self.visible
        self.hidden=np.zeros_like(self.visible)
        self.hidden[56:124,84:150]=True
        self.hidden[56:86,150:189]=True
        self.colours=np.full((*self.visible.shape,3),180,np.uint8)
        self.colours[self.hidden]=30
        self.rgb=np.full_like(self.colours,180)
        self.rgb[self.cover]=[230,0,90]

    def run_bridge(self,v=None,hidden=None,transform=lambda x:x):
        rgb,vis,h,c,p=map(transform,(self.rgb,self.visible if v is None else v,
                         self.hidden if hidden is None else hidden,self.cover,self.colours))
        out,mask,meta=reconstruct(Image.fromarray(rgb),vis,h,c,Image.fromarray(p),
                                  vis|h,Image.fromarray(p))
        pixels=np.asarray(out)
        np.testing.assert_array_equal(pixels[~mask],p[~mask])
        self.assertFalse((~h&mask&~c).any())
        return pixels,mask,meta

    def test_two_tips_and_material(self):
        p,m,d=self.run_bridge()
        self.assertTrue(d['tips'])
        self.assertTrue(m[105,175])
        self.assertFalse((m&self.visible).any())
        self.assertGreater(p[105,175,1],160)
        np.testing.assert_array_equal(p,self.run_bridge()[0])
        for op in (lambda x:x.swapaxes(0,1),lambda x:x[:,::-1]):
            q,s,meta=self.run_bridge(transform=op)
            np.testing.assert_array_equal(s,op(m))
            np.testing.assert_array_equal(q,op(p))

    def test_no_invention_from_one_tip(self):
        v=self.visible.copy()
        v[123,189:]=False
        self.assertIsNone(_stem(self.rgb,v,self.hidden,self.cover,self.colours))
        self.assertEqual(self.run_bridge(v=v)[2]['changed'],0)

    def test_small_occlusions_are_untouched(self):
        m=np.zeros_like(self.visible)
        m[60:90,90:94]=True
        p,mask,meta=self.run_bridge(hidden=m)
        np.testing.assert_array_equal(p,self.colours)
        np.testing.assert_array_equal(mask,m)
        self.assertEqual(meta['changed'],0)

    def test_real_hole_and_pinhole(self):
        full=np.zeros_like(self.visible)
        full[10:170,10:205]=True
        ref=full.copy()
        full[79:86,91:99]=False
        full[101:147,150:180]=False
        holes=_close_leaks(full,full&False,self.cover,ref)
        self.assertEqual(holes.sum(),56)
        self.assertFalse(_close_leaks(full,full&False,self.cover,full).any())

    def test_tapered_surfaces(self):
        y,x=np.indices(self.visible.shape)
        edge=30+63*(1-np.clip((x-50)/122,0,1))**2
        surface=(y>=edge)&(y<160)&(x>8)&(x<223)
        a=surface&(x<50)
        b=surface&(x>172)
        cover=(x>=50)&(x<=172)
        hidden=surface&cover
        hidden &= (y>edge+6)
        pixels,mask,meta=_span(self.rgb.astype(float),a|b,hidden,cover,
                               self.colours.astype(float),a,b)
        self.assertTrue(meta.get('taper'),meta)
        self.assertFalse((mask&~cover).any())
        self.assertTrue(np.isfinite(pixels).all())
        np.testing.assert_array_equal(pixels[~mask],self.colours[~mask])

if __name__=='__main__':
    unittest.main()
