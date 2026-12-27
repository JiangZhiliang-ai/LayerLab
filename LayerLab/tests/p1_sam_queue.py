"""Regression for SAM object choices and reloads. No model, server or user storage.

Run: python3 LayerLab/tests/p1_sam_queue.py
"""
from hashlib import sha256
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from p1_queue_ui import Studio, URL, WEB, fields, uid, until


# Skip one original entirely, and select different candidates on the rest.
PICKS = {0: [1], 2: [0, 2], 3: [2]}


class SamStudio(Studio):
    def __init__(self, pause):
        super().__init__('sam')
        self.sources.append(dict(id=uid(), asset=uid(), name='图片 4',
                                 src='/source/3.png', x=720, y=0, w=220, h=165))
        self.pause = list(pause)
        self.scanned = []
        self.extracted = []
        self.assets = {}

    def route(self, route):
        req = route.request
        path = urlsplit(req.url).path
        if path.startswith('/source/'):
            number = int(path.split('/')[-1].split('.')[0]) + 1
            return route.fulfill(path=WEB / f'sample/layer_{number:02}.png')
        if path == '/precision/api/upload':
            # Re-uploading the same original after navigation yields the same ID.
            return route.fulfill(json={'source': sha256(req.post_data_buffer).hexdigest()})
        if path == '/precision/api/scan':
            key = req.post_data_json['src']
            self.scanned.append(key)
            return route.fulfill(json=[dict(name=f'候选 {i}', checked=(i == 0), thumb=f'{i+1}')
                                       for i in range(3)])
        if path == '/precision/api/batch':
            data = req.post_data_json
            index = list(PICKS)[self.scanned.index(data['src'])]
            choices = data['indices']
            self.extracted.append((index, choices))
            if self.pause and index == self.pause[0]:
                self.pause.pop(0)
                self.delayed.append(route)
                return
            front = [dict(id=str(i+1), x=0, y=0, name=f'候选 {i}') for i in reversed(choices)]
            return route.fulfill(json=dict(front=front, back=dict(id='6')))
        if path.startswith('/precision/asset/'):
            return route.fulfill(path=WEB / f"sample/layer_0{path.split('/')[-1]}.png")
        if path == '/studio/assets' and req.method == 'POST':
            key = uid()
            self.assets[key] = fields(req)['image']
            return route.fulfill(json=dict(id=key, url='/studio/assets/'+key, width=576, height=416))
        if path.startswith('/studio/assets/'):
            return route.fulfill(body=self.assets[path.split('/')[-1]], content_type='image/png')
        return super().route(route)

    def verify(self):
        assert not self.errors and not self.posts, (self.errors, self.posts)
        assert len(self.scanned) == len(set(self.scanned)) == len(PICKS)
        assert len(self.objects) == len(self.sources) + sum(map(len, PICKS.values()))
        for i, source in enumerate(self.sources):
            group = [o for o in self.objects if o.get('sourceGroup') == source['id']]
            original = next(o for o in self.objects if o['id'] == source['id'])
            if i not in PICKS:
                assert not group and original['src'] == source['src'] and not original.get('crop')
                continue
            assert original['base'] and original in group
            assert all(o['originalSrc'] == source['src'] for o in group)
            assert len(group) == len(PICKS[i])+1
            assert {o['name'] for o in group if not o['base']} == {f'候选 {x}' for x in PICKS[i]}
            for obj in group:
                number = 6 if obj['base'] else 1+int(obj['name'].split()[-1])
                assert self.assets[obj['asset']] == (WEB / f'sample/layer_{number:02}.png').read_bytes()


def run(browser, pauses):
    s = SamStudio(pauses)
    ctx = browser.new_context(viewport=dict(width=1280, height=820), service_workers='block')
    ctx.route('**/*', s.route)
    ctx.route_web_socket('**/*', lambda ws: None)
    page = ctx.new_page()
    page.set_default_timeout(7000)
    page.on('pageerror', lambda exc: s.errors.append(str(exc)))
    page.on('dialog', lambda dialog: dialog.accept())
    try:
        page.goto(URL+'/?canvas='+s.canvas['id'])
        page.click('#precision-step')
        page.click('#r-multi')
        page.click('#photos-objects')
        page.click('#photos-all')
        rows = page.locator('#photos-list article')
        assert rows.count() == len(s.sources)
        rows.nth(1).locator('label input').first.uncheck()
        page.click('#photos-scan')
        page.wait_for_selector('#split-tasks:not(.running)')
        page.click('#split-tasks')
        assert len(set(s.scanned)) == len(PICKS)
        assert rows.nth(1).locator('div input').count() == 0
        for i, indices in PICKS.items():
            choices = rows.nth(i).locator('div input')
            assert choices.count() == 3
            for j in range(3):
                choices.nth(j).set_checked(j in indices)
        page.click('#photos-run')
        for i in pauses:
            until(page, lambda: bool(s.delayed))
            assert s.extracted[-1] == (i, PICKS[i])
            assert {o['sourceGroup'] for o in s.objects if o.get('base')} == {
                s.sources[j]['id'] for j in PICKS if j < i}
            held = s.delayed.pop()
            page.reload()
            held.abort()
        page.wait_for_selector('#split-tasks:not(.running)')
        until(page, lambda: len(s.objects) == len(s.sources)+sum(map(len, PICKS.values())))
        s.verify()
        # Only the interrupted requests may repeat. Completed sources stay intact.
        expected = [(i, choices) for i, choices in PICKS.items()
                    for _ in range(1 + pauses.count(i))]
        assert s.extracted == expected
        page.reload()
        page.wait_for_selector('#canvas-button:enabled')
        page.wait_for_timeout(2000)
        s.verify()
        assert s.extracted == expected
        assert len(s.assets) == sum(len(v)+1 for v in PICKS.values())
        print('PASS SAM', pauses, s.extracted, len(s.objects), 'saved objects')
    except Exception:
        print('Failure', pauses, s.errors, s.scanned, s.extracted, len(s.objects),
              page.locator('#photos-state').text_content(), page.locator('#photos-list').text_content())
        raise
    finally:
        ctx.close()


if __name__ == '__main__':
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(headless=True)
        for pause in [[0], [2], [0, 2]]:
            run(chrome, pause)
        chrome.close()
