"""Exercise crowded selections without weights or a running workbench."""
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

import detector
import discover
import instances


class SelectionCoverageTests(TestCase):
    def setUp(self):
        self.photo = SimpleNamespace(original=Image.new("RGBA", (160, 90), "white"))
        self.photo.rgb = self.photo.original.convert("RGB")
        self.depth = np.zeros((90, 160))
        self.objects = [self.item("人物" if i < 7 else "椅子", (20*i, 1, 20*i+16, 28),
                                  .65 - i*.05) for i in range(8)]
        self.near = self.item("前景遮挡物", (45, 27, 81, 61), .93)
        self.tail = [("椅子", self.near["box"])]
        self.addCleanup(discover.object_choices.cache_clear)
        self.addCleanup(instances.locate.cache_clear)

    def item(self, name, box, depth):
        x,y,r,b = box
        mask = np.zeros(self.depth.shape, dtype=bool)
        mask[y:b, x:r] = True
        return dict(name=name, mask=mask, box=box, z=depth)

    def test_detector_saves_only_confident_leftovers_without_more_predictions(self):
        entries = [("person", .99, row["box"]) for row in self.objects]
        entries += [("chair", .95, self.near["box"]), ("dog", .86, (32, 45, 56, 75))]
        self.photo.predict = Mock(side_effect=lambda box: (self.item("", box, 0)["mask"], 1))
        for editor in (False, True):
            self.photo.predict.reset_mock()
            tail = []
            with patch.object(detector, "detect", return_value=entries):
                rows = detector.subjects(self.photo, self.depth, 8, editor=editor, overflow=tail)
            self.assertEqual((len(rows), self.photo.predict.call_count), (8, 8))
            self.assertEqual(tail, self.tail if editor else [])

    def test_no_promotion_when_depth_geometry_or_category_disagrees(self):
        cases = [
            (dict(self.near, z=.51), self.tail),
            (self.near, [("椅子", (5, 1, 55, 21))]),
            (self.near, [("花瓶", self.near["box"])]),
            (self.item("前景遮挡物", (48, 33, 60, 49), .96), [("椅子", (48, 33, 60, 49))]),
        ]
        for candidate, tail in cases:
            with patch.object(instances, "foreground_blockers", return_value=[candidate]):
                self.assertIs(instances._reserve_front(self.photo, self.depth, self.objects, tail),
                              self.objects)

    def test_no_depth_or_ambiguous_existing_selections_are_unchanged(self):
        with patch.object(instances, "foreground_blockers") as infer:
            for depth, items, tail in [(None, self.objects, self.tail),
                                       (self.depth, self.objects, []),
                                       (self.depth, self.objects[:-1]+[self.objects[0]], self.tail)]:
                self.assertIs(instances._reserve_front(self.photo, depth, items, tail), items)
            infer.assert_not_called()

    def test_expanded_editor_retains_masks_and_checks_only_eight(self):
        def subjects(*args, overflow, **kwargs):
            overflow.extend(self.tail)
            return [item.copy() for item in self.objects]

        with patch("collaboration.depth_map", return_value=self.depth), \
             patch.object(detector, "subjects", side_effect=subjects), \
             patch.object(instances, "photo", return_value=self.photo), \
             patch.object(instances, "contextual_mask", side_effect=lambda p,m,o: m), \
             patch.object(instances, "foreground_blockers", return_value=[self.near]) as infer, \
             patch.object(discover, "photo", return_value=self.photo), \
             patch.object(discover, "scan", return_value=[]), \
             patch.object(discover, "store", side_effect=lambda im: np.asarray(im)):
            classic = discover.object_choices("crowded")
            self.assertEqual(len(classic), 8)
            infer.assert_not_called()
            rows = discover.object_choices("crowded", expanded=True)
            self.assertEqual(len(rows), 9)
            self.assertEqual([r["checked"] for r in rows], [True]*8 + [False])
            self.assertTrue(rows[0]["name"].startswith("椅子"))
            for old, new in zip(classic, rows[1:]):
                np.testing.assert_array_equal(old["instance"], new["instance"])
            self.assertTrue((np.sum([r["instance"] > 0 for r in rows], axis=0) <= 1).all())


if __name__ == "__main__":
    main()
