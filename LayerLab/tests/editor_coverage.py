"""Regression cases for automatic object extraction. No weights or camera access."""
from unittest import TestCase, main
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
from PIL import Image

from detector import subjects
from discover import editor_masks
from instances import visible_masks


class EditorCoverageTests(TestCase):
    def region(self, left, right, y=12, b=78):
        m = np.zeros((100, 160), bool)
        m[y:b, left:right] = True
        return m

    def detect(self, entries, editor=True):
        pic = SimpleNamespace(rgb=Image.new('RGB', (160, 100)))
        def predict(box):
            return self.region(box[0], box[2], box[1], box[3]), 1
        pic.predict = predict
        with patch('detector.detect', return_value=entries):
            return subjects(pic, None, 8, editor=editor)

    def test_editor_categories_do_not_change_ming(self):
        entries = [('person', .999, [0, 0, 65, 87]), ('cup', .95, [73, 35, 101, 63])]
        self.assertEqual(self.detect(entries, False), [])
        self.assertEqual([x['name'] for x in self.detect(entries)], ['人物','杯子'])

    def test_marginal_scores_require_sufficient_footprint(self):
        entries = [('person', .99, [0, 0, 65, 87]), ('dog', .87, [82, 40, 141, 91])]
        self.assertEqual(self.detect(entries, False), [])
        self.assertEqual(len(self.detect(entries)), 2)
        for label, score, box in [('dog', .8, [82,40,141,91]),
                                  ('cup', .95, [14,12,41,52]),
                                  ('book', .83, [71,1,86,19])]:
            self.assertEqual(self.detect([entries[0], (label,score,box)]), [])

    def test_no_swapping_unrelated_regions(self):
        a,b = self.region(10,55), self.region(97,150)
        items = [dict(mask=m) for m in (a,b)]
        kept,masks = editor_masks(items)
        self.assertEqual(len(kept),2)
        self.assertTrue(all(np.array_equal(a,b) for a,b in zip(masks,visible_masks([a,b]))))

    def test_protect_smaller_object_and_do_not_mutate_cached_masks(self):
        big,small = self.region(1,111),self.region(101,133)
        before = big.copy()
        self.assertFalse(visible_masks([big,small]))
        _,masks = editor_masks([dict(mask=m) for m in (big,small)])
        self.assertTrue(np.array_equal(before,big))
        self.assertTrue(np.array_equal(masks[1],small))
        self.assertFalse((masks[0]&masks[1]).any())
        self.assertTrue(np.array_equal(masks[0]|masks[1],big|small))

    def test_bad_pair_does_not_remove_neighbours_or_leave_holes(self):
        a,b,c = self.region(2,55),self.region(40,98),self.region(112,146)
        rows,masks=editor_masks([dict(mask=m) for m in (a,b,c)])
        self.assertEqual(len(rows),2)
        self.assertTrue(np.array_equal(masks[0],a))
        self.assertTrue(np.array_equal(masks[1],c))
        self.assertEqual(editor_masks([dict(mask=m) for m in (a,b)]),([],[]))


    def test_expanded_does_not_mutate_classic_or_cached_lists(self):
        import server
        rows=[dict(name='tea',thumb='one',checked=True)]
        with patch.object(server,'object_choices',return_value=rows) as choices:
            a=server.run('/api/scan',dict(src='t',expanded=True))
            self.assertTrue(a[0]['expanded'])
            choices.assert_called_once_with('t',expanded=True)
            self.assertNotIn('expanded',rows[0])
            self.assertIs(server.run('/api/scan',dict(src='t')),rows)
            choices.assert_called_with('t',expanded=False)

    def test_restored_selection_refuses_mismatched_thumbnails(self):
        import discover, server
        d=dict(src='t',source='t',indices=[0],expected=['old'],expanded=True)
        with patch.object(discover,'object_choices',return_value=[dict(name='one',thumb='new',instance='mask')]) as choices:
            with self.assertRaisesRegex(ValueError,'物件列表已变化'):
                server.run('/api/batch',d)
            choices.assert_called_once_with('t',expanded=True)
            with patch.object(discover,'reuse_extraction',return_value='OK'):
                self.assertEqual(server.run('/api/batch',{**d,'expected':['new']}),'OK')
                self.assertEqual(server.run('/api/batch',dict(src='t',source='t',indices=[0])),'OK')
                choices.assert_called_with('t',expanded=False)


if __name__ == '__main__':
    main()
