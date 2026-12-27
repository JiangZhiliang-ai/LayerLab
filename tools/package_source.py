"""Build and verify the local LayerLab source tree and ZIP. Does not publish remotely."""
import argparse
import re
from pathlib import Path
from shutil import copystat
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "publish"
TREE = OUTPUT / "LayerLab"
ARCHIVE = OUTPUT / "LayerLab-source.zip"

# Limit collection to source directories. Never walk the installed engines, weights,
# virtualenvs, user canvases, generated results, downloads or previous releases.
FILES = (
    ".gitignore", "LICENSE", "README.md", "icon.png", "install.js", "pinokio.js",
    "pinokio.json", "reset.js", "start.js", "update.js", "打开分层工作台.command",
    "LayerLab/.gitignore", "LayerLab/README.md", "LayerLab/打开分层工作台.command",
    "LayerLab/package.json", "LayerLab/package-lock.json", "LayerLab/requirements.in",
    "LayerLab/requirements.lock", "tools/package_source.py", "tools/check_showcase.py",
    "docs/.nojekyll", "docs/index.html", "docs/showcase.css", "docs/showcase.js",
    # Only the public examples are distributed. Never collect design drafts or exports.
    "docs/showcase/background.png", "docs/showcase/batch.png", "docs/showcase/batch.psd",
    "docs/showcase/batch-inputs.zip",
    "docs/showcase/cat.png", "docs/showcase/figurine.png", "docs/showcase/final.png",
    "docs/showcase/final.psd", "docs/showcase/flow.gif", "docs/showcase/journey.gif",
    "docs/showcase/layers.gif", "docs/showcase/light.gif", "docs/showcase/opening.png",
    "docs/showcase/plain.png", "docs/showcase/queue.png", "docs/showcase/relations.png",
    "docs/showcase/repair.png", "docs/showcase/room-study.png",
    "docs/showcase/room.psd", "docs/showcase/flow.webp", "docs/showcase/light.webp",
    "docs/showcase/journey.webp", "docs/showcase/select.webp",
    "docs/showcase/sea.png", "docs/showcase/select.gif", "docs/showcase/shadow.png",
    "docs/showcase/studio-icon.png",
)
TYPES = {
    "app": ".py .json",
    "app/extension": ".py",
    "app/licenses": ".txt",
    "app/web": ".css .html .js .json .png .jpg .svg .ttf .woff2 .txt",
    "app/web/sample": ".png .jpg .webp .zip",
    "LayerLab": ".py .cjs",
    "LayerLab/web": ".html .js .css",
    "LayerLab/tests": ".py .html .js .cjs .mjs",
}


def sources():
    paths = {ROOT / name for name in FILES}
    for folder, types in TYPES.items():
        paths.update(p for p in (ROOT / folder).iterdir()
                     if p.suffix in types.split() and not p.name.startswith("."))
    files = {}
    for path in sorted(paths):
        if path.resolve() != path or not path.is_file():
            raise SystemExit(f"Missing or linked source file: {path}")
        name = path.relative_to(ROOT).as_posix()
        data = path.read_bytes()
        # Keep development preferences intact. Publish only the LayerLab namespace.
        if name in {"app/web/theme.js", "app/web/panes.js", "app/web/relations.js",
                    "app/web/splits.js", "LayerLab/web/main.js"}:
            data = re.sub(rb"""(["'])[a-zA-Z]+[.](theme|panes[.]v1|direction[.]|waiting[.])(["'])""",
                          rb"\1layerlab.\2\3", data)
        if name == "LayerLab/README.md":
            # Local comparison files are not distributed. Keep their labels as text.
            data = re.sub(rb"\[([^\]]+)\]\((results/[^)]+)\)", rb"\1", data)
        files[name] = (data, 0o755 if path.suffix == ".command" else 0o644)
    return files


def tree_files():
    return {p.relative_to(TREE).as_posix(): p for p in TREE.rglob("*")
            if ".git" not in p.relative_to(TREE).parts and p.name != ".DS_Store" and p.is_file()}


def check(files, archive, *, check_tree=True):
    paths = tree_files() if check_tree else {}
    problems = [f"unexpected file in release directory: {n}" for n in paths.keys() - files.keys()]
    with ZipFile(archive) as z:
        expected = {"LayerLab/" + name for name in files}
        entries = set(z.namelist())
        if len(z.infolist()) != len(entries):
            problems.append("ZIP contains duplicate paths")
        if entries != expected:
            problems.append(f"ZIP file list differs: {sorted(entries ^ expected)}")
        for name, (data, mode) in files.items():
            path = paths.get(name)
            if check_tree and (not path or path.read_bytes() != data
                               or (path.stat().st_mode & 0o111) != (mode & 0o111)):
                problems.append(f"missing or different in release directory: {name}")
            entry = "LayerLab/" + name
            if entry in entries and (z.read(entry) != data or (z.getinfo(entry).external_attr >> 16) & 0o777 != mode):
                problems.append(f"different in ZIP: {name}")
    if problems:
        raise SystemExit("\n".join(problems))


def build(files):
    OUTPUT.mkdir(exist_ok=True)
    # Keep the release directory's own .git intact. Never delete unknown files.
    extra = tree_files().keys() - files.keys()
    if extra:
        raise SystemExit(f"Review extra files in {TREE} before rebuilding: {sorted(extra)}")
    with TemporaryDirectory(dir=OUTPUT) as temp:
        temp = Path(temp)
        archive = temp / ARCHIVE.name
        with ZipFile(archive, "w") as z:
            for name, (data, mode) in files.items():
                info = ZipInfo.from_file(ROOT / name, "LayerLab/" + name, strict_timestamps=False)
                info.create_system = 3
                info.external_attr = (0o100000 | mode) << 16
                z.writestr(info, data, compress_type=ZIP_DEFLATED)
        if sources() != files:
            raise SystemExit("Source changed while packaging. Rebuild from the new version.")
        for name, (data, mode) in files.items():
            target = TREE / name
            if target.resolve() != target:
                raise SystemExit(f"Refusing to follow a release symlink: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = temp / "file"
            staged.write_bytes(data)
            copystat(ROOT / name, staged)
            staged.chmod(mode)
            staged.replace(target)
        check(files, archive)
        archive.replace(ARCHIVE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check existing files without rewriting them")
    mode.add_argument("--check-archive", type=Path, metavar="ZIP",
                      help="compare a downloaded LayerLab-source.zip to this checkout without writing files")
    args = parser.parse_args()
    if args.check_archive is not None:
        files = sources()
        check(files, args.check_archive, check_tree=False)
        print(f"Verified {len(files)} source files in {args.check_archive}")
        raise SystemExit(0)
    if not args.check:
        build(sources())
    files = sources()
    check(files, ARCHIVE)
    print(f"Verified {len(files)} source files in {TREE} and {ARCHIVE}")
