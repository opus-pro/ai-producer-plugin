import json
import re

from editing_script_sync import EDITING_SCRIPT
from sync_sources import (
    ENHANCED_VOICE_SUFFIX,
    RAW_AUDIO,
    _source_path,
    _source_stem,
    _sources,
    _voice_path,
)

INDEX = "index.html"
SOURCES_HEADER_RULE = "multi_source_sources_header"
CLIP_FILE_RULE = "multi_source_clip_file"
ANCHOR_FILE_RULE = "multi_source_anchor_file"
SOURCE_RANGE_RULE = "source_range"
SOURCE_RANGE_TOLERANCE_S = 0.001
SPEAKER_CLIP = "speaker-clip"
LATER_VOICE = re.compile(r"^public/sources/([^/]+)\.mp3$")

HEADER_HINT = (
    "Keep the editing script's sources list as the project wrote it: one {id, path, duration} entry per "
    "video, the project's own upload first. Commit it with the index if the round changes either."
)
CLIP_HINT = (
    "Point each speaker clip's src at one video's path from the editing script's sources list (the first "
    "video is public/source.mp4, a later one public/sources/<id>.mp4), and its audio twin at the same "
    "video's .mp3."
)
ANCHOR_HINT = (
    'Give the element data-source-id="<id>" naming the video its data-src-anchor second is in, one of '
    "the ids in the editing script's sources list."
)
RANGE_HINT = (
    "Keep each speaker clip inside its own video: data-media-start at 0 or later, and data-media-start "
    "plus data-duration at most that video's length (the editing script's sources list gives each "
    "video's duration in ms). To play another video, point src at its path and pick a range inside it."
)


def source_id_of_media_path(src, sources):
    stem = _source_stem(src)
    if not stem or not isinstance(sources, list):
        return None
    matches = [
        entry["id"]
        for entry in sources
        if isinstance(entry, dict)
        and isinstance(entry.get("id"), str)
        and entry["id"]
        and _source_stem(entry.get("path")) == stem
    ]
    return matches[0] if len(matches) == 1 else None


def read_script(root):
    try:
        loaded = json.loads((root / EDITING_SCRIPT).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _value(attrs, name, default=None):
    if name not in attrs:
        return default
    return "" if attrs[name] is None else attrs[name]


def _classes(attrs):
    return (_value(attrs, "class") or "").split()


def _number(attrs, name, default=None):
    raw = _value(attrs, name, default)
    try:
        return None if raw is None else float(raw)
    except ValueError:
        return None


def _speaker_clips(elements, tag):
    return [
        attrs
        for name, attrs, _ in elements
        if name == tag and SPEAKER_CLIP in _classes(attrs) and "data-hf-id" in attrs
    ]


def _element_id(attrs):
    return _value(attrs, "id") or _value(attrs, "data-composition-id") or _value(attrs, "data-hf-id")


def _named(tag, attrs):
    ident = _element_id(attrs)
    return f'<{tag} id="{ident}">' if ident else f"<{tag}>"


def _occurrences(script):
    tracks = script.get("tracks") if script is not None else None
    for track in tracks if isinstance(tracks, list) else []:
        if not isinstance(track, dict) or track.get("type") != "av":
            continue
        if "canonicalCut" in track:
            cut = track["canonicalCut"]
            rows = cut.get("occurrences") if isinstance(cut, dict) else None
        else:
            items = track.get("items")
            rows = (
                [row for row in items if isinstance(row, dict) and "state" not in row]
                if isinstance(items, list)
                else None
            )
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]
    return []


def is_multi_source(elements, script):
    played = set()
    for attrs in _speaker_clips(elements, "video"):
        start, duration = (
            _number(attrs, "data-media-start", "0"),
            _number(attrs, "data-duration", "0"),
        )
        path = _source_path(_value(attrs, "src") or "")
        if start is not None and duration is not None and duration > 0 and path:
            played.add(path)
    listed = script.get("sources") if script is not None else None
    return (
        len(played) >= 2
        or (isinstance(listed, list) and len(listed) >= 2)
        or any(row.get("sourceId") is not None for row in _occurrences(script))
    )


def _issue(path, rule, code, message, hint, **where):
    item = {"code": code, "rule": rule, "file": path}
    item.update((key, value) for key, value in where.items() if value is not None)
    item.update(message=message, repair_hint=hint)
    return item


def _voice_source_id(src, header):
    path = _voice_path(_source_path(src))
    if path in RAW_AUDIO:
        return str(header[0]["id"])
    match = LATER_VOICE.match(path)
    if match is None:
        return None
    stem = match.group(1).removesuffix(ENHANCED_VOICE_SUFFIX)
    return source_id_of_media_path(f"public/sources/{stem}.mp4", header)


def _clip_issues(elements, header):
    issues, files = [], {}
    for attrs in _speaker_clips(elements, "video"):
        src = _value(attrs, "src") or ""
        source_id = source_id_of_media_path(src, header)
        if source_id is None:
            issues.append(
                _issue(
                    INDEX,
                    CLIP_FILE_RULE,
                    "clip_file_unplaced",
                    "Speaker clip {} plays {!r}, which is not the path of a video in the editing script's sources "
                    "list, so the project cannot tell which video it plays.".format(_named("video", attrs), src),
                    CLIP_HINT,
                    element="video",
                    element_id=_element_id(attrs),
                    attribute="src",
                    actual=src,
                )
            )
            continue
        files[_value(attrs, "data-hf-id")] = source_id
    for attrs in _speaker_clips(elements, "audio"):
        voice = _voice_source_id(_value(attrs, "src") or "", header)
        picture = files.get(_value(attrs, "data-hf-id"))
        if voice is None or picture is None or voice == picture:
            continue
        issues.append(
            _issue(
                INDEX,
                CLIP_FILE_RULE,
                "audio_twin_other_file",
                "Speaker audio clip {} plays the voice of video {!r} under the picture of video {!r}, so the "
                "sound would not match the speaker.".format(_named("audio", attrs), voice, picture),
                CLIP_HINT,
                element="audio",
                element_id=_element_id(attrs),
                attribute="src",
                expected=picture,
                actual=voice,
            )
        )
    return issues


def _anchor_issues(elements, ids):
    issues = []
    for tag, attrs, _ in elements:
        if "data-src-anchor" not in attrs or SPEAKER_CLIP in _classes(attrs):
            continue
        named = _value(attrs, "data-source-id")
        if named in ids:
            continue
        missing = not named
        message = (
            "{} holds a source second (data-src-anchor) but does not name the video it is in."
            if missing
            else "{} names video {!r}, which is not in the editing script's sources list."
        )
        issues.append(
            _issue(
                INDEX,
                ANCHOR_FILE_RULE,
                "anchor_file_missing" if missing else "anchor_file_unknown",
                message.format(_named(tag, attrs), named),
                ANCHOR_HINT,
                element=tag,
                element_id=_element_id(attrs),
                attribute="data-source-id",
                actual=named,
            )
        )
    return issues


def _range_issues(elements, header):
    lengths = {str(entry["id"]): float(str(entry["duration"])) / 1000.0 for entry in header}
    issues = []
    for attrs in _speaker_clips(elements, "video"):
        source_id = source_id_of_media_path(_value(attrs, "src") or "", header)
        start, duration = (
            _number(attrs, "data-media-start"),
            _number(attrs, "data-duration"),
        )
        if source_id is None or start is None or duration is None:
            continue
        length, end = lengths[source_id], start + duration
        if start >= -SOURCE_RANGE_TOLERANCE_S and end <= length + SOURCE_RANGE_TOLERANCE_S:
            continue
        before = start < -SOURCE_RANGE_TOLERANCE_S
        tail = (
            "but a video starts at 0s."
            if before
            else f"but that video is only {length:.3f}s long, so the export has nothing to play past it."
        )
        issues.append(
            _issue(
                INDEX,
                SOURCE_RANGE_RULE,
                "clip_before_source_start" if before else "clip_past_source_end",
                "Speaker clip {} plays video {!r} from {:.3f}s to {:.3f}s, {}".format(
                    _named("video", attrs), source_id, start, end, tail
                ),
                RANGE_HINT,
                element="video",
                element_id=_element_id(attrs),
                attribute="data-media-start" if before else "data-duration",
                expected="0.000" if before else f"{length:.3f}",
                actual=f"{start:.3f}" if before else f"{end:.3f}",
            )
        )
    return issues


def issues(elements, script):
    if not is_multi_source(elements, script):
        return []
    header = _sources(script)
    if header is None:
        return [
            _issue(
                EDITING_SCRIPT if script is not None else INDEX,
                SOURCES_HEADER_RULE,
                "sources_header_missing",
                "This project is cut from more than one video, but the editing script has no sources list "
                "naming each video, so nothing says which video a clip or an anchor plays.",
                HEADER_HINT,
                expected="sources: two or more {id, path, duration} entries",
            )
        ]
    clips = _clip_issues(elements, header)
    anchors = _anchor_issues(elements, {str(entry["id"]) for entry in header})
    return clips + anchors + ([] if clips else _range_issues(elements, header))
