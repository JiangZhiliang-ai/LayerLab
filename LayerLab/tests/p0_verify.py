from pathlib import Path
from playwright.sync_api import sync_playwright
out=Path(__file__).resolve().parents[1]/'results/P0'
with sync_playwright() as w:
    b=w.chromium.launch()
    pg=b.new_page(viewport={'width':1060,'height':925});errors=[]
    pg.on('pageerror',lambda e:errors.append(str(e)))
    pg.goto((out/'分离与去重.html').as_uri())
    for mode,n in [('air',5),('ball',1)]:
        pg.click('#'+mode)
        pg.wait_for_function('Array.from(document.images).every(x=>x.complete&&x.naturalWidth>0)')
        pg.screenshot(path=out/(mode+'.png'),full_page=True)
        stage=pg.locator('.stage').last;box=stage.bounding_box()
        assert stage.locator('img').count()==n+1
        for idx in range(n):
            pg.locator('#pick button').nth(idx).click()
            pg.mouse.move(box['x']+55,box['y']+55);pg.mouse.down()
            pg.mouse.move(box['x']+90,box['y']+55,steps=5);pg.mouse.up()
            for j in range(n+1):
                shift=stage.locator('img').nth(j).bounding_box()['x']-box['x']
                assert abs(shift-(35 if j==idx else 0))<1
        pg.click('#bg');assert pg.locator('.stage img:visible').count()==2
        pg.click('#home');assert stage.locator('img:visible').count()==n+1
        print(mode,'PASS',n)
    assert not errors, errors
    b.close()
