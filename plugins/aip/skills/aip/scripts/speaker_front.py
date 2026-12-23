"""Put chosen moments behind the speaker for one window: a cutout layer over them, the rest of the edit untouched.

usage:
  speaker_front.py --root render-engine --slug <matte slug> --start <s> --end <s> --behind <host id>[,<host id>...]
                   [--id <host id>] [--title <label>]

It writes compositions/<id>.html (default id: front-<slug>), holding only the alpha webm frame_speaker staged for
the slug (public/speaker_<slug>.webm), laid over the root speaker at the same box, fit and position, and replaying
the zoom hosts that play in the window at the same scale, origin and timing, so the silhouette stays on the speaker's
own pixels. It mounts that composition as a moment on a track above every --behind host and paints it above them,
caption moments included, which stay separate hosts the editor can still retype and restyle. The window is the one
the matte was cut for, on the cut, in seconds.

It refuses, writing nothing, when the window crosses a cut, no speaker clip plays in it, it plays a later video than
the first (frame_speaker mattes only that one), the speaker is off camera for most of it, the webm is missing or was
cut for another window, a --behind host does not play in the window, another moment plays in it without being named in
--behind, or a filter or motion effect plays in it (only zooms are followed). Output: one JSON object on stdout; a
refusal exits 2 with {"ok": false, "error": {...}}.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import speaker_effects
from editing_script_sync import EDITING_SCRIPT, stage_text, synchronize
from html_scan import Element, QuotedTag
from sync_sources import _source_stem

FIRST_VIDEO = "public/source.mp4"
FRONT_ATTR = "data-aip-speaker-front"
FRONT_Z = 60
FRONT_RULE = f"#stage > .visual-host[{FRONT_ATTR}] {{ z-index: {FRONT_Z}; }}"
CUT_TOLERANCE_S = 0.002
MATTE_TOLERANCE_S = 0.05
MIN_WINDOW_S = 0.3
MIN_ON_CAMERA = 0.8
MIN_OBSERVED_S = 0.6
MAX_RAMP_S = speaker_effects.MAX_RAMP
MAX_SCALE = speaker_effects.MAX_SCALE
EFFECT_TRACKS = {int(t) for t in speaker_effects.TRACKS.values()}
MOTION_TRACKS = range(speaker_effects.MIN_MOTION_TRACK, speaker_effects.MAX_MOTION_TRACK + 1)
MAX_TRACK = 999
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
TAG = QuotedTag(r"<(div|video)\b", re.IGNORECASE)
ATTR = re.compile(r"""\s([^\s=>"'/]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\s>"']+)))?""")
STYLE = Element(r"<style\b", "style")
CSS_RULE = re.compile(r"(?:^|(?<=[{}]))([^{}]+)\{([^{}]*)\}")
HIDDEN = re.compile(r"(?:^|;)\s*display\s*:\s*none\s*(?=;|$)", re.IGNORECASE)
SPEAKER_SELECTORS = ('#stage > video[data-track-index="0"]', "#stage > video", "#speaker", ".speaker-clip", "video")


class RefusalError(Exception):
    def __init__(self, reason, message, hint):
        super().__init__(message)
        self.reason, self.message, self.hint = reason, message, hint


def attributes(body):
    out = {}
    for match in ATTR.finditer(body):
        value = next((g for g in match.groups()[1:] if g is not None), None)
        out.setdefault(match.group(1).lower(), value)
    return out


def number(attrs, name, default=None):
    try:
        value = float(attrs.get(name))
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def read_root(html):
    """The stage's size, its track-0 speaker clips, and its moment hosts, each with where its tag sits."""
    stage, clips, hosts = None, [], []
    for match in TAG.finditer(html):
        tag, attrs = match.group(1).lower(), attributes(match.attrs)
        if tag == "div" and attrs.get("id") == "stage":
            stage = attrs
        elif tag == "video" and attrs.get("data-track-index") == "0" and attrs.get("src"):
            start, duration = number(attrs, "data-start"), number(attrs, "data-duration")
            if start is not None and duration:
                media_start, src = number(attrs, "data-media-start", 0.0), attrs.get("src").lstrip("./")
                clips.append({"start": start, "end": start + duration, "media_start": media_start, "src": src})
        elif tag == "div" and "visual-host" in (attrs.get("class") or "").split():
            if HIDDEN.search(attrs.get("style") or ""):
                continue
            start, duration = number(attrs, "data-start"), number(attrs, "data-duration")
            if start is None or not duration:
                continue
            host = {
                "id": attrs.get("data-composition-id") or "",
                "start": start,
                "end": start + duration,
                "attrs": attrs,
            }
            host.update(track=number(attrs, "data-track-index"), effect=attrs.get("data-aip-effect"), at=match.start())
            hosts.append(host)
    if stage is None:
        raise RefusalError(
            "no_stage", 'index.html has no <div id="stage">.', "Run it on a project's render-engine folder."
        )
    return stage, sorted(clips, key=lambda c: c["start"]), hosts


def overlaps(item, start, end):
    return item["start"] < end and start < item["end"]


def speaker_clip(clips, start, end):
    inside = [c for c in clips if c["start"] - CUT_TOLERANCE_S <= start and end <= c["end"] + CUT_TOLERANCE_S]
    if inside:
        return inside[0]
    if any(overlaps(c, start, end) for c in clips):
        raise RefusalError(
            "window_crosses_cut",
            f"The window {start:.3f}-{end:.3f} s crosses a cut between two speaker clips, so one cutout would splice "
            "two takes.",
            "Split the beat at the cut, matte each part with its own frame_speaker window, and run this once per part.",
        )
    raise RefusalError(
        "speaker_off_camera",
        f"No speaker clip plays at {start:.3f}-{end:.3f} s, so there is no speaker to put in front.",
        "Keep the words clear of the head in that window instead.",
    )


def _spans(raw):
    return [
        (float(entry["start"]), float(entry["end"]))
        for entry in (raw if isinstance(raw, list) else [])
        if isinstance(entry, dict)
        and isinstance(entry.get("start"), (int, float))
        and isinstance(entry.get("end"), (int, float))
    ]


def _covered(spans, start, end):
    return sum(max(0.0, min(e, end) - max(s, start)) for s, e in spans)


def on_camera_share(presence, source_start, source_end):
    """The share of the window's source seconds the speaker is on camera, or None without enough measurement."""
    if not isinstance(presence, dict):
        return None
    seen = _covered(_spans(presence.get("observed")), source_start, source_end)
    if seen < MIN_OBSERVED_S:
        return None
    return min(1.0, _covered(_spans(presence.get("spans")), source_start, source_end) / seen)


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def check_matte(project, root, slug, source_start, duration):
    webm = f"public/speaker_{slug}.webm"
    if not any((base / webm).is_file() for base in (root, root / "_ingress")):
        raise RefusalError(
            "matte_missing",
            f"{webm} is not in the project, so there is no cutout of the speaker to lay over the moments.",
            f"Call frame_speaker for exactly this window with matte true and slug {slug!r} first.",
        )
    sidecar = read_json(project / "upload" / "speaker" / f"speaker_{slug}.json")
    cut_from = None if sidecar is None else sidecar.get("source_start")
    cut_to = None if sidecar is None else sidecar.get("source_end")
    cut = isinstance(cut_from, (int, float)) and isinstance(cut_to, (int, float))
    if cut and (
        abs(cut_from - source_start) > MATTE_TOLERANCE_S or abs((cut_to - cut_from) - duration) > MATTE_TOLERANCE_S
    ):
        raise RefusalError(
            "matte_window_mismatch",
            f"The cutout {webm} was cut from source {cut_from:.2f}-{cut_to:.2f} s, but this window plays source "
            f"{source_start:.2f}-{source_start + duration:.2f} s.",
            f"Pass the start and end you gave frame_speaker for slug {slug!r}, or matte this window again.",
        )
    return webm


def check_hosts(hosts, behind, start, end, own_id):
    by_id = {h["id"]: h for h in hosts if not h["effect"]}
    unknown = [i for i in behind if i not in by_id]
    if unknown:
        raise RefusalError(
            "host_not_found", f"No moment host is named {', '.join(unknown)}.", "Name hosts by their id."
        )
    outside = [i for i in behind if not overlaps(by_id[i], start, end)]
    if outside:
        raise RefusalError(
            "host_outside_window",
            f"{', '.join(outside)} does not play inside {start:.3f}-{end:.3f} s.",
            "Name only the moments that play in the window.",
        )
    unlisted = [
        h["id"] for h in by_id.values() if h["id"] not in behind and h["id"] != own_id and overlaps(h, start, end)
    ]
    if unlisted:
        raise RefusalError(
            "unlisted_host_in_window",
            f"{', '.join(unlisted)} also plays in the window and would sit behind the speaker too.",
            "Add it to --behind, or move the window or that moment so they do not overlap.",
        )
    others = [h for h in hosts if h["effect"] in ("filter", "motion") and overlaps(h, start, end)]
    if others:
        raise RefusalError(
            "effect_not_followed",
            f"{others[0]['id']} (a {others[0]['effect']} effect) plays in the window; the cutout follows zooms only.",
            "Move the window off that effect, or drop the effect there.",
        )
    return [by_id[i] for i in behind]


def settled_zooms(hosts):
    """The zooms as they play, none overlapping: a later zoom takes over where it starts, from the scale held there,
    and ramps longer than their zoom are shortened to fit."""
    zooms = []
    for h in sorted((h for h in hosts if h["effect"] == "zoom"), key=lambda h: h["start"]):
        held = number(h["attrs"], "data-effect-scale")
        rin, rout = number(h["attrs"], "data-effect-in", 0.0), number(h["attrs"], "data-effect-out", 0.0)
        if held is None or not 1 < held <= MAX_SCALE or rin is None or rout is None or rin < 0 or rout < 0:
            continue
        origin = (h["attrs"].get("data-effect-origin") or "").strip()
        fx = {"id": h["id"], "start": h["start"], "end": h["end"], "held": held, "from": None, "taken": False}
        fx.update(rin=min(rin, MAX_RAMP_S), rout=min(rout, MAX_RAMP_S))
        fx["origin"] = origin if len(origin) <= 40 and speaker_effects.ORIGIN.match(origin) else None
        zooms.append(fx)
    for prev, fx in zip(zooms, zooms[1:]):
        if fx["start"] < prev["end"]:
            prev["end"], prev["taken"], fx["from"] = fx["start"], True, prev["held"]
    kept = []
    for fx in zooms:
        span = fx["end"] - fx["start"]
        if not span > 0:
            continue
        ramps = fx["rin"] + (0 if fx["taken"] else fx["rout"])
        if ramps > span:
            fx["rin"], fx["rout"] = fx["rin"] * span / ramps, fx["rout"] * span / ramps
        kept.append(fx)
    return kept


def window_zooms(zooms, start, end):
    """The settled zooms that play in the window, on the window's own clock."""
    local = []
    for fx in zooms:
        if overlaps(fx, start, end):
            shifted = dict(fx, start=round(fx["start"] - start, 6), end=round(fx["end"] - start, 6))
            local.append(shifted)
    return local


def _ease_in(p):
    """GSAP power2.out, a cubic."""
    return 1 - (1 - p) ** 3


def _ease_out(p):
    """GSAP power2.inOut, a cubic."""
    return 4 * p**3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2


def scale_at(zooms, t):
    """The scale the cutout is drawn at: a cubic ease-out in, the held scale, then a cubic ease-in-out back to 1."""
    s = 1.0
    for fx in zooms:
        if not fx["start"] <= t < fx["end"]:
            continue
        local, out_at = t - fx["start"], fx["end"] - fx["start"] - fx["rout"]
        begin = 1.0 if fx["from"] is None else fx["from"]
        if fx["rin"] > 0 and local < fx["rin"]:
            s = begin + (fx["held"] - begin) * _ease_in(local / fx["rin"])
        elif fx["taken"] or fx["rout"] <= 0 or local < out_at:
            s = fx["held"]
        else:
            s = fx["held"] + (1 - fx["held"]) * _ease_out((local - out_at) / fx["rout"])
    return s


def origin_at(zooms, t, base):
    for fx in reversed(zooms):
        if fx["start"] <= t < fx["end"]:
            return fx["origin"] or base
    return base


def _specificity(selector):
    ids = len(re.findall(r"#[\w-]+", selector))
    classes = len(re.findall(r"\.[\w-]+|\[[^\]]*\]|:[\w-]+", selector))
    elements = len(re.findall(r"(?:^|[\s>+~])([a-zA-Z][\w-]*)", selector))
    return ids, classes, elements


def speaker_look(html):
    """object-fit, object-position and transform-origin the root stylesheet gives the speaker clips."""
    look, rank = {"object-fit": "cover", "object-position": "50% 50%", "transform-origin": "50% 50%"}, {}
    order = 0
    for block in STYLE.finditer(html):
        for selectors, body in CSS_RULE.findall(re.sub(r"/\*.*?\*/", "", block.body, flags=re.DOTALL)):
            matched = [s.strip() for s in selectors.split(",") if s.strip() in SPEAKER_SELECTORS]
            if not matched:
                continue
            order += 1
            weight = (*max(_specificity(s) for s in matched), order)
            for raw_name, raw_value in re.findall(r"([\w-]+)\s*:\s*([^;]+)", body):
                name, value = raw_name.strip().lower(), raw_value.replace("!important", "").strip()
                if name in look and weight >= rank.get(name, (0, 0, 0, 0)):
                    look[name], rank[name] = value, weight
    return look


def pick_track(hosts, behind, start, end, own_id):
    above = int(max(h["track"] or 0 for h in behind))
    busy = {int(h["track"]) for h in hosts if h["id"] != own_id and h["track"] is not None and overlaps(h, start, end)}
    for track in range(above + 1, MAX_TRACK + 1):
        if track not in busy and track not in EFFECT_TRACKS and track not in MOTION_TRACKS:
            return track
    raise RefusalError(
        "no_free_track", f"No track above {above} is free over the window.", "Free a track or move a host."
    )


def composition(ident, slug, window, size, look, zooms):
    start, duration = window
    data = json.dumps(
        [{k: fx[k] for k in ("start", "end", "rin", "rout", "held", "from", "taken", "origin")} for fx in zooms]
    )
    css = (
        f'[data-composition-id="{ident}"] .twin {{ position: absolute; left: 0; top: 0; width: {size[0]}px; '
        f"height: {size[1]}px; object-fit: {look['object-fit']}; object-position: {look['object-position']}; "
        f"transform-origin: {look['transform-origin']}; }}"
    )
    return TEMPLATE.format(
        id=ident,
        width=size[0],
        height=size[1],
        css=css,
        slug=slug,
        start=f"{start:.3f}",
        duration=f"{duration:.3f}",
        zooms=data,
        origin=json.dumps(look["transform-origin"]),
    )


TEMPLATE = """<template>
  <div data-composition-id="{id}" data-width="{width}" data-height="{height}">
    <style>
      {css}
    </style>
    <video class="twin" id="{id}-cutout" data-pip-src="public/speaker_{slug}.webm" data-start="{start}" data-duration="{duration}" data-media-start="0" muted playsinline data-volume="0"></video>
    <script>
      (function () {{
        // Written by speaker_front.py: the speaker's cutout over the moments behind it, drawn where the root speaker
        // is and replaying the zooms that play in this window, so the two stay pixel-locked.
        const root = document.querySelector('[data-composition-id="{id}"]');
        const twin = root.querySelector("video");
        const ZOOMS = {zooms};
        const BASE_ORIGIN = {origin};
        const DURATION = {duration};
        const speaker = document.querySelector('#stage > video[data-track-index="0"]');
        if (speaker && window.getComputedStyle) {{
          const cs = window.getComputedStyle(speaker);
          if (cs.objectFit) twin.style.objectFit = cs.objectFit;
          if (cs.objectPosition) twin.style.objectPosition = cs.objectPosition;
          if (speaker.offsetWidth && speaker.offsetHeight) {{
            twin.style.left = speaker.offsetLeft + "px";
            twin.style.top = speaker.offsetTop + "px";
            twin.style.width = speaker.offsetWidth + "px";
            twin.style.height = speaker.offsetHeight + "px";
          }}
        }}
        const easeIn = gsap.parseEase("power2.out");
        const easeOut = gsap.parseEase("power2.inOut");
        function scaleAt(t) {{
          let s = 1;
          for (const fx of ZOOMS) {{
            if (!(t >= fx.start && t < fx.end)) continue;
            const local = t - fx.start;
            const outAt = fx.end - fx.start - fx.rout;
            const from = fx.from === null ? 1 : fx.from;
            if (fx.rin > 0 && local < fx.rin) s = from + (fx.held - from) * easeIn(local / fx.rin);
            else if (fx.taken || fx.rout <= 0 || local < outAt) s = fx.held;
            else s = fx.held + (1 - fx.held) * easeOut((local - outAt) / fx.rout);
          }}
          return s;
        }}
        function originAt(t) {{
          for (let i = ZOOMS.length - 1; i >= 0; i--) {{
            if (t >= ZOOMS[i].start && t < ZOOMS[i].end) return ZOOMS[i].origin || BASE_ORIGIN;
          }}
          return BASE_ORIGIN;
        }}
        function paint(t) {{
          twin.style.transformOrigin = originAt(t);
          twin.style.transform = "scale(" + scaleAt(t) + ")";
        }}
        let now = 0;
        const clock = {{
          t: function (value) {{
            if (arguments.length === 0) return now;
            now = value;
            paint(value < DURATION ? value : DURATION);
          }},
        }};
        paint(0);
        const tl = gsap.timeline({{ paused: true }});
        tl.fromTo(clock, {{ t: 0 }}, {{ t: DURATION, duration: DURATION, ease: "none", immediateRender: false }}, 0);
        window.__timelines["{id}"] = tl;
      }})();
    </script>
  </div>
</template>
"""


def host_line(ident, title, start, duration, track, size):
    label = title.replace('"', "&quot;")
    return (
        f'      <div class="visual-host clip" data-composition-id="{ident}" data-composition-src="compositions/{ident}.html" '
        f'data-start="{start:.3f}" data-duration="{duration:.3f}" data-track-index="{track}" data-width="{size[0]}" '
        f'data-height="{size[1]}" data-title="{label}" {FRONT_ATTR}></div>\n'
    )


def place_host(html, hosts, ident, line):
    own = next((h for h in hosts if h["id"] == ident), None)
    if own is not None:
        begin = html.rfind("\n", 0, own["at"]) + 1
        end = html.find("\n", own["at"]) + 1 or len(html)
        return html[:begin] + line + html[end:]
    last = max((h["at"] for h in hosts), default=None)
    if last is None:
        stage_end = html.rfind("</div>", 0, html.lower().rfind("</body>"))
        at = html.rfind("\n", 0, stage_end) + 1
    else:
        at = html.find("\n", last) + 1 or len(html)
    return html[:at] + line + html[at:]


def with_front_rule(html):
    if FRONT_RULE in html:
        return html
    close = html.lower().find("</style>")
    if close < 0:
        head = html.lower().find("</head>")
        return html[:head] + f"    <style>\n      {FRONT_RULE}\n    </style>\n" + html[head:]
    return html[:close] + "  " + FRONT_RULE + "\n    " + html[close:]


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = stage_text(path, text, newline=None)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def editing_script_in_step(root, html):
    path = root / EDITING_SCRIPT
    document = read_json(path) if path.is_file() else None
    if document is None:
        return None
    try:
        return synchronize(html, document) == document
    except ValueError:
        return False


def keep_in_step(root, html, in_step):
    if in_step and not editing_script_in_step(root, html):
        raise RefusalError(
            "editing_script_out_of_step", "Mounting would put the editing script out of step.", "Report this."
        )


def plan(root, args, behind, ident):
    slug, start, end = args.slug, args.start, args.end
    if not SLUG.match(slug):
        raise RefusalError("invalid_arguments", "--slug is the kebab-case slug frame_speaker cut.", "Pass that slug.")
    if not IDENT.match(ident):
        raise RefusalError("invalid_arguments", "--id must be 1 to 64 letters, digits, - or _.", "Pick another id.")
    if not (math.isfinite(start) and math.isfinite(end) and start >= 0 and end - start >= MIN_WINDOW_S):
        raise RefusalError(
            "invalid_arguments",
            f"--start and --end need 0 <= start and at least {MIN_WINDOW_S:.1f} s between.",
            "Pass the matte's window.",
        )
    if not behind:
        raise RefusalError(
            "invalid_arguments", "--behind names no host.", "Name the caption or graphic hosts to put behind."
        )
    html = (root / "index.html").read_text(encoding="utf-8")
    stage, clips, hosts = read_root(html)
    clip = speaker_clip(clips, start, end)
    source_start = clip["media_start"] + (start - clip["start"])
    project = root.parent
    if _source_stem(clip["src"]) != _source_stem(FIRST_VIDEO):
        raise RefusalError(
            "window_on_another_video",
            f"The window plays {clip['src']}; frame_speaker cuts the speaker out only of the first video, {FIRST_VIDEO}.",
            "Keep the words clear of the head in that window instead.",
        )
    share = on_camera_share(
        read_json(project / "upload" / "speaker" / "speaker_presence.json"), source_start, source_start + end - start
    )
    if share is not None and share < MIN_ON_CAMERA:
        raise RefusalError(
            "speaker_off_camera",
            f"The speaker is on camera for {int(share * 100)}% of this window; a cutout needs {int(MIN_ON_CAMERA * 100)}%.",
            "Keep the words clear of the head in that window instead.",
        )
    check_matte(project, root, slug, source_start, end - start)
    behind_hosts = check_hosts(hosts, behind, start, end, ident)
    zooms = window_zooms(settled_zooms(hosts), start, end)
    size = (int(number(stage, "data-width", 1080)), int(number(stage, "data-height", 1920)))
    look = speaker_look(html)
    track = pick_track(hosts, behind_hosts, start, end, ident)
    page = composition(ident, slug, (start, end - start), size, look, zooms)
    line = host_line(ident, args.title, start, end - start, track, size)
    new_html = with_front_rule(place_host(html, hosts, ident, line))
    return html, new_html, page, track, zooms, look


def run(args):
    root = Path(args.root)
    if not (root / "index.html").is_file():
        raise RefusalError("index_missing", f"{args.root} has no index.html.", "Pass --root render-engine.")
    behind = [i.strip() for i in (args.behind or "").split(",") if i.strip()]
    ident = args.id or f"front-{args.slug}"
    before, after, page, track, zooms, look = plan(root, args, behind, ident)
    in_step = editing_script_in_step(root, before)
    target = root / "compositions" / f"{ident}.html"
    previous = target.read_text(encoding="utf-8") if target.is_file() else None
    write_atomic(target, page)
    try:
        keep_in_step(root, after, in_step)
        write_atomic(root / "index.html", after)
    except BaseException:
        if previous is None:
            target.unlink()
        else:
            write_atomic(target, previous)
        raise
    return {
        "ok": True,
        "written": [f"compositions/{ident}.html", "index.html"],
        "host": {"id": ident, "start": round(args.start, 3), "end": round(args.end, 3), "track": track},
        "behind": behind,
        "speaker": {"fit": look["object-fit"], "position": look["object-position"]},
        "zooms_followed": [{"id": fx["id"], "scale": fx["held"], "origin": fx["origin"]} for fx in zooms],
        "stage_files": [f"render-engine/public/speaker_{args.slug}.webm"],
        "report": f"Mounted {ident} on track {track} above {', '.join(behind)}; stage the webm and commit both files "
        "with the composition.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--start", required=True, type=float)
    parser.add_argument("--end", required=True, type=float)
    parser.add_argument("--behind", required=True)
    parser.add_argument("--id")
    parser.add_argument("--title", default="Speaker in front")
    try:
        result = run(parser.parse_args(argv))
    except RefusalError as refusal:
        error = {"reason": refusal.reason, "message": refusal.message, "hint": refusal.hint}
        sys.stdout.write(json.dumps({"ok": False, "error": error}, separators=(",", ":")) + "\n")
        return 2
    sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
