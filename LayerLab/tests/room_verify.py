from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]/'results/协同拆图/room'
with sync_playwright() as pw:
    b=pw.chromium.launch(headless=True)
    page=b.new_page(viewport={'width':1120,'height':790})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto((root/'房间拆图对照.html').as_uri())
    page.wait_for_function('Array.from(document.images).every(x=>x.complete&&x.naturalWidth>0)')
    page.screenshot(path=root/'移开花瓶.png')
    page.click('#reset')
    box=page.locator('#stack').bounding_box()
    for i in range(5):
        page.locator('#pick button').nth(i).click()
        layer=page.locator('#stack img').nth(i)
        before=layer.bounding_box()
        page.mouse.move(box['x']+100,box['y']+100)
        page.mouse.down()
        page.mouse.move(box['x']+160,box['y']+100,steps=5)
        page.mouse.up()
        assert abs(layer.bounding_box()['x']-before['x']-60)<1
    page.click('#bg')
    assert page.locator('#stack img:visible').count()==1
    page.screenshot(path=root/'背景对照.png')
    page.click('#reset')
    assert page.locator('#stack img:visible').count()==6
    assert all(abs(page.locator('#stack img').nth(i).bounding_box()['x']-box['x'])<1 for i in range(6))
    assert not errors,errors
    print('5 layers draggable, background and reset verified')
    b.close()
