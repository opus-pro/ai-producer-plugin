import json
import math
import os
import re
from pathlib import Path

PLAN_FILE = "brief.json"
ABOUT = 0.10
ROUNDING_S = 0.05
GAP_S = 1.0
QUIET_DEPTHS = ("captions_only", "clean_up")

ZOOM = re.compile(r"\bzoom(?:s|ing)?\b|\bpunch[- ]?ins?\b|\bpush[- ]?ins?\b")
SHAKE = re.compile(r"\bshak(?:e|es|ing)\b|\bflash(?:es)?\b")
MUSIC = re.compile(r"\bmusic\b|\bbgm\b")
BROLL = re.compile(r"\bb-?roll\b|\bstock (?:footage|clips?|video)\b")
GRAPHICS = re.compile(r"\bgraphics?\b|\banimations?\b|\btext overlays?\b")
SOUND = re.compile(r"\bsound effects?\b|\bsfx\b")
EFFECTS = re.compile(r"\beffects?\b")
# The same labels and line count the plugin e2e harness reads from the transcript.
PLAN_LABEL = re.compile(r"[(\[](?:you said|saved|from your video|our pick|answered)\b", re.IGNORECASE)
# A plan in another language carries translated labels, which only a reader can judge.
ANY_LABEL = re.compile(r"[(\[\uff08\u3010][^()\[\]\uff08\uff09\u3010\u3011]+[)\]\uff09\u3011][\s.\u3002]*$")
MIN_PLAN_LINES = 3
PLAN_SHOWN_CHECK = "plan shown"


def plan_path(workspace):
    return Path(workspace).resolve().parent / PLAN_FILE


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if not math.isnan(number) else None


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


def _record_element(found, tag, attrs):
    classes = _classes(attrs)
    if attrs.get("id") == "stage":
        found["duration"] = _number(attrs.get("data-duration"))
        return
    speaker = attrs.get("id") in ("speaker", "speaker-audio") or "speaker-clip" in classes
    if tag == "video" and speaker:
        start, length = (
            _number(attrs.get("data-media-start", "0")),
            _number(attrs.get("data-duration")),
        )
        found["files"].add(_file(attrs))
        if start is not None and length:
            found["kept"].append((start, start + length))
        return
    if tag == "audio" and not speaker:
        label = " ".join(str(attrs.get(key) or "") for key in ("id", "class", "src", "data-title")).lower()
        if MUSIC.search(label):
            found["music"] += 1
        return
    if tag in ("video", "img") and not speaker and "clip" in classes:
        found["broll"] += 1
        return
    _record_host_effect(found, attrs)


def _record_host_effect(found, attrs):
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


def facts(elements):
    found = {
        "duration": None,
        "kept": [],
        "files": set(),
        "captions": 0,
        "zooms": 0,
        "filters": 0,
        "motions": [],
        "graphics": 0,
        "broll": 0,
        "music": 0,
    }
    for tag, attrs, depth in elements:
        if not depth:
            _record_element(found, tag, attrs)
    return found


def _merged(spans):
    merged = []
    for start, end in sorted(spans):
        if merged and start - merged[-1][1] <= GAP_S:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _item(check, detail, *, ok):
    return {"check": check, "ok": ok, "detail": detail}


def _plan_text(value):
    if isinstance(value, list):
        return "\n".join(str(line) for line in value)
    return value if isinstance(value, str) else ""


# Where the plan went: `sent` records `reply_text` only after reading it in a reply the user saw.
PLAN_SEEN_KEY = "plan_seen"
PLAN_SEEN_REPLY = "reply_text"
PLAN_SEEN_UNVERIFIED = "unverified"
PLAN_ANCHOR_KEY = "plan_anchor"
SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{7,127}")


def session_id():
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    return session if SESSION_ID.fullmatch(session) else None


def conversation_log():
    """This conversation's log, when the host keeps one this script can read; None otherwise.

    Claude Code puts the session id in every command's environment and writes each message of the session
    to `<config>/projects/<folder>/<session id>.jsonl` before the next tool runs. Other hosts keep no such
    file, so the plan step there cannot see what the user saw.
    """
    session = session_id()
    if session is None:
        return None
    config = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    projects = (Path(config).expanduser() if config else Path.home() / ".claude") / "projects"
    try:
        found = [path for path in projects.glob(f"*/{session}.jsonl") if path.is_file()]
    except OSError:
        return None
    return max(found, key=lambda path: path.stat().st_mtime) if found else None


def log_size(log):
    try:
        return log.stat().st_size
    except OSError:
        return None


def reply_texts(log, offset=0):
    """The reply text blocks the user saw in `log` from byte `offset` on, oldest first; None if unreadable.

    Only `text` blocks reach the user. Reasoning, and a summary or narration written inside it, never do.
    """
    try:
        with Path(log).open("rb") as handle:
            handle.seek(max(int(offset or 0), 0))
            data = handle.read()
    except (OSError, TypeError, ValueError):
        return None
    texts = []
    for line in data.decode("utf-8", "replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("type") != "assistant" or row.get("isSidechain"):
            continue
        content = (row.get("message") or {}).get("content")
        texts.extend(
            block["text"]
            for block in (content if isinstance(content, list) else ())
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        )
    return texts


# A plan line in any language: a bullet or a "Name:" line that carries a bracketed label, which may be followed
# by a few more words, such as "- Música: ninguna (nuestra elección). Efectos activados."
PLAN_LINE = re.compile(
    r"^(?:[-*\u2022]|\d+[.)]|\**[^\s:：*]{1,40}\**\s?[:：])\s*.*[(\uff08][^()\uff08\uff09]{2,60}[)\uff09]"
)


def labeled_lines(text):
    """The lines of `text` that say how they were settled, in English or translated."""
    lines = [line.strip() for line in _plan_text(text).splitlines()]
    return [
        line for line in lines if line and (PLAN_LABEL.search(line) or ANY_LABEL.search(line) or PLAN_LINE.search(line))
    ]


def plan_in_replies(texts):
    """The plan lines of the first reply holding at least `MIN_PLAN_LINES` labeled lines, else []."""
    for text in texts or ():
        lines = labeled_lines(text)
        if len(lines) >= MIN_PLAN_LINES:
            return lines
    return []


def _valid_anchor(plan):
    """Return `(session, offset)` when `plan_anchor` is well-formed, else `(None, None)`."""
    anchor = plan.get(PLAN_ANCHOR_KEY)
    if not isinstance(anchor, dict):
        return None, None
    session = anchor.get("session")
    offset = anchor.get("offset")
    if (
        isinstance(session, str)
        and SESSION_ID.fullmatch(session)
        and isinstance(offset, int)
        and not isinstance(offset, bool)
        and offset >= 0
    ):
        return session, offset
    return None, None


def _anchor_offset(plan):
    """Where the log stood at `show`, when `show` ran in this same session; None otherwise."""
    anchor_session, offset = _valid_anchor(plan)
    return offset if anchor_session is not None and anchor_session == session_id() else None


def _from_other_session(plan):
    """True when `plan` carries a valid anchor from another session and was verified there."""
    anchor_session, _ = _valid_anchor(plan)
    return anchor_session is not None and anchor_session != session_id() and plan.get(PLAN_SEEN_KEY) == PLAN_SEEN_REPLY


def _seen_in_conversation(plan, log):
    """Hold a plan that claims it went out to the replies the user saw after `show`."""
    offset = _anchor_offset(plan)
    texts = reply_texts(log, offset or 0) if offset is not None else None
    if plan.get(PLAN_SEEN_KEY) != PLAN_SEEN_REPLY or texts is None:
        return _item(
            PLAN_SHOWN_CHECK,
            "plan_shown is true but the plan step never read the plan in a reply the user saw; this is about "
            "the brief, not the edit: set plan_shown to false, and send the plan lines as reply text before "
            "more edit work",
            ok=False,
        )
    lines = plan_in_replies(texts)
    if len(lines) < MIN_PLAN_LINES:
        return _item(
            PLAN_SHOWN_CHECK,
            "no reply the user saw after the plan step holds the plan's labeled lines; this is about the "
            "brief, not the edit: set plan_shown to false",
            ok=False,
        )
    return _item(PLAN_SHOWN_CHECK, f"{len(lines)} labeled line(s) in a reply the user saw", ok=True)


def shown(plan):
    log = conversation_log()
    if plan.get("plan_shown") is not True:
        if log is not None and _anchor_offset(plan) is not None and plan.get(PLAN_SEEN_KEY) == PLAN_SEEN_UNVERIFIED:
            return _item(
                PLAN_SHOWN_CHECK,
                "the plan never reached the user as reply text before the edit; say its lines in the hand-back",
                ok=False,
            )
        return None
    if log is not None and not _from_other_session(plan):
        return _seen_in_conversation(plan, log)
    return _shown_in_plan_text(plan)


def _shown_in_plan_text(plan):
    """On a host with no readable log, the plan text is all there is to hold the claim to."""
    lines = [line.strip() for line in _plan_text(plan.get("plan_text")).splitlines()]
    labeled = sum(1 for line in lines if PLAN_LABEL.search(line))
    fix = (
        "; this is about the brief, not the edit: record the plan as sent in "
        "plan_text, or set plan_shown to false if no plan reached the user before the edit"
    )
    if labeled >= MIN_PLAN_LINES:
        return _item(PLAN_SHOWN_CHECK, f"{labeled} labeled line(s) in plan_text", ok=True)
    if not any(lines):
        return _item(
            PLAN_SHOWN_CHECK,
            "plan_shown is true but there is no plan_text" + fix,
            ok=False,
        )
    if len(labeled_lines(plan.get("plan_text"))) >= MIN_PLAN_LINES:
        return _item(
            PLAN_SHOWN_CHECK,
            "plan_text labels are not in English; check by hand that at least "
            f"{MIN_PLAN_LINES} lines each say how they were settled",
            ok=None,
        )
    return _item(
        PLAN_SHOWN_CHECK,
        f"plan_shown is true but plan_text holds {labeled} labeled line(s), fewer than {MIN_PLAN_LINES}" + fix,
        ok=False,
    )


def _check_length(edit, duration):
    most, about = _number(edit.get("max_seconds")), _number(edit.get("about_seconds"))
    if duration is not None and most:
        return _item(
            "length",
            f"{duration:.1f} s for at most {most:g} s",
            ok=duration <= most + ROUNDING_S,
        )
    if duration is not None and about:
        return _item(
            "length",
            f"{duration:.1f} s for about {about:g} s",
            ok=abs(duration - about) <= ABOUT * about,
        )
    return None


def _check_must_keep(edit, seen):
    several = len(seen["files"]) > 1
    kept = _merged(seen["kept"])
    items = []
    for moment in _list(edit.get("must_keep")):
        text = moment.get("text", moment.get("words", "")) if isinstance(moment, dict) else str(moment)
        start = _number(moment.get("start")) if isinstance(moment, dict) else None
        end = _number(moment.get("end")) if isinstance(moment, dict) else None
        if several:
            items.append(
                _item(
                    "must-keep",
                    f'"{text}": the cut plays several videos; check it by hand',
                    ok=None,
                )
            )
        elif start is None or end is None:
            items.append(
                _item(
                    "must-keep",
                    f'"{text}" has no source times; check it by hand',
                    ok=None,
                )
            )
        else:
            held = any(a <= start and end <= b for a, b in kept)
            items.append(
                _item(
                    "must-keep",
                    f'"{text}" ({start:g} to {end:g} s in the source) '
                    + ("is in the kept speech" if held else "is cut"),
                    ok=held,
                )
            )
    return items


def _check_off_item(name, seen, zooms, shakes, effects):
    code = _code(name)
    if code == "captions":
        ok, detail = seen["captions"] == 0, f"captions: {seen['captions']} caption host(s) mounted"
    elif code in ("music", "background_music"):
        ok, detail = (
            False if seen["music"] else None,
            f"music: {seen['music']} music track(s) mounted; make no add_music call",
        )
    elif code in ("zoom", "zooms", "punch_ins"):
        ok, detail = zooms == 0, f"{name}: {zooms} zoom or push-in host(s) mounted"
    elif code in ("motion_graphics", "graphics"):
        ok, detail = seen["graphics"] == 0, f"{name}: {seen['graphics']} graphic host(s) mounted"
    elif code in ("b_roll", "broll"):
        ok, detail = seen["broll"] == 0, f"{name}: {seen['broll']} B-roll clip(s) mounted"
    elif code in ("effects", "shake", "flash"):
        count = effects if code == "effects" else shakes
        ok, detail = count == 0, f"{name}: {count} host(s) mounted"
    elif code in ("sound_effects", "sfx"):
        ok, detail = None, f"{name}: place no sound effects after publishing"
    else:
        ok, detail = None, f"{name}: no file shows this; check it by hand"
    return _item("off", detail, ok=ok)


def _check_dont_item(dont, seen, zooms, shakes, effects):
    text = str(dont).lower()
    if ZOOM.search(text):
        ok, detail = zooms == 0, f'"{dont}": {zooms} zoom or push-in host(s) mounted'
    elif SHAKE.search(text):
        ok, detail = shakes == 0, f'"{dont}": {shakes} shake or flash host(s) mounted'
    elif MUSIC.search(text):
        ok, detail = (
            False if seen["music"] else None,
            f'"{dont}": {seen["music"]} music track(s) mounted; make no add_music call',
        )
    elif BROLL.search(text):
        ok, detail = seen["broll"] == 0, f'"{dont}": {seen["broll"]} B-roll clip(s) mounted'
    elif GRAPHICS.search(text):
        ok, detail = seen["graphics"] == 0, f'"{dont}": {seen["graphics"]} graphic host(s) mounted'
    elif SOUND.search(text):
        ok, detail = None, f'"{dont}": place no sound effects after publishing'
    elif EFFECTS.search(text):
        ok, detail = effects == 0, f'"{dont}": {effects} effect, graphic or B-roll host(s) mounted'
    else:
        ok, detail = None, f'"{dont}": no file shows this; check it by hand'
    return _item("don't", detail, ok=ok)


def _check_depth(edit, shakes, effects):
    depth = _code(edit.get("depth"))
    if depth in QUIET_DEPTHS:
        return _item(
            "depth",
            f"{depth}: {effects} effect, graphic or B-roll host(s) mounted",
            ok=effects == 0,
        )
    if depth == "light_polish":
        return _item(
            "depth",
            f"light_polish: {shakes} shake or flash host(s) mounted",
            ok=shakes == 0,
        )
    return None


def check(path, elements):
    try:
        plan = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [
            _item(
                "brief",
                f"{PLAN_FILE} could not be read ({type(error).__name__})",
                ok=False,
            )
        ]
    if not isinstance(plan, dict):
        return [_item("brief", f"{PLAN_FILE} could not be read (ValueError)", ok=False)]
    edit = plan.get("edit") if isinstance(plan.get("edit"), dict) else {}
    seen = facts(elements)
    zooms = seen["zooms"] + sum(1 for name in seen["motions"] if "push" in name or "zoom" in name)
    shakes = sum(1 for name in seen["motions"] if "shake" in name or "flash" in name or "impact" in name)
    effects = seen["zooms"] + seen["filters"] + len(seen["motions"]) + seen["graphics"] + seen["broll"]
    items = []
    length_item = _check_length(edit, seen["duration"])
    if length_item is not None:
        items.append(length_item)
    items.extend(_check_must_keep(edit, seen))
    items.extend(_check_off_item(name, seen, zooms, shakes, effects) for name in _list(edit.get("off")))
    if "captions" in [_code(name) for name in _list(edit.get("on"))]:
        items.append(
            _item(
                "on",
                f"captions: {seen['captions']} caption host(s) mounted"
                + ("" if seen["captions"] else "; check again once they are written"),
                ok=True if seen["captions"] else None,
            )
        )
    items.extend(_check_dont_item(dont, seen, zooms, shakes, effects) for dont in _list(edit.get("dont")))
    depth_item = _check_depth(edit, shakes, effects)
    if depth_item is not None:
        items.append(depth_item)
    record = shown(plan)
    if record is not None:
        items.append(record)
    return items
