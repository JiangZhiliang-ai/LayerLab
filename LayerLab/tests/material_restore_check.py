"""Model-free invariants for the texture and contact cleanup mode."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
from PIL import Image
import material_restore as repair
import precision_models


class Materials(unittest.TestCase):
    def setUp(self):
        self.rgb=np.full((220,250,3),190,np.uint8)
        self.mask=np.zeros((220,250),np.uint8)
        self.mask[30:130,60:180]=255

    def test_detached_dark_neighbour(self):
        self.rgb[155:169,45:210]=35
        out,count=repair.contact_mask(Image.fromarray(self.rgb),Image.fromarray(self.mask))
        self.assertEqual(count,0)
        np.testing.assert_array_equal(out,self.mask)

    def test_attached_shadow(self):
        self.rgb[130:144,64:170]=35
        self.rgb[155:170,10:31]=25
        out,count=repair.contact_mask(Image.fromarray(self.rgb),Image.fromarray(self.mask))
        self.assertGreater(count,0)
        self.assertEqual(out.getpixel((90,135)),255)
        self.assertEqual(out.getpixel((20,160)),0)

    def test_empty_and_tiny(self):
        for size in (0,10):
            a=self.mask[:size+40,:100]
            _,count=repair.contact_mask(Image.fromarray(self.rgb[:size+40,:100]),Image.fromarray(a))
            self.assertEqual(count,0)

    def test_switch_and_legacy(self):
        image=Image.fromarray(self.rgb).convert('RGBA')
        mask=Image.fromarray(self.mask)
        with patch('workspace.photo',return_value=SimpleNamespace(original=image)), \
             patch('precision_models.alpha_of',return_value=mask), patch('workspace.store'), \
             patch('workspace.coverage'),patch('imaging.fill',return_value=image), \
             patch('material_restore.contact_mask',return_value=(mask,5)) as contact, \
             patch('material_restore.finish_background',return_value=(image,{})) as finish:
            precision_models.remove_pair('x',{},dict(pairMode='hybrid'),8,False,'lama')
            finish.assert_not_called()
            precision_models.remove_pair('x',{},dict(pairMode='restore'),8,False,'lama',contact=False)
            contact.assert_not_called()
            precision_models.remove_pair('x',{},dict(pairMode='restore'),8,False,'lama')
            contact.assert_called_once()
            self.assertEqual(finish.call_count,2)

    def test_rear_known_pixels_locked(self):
        source=Image.fromarray(self.rgb)
        fg=self.mask>0
        hidden=np.zeros_like(fg)
        hidden[65:91,180:190]=True
        est=self.rgb.copy()
        est[hidden]=[30,60,45]
        out,mask,detail=repair.restore_rear(source,fg,hidden,hidden,Image.fromarray(est),hidden,source)
        self.assertGreater(detail['repainted'],0)
        self.assertFalse((mask&fg).any())
        np.testing.assert_array_equal(np.array(out)[~hidden],self.rgb[~hidden])

    def test_background_pixels_outside_unchanged(self):
        rand=np.random.default_rng(42).integers(50,113,self.rgb.shape,dtype=np.uint8)
        image=Image.fromarray(rand).convert('RGBA')
        filled=np.array(image)
        filled[self.mask>0,:3]=85
        filled[0,0,3]=0
        mask=Image.fromarray(self.mask)
        res,report=repair.finish_background(image,Image.fromarray(filled),mask,mask,5)
        self.assertGreater(report['texturePatches'],0)
        np.testing.assert_array_equal(np.array(res)[self.mask==0],filled[self.mask==0])
        np.testing.assert_array_equal(np.array(res)[:,:,3],filled[:,:,3])

    def test_large_hole_has_no_repeating_donors(self):
        image=Image.fromarray(np.random.default_rng(42).integers(
            20,200,self.rgb.shape,dtype=np.uint8)).convert('RGBA')
        mask=Image.new('L',image.size,0)
        mask.paste(255,(0,0,180,185))
        filled=Image.new('RGBA',image.size,(110,110,110,255))
        out,info=repair.finish_background(image,filled,mask,mask,5)
        self.assertEqual(info['texturePatches'],0)
        np.testing.assert_array_equal(out,filled)

    def test_unconfirmed_sliver_kept(self):
        cover=np.zeros_like(self.mask,bool)
        v=self.mask>0
        v[150:185,195:198]=True
        image=Image.fromarray(self.rgb)
        np.testing.assert_array_equal(repair.reject_slivers(v,cover,v,image,image),v)


if __name__=='__main__':
    unittest.main()
