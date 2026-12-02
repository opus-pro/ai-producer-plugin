"""Hold a new project's workspace to its brief, the brief.json beside it, without rendering.

Preflight runs this whenever the project's working folder holds the brief. Each item is ok, off,
or left to you: a call still to come, a "don't" no file can show, or a moment on a cut from
several videos. Being off never blocks a publication here: when two choices cannot both hold, the
plan's rules say which one gives way. The brief's shape is the plan's: new-project.md names it.
"""

import json
from pathlib import Path
import re

PLAN_FILE = "brief.json"
# "About" a length allows a tenth either way; a maximum allows only rounding.
ABOUT = 0.10
ROUNDING_S = 0.05
# A pause the rough cut removes inside a must-keep moment does not cut the moment.
GAP_S = 1.0
QUIET_DEPTHS = ("captions_only", "clean_up")

ZOOM = re.compile(r"\bzoom(?:s|ing)?\b|\bpunch[- ]?ins?\b|\bpush[- ]?ins?\b")
SHAKE = re.compile(r"\bshak(?:e|es|ing)\b|\bflash(?:es)?\b")
MUSIC = re.compile(r"\bmusic\b|\bbgm\b")
BROLL = re.compile(r"\bb-?roll\b|\bstock (?:footage|clips?|video)\b")
GRAPHICS = re.compile(r"\bgraphics?\b|\banimations?\b|\btext overlays?\b")
SOUND = re.compile(r"\bsound effects?\b|\bsfx\b")
EFFECTS = re.compile(r"\beffects?\b")


def plan_path(workspace):
    """The brief sits in the working folder that holds the workspace, outside the files published."""
    return Path(workspace).resolve().parent / PLAN_FILE


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _list(value):
    if isinstance(value, list):
        return value
    return [] if value in (None, "") else [value]


def _code(value):
    return re.sub(r"[\s-]+", "_", str(value or "").strip().lower())


def _classes(attrs):
    return str(attrs.get("class") or "").split()


def _file(attrs):
    path = re.split(r"[?#]", str(attrs.get("src") or "").strip(), maxsplit=1)[0]
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def facts(elements):
    """What the entry document mounts, read the way the export reads it."""
    found = {"duration": None, "kept": [], "files": set(), "captions": 0, "zooms": 0, "filters": 0,
             "motions": [], "graphics": 0, "broll": 0, "music": 0}
    for tag, attrs, depth in elements:
        if depth:
            continue
        classes = _classes(attrs)
        if attrs.get("id") == "stage":
            found["duration"] = _number(attrs.get("data-duration"))
            continue
        speaker = attrs.get("id") in ("speaker", "speaker-audio") or "speaker-clip" in classes
        if tag == "video" and speaker:
            start, length = _number(attrs.get("data-media-start", "0")), _number(attrs.get("data-duration"))
            found["files"].add(_file(attrs))
            if start is not None and length:
                found["kept"].append((start, start + length))
            continue
        if tag == "audio" and not speaker:
            label = " ".join(str(attrs.get(key) or "") for key in ("id", "class", "src", "data-title")).lower()
            if MUSIC.search(label):
                found["music"] += 1
            continue
        if tag in ("video", "img") and not speaker and "clip" in classes:
            found["broll"] += 1
            continue
        kind = attrs.get("data-aip-effect")
        source = str(attrs.get("data-composition-src") or "")
        identifier = str(attrs.get("data-composition-id") or "")
        if kind == "zoom":
            found["zooms"] += 1
        elif kind == "filter":
            found["filters"] += 1
        elif kind == "motion":
            found["motions"].append(str(attrs.get("data-effect-motion") or "").strip().lower())
        elif "/captions-" in source or identifier.startswith("captions") or identifier == "narrator-captions":
            found["captions"] += 1
        elif source:
            found["graphics"] += 1
    return found


def _merged(spans):
    merged = []
    for start, end in sorted(spans):
        if merged and start - merged[-1][1] <= GAP_S:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _item(check, ok, detail):
    return {"check": check, "ok": ok, "detail": detail}


def check(path, elements):
    """One item per choice the brief states; a brief that cannot be read is one item, off."""
    try:
        plan = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(plan, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as error:
        return [_item("brief", False, f"{PLAN_FILE} could not be read ({type(error).__name__})")]
    edit = plan.get("edit") if isinstance(plan.get("edit"), dict) else {}
    seen = facts(elements)
    zooms = seen["zooms"] + sum(1 for name in seen["motions"] if "push" in name or "zoom" in name)
    shakes = sum(1 for name in seen["motions"] if "shake" in name or "flash" in name or "impact" in name)
    effects = seen["zooms"] + seen["filters"] + len(seen["motions"]) + seen["graphics"] + seen["broll"]
    items = []

    duration = seen["duration"]
    most, about = _number(edit.get("max_seconds")), _number(edit.get("about_seconds"))
    if duration is not None and most:
        items.append(_item("length", duration <= most + ROUNDING_S, f"{duration:.1f} s for at most {most:g} s"))
    elif duration is not None and about:
        items.append(_item("length", abs(duration - about) <= ABOUT * about, f"{duration:.1f} s for about {about:g} s"))

    several = len(seen["files"]) > 1
    kept = _merged(seen["kept"])
    for moment in _list(edit.get("must_keep")):
        text = moment.get("text", moment.get("words", "")) if isinstance(moment, dict) else str(moment)
        start = _number(moment.get("start")) if isinstance(moment, dict) else None
        end = _number(moment.get("end")) if isinstance(moment, dict) else None
        if several:
            items.append(_item("must-keep", None, f"\"{text}\": the cut plays several videos; check it by hand"))
        elif start is None or end is None:
            items.append(_item("must-keep", None, f"\"{text}\" has no source times; check it by hand"))
        else:
            held = any(a <= start and end <= b for a, b in kept)
            items.append(_item("must-keep", held, f"\"{text}\" ({start:g} to {end:g} s in the source) "
                               + ("is in the kept speech" if held else "is cut")))

    for name in _list(edit.get("off")):
        code = _code(name)
        if code == "captions":
            items.append(_item("off", seen["captions"] == 0, f"captions: {seen['captions']} caption host(s) mounted"))
        elif code in ("music", "background_music"):
            items.append(_item("off", False if seen["music"] else None,
                               f"music: {seen['music']} music track(s) mounted; make no add_music call"))
        elif code in ("zoom", "zooms", "punch_ins"):
            items.append(_item("off", zooms == 0, f"{name}: {zooms} zoom or push-in host(s) mounted"))
        elif code in ("motion_graphics", "graphics"):
            items.append(_item("off", seen["graphics"] == 0, f"{name}: {seen['graphics']} graphic host(s) mounted"))
        elif code in ("b_roll", "broll"):
            items.append(_item("off", seen["broll"] == 0, f"{name}: {seen['broll']} B-roll clip(s) mounted"))
        elif code in ("effects", "shake", "flash"):
            count = effects if code == "effects" else shakes
            items.append(_item("off", count == 0, f"{name}: {count} host(s) mounted"))
        elif code in ("sound_effects", "sfx"):
            items.append(_item("off", None, f"{name}: place no sound effects after publishing"))
        else:
            items.append(_item("off", None, f"{name}: no file shows this; check it by hand"))
    if "captions" in [_code(name) for name in _list(edit.get("on"))]:
        items.append(_item("on", True if seen["captions"] else None, f"captions: {seen['captions']} caption host(s) mounted"
                           + ("" if seen["captions"] else "; check again once they are written")))

    for dont in _list(edit.get("dont")):
        text = str(dont).lower()
        if ZOOM.search(text):
            items.append(_item("don't", zooms == 0, f"\"{dont}\": {zooms} zoom or push-in host(s) mounted"))
        elif SHAKE.search(text):
            items.append(_item("don't", shakes == 0, f"\"{dont}\": {shakes} shake or flash host(s) mounted"))
        elif MUSIC.search(text):
            items.append(_item("don't", False if seen["music"] else None,
                               f"\"{dont}\": {seen['music']} music track(s) mounted; make no add_music call"))
        elif BROLL.search(text):
            items.append(_item("don't", seen["broll"] == 0, f"\"{dont}\": {seen['broll']} B-roll clip(s) mounted"))
        elif GRAPHICS.search(text):
            items.append(_item("don't", seen["graphics"] == 0, f"\"{dont}\": {seen['graphics']} graphic host(s) mounted"))
        elif SOUND.search(text):
            items.append(_item("don't", None, f"\"{dont}\": place no sound effects after publishing"))
        elif EFFECTS.search(text):
            items.append(_item("don't", effects == 0, f"\"{dont}\": {effects} effect, graphic or B-roll host(s) mounted"))
        else:
            items.append(_item("don't", None, f"\"{dont}\": no file shows this; check it by hand"))

    depth = _code(edit.get("depth"))
    if depth in QUIET_DEPTHS:
        items.append(_item("depth", effects == 0, f"{depth}: {effects} effect, graphic or B-roll host(s) mounted"))
    elif depth == "light_polish":
        items.append(_item("depth", shakes == 0, f"light_polish: {shakes} shake or flash host(s) mounted"))
    return items

