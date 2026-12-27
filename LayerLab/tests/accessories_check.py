"""Guard rails for optional accessory separation. No model weights required."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from accessories import suggest, clean_rear, recover_visible, continue_edge, strap_mask


class AccessoryTests(unittest.TestCase):
    def test_attached_object_only(self):
        fg = np.zeros((256,256), bool)
        fg[10:230,50:180] = True
        def item(x):
            mask = np.zeros_like(fg)
            mask[50:90,x:x+40] = True
            return (.9,0,(x,50,x+40,90),mask,1600)
        pic = SimpleNamespace(rgb=Image.new("RGB",(512,256)))
        with patch("discover.shortlist",return_value=[item(89),item(210)]), \
             patch("discover.classify",return_value=[[("头盔",.29)]]) as classifier:
            box,name,_,mask = suggest(pic,fg)
            self.assertEqual(name,"头盔")
            self.assertEqual(len(classifier.call_args.args[1]),1)
            self.assertEqual(box,[175,47,261,93])
            self.assertEqual(mask.shape,(256,512))
            for label in [('手',.37),('头盔',.21)]:
                classifier.return_value=[[label]]
                with self.assertRaisesRegex(ValueError,"未识别"):
                    suggest(pic,fg)

    def test_tether_excludes_fingers_and_detached_marks(self):
        data = np.full((210,220,3),220,np.uint8)
        mask = np.zeros(data.shape[:2],bool)
        mask[20:120,50:150] = True
        data[115:158,84:88] = 17
        data[144:161,116:118] = 17
        trail = strap_mask(Image.fromarray(data),mask,np.zeros_like(mask))
        self.assertTrue(trail[130,85])
        self.assertFalse(trail[:,116:].any())
        hand = np.zeros_like(mask)
        hand[107:165,83:90] = True
        self.assertFalse(strap_mask(Image.fromarray(data),mask,hand).any())

    def test_recover_only_unchanged_exposed_pixels(self):
        visible = np.zeros((150,240),bool)
        visible[20:135,15:150] = True
        cover = np.zeros_like(visible)
        cover[40:111,159:180] = True
        rgb = Image.new('RGB',(240,150))
        ref = visible.copy()
        ref[55:100,148:173] = True
        accepted = recover_visible(visible,cover,ref,rgb,rgb)
        self.assertFalse((accepted&cover).any())
        self.assertTrue(accepted[80,155])
        changed = Image.new('RGB',rgb.size,'white')
        self.assertTrue(np.array_equal(recover_visible(visible,cover,ref,rgb,changed),visible))

    def test_ground_requires_external_support(self):
        fg = np.zeros((210,360),bool)
        fg[20:150,5:160] = fg[20:150,200:340] = True
        fg[100:162,177:182] = True
        cover = np.zeros_like(fg)
        cover[95:170,160:177] = cover[95:170,182:198] = True
        data = np.full((*fg.shape,3),30,np.uint8)
        data[140:162,177:182] = 230
        def run():
            im = Image.fromarray(data)
            return clean_rear(fg,np.zeros_like(fg),cover,fg,im,im)[0]
        self.assertTrue(run()[157,178])
        data[150:] = 230
        kept = run()
        self.assertFalse(kept[157,178])
        self.assertTrue(kept[125,178])

    def test_edge_cannot_recolour_measured_pixels(self):
        fg = np.zeros((150,300),bool)
        fg[35:132,10:115] = fg[35:132,183:290] = True
        cover = np.zeros_like(fg)
        cover[0:130,115:183] = True
        rgb = Image.new('RGB',(300,150),'red')
        original = Image.new('RGB',rgb.size,'blue')
        im,extra,n = continue_edge(fg,cover,cover,rgb,original)
        self.assertGreater(n,0)
        self.assertFalse((extra & fg).any())
        self.assertFalse(extra[:35].any())
        np.testing.assert_array_equal(np.asarray(im)[fg],np.asarray(original)[fg])

if __name__=='__main__':
    unittest.main()
