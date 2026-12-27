"""Opt-in smoke test against a local LayerLab. Submits two fast jobs.
Only canvas saves are private and the first PNG response is damaged in transit.
"""
import json, time, sys
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from playwright.sync_api import sync_playwright

host='http://127.0.0.1:8188'
root=Path(__file__).resolve().parents[1]/'results'
folder=root/'P1'
def original(n):
    job=json.loads((root/'新图实测'/n/'job.json').read_text())
    return dict(id=str(uuid4()),name='篮球' if n=='154651' else '鹦鹉',
                src='/view?type=input&subfolder=studio&filename='+job['id']+'.png',
                sourceJob=job['id'],w=job['width'],h=job['height'],x=0 if n=='154651' else 690,y=0)
sources=[original(n) for n in ('154651','155272')]
canvas=dict(id=str(uuid4()),revision=1,name='批量拆图回归',document=dict(objects=sources,frames=[],settings={'count':2,'resolution':512}))
posts=[];bad=[];errors=[];held=[]
def route(r):
    req=r.request
    url=urlsplit(req.url)
    if url.path.startswith('/studio/canvases'):
        if req.method=='PUT':
            data=req.post_data_json
            assert data['revision']==canvas['revision']
            canvas.update(data,revision=canvas['revision']+1)
        return r.fulfill(json=[canvas] if url.path=='/studio/canvases' else canvas)
    if url.path=='/studio/jobs' and req.method=='POST':
        response=r.fetch()
        assert response.ok, response.text()
        posts.append((req.headers['x-layerlab-batch'],response.json()['id']))
        print('POST',len(posts),posts[-1][1],flush=True)
        if len(posts)==1:
            held.append(r)  # accepted; force a reload before JS can read the id
            return
        return r.fulfill(response=response)
    if url.path=='/view' and posts and posts[0][1] in url.query and 'type=output' in url.query and 'layer_01' in url.query:
        bad.append(url.query)
        return r.fulfill(content_type='image/png',body=b'\x89PNG\r\n\x1a\n')
    if req.method!='GET':return r.abort()
    r.continue_()

def wait(fn,seconds):
    end=time.monotonic()+seconds
    while not fn():
        assert time.monotonic()<end,(posts,bad,errors)
        page.wait_for_timeout(200)

if __name__=='__main__':
    if '--run-local-jobs' not in sys.argv:raise SystemExit('Pass --run-local-jobs to submit two real jobs')
    folder.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        page=browser.new_page(viewport=dict(width=1280,height=860))
        page.on('dialog',lambda d:d.accept())
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('**/*',route)
        page.goto(host+'/?canvas='+canvas['id'])
        page.click('#precision-step')
        page.click('#r-multi')
        page.click('#photos-all')
        page.select_option('#photos-speed','fast')
        page.select_option('#photos-layers','2')
        page.uncheck('#photos-clean')
        page.click('#photos-run')
        wait(lambda:len(posts)==1,25)
        page.reload()
        held.pop().abort()
        wait(lambda:len(posts)==2,25)
        assert posts[0]==posts[1]
        wait(lambda:len(posts)==3,360)
        wait(lambda:any(o.get('pending')==posts[2][1] for o in canvas['document']['objects']),20)
        page.reload()
        wait(lambda:any(o.get('job')==posts[2][1] for o in canvas['document']['objects']),360)
        page.wait_for_selector('#split-tasks:not(.running)')
        page.click('#split-tasks')
        page.screenshot(path=folder/'批量实测.png')
        assert page.locator('#photos-list article.failed').count()==1
        assert len(bad)==1 and len(posts)==3 and len(set(posts))==2 and not errors
        objects=canvas['document']['objects']
        assert not any(o.get('pending') for o in objects)
        assert any(o['id']==sources[0]['id'] and o['src']==sources[0]['src'] for o in objects)
        assert len([o for o in objects if o.get('job')==posts[2][1]])==2
        print('PASS',page.inner_text('#photos-list'),flush=True)
        browser.close()
