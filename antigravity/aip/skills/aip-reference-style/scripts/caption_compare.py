#!/usr/bin/env python3
"""The caption match's plumbing: installed fonts, a face specimen, and like-for-like comparison images.

usage:
  caption_compare.py fonts [<query>]
      Installed font files whose family or file name contains <query> (all of them without one): one line per
      face, "<file> #<index> <family> / <style>". Needs fontTools (run through `uv run --with fonttools python`).
  caption_compare.py specimen <out.png> <frame> --text "<words>" [--crop X,Y,W,H] [--size PX] <query> [<query> ...]
      The frame (cropped to the caption) above the words set in every installed face whose family or file name
      contains a query, one labeled row per face, so one image settles the faces and weights. Prints the rows'
      faces in order as "<n> <file> #<index> <family> / <style>". Needs fontTools, like `fonts`.
  caption_compare.py extract <font file> <index> <out.ttf>
      One face of a collection (.ttc / .otc) as its own file.
  caption_compare.py page <out.html> <composition.html> --root <render-engine dir> [--under <image>]
                          [--host-style "<css>"]
      A page that mounts one composition the way the edit does, over <image> (the frame it is compared with) or
      a black canvas, with the project's GSAP, fonts and images from <root>/public, and seeks the composition's
      timeline to ?t=<seconds>. <out.html> goes in a directory of its own, beside a `public` link to the root's;
      --host-style is the CSS its host carries in index.html, such as a blend or a backdrop filter.
  caption_compare.py compare <out.png> <frame>=<page>[@<seconds>] [...] [--crop X,Y,W,H] [--t SECONDS]
      Renders each page in headless Chrome at its frame's pixel size and sets it beside that frame, frame on the
      left; pairs stack top to bottom in one image. --crop keeps one region of both (fractions of the frame), at
      full resolution; a pair's @<seconds>, else --t, is passed to its page as ?t=<seconds>, so one image holds a
      graphic's entrance, peak and exit. Pages load over HTTP from their own directory, so their relative fonts
      and images resolve.

It measures and draws nothing on its own: what to compare, and whether the two match, is the caller's call.
"""

import functools
import html
import http.server
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import NoReturn

try:
    from fontTools.ttLib import TTCollection, TTFont, TTLibError
except ImportError:
    TTCollection = TTFont = None
    TTLibError = OSError

CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
    "chromium-browser",
)
CHROME_FALLBACKS = ((), ("--single-process", "--no-zygote"))
# A Linux container often lacks the user namespaces Chrome's sandbox needs, and root cannot use it at all; other
# hosts keep the sandbox on.
LINUX_CHROME_FALLBACKS = (
    (),
    ("--no-sandbox",),
    ("--no-sandbox", "--single-process", "--no-zygote"),
)
FONT_DIRS = (
    "/System/Library/Fonts",
    "/Library/Fonts",
    "~/Library/Fonts",
    "/usr/share/fonts",
    "~/.fonts",
    "~/.local/share/fonts",
    "C:/Windows/Fonts",
)
FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")
SPECIMEN_MAX_FACES = 24
SPECIMEN_MIN_WIDTH = 900


def fail(message) -> NoReturn:
    print(f"caption_compare: {message}", file=sys.stderr)
    sys.exit(1)


def size_of(image):
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            image,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    stream = json.loads(out)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def faces(path):
    if TTCollection is None or TTFont is None:
        fail("needs fontTools: run it through `uv run --with fonttools python caption_compare.py ...`")
    if path.suffix.lower() in (".ttc", ".otc"):
        fonts = TTCollection(str(path), lazy=True).fonts
    else:
        fonts = [TTFont(str(path), lazy=True)]
    for index, font in enumerate(fonts):
        names = font["name"]
        family = names.getDebugName(16) or names.getDebugName(1) or "?"
        style = names.getDebugName(17) or names.getDebugName(2) or "?"
        yield index, family, style


def _read_faces(path):
    try:
        return list(faces(path))
    except (OSError, KeyError, ValueError, struct.error, TTLibError):
        return []


def installed(queries):
    if TTCollection is None or TTFont is None:
        fail("needs fontTools: run it through `uv run --with fonttools python caption_compare.py ...`")
    queries = [q.lower() for q in queries] or [""]
    for root in FONT_DIRS:
        base = Path(root).expanduser()
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.suffix.lower() not in FONT_SUFFIXES:
                continue
            for index, family, style in _read_faces(path):
                if any(q in family.lower() or q in path.name.lower() for q in queries):
                    yield path, index, family, style


def fonts(args):
    for path, index, family, style in installed(args[:1]):
        print(f"{path} #{index} {family} / {style}")


def save_face(path, index, out):
    if TTCollection is None or TTFont is None:
        fail("needs fontTools: run it through `uv run --with fonttools python caption_compare.py ...`")
    font = TTCollection(str(path)).fonts[index] if path.suffix.lower() in (".ttc", ".otc") else TTFont(str(path))
    font.save(out)


def extract(args):
    if len(args) != 3:
        fail("extract <font file> <index> <out.ttf>")
    save_face(Path(args[0]), int(args[1]), args[2])
    print(args[2])


def chrome():
    for path in (os.environ.get("CHROME"), *CHROME_PATHS):
        if path and (Path(path).exists() or shutil.which(path)):
            return path
    fail("no Chrome or Chromium found; set CHROME to its path")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(directory):
    handler = functools.partial(QuietHandler, directory=directory)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def render(browser, page, width, height, out, t):
    server = serve(str(page.parent))
    try:
        url = f"http://127.0.0.1:{server.server_port}/{page.name}" + (f"?t={t}" if t is not None else "")
        profile = str(Path(out).resolve().parent / "chrome-profile")
        base = [
            browser,
            "--headless=new",
            f"--user-data-dir={profile}",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={width},{height}",
            "--virtual-time-budget=8000",
            f"--screenshot={out}",
        ]
        fallbacks = CHROME_FALLBACKS
        if sys.platform.startswith("linux"):
            fallbacks = LINUX_CHROME_FALLBACKS
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                fallbacks = fallbacks[1:]
        for extra in fallbacks:
            subprocess.run([*base, *extra, url], capture_output=True, timeout=120, check=False)
            if Path(out).exists():
                return
        fail(f"Chrome rendered nothing for {page}; a sandbox that stops it may need CHROME set to another browser")
    finally:
        server.shutdown()
        server.server_close()


def split_options(args, names):
    options, rest = {}, []
    i = 0
    while i < len(args):
        if args[i] in names and i + 1 < len(args):
            options[args[i][2:]] = args[i + 1]
            i += 2
        else:
            rest.append(args[i])
            i += 1
    return options, rest


CROP_USAGE = "--crop X,Y,W,H takes four fractions of the frame from 0 to 1, not pixels"


def checked_crop(crop, shown):
    try:
        finite = len(crop) == 4 and all(math.isfinite(v) for v in crop)
    except TypeError:
        finite = False
    if not finite:
        fail(f"{CROP_USAGE}; got {shown}")
    x, y, w, h = crop
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
        fail(f"{CROP_USAGE}; got {shown}")
    if x + w > 1 or y + h > 1:
        fail(f"{CROP_USAGE}, and X+W and Y+H stay within 1; got {shown}")
    return crop


def parse_crop(raw):
    try:
        crop = [float(v) for v in raw.split(",")]
    except ValueError:
        fail(f"{CROP_USAGE}; got {raw}")
    return checked_crop(crop, raw)


def crop_filter(crop, width, height):
    x, y, w, h = checked_crop(list(crop), ",".join(str(v) for v in crop))
    cw, ch, cx, cy = int(w * width), int(h * height), int(x * width), int(y * height)
    if cw < 1 or ch < 1 or cx + cw > width or cy + ch > height:
        fail(f"{CROP_USAGE}; {crop} keeps no whole pixel of a {width}x{height} frame")
    return f"crop={cw}:{ch}:{cx}:{cy}"


def specimen(args):
    options, rest = split_options(args, ("--text", "--crop", "--size"))
    if len(rest) < 3 or "text" not in options:
        fail('specimen <out.png> <frame> --text "<words>" [--crop X,Y,W,H] [--size PX] <query> [<query> ...]')
    out, frame, queries = rest[0], Path(rest[1]).resolve(), rest[2:]
    crop = parse_crop(options["crop"]) if "crop" in options else [0, 0, 1, 1]
    size = float(options.get("size", 72))
    found = list(installed(queries))
    if not found:
        fail(f"no installed face matches {', '.join(queries)}; `fonts` lists them all")
    if len(found) > SPECIMEN_MAX_FACES:
        print(f"{len(found)} faces match; showing the first {SPECIMEN_MAX_FACES}, narrow the query for the rest")
        found = found[:SPECIMEN_MAX_FACES]
    width, height = size_of(str(frame))
    region = crop_filter(crop, width, height)
    crop_w = int(crop[2] * width)
    page_w = max(crop_w, SPECIMEN_MIN_WIDTH)
    row_h = int(size * 1.35) + 34
    work = Path(tempfile.mkdtemp(prefix="caption-specimen-"))
    try:
        rules, rows = [], []
        for n, (path, index, family, style) in enumerate(found):
            save_face(path, index, str(work / f"f{n}.ttf"))
            rules.append(f"@font-face{{font-family:f{n};src:url(f{n}.ttf)}}")
            rows.append(
                f'<div class="row"><div class="label">{n} {html.escape(path.name)} #{index} '
                f"{html.escape(family)} / {html.escape(style)}</div>"
                f'<div class="text" style="font-family:f{n}">{html.escape(options["text"])}</div></div>'
            )
        page = work / "specimen.html"
        page.write_text(
            "<!doctype html><meta charset=utf-8><style>"
            + "".join(rules)
            + f"body{{margin:0;background:#3a3a3a;color:#fff}}.row{{height:{row_h}px;padding:0 12px;overflow:hidden}}"
            + ".label{font:24px/32px monospace;color:#ffd84d}"
            + f".text{{font-size:{size}px;line-height:{int(size * 1.3)}px;white-space:nowrap}}</style>"
            + "".join(rows),
            encoding="utf-8",
        )
        shot = str(work / "specimen.png")
        render(chrome(), page, page_w, row_h * len(rows), shot, None)
        graph = f"[0]{region},pad={page_w}:ih:0:0:black[a];[1]scale={page_w}:-2[b];[a][b]vstack"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(frame),
                "-i",
                shot,
                "-filter_complex",
                graph,
                "-frames:v",
                "1",
                out,
            ],
            check=True,
        )
        for n, (path, index, family, style) in enumerate(found):
            print(f"{n} {path} #{index} {family} / {style}")
        w, h = size_of(out)
        print(f"{out} {w}x{h} (the frame on top, then one row per face)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


COMPOSITION_ID = re.compile(r'data-composition-id="([^"]+)"')
SCRIPT_SRC = re.compile(r'src="([^"]*)"')
SCRIPT_END = re.compile(r"\s*</script>")
PARENT_PUBLIC = re.compile(r"(\.\./)+public/")
SIZE = re.compile(r'data-(width|height)="(\d+)"')
SEEK = """<script>
  const seekTo = Number(new URLSearchParams(location.search).get("t") || 0);
  document.fonts.ready.then(() => {{
    const tl = window.__timelines[{cid}];
    if (tl) tl.seek(seekTo, false);
    document.body.dataset.seeked = String(seekTo);
  }});
</script>"""


def without_gsap(markup):
    """The markup without its empty GSAP script elements, each start tag read once, through its first `>`."""
    parts, last, pos = [], 0, 0
    while (start := markup.find("<script", pos)) >= 0 and (head := markup.find(">", start)) >= 0:
        pos = head + 1
        closed = SCRIPT_END.match(markup, pos)
        if closed and any("gsap" in src[1] for src in SCRIPT_SRC.finditer(markup, start, head)):
            parts.append(markup[last:start])
            last = pos = closed.end()
    return "".join([*parts, markup[last:]])


def page(args):
    options, rest = split_options(args, ("--root", "--under", "--host-style"))
    if len(rest) != 2 or "root" not in options:
        fail('page <out.html> <composition.html> --root <render-engine dir> [--under <image>] [--host-style "<css>"]')
    out, composition = Path(rest[0]).resolve(), Path(rest[1]).resolve()
    source = composition.read_text(encoding="utf-8")
    body, closed, _ = source.partition("<template>")[2].rpartition("</template>")
    cid = COMPOSITION_ID.search(source)
    if not closed or not cid:
        fail(f"{composition} holds no <template> with a data-composition-id")
    inner = PARENT_PUBLIC.sub("public/", without_gsap(body))
    size = {name: int(value) for name, value in SIZE.findall(source)}
    width, height = size.get("width", 1080), size.get("height", 1920)
    public = Path(options["root"]).resolve() / "public"
    if not (public / "vendor" / "gsap.min.js").is_file():
        fail(
            f"{public}/vendor/gsap.min.js is missing: the edit fetches this project's copy there before the matches "
            "start; a match reads no other project"
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    link = out.parent / "public"
    if not link.exists():
        link.symlink_to(public, target_is_directory=True)
    under = ""
    if "under" in options:
        image = Path(options["under"]).resolve()
        name = f"{out.stem}-under{image.suffix.lower()}"
        shutil.copyfile(image, out.parent / name)
        under = f'<img src="{name}" style="position:absolute;inset:0;width:{width}px;height:{height}px">'
    host = html.escape(options.get("host-style", ""), quote=True)
    out.write_text(
        "<!doctype html><meta charset=utf-8>"
        f"<style>html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:#000}}</style>"
        '<script src="public/vendor/gsap.min.js"></script><script>window.__timelines = {};</script>'
        f'<div style="position:relative;width:{width}px;height:{height}px">{under}'
        f'<div class="visual-host" style="position:absolute;inset:0;{host}">{inner}</div></div>'
        + SEEK.format(cid=json.dumps(cid.group(1))),
        encoding="utf-8",
    )
    print(out)


def compare(args):
    options, rest = split_options(args, ("--crop", "--t"))
    if len(rest) < 2:
        fail("compare <out.png> <frame>=<page>[@<seconds>] [...] [--crop X,Y,W,H] [--t SECONDS]")
    out = rest[0]
    crop = parse_crop(options["crop"]) if "crop" in options else None
    t = float(options["t"]) if "t" in options else None
    pairs = []
    for arg in rest[1:]:
        frame, _, target = arg.partition("=")
        target, at, when = target.rpartition("@") if "@" in target else (target, "", "")
        if not target:
            fail(f"expected <frame>=<page>[@<seconds>], got {arg}")
        pairs.append((Path(frame).resolve(), Path(target).resolve(), float(when) if at else t))
    browser = chrome()
    work = Path(tempfile.mkdtemp(prefix="caption-compare-"))
    rows = []
    try:
        for n, (frame, target, when) in enumerate(pairs):
            width, height = size_of(str(frame))
            region = crop_filter(crop, width, height) if crop else None
            shot = str(work / f"page{n}.png")
            render(browser, target, width, height, shot, when)
            row = str(work / f"row{n}.png")
            if region:
                graph = f"[0]{region}[a];[1]scale={width}:{height},{region}[b];[a][b]hstack"
            else:
                graph = f"[1]scale={width}:{height}[b];[0][b]hstack"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    str(frame),
                    "-i",
                    shot,
                    "-filter_complex",
                    graph,
                    "-frames:v",
                    "1",
                    row,
                ],
                check=True,
            )
            rows.append(row)
        if len(rows) == 1:
            shutil.copy(rows[0], out)
        else:
            widths = [size_of(r)[0] for r in rows]
            pads = [f"[{i}]pad={max(widths)}:ih[p{i}]" for i in range(len(rows))]
            graph = ";".join(pads) + ";" + "".join(f"[p{i}]" for i in range(len(rows))) + f"vstack=inputs={len(rows)}"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    *[arg for r in rows for arg in ("-i", r)],
                    "-filter_complex",
                    graph,
                    "-frames:v",
                    "1",
                    out,
                ],
                check=True,
            )
        w, h = size_of(out)
        print(f"{out} {w}x{h} ({len(rows)} pair{'s' if len(rows) != 1 else ''}, frame left, page right)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    commands = {
        "fonts": fonts,
        "specimen": specimen,
        "extract": extract,
        "page": page,
        "compare": compare,
    }
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        print(__doc__.strip())
        sys.exit(len(sys.argv) >= 2 and sys.argv[1] not in ("-h", "--help"))
    commands[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
