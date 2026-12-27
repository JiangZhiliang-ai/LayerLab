"""Check the published LayerLab examples with Pillow, numpy and psd-tools.

Run python tools/check_showcase.py from a source checkout or extracted release.
The clip coordinates refer to the 100% workbench recording of the room example.
"""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageSequence
from psd_tools import PSDImage


MEDIA = Path(__file__).resolve().parents[1] / "docs" / "showcase"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def photo(name):
    with Image.open(MEDIA / name) as image:
        return image.convert("RGBA")


def layers(name, count):
    doc = PSDImage.open(MEDIA / name)
    require(len(doc) == count, f"{name} should have {count} editable layers")
    images = [layer.composite(force=True).convert("RGBA") for layer in doc]
    for layer, image in zip(doc, images):
        require(layer.visible and image.getbbox(), f"Empty or hidden layer in {name}")

    def render(hidden=()):
        result = Image.new("RGBA", doc.size)
        for index, (layer, image) in enumerate(zip(doc, images)):
            if index not in hidden:
                result.alpha_composite(image, dest=layer.bbox[:2])
        return result

    return doc, images, render


def compare(left, right, label, tolerance=0):
    require(left.size == right.size, f"Size mismatch in {label}")
    delta = np.abs(np.asarray(left, dtype=np.int16) - np.asarray(right, dtype=np.int16))
    require(delta.max() <= tolerance, f"{label} mismatch, maximum delta {delta.max()}")


def check_samples():
    # Canvas and PSD renderers round partially transparent pixels differently.
    room, _, render = layers("room.psd", 6)
    require(room[5].name == "金色猫摆件" and room[3].name == "书本", "Unexpected room layers")
    compare(render(), photo("room-study.png"), "Room before moving the cat", 3)
    compare(render([5]), photo("background.png"), "Room with the cat hidden", 3)
    require(render([5, 3]).tobytes() != render([5]).tobytes(), "Books must be independent")

    sea, parts, render = layers("final.psd", 3)
    for layer, image, name, xy in zip(sea, parts, ("sea.png", "shadow.png", "figurine.png"),
                                      ((0, 0), (277, 309), (296, 211))):
        require(layer.bbox[:2] == xy, f"Incorrect preview position for {name}")
        compare(image, photo(name), name)
    compare(render(), photo("final.png"), "Beach composite", 3)
    compare(render([1, 2]), photo("sea.png"), "Beach without the cat or shadow")

    _, _, render = layers("batch.psd", 6)
    empty = render([2, 3, 4, 5])
    with ZipFile(MEDIA / "batch-inputs.zip") as archive:
        require(len(archive.namelist()) == 4 and archive.testzip() is None, "Bad input package")
        for x, label in ((0, "木柜"), (640, "沙滩")):
            plate = Image.open(BytesIO(archive.read(f"02-干净底图/{label}底图.png"))).convert("RGBA")
            compare(empty.crop((x, 0, x + plate.width, plate.height)), plate, label)
    require(photo("cat.png").getextrema()[3] == (0, 255), "Missing cutout transparency")


def check_recordings():
    # The left scene starts at (14, 68). Once the cat clears the books, every
    # remaining frame must match the independently exported room background.
    target = np.asarray(photo("background.png").convert("RGB"), dtype=np.int16)[244:348, 275:380]
    for name in ("flow", "select", "light", "journey", "layers"):
        length = None
        for ext in (("gif",) if name == "layers" else ("gif", "webp")):
            path = MEDIA / f"{name}.{ext}"
            time_ms = checks = 0
            with Image.open(path) as clip:
                require(clip.n_frames > 1 and clip.info.get("loop") == 0, f"Not looping: {path.name}")
                for frame in ImageSequence.Iterator(clip):
                    frame.load()
                    if name == "flow" and time_ms >= 2800:
                        area = np.asarray(frame.convert("RGB"))[312:416, 289:394]
                        # GIF palette quantization adds more error than lossless WebP.
                        limit = 5 if ext == "gif" else 2
                        require(np.abs(area - target).mean() < limit,
                                f"Recheck exposed book edges at {time_ms} ms in {path.name}")
                        checks += 1
                    time_ms += frame.info["duration"]
            if name == "flow":
                require(checks >= 20, "Not enough frames showing the uncovered books")
            require(time_ms > 0 and length in (None, time_ms), f"Duration mismatch in {path.name}")
            length = time_ms
            print(path.name, time_ms, "ms", f"({checks} uncovered frames)" if checks else "")


if __name__ == "__main__":
    check_samples()
    check_recordings()
    print("Showcase checks passed.")
