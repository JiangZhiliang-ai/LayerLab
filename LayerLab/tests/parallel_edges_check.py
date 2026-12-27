"""Run with PYTHONPATH=LayerLab python -m unittest discover -s LayerLab/tests -p parallel_edges_check.py"""
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

import imaging
from parallel_edges import detect, refine


def scene(bands=2, start=75, turns=0):
    """Partially hide the ends of flat surfaces. Blur only the predicted ends."""
    truth = np.full((142, 164), 138, np.uint8)
    for n in range(bands):
        truth[36 + 20*n:56 + 20*n, start:] = 34 if n % 2 else 238
    gate = np.zeros_like(truth)
    gate[23:116, 45:104] = 255
    source = np.where(gate, 90, truth).astype('uint8')
    blurred = ndi.gaussian_filter1d(truth, 5, axis=1)
    guess = np.where(gate, blurred, truth)
    return tuple(Image.fromarray(np.rot90(a, turns)).convert(mode) for a, mode in
                 zip((truth, source, gate, guess), ('RGBA', 'RGBA', 'L', 'RGBA')))


class ParallelEdges(unittest.TestCase):
    def test_ends_in_all_directions(self):
        for turns in range(4):
            with self.subTest(turns=turns):
                truth, source, gate, guess = scene(turns=turns)
                run = detect(source, gate, 0, guess)
                self.assertIsNotNone(run)
                result = refine(source, guess.copy(), run)
                roi = np.asarray(gate) > 0
                def error(im):
                    return np.abs(np.asarray(im, float) - np.asarray(truth))[roi].mean()
                self.assertLess(error(result), error(guess))
                np.testing.assert_array_equal(np.asarray(result)[~roi], np.asarray(guess)[~roi])
                np.testing.assert_array_equal(result.getchannel('A'), guess.getchannel('A'))

    def test_uncertain_edges_are_ignored(self):
        for args in (dict(bands=0), dict(bands=1), dict(bands=3), dict(start=0)):
            with self.subTest(args=args):
                _, source, gate, guess = scene(**args)
                self.assertIsNone(detect(source, gate, 0, guess))
        _, source, gate, guess = scene()
        source.putpixel((105, 52), (0, 0, 0, 0))
        self.assertIsNone(detect(source, gate, 0, guess))

    def test_single_pass_uses_tighter_context_only_for_terminating_edges(self):
        _, source, gate, guess = scene()
        full = Image.new('RGBA', (600, 450), 'gray')
        full.paste(source, (180, 125))
        mask = Image.new('L', full.size)
        mask.paste(gate, (180, 125))
        regular = full.copy()
        regular.paste(guess, (180, 125))
        with patch.object(imaging, '_patch', return_value=regular.copy()) as model:
            result = imaging.fill(full, mask, 0, engine='auto')
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.kwargs['context'], round(3.5 * 93))
        outside = np.asarray(mask) == 0
        np.testing.assert_array_equal(np.asarray(result)[outside], np.asarray(regular)[outside])
        self.assertFalse(np.array_equal(result, regular))

        # Spines continuing on the opposite side need the original context.
        _, source, gate, guess = scene(start=0)
        full.paste(source, (180, 125))
        regular.paste(guess, (180, 125))
        with patch.object(imaging, '_patch', return_value=regular.copy()) as model:
            result = imaging.fill(full, mask, 0, engine='auto')
        self.assertEqual(model.call_count, 1)
        self.assertIsNone(model.call_args.kwargs['context'])
        np.testing.assert_array_equal(result, regular)

    def test_sharp_predictions_and_through_edges_stay_intact(self):
        for turns in range(4):
            for blur in (0, 1):
                truth, source, gate, _ = scene(turns=turns)
                guess = (Image.fromarray(ndi.gaussian_filter1d(np.asarray(truth), blur, axis=1-turns%2))
                         if blur else truth)
                self.assertIsNone(detect(source, gate, 0, guess))
            # Simulate a prediction that incorrectly ends a continuous band.
            _, source, gate, _ = scene(start=0, turns=turns)
            _, _, _, stop = scene(turns=turns)
            guess = Image.composite(stop, source, gate)
            self.assertIsNone(detect(source, gate, 0, guess))

    def test_reflected_padding_does_not_resubmit_the_same_tile(self):
        source = Image.new('RGBA', (123, 621), 'gray')
        gate = Image.new('L', source.size)
        gate.paste(255, (0, 0, 41, 185))
        with patch.object(imaging, 'predict_patch', return_value=Image.new('RGB', (512, 512), 'white')) as model:
            result = imaging.fill(source, gate, 0, engine='auto')
        self.assertEqual(model.call_count, 1)
        self.assertEqual(result.getpixel((20, 55)), (255, 255, 255, 255))
        self.assertEqual(result.getpixel((43, 55)), source.getpixel((43, 55)))

    def test_resizing_never_replaces_pixels_beyond_margin(self):
        source = Image.new('RGBA', (800, 700), 'gray')
        gate = Image.new('L', source.size)
        gate.paste(255, (155, 120, 645, 580))
        with patch.object(imaging, 'predict_patch', return_value=Image.new('RGB', (512, 512), 'white')):
            result = imaging.fill(source, gate, 10, engine='auto')
        outside = ndi.maximum_filter(np.asarray(gate), size=21) == 0
        np.testing.assert_array_equal(np.asarray(result)[outside], np.asarray(source)[outside])
        self.assertEqual(result.getpixel((400, 300)), (255, 255, 255, 255))

    def test_empty_and_tiny_selections(self):
        _, source, gate, guess = scene()
        gate = Image.new('L', source.size)
        with self.assertRaises(ValueError):
            imaging.fill(source, gate, engine='auto')
        gate.putpixel((0, 0), 255)
        with patch.object(imaging, '_patch', return_value=guess) as model:
            self.assertIs(imaging.fill(source, gate, engine='auto'), guess)
            self.assertEqual(model.call_count, 1)


if __name__ == '__main__':
    unittest.main()
