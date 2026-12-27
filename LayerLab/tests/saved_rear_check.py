"""Regression tests for completing a saved cutout without repainting the stack."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

import numpy as np
from PIL import Image
import saved_rear as saved
import workspace


class SavedRearTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        backing = patch.object(workspace, 'STORE', Path(temp.name))
        backing.start()
        self.addCleanup(backing.stop)
        self.raw = np.random.default_rng(7).integers(0, 256, (86, 132, 4), np.uint8)
        self.raw[:,:,3] = 255
        self.source = saved.store(Image.fromarray(self.raw))
        self.front = self.raw[8:75,40:70].copy()
        self.front[:,:2,3] = 110
        self.visible = np.zeros(self.raw.shape[:2],bool)
        self.visible[25:50,20:40] = True
        self.visible[25:50,70:90] = True
        # Padded cutout with a translucent fringe. Both items were dragged.
        self.rear = self.raw[21:55,15:95].copy()
        self.rear[:,:,3] = 255*self.visible[21:55,15:95].astype('uint8')
        self.rear[4:29,24,3] = 176
        self.data = dict(src=self.source,
                         rear=dict(x=-500,y=43,id=saved.store(Image.fromarray(self.rear))),
                         front=dict(x=60,y=80,id=saved.store(Image.fromarray(self.front))))
        self.candidate = dict(x=20,y=25,combined=750,pcNet={'order':'normal'},
                              id=saved.store(Image.new('RGBA',(70,25),'red')),
                              visibleRef=saved.store(Image.fromarray(self.visible).convert('L')))

    def test_dragged_both(self):
        self.assertEqual((15,21),saved._locate(self.raw,self.rear,(-500,43)))
        self.assertEqual((40,8),saved._locate(self.raw,self.front,(60,80)))

    def test_changed_pixels(self):
        self.front[:,:,:3] = 12
        with self.assertRaises(ValueError):
            saved._locate(self.raw,self.front,(40,8))

    def test_pair_rank_ignores_dragged_position_and_missing_layer(self):
        unrelated = dict(x=40,y=8,id=saved.store(Image.fromarray(self.raw[9:75,102:128])))
        items=[unrelated,self.data['rear'],None,self.data['front']]
        pairs=saved.rank_pairs(dict(src=self.source,layers=items))
        self.assertEqual([(p['rear'],p['front']) for p in pairs],[(1,3)])

    def test_pair_limit(self):
        with self.assertRaises(ValueError):
            saved.rank_pairs(dict(src=self.source,layers=[self.data['rear']]*9))

    def test_prioritize_a_break_over_a_long_touching_edge(self):
        edge = dict(x=70,y=0,id=saved.store(Image.fromarray(self.raw[:,70:95])))
        # The foreground touches this object's long edge but only cuts
        # across the shorter separated pieces of the other rear object.
        items=[edge,self.data['rear'],self.data['front']]
        pairs=saved.rank_pairs(dict(src=self.source,layers=items))
        behind=[p for p in pairs if p['front']==2]
        self.assertEqual([p['rear'] for p in behind],[1,0])
        self.assertLess(behind[0]['contact'],behind[1]['contact'])

    def test_ambiguous_drag(self):
        tile = self.raw[8:28,40:60].copy()
        self.raw[58:78,88:108] = tile
        with self.assertRaisesRegex(ValueError,'唯一'):
            saved._locate(self.raw,tile,(-1,-1))

    def test_padding_alpha_and_offsets(self):
        with patch('precision_models.behind',return_value=self.candidate) as run, \
             patch('texture_detail.refine',side_effect=lambda d: d['layer']):
            r = saved.preview(self.data)
        self.assertEqual(run.call_args.args[1]['x'],40)
        self.assertEqual(run.call_args.args[2],[20,25,90,50])
        self.assertEqual((r['dx'],r['dy'],r['w'],r['h']),(0,0,80,34))
        self.assertEqual(r['added'],28*25)
        for k in ('id','joined'):
            with Image.open(saved.path(r[k])) as im:
                actual=np.array(im)
            a=self.rear[:,:,3]
            fixed=a>0 if k=='id' else a==255
            np.testing.assert_array_equal(actual[fixed],self.rear[fixed])
            self.assertTrue((actual[:,:,3]>=a).all())
            self.assertEqual(actual[10,26,3],0 if k=='id' else 255)
            self.assertEqual(actual[10,32].tolist(),[255,0,0,255])
            self.assertEqual(actual[3,32,3],0)

    def test_wrong_order(self):
        self.candidate['pcNet']['order']='reverse'
        with patch('precision_models.behind',return_value=self.candidate), \
             self.assertRaisesRegex(ValueError,'相反'):
            saved.preview(self.data)

    def test_other_object(self):
        self.candidate['visibleRef']=saved.store(Image.new('L',(132,86),255))
        with patch('precision_models.behind',return_value=self.candidate), \
             self.assertRaisesRegex(ValueError,'轮廓'):
            saved.preview(self.data)

    def test_no_contact(self):
        self.data['front']['id']=saved.store(Image.fromarray(self.raw[8:75,100:129]))
        with patch('precision_models.behind') as run, self.assertRaisesRegex(ValueError,'接触'):
            saved.preview(self.data)
        run.assert_not_called()

    def test_disconnected_island_and_partial_cover(self):
        candidate=np.full((86,132),255,dtype=np.uint8)
        cover=np.zeros_like(candidate)
        cover[25:50,40:70]=255
        cover[25:50,40:42]=190
        cover[65:80,75:90]=255
        joined=saved._join(self.visible,cover,candidate,self.visible.astype(np.uint8)*255)
        self.assertEqual(int(joined.sum()),28*25)

    def test_real_openings_survive_seam(self):
        alpha=self.visible.astype(np.uint8)*255
        extra=np.zeros_like(self.visible)
        extra[25:50,42:70]=True
        cand=np.full_like(alpha,255)
        cand[29:43,40:42]=0
        seam=saved._seam(self.visible,np.full_like(alpha,165),cand,alpha,extra)
        self.assertFalse(seam[29:43,40:42].any())
        self.assertTrue(seam[43:50,40:42].all())


if __name__=='__main__':
    main()
