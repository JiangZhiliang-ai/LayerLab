"""python3 LayerLab/tests/split_export_ui.py  (Playwright Chromium and Pillow)

Serve only the bundled web files. Capture the browser's actual multipart requests
and decode its downloaded PNGs without writing to a live canvas or starting ML.
"""
import io
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from PIL import Image
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[2] / "app/web"
URL = "http://127.0.0.1:17321"


def test_split_and_export(browser):
    canvas = dict(id=str(uuid4()), name="Test", revision=1, document=dict(objects=[], frames=[]))
    posts, errors, downloads = [], [], []
    # Alternating 1px details, transparent rows and a distinct last column expose rescaling or cropping.
    row = bytes([233, 57, 88, 255, 32, 109, 227, 255]) * 4549 + bytes([1, 2, 3, 255, 4, 5, 6, 255])
    pixels = row * 112 + bytes(9100 * 16 * 4)
    fixture = io.BytesIO()
    Image.frombytes("RGBA", (9100, 128), pixels).save(fixture, "PNG")

    def route(r):
        req = r.request
        path = urlsplit(req.url).path
        if path == "/precision/api/health" and req.method == "GET":
            return r.fulfill(json=dict(app="LayerLab", version=3, detailMatte=False,
                                       segRefiner=False, pcNet=False))
        if path == "/studio/health":
            return r.fulfill(json=dict(device="test", speeds=["exact", "fast"]))
        if path.startswith("/studio/canvases"):
            if req.method == "PUT":
                canvas.update(req.post_data_json, revision=canvas["revision"] + 1)
            return r.fulfill(json=[canvas] if path.endswith("canvases") else canvas)
        if path == "/studio/jobs" and req.method == "POST":
            header = f"Content-Type: {req.headers['content-type']}\r\n\r\n".encode()
            msg = BytesParser(policy=policy.default).parsebytes(header + req.post_data_buffer)
            posts.append({p.get_param("name", header="content-disposition"): p.get_payload(decode=True).decode()
                          for p in msg.iter_parts()})
            # Leave the split panel open for the next input.
            return r.fulfill(status=400, json={"error": "Test submission captured"})
        if path == "/studio/assets" and req.method == "POST":
            return r.fulfill(json=dict(id="wide", url="/wide.png", width=9100, height=128))
        if path == "/wide.png":
            return r.fulfill(body=fixture.getvalue(), content_type="image/png")
        file = WEB / (path.lstrip("/") or "index.html")
        if file.is_file() and WEB in file.resolve().parents:
            return r.fulfill(path=file)
        errors.append(path)
        return r.abort()

    page = browser.new_page(viewport=dict(width=1320, height=860), accept_downloads=True)
    page.set_default_timeout(6000)
    page.route("**/*", route)
    page.route_web_socket("**/ws*", lambda ws: None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("download", lambda d: downloads.append(d))
    page.goto(URL)
    page.click("#example")
    field = page.locator("#split-prompt")
    field.wait_for()
    assert page.input_value("#count") == "6"
    numerals = "一 二 三 四 五 六 七 八 九 十 十一 十二 十三 十四 十五 十六 十七 十八 十九 二十 " \
               "二十一 二十二 二十三 二十四 二十五 二十六 二十七 二十八 二十九 三十 三十一 三十二"
    totals = page.evaluate("""async labels => {
        const {splitCount} = await import('/splits.js')
        return labels.map(n => splitCount({prompt: '拆成' + n + '层', count: 6}))
    }""", numerals.split())
    assert totals == list(range(1, 33))

    def submit(count, mode="button"):
        assert page.input_value("#count") == str(count)
        prompt = field.input_value()
        with page.expect_response("**/studio/jobs"):
            if mode == "live":
                page.click("#commands")
                page.fill("#query", "run live split")
                page.press("#query", "Enter")
            elif mode == "enter":
                field.press("Enter")
            else:
                page.click("#enter")
        assert posts[-1]["layers"] == str(count) and posts[-1]["prompt"] == prompt, posts[-1]
        assert "cleanup" not in posts[-1]

    for text in ("第 3 层放人物", "3层蛋糕", "把背景单独放一层", "框选 [10, 20, 33, 67]"):
        field.fill(text)
        assert page.input_value("#count") == "6", text
    for text in ("拆成 0 层", "拆成三十三层", "拆成 3.5 层", "层数：-1"):
        field.fill(text)
        assert page.input_value("#count") == "" and "32" in field.evaluate("el => el.validationMessage")
        field.press("Enter")
    assert not posts
    field.fill("拆成 3 层")
    submit(3)
    field.fill("拆分为两层")
    submit(2, "enter")
    field.fill("第 1 层是猫，拆成三十二个可编辑的图层")
    assert page.input_value("#count") == "32"
    page.select_option("#count", "5")
    assert field.input_value() == "第 1 层是猫，拆成5个可编辑的图层"
    submit(5)
    field.fill("Make three transparent layers")
    submit(3)
    field.fill("把台灯和花瓶单独拆出")
    submit(5)
    field.fill("图层数量：１２")
    submit(12, "live")
    assert len(posts) == 6

    page.set_input_files("#file", dict(name="wide.png", mimeType="image/png", buffer=fixture.getvalue()))
    page.wait_for_function("document.querySelector('#split-prompt').value === ''")
    assert not page.is_checked("#split-clean")
    for enabled in (False, True, False):
        page.set_checked("#split-clean", enabled)
        with page.expect_response("**/studio/jobs"):
            page.click("#enter")
        assert posts[-1].get("cleanup") == ("1" if enabled else None)
        assert posts[-1].get("speed") == "exact"
        assert "cooperate" not in posts[-1]
    page.click("#top-export")
    assert "9100 × 128" in page.inner_text("#png-size")
    with page.expect_download() as dl:
        page.click("#save-png")
    with Image.open(dl.value.path()) as png:
        assert png.format == "PNG" and png.size == (9100, 128)
        assert png.convert("RGBA").tobytes() == pixels

    # Scale the same object beyond the side limit and try both answers to the warning.
    page.click("#edit-step")
    width = page.locator('input[data-transform="w"]')
    width.fill("36400")
    width.press("Tab")
    page.click("#top-export")
    note = page.inner_text("#png-size")
    assert "36400 × 512" in note and "32767" in note, note
    warnings = []
    def answer(dialog):
        warnings.append(dialog.message)
        if len(warnings) == 1:
            dialog.dismiss()
        else:
            dialog.accept()
    page.on("dialog", answer)
    page.click("#save-png")
    assert len(downloads) == 1 and note in warnings[0]
    with page.expect_download() as dl:
        page.click("#save-png")
    with Image.open(dl.value.path()) as png:
        png.load()
        assert png.width == 32767 and f"{png.width} × {png.height}" in note
    assert len(warnings) == 2 and len(downloads) == 2
    assert page.evaluate("""async () => {
        const {pngSize, Board} = await import('/board.js')
        const large = pngSize({w:9100,h:4000}), max = pngSize({w:12000,h:4000})
        const over = pngSize({w:12000,h:4001})
        if (large.scale !== 1 || max.scale !== 1 || over.scale >= 1 || over.width*over.height > 48e6)
            return false
        try { await Board.prototype.bitmap.call({}, [], {w:12000,h:4001}) }
        catch (e) { return e.message.includes('上限') }
        return false
    }""")
    assert not errors, errors
    page.close()
    print("PASS: Chinese/English layer totals, form/Enter/live requests, invalid input, "
          "9100px RGBA, size limits and cancel/confirm downloads")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            test_split_and_export(browser)
        finally:
            browser.close()
