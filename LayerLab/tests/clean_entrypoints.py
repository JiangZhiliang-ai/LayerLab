"""Replay both /api/clean payloads without submitting a new job or editing a canvas.

Run from LayerLab: PYTHONPATH=. .venv/bin/python tests/clean_entrypoints.py
"""
from pathlib import Path
import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from PIL import Image, ImageDraw

import clean_layers
import collaboration
from server import run
import workspace


def check(job, **options):
    # Calls from automatic cleanup, manual cleanup and older saved canvases.
    return run('/api/clean', {'job': job, **options})


class CleanEntryPoints(unittest.TestCase):
    def test_no_detected_masks(self):
        # Independent of downloaded weights and local job history.
        with TemporaryDirectory() as folder:
            data = Path(folder)
            job = str(uuid4())
            output = data / 'output/ming' / job
            meta = data / 'user/studio-jobs' / (job + '.json')
            output.mkdir(parents=True)
            meta.parent.mkdir(parents=True)
            with (patch.object(workspace, 'STORE', data),
                  patch.object(clean_layers, 'DATA', data),
                  patch.object(collaboration, 'DATA', data)):
                ball = Image.new('RGBA', (96, 72))
                ImageDraw.Draw(ball).ellipse((16, 16, 40, 40), fill='orange')
                bg = Image.new('RGBA', ball.size, 'black')
                for i, layer in enumerate([ball, ball, bg]):
                    layer.save(output / f'layer_{i}.png')
                source = workspace.store(Image.alpha_composite(bg, ball))
                meta.write_text(json.dumps(dict(id=job, width=96, height=72, layers=3,
                    names=['one', 'two', 'background'], cooperation=dict(source=source, objects=[]))))
                manual = check(job, separateCopy=True, cooperation=False)
                auto = check(job, separateCopy=False, cooperation=True)
                self.assertEqual(manual, auto)
                self.assertEqual(manual, check(job, separateCopy=True))
                self.assertEqual(manual['removed'], [2])
                self.assertEqual([o['id'] for o in manual['images']],
                                 [workspace.store(ball), workspace.store(bg)])
                self.assertEqual(len(list(output.glob('layer_*.png'))), 3)

    def test_regular_job_keeps_old_checker(self):
        with TemporaryDirectory() as folder, patch.object(clean_layers,'DATA',Path(folder)):
            job = str(uuid4())
            meta = Path(folder)/'user/studio-jobs'/(job+'.json')
            meta.parent.mkdir(parents=True)
            meta.write_text(json.dumps(dict(id=job, layers=1)))
            for f in [Path(folder)/'input/studio'/(job+'.png'),
                      Path(folder)/'output/ming'/job/'layer_01.png']:
                f.parent.mkdir(parents=True)
                f.touch()
            self.assertEqual(check(job, cooperation=True), check(job, separateCopy=True))
            self.assertFalse(check(job)['applied'])

    @unittest.skipUnless((workspace.RESULTS/'新图实测/154651/job.json').exists(),
                         'real basketball fixture unavailable')
    def test_basketball_replay(self):
        job = json.loads((workspace.RESULTS/'新图实测/154651/job.json').read_text())['id']
        auto = check(job, separateCopy=False, cooperation=True)
        manual = check(job, separateCopy=True, cooperation=False)
        self.assertTrue(auto['applied'])
        self.assertEqual(len(auto['removed']), 1)
        self.assertEqual(len(auto['images']), 2)
        self.assertEqual(auto, manual)
        for image in manual['images']:
            with Image.open(workspace.path(image['id'])) as im:
                self.assertEqual(im.mode, 'RGBA')
                im.load()


if __name__ == '__main__':
    unittest.main(verbosity=2)
