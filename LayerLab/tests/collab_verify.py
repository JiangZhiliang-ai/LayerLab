from pathlib import Path
import json,uuid
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
base=Path(__file__).resolve().parents[1]
out=base/'results/协同拆图'
with sync_playwright() as w:
 b=w.chromium.launch()
 pg=b.new_page(viewport={'width':1200,'height':820});errors=[]
 pg.on('pageerror',lambda e:errors.append(str(e)))
 pg.goto((out/'协同拆图实测.html').as_uri())
 for i in range(6):
  pg.locator('#cases button').nth(i).click()
  for j in range(4):
   pg.locator('#mode button').nth(j).click()
   pg.wait_for_function('Array.from(document.querySelectorAll("main img")).every(x=>x.complete&&x.naturalWidth===512)',timeout=4000)
   assert pg.locator('main img').count()==6
 pg.locator('#cases button').first.click();pg.locator('#mode button').first.click()
 pg.screenshot(path=out/'对比预览.png')
 pg.locator('main img').first.click();assert pg.locator('dialog').is_visible();pg.keyboard.press('Escape')
 assert not errors,errors
 print('24 comparisons OK')
 project=dict(id=str(uuid.uuid4()),revision=0,name='单图入口测试',document=dict(objects=[dict(id=str(uuid.uuid4()),x=0,y=0,w=512,h=512,src='/sample-test.png',name='测试.png')],frames=[]))
 def route(r):
  u=urlsplit(r.request.url).path
  if u.startswith('/studio/canvases'):return r.fulfill(json=[project] if u.endswith('canvases') else project)
  if u=='/sample-test.png':return r.fulfill(path=str(base/'results/同图模型横测/1/input.png'),content_type='image/png')
  if r.request.method!='GET':return r.abort()
  r.continue_()
 pg.route('**/*',route)
 pg.goto('http://127.0.0.1:8188/')
 pg.set_default_timeout(4000)
 pg.wait_for_selector('#board')
 pg.wait_for_timeout(550);pg.mouse.click(470,410);pg.wait_for_timeout(350)
 pg.screenshot(path=out/'单图入口.png')
 pg.click('#split-cooperate')
 assert pg.is_visible('#photos') and pg.input_value('#photos-layers')=='auto'
 assert pg.locator('#photos-cooperate').get_attribute('aria-pressed')=='true'
 pg.click('#photos-close');pg.wait_for_timeout(350)
 pg.click('#split-multi')
 assert pg.input_value('#photos-layers')!='auto' and pg.is_visible('#photos-clean')
 assert not errors,errors
 print('single and multi entry OK')
 b.close()
