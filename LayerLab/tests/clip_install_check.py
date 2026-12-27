"""Check the two supported CLIP directory layouts without fetching weights."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import hashlib
import json

import discover


class ClipInstallTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.name = 'vision_model_quantized.onnx'
        self.model = b'test model'
        self.digest = hashlib.sha256(self.model).hexdigest()

    def test_hub_and_flat_layouts(self):
        (self.root/'onnx').mkdir()
        download = self.root/'onnx'/self.name
        download.write_bytes(self.model)
        with patch.dict(discover._CLIP_SHA256, vision=self.digest):
            self.assertEqual(discover._clip_path(self.root, 'vision'), download)
            flat = download.rename(self.root/self.name)
            self.assertEqual(discover._clip_path(self.root, 'vision'), flat)

    def test_absent_or_changed_file(self):
        with self.assertRaisesRegex(ValueError, '缺少'):
            discover._clip_path(self.root, 'vision')
        (self.root/self.name).write_bytes(self.model)
        with self.assertRaisesRegex(ValueError, '校验失败'):
            discover._clip_path(self.root, 'vision')

    def test_older_explicit_revision_checks_both_name_and_hash(self):
        file = self.root/self.name
        file.write_bytes(self.model)
        entry = dict(rfilename='onnx/'+self.name, lfs=dict(sha256=self.digest))
        meta = self.root/'source.json'
        meta.write_text(json.dumps(dict(siblings=[entry])))
        self.assertEqual(discover._clip_path(self.root, 'vision'), file)
        file.write_bytes(self.model+b'changed')
        with self.assertRaisesRegex(ValueError, '校验失败'):
            discover._clip_path(self.root, 'vision')


if __name__ == '__main__':
    main()
