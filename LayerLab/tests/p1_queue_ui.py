"""Exercise the real workbench JS in Chromium without a server or any user data.

Run: python3 LayerLab/tests/p1_queue_ui.py [corrupt|reload|stop|lost-response|mixed|early|retry ...]
"""
import re
import sys
import time
import traceback
from collections import Counter
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import sync_playwright


WEB = Path(__file__).resolve().parents[2] / 'app/web'
URL = 'http://127.0.0.1:17037'


def uid():
    return str(uuid4())


def fields(request):
    head = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    message = BytesParser(policy=policy.default).parsebytes(head + request.post_data_buffer)
    return {p.get_param('name', header='content-disposition'): p.get_content()
            for p in message.iter_parts()}


class Studio:
    """Replay PNG files from the standard demo. Only canvas revisions keep state."""

    def __init__(self, case):
        self.case = case
        self.sources = [dict(id=uid(), asset=uid(), name=f'图片 {i+1}',
                             src=f'/source/{i}.png', x=i*240, y=0, w=220, h=165)
                        for i in range(3)]
        self.canvas = dict(id=uid(), name='Queue test', revision=1,
                           document=dict(objects=self.sources, frames=[],
                                         settings=dict(count=2, resolution=512)))
        self.submitted = []
        self.options = []
        self.checks = []
        self.polls = Counter()
        self.bad_reads = 0
        self.pause_at = {'reload': 0, 'stop': 0, 'mixed': 1, 'early': 0}.get(case)
        self.delayed = []
        self.accepted = {}
        self.posts = []
        self.errors = []
        self.jobs = {}

    @property
    def objects(self):
        return self.canvas['document']['objects']

    def route(self, route):
        req = route.request
        path = urlsplit(req.url).path
        if path == '/precision/api/health' and req.method == 'GET':
            return route.fulfill(json=dict(app='LayerLab',version=3,detailMatte=False,
                                           segRefiner=False,pcNet=False))
        if path == '/studio/health':
            return route.fulfill(json=dict(device='mock', speeds=['exact', 'fast']))
        if path == '/studio/canvases':
            return route.fulfill(json=[self.canvas])
        if path == '/studio/canvases/' + self.canvas['id']:
            if req.method == 'PUT':
                data = req.post_data_json
                if self.case == 'early' and self.pause_at is not None:
                    if any(o.get('pending') for o in data['document']['objects']):
                        self.delayed.append(route)
                        return
                if data['revision'] != self.canvas['revision']:
                    self.errors.append('revision conflict')
                    return route.fulfill(status=409, json={'error': 'conflict'})
                self.canvas.update(data, revision=data['revision'] + 1)
            return route.fulfill(json=self.canvas)
        if path.startswith('/source/'):
            return route.fulfill(path=WEB / 'sample/layer_06.png')
        if path == '/studio/jobs' and req.method == 'POST':
            data = fields(req)
            asset = data['asset']
            index = [o['asset'] for o in self.sources].index(asset)
            self.posts.append(index)
            key = req.headers.get('x-layerlab-batch')
            if key:
                if not re.fullmatch('[0-9a-f]{32}', key):
                    self.errors.append('invalid batch key')
                    return route.fulfill(status=400, json={'error': 'invalid batch key'})
                if key in self.accepted:
                    # Match the server's idempotent acceptance of a second POST.
                    return route.fulfill(status=202, json=self.accepted[key])
            self.submitted.append(index)
            self.options.append(tuple(data.get(k) for k in
                                      ('layers', 'speed', 'resolution', 'cooperate', 'cleanup')))
            job = dict(id=uid(), state='queued', layers=2, cleanup='cleanup' in data)
            if 'cooperate' in data:
                job['cooperation'] = {'objects': [], 'layers': 2}
            self.jobs[job['id']] = index, job
            if key:
                self.accepted[key] = job
            if self.case == 'lost-response' and len(self.posts) == 1:
                # The job exists, but the tab is reloaded before its response arrives.
                self.delayed.append(route)
                return
            return route.fulfill(status=202, json=job)
        if path.startswith('/studio/jobs/'):
            index, job = self.jobs[path.split('/')[-1]]
            self.polls[index] += 1
            if index == self.pause_at:
                return route.fulfill(json=dict(job, state='running'))
            images = [dict(name=name, url=f'/outputs/{index}/{n}.png')
                      for n, name in enumerate(['前景', '背景'])]
            return route.fulfill(json=dict(job, state='done', images=images))
        if path == '/precision/api/clean':
            self.checks.append(req.post_data_json['job'])
            if self.case == 'enhance':
                return route.fulfill(json=dict(applied=True, message='检查完成',
                    images=[dict(name='损坏的结果',id='missing')]))
            return route.fulfill(json=dict(applied=False, message='无需修补'))
        if path == '/precision/asset/missing':
            return route.fulfill(status=404)
        if path.startswith('/outputs/'):
            if (self.case in ('corrupt', 'mixed', 'retry') and path == '/outputs/0/1.png'
                    and self.submitted.count(0) == 1):
                self.bad_reads += 1
                # HTTP 200 and PNG content type, but decoding must fail.
                return route.fulfill(body=b'\x89PNG\r\n\x1a\n', content_type='image/png')
            layer = '01' if path.endswith('/0.png') else '06'
            return route.fulfill(path=WEB / ('sample/layer_' + layer + '.png'))
        file = (WEB / (path.lstrip('/') or 'index.html')).resolve()
        if req.method == 'GET' and WEB in file.parents and file.is_file():
            return route.fulfill(path=file)
        self.errors.append(req.method + ' ' + path)
        return route.fulfill(status=404, json=dict(error='Unmocked request'))

    def summary(self):
        return dict(posts=self.posts, submitted=self.submitted, polls=dict(self.polls), bad_reads=self.bad_reads,
                    saved_layers=sum('job' in o for o in self.objects),
                    pending=sum('pending' in o for o in self.objects), errors=self.errors)


def until(page, check, timeout=12):
    end = time.monotonic() + timeout
    while not check() and time.monotonic() < end:
        page.wait_for_timeout(100)
    assert check(), 'Timed out waiting for ' + check.__name__


def run(browser, case):
    s = Studio(case)
    ctx = browser.new_context(viewport=dict(width=1280, height=820), service_workers='block')
    ctx.route('**/*', s.route)
    ctx.route_web_socket('**/*', lambda ws: None)
    page = ctx.new_page()
    page.set_default_timeout(6000)
    page.on('pageerror', lambda error: s.errors.append(str(error)))
    page.on('dialog', lambda dialog: dialog.accept())
    try:
        page.goto(URL + '/?canvas=' + s.canvas['id'])
        page.click('#precision-step')
        page.click('#r-multi')
        page.click('#photos-all')
        assert not page.is_checked('#photos-clean')
        page.click('#photos-cooperate' if case == 'reload' else '#photos-ming')
        if case == 'enhance':
            page.check('#photos-clean')
        page.select_option('#photos-speed', 'fast')
        page.select_option('#photos-resolution', '1024')
        page.click('#photos-run')
        if case in ('lost-response','early'):
            until(page, lambda: bool(s.delayed))
            assert not any(o.get('pending') for o in s.objects)
            s.pause_at = None
            page.reload()
            for route in s.delayed:
                route.abort()
        elif s.pause_at is not None:
            until(page, lambda: s.polls[s.pause_at] >= 1 and
                  any(o.get('pending') and s.jobs[o['pending']][0] == s.pause_at for o in s.objects))
            if case == 'stop':
                page.click('#split-tasks')
                page.click('#photos-stop')
            page.reload()
            until(page, lambda: page.is_enabled('#canvas-button'))
            s.pause_at = None

        wanted = {'corrupt': [1, 2], 'retry': [1, 2], 'mixed': [1, 2], 'reload': [0, 1, 2], 'enhance': [0, 1, 2],
                  'early': [0, 1, 2], 'lost-response': [0, 1, 2], 'stop': [0]}[case]
        def all_saved():
            return (sum(bool(o.get('job')) for o in s.objects) == 2*len(wanted)
                    and not any(o.get('pending') for o in s.objects))
        until(page, all_saved)
        if case in ('corrupt', 'retry', 'mixed'):
            assert s.bad_reads >= 1
            page.wait_for_selector('#split-tasks:not(.running)')
            page.click('#split-tasks')
            assert page.locator('#photos-list article.failed').count() == 1
            assert page.locator('#photos-list article.failed input').first.is_enabled()
            if case == 'retry':
                wanted = [0, 1, 2]
                page.click('#photos-run')
                until(page, all_saved)
            else:
                page.click('#photos-close')
        page.reload()
        page.wait_for_selector('#canvas-button:enabled')
        page.wait_for_timeout(2200)  # More than one poll: no re-submit after a second reload.
        assert all_saved()
        assert s.submitted == {'stop': [0], 'retry': [0, 1, 2, 0]}.get(case, [0, 1, 2])
        assert s.posts == ([0, 0, 1, 2] if case == 'lost-response' else s.submitted)
        assert len(set(s.options)) == 1, s.options
        assert s.options[0][1:3] == ('fast', '1024')
        assert s.options[0][3] == ('auto' if case == 'reload' else None)
        enhanced = case in ('reload', 'enhance')
        assert s.options[0][4] == ('1' if enhanced else None)
        assert bool(s.checks) == enhanced, s.checks
        if case == 'enhance':
            assert all(o.get('cleanupPending') and not o.get('cleaned') for o in s.objects)
        for index, src in enumerate(s.sources):
            layers = [o for o in s.objects if o.get('sourceGroup') == src['id']]
            originals = [o for o in s.objects if o['id'] == src['id']]
            if index in wanted:
                assert len(layers) == 2 and not originals
                assert all(s.jobs[o['job']][0] == index for o in layers)
            else:
                assert not layers and len(originals) == 1 and originals[0]['src'] == src['src']
        assert not s.errors
    finally:
        print(case, s.summary(), flush=True)
        ctx.close()


if __name__ == '__main__':
    failures = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        for name in sys.argv[1:] or ['corrupt', 'reload', 'stop', 'lost-response', 'mixed', 'early', 'retry', 'enhance']:
            try:
                run(browser, name)
            except Exception:
                failures.append(name)
                traceback.print_exc()
        browser.close()
    if failures:
        raise SystemExit(f'FAILED {failures}')
    print('PASS')
