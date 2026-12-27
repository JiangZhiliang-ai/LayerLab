"""Invariants for source-size rebuilding and reusing exact selections."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
from PIL import Image
import discover
from instances import reconstruct
from imaging import Photo


class DetailTests(unittest.TestCase):
    def test_source_texture_and_alignment(self):
        yy, xx = np.indices((120, 160))
        checker = ((xx + yy) % 2 * 255).astype('uint8')
        pic = Photo(Image.fromarray(checker).convert('RGBA'))
        masks = [(xx >= x) & (xx < x+42) & (yy >= 20) & (yy < 100) for x in (12, 94)]
        items = [dict(name='物件', mask=m) for m in masks]
        low = np.asarray(pic.original.resize((80,60)))
        saved = []
        def save(im):
            saved.append(im)
            return len(saved)
        def extract(m, refine):
            cut = pic.original.copy()
            cut.putalpha(Image.fromarray(m).convert('L'))
            return cut,0,0,'test'
        with patch('instances.store',save), patch.object(pic,'extract',extract), \
             patch('instances.fill',side_effect=lambda im,*a,**kw:Image.new('RGBA',im.size,'white')):
            result=reconstruct(pic,items,[(0,masks[0][::2,::2],low)],low[:,:,:3],low)
        self.assertTrue(result['applied'])
        self.assertEqual([im.size for im in saved], [pic.original.size]*3)
        for m,layer in zip(masks,saved):
            self.assertTrue(np.array_equal(np.asarray(layer)[m,0],checker[m]))

    def test_reuse_is_scoped_to_photo(self):
        a,b=SimpleNamespace(),SimpleNamespace()
        with patch.object(discover,'_shortlist',return_value=[]) as run:
            discover.shortlist(a)
            discover.shortlist(a)
            discover.shortlist(b)
            self.assertEqual(run.call_count,2)

    def test_cache_protects_other_selections_and_neighbours(self):
        rows=[dict(instance='a',name='A'),dict(instance='b',name='B')]
        result=dict(front=[dict(id='cut')],back=dict(id='bg',covered='union'))
        discover._extracted.cache_clear()
        self.addCleanup(discover._extracted.cache_clear)
        with patch.object(discover,'extract_instances',return_value=result) as run, \
             patch.object(discover,'path') as path:
            def read(indices=(0,)):
                return discover.reuse_extraction('photo',rows,indices)
            read()['front'][0]['id']='edited'
            self.assertEqual(read()['front'][0]['id'],'cut')
            self.assertEqual(run.call_count,1)
            read([1])
            rows[1]['instance']='different'
            read()
            self.assertEqual(run.call_count,3)
            path.side_effect=ValueError('missing')
            read()
            self.assertEqual(run.call_count,4)


if __name__ == '__main__':
    unittest.main(verbosity=2)
