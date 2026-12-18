"""Which video a speaker clip's file belongs to, on a project cut from several videos.

The editing-script sync (editing_script_sync.py) and the commit checks run offline
(source_files.py) place every path by these rules, as the editor does.
"""

import math
import re

RAW_AUDIO = {"public/source.mp3", "public/source.enhanced.mp3"}
# An enhanced copy that replaced the first one, at a path of its own: `<stem>.enhanced.v2.mp3`, then v3 and on.
ENHANCED_VERSION = re.compile(r"(\.enhanced)\.v[1-9][0-9]*(?=\.mp3$)")
# A source video's proxy is `<stem>.mp4` and its full-res file of record `<stem>_full.mp4`;
# its recorded voice is `<stem>.mp3`.
SOURCE_VIDEO_EXTENSION = ".mp4"
FULL_RES_SUFFIX = "_full"
VOICE_EXTENSION = ".mp3"
ENHANCED_VOICE_SUFFIX = ".enhanced"
# The voice of a project cut from several videos as the mix bakes it when it mixes the voice
# alone: every span from its own file, spliced into one stem on the cut's clock. An audio clip
# playing it plays its picture's file.
SPLICED_VOICE = re.compile(r"out/audio/voice-[0-9a-f]+\.m4a")
# The mix finishing points the speaker audio of a project cut from one video at.
VOICE_MIX = re.compile(r"out/audio/[0-9a-f]+\.m4a")


def _source_path(value):
    """A media path as a whole, without a query, fragment, or leading `./` or `/`."""
    if not isinstance(value, str):
        return ""
    path = re.split(r"[?#]", value.strip(), maxsplit=1)[0]
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def _source_stem(value):
    """The stem a source video path shares with its other variant, or "" for a non-video."""
    path = _source_path(value)
    if not path.endswith(SOURCE_VIDEO_EXTENSION):
        return ""
    stem = path[: -len(SOURCE_VIDEO_EXTENSION)]
    return stem.removesuffix(FULL_RES_SUFFIX)


def _voice_path(path):
    """A voice path with an enhanced copy named as the first one, which every voice rule is written for."""
    return ENHANCED_VERSION.sub(r"\1", path)


def _integral_ms(value):
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value == int(value)
    )


def _sources(doc):
    """The `sources` list of a project cut from several videos, or None.

    None for a document with no list, an invalid one, or one naming a single video: the
    service reads an invalid list as no list, and such a document syncs as one video,
    exactly as before.
    """
    value = doc.get("sources") if isinstance(doc, dict) else None
    if not isinstance(value, list) or len(value) < 2:
        return None
    ids = set()
    for entry in value:
        if not (
            isinstance(entry, dict)
            and set(entry) == {"id", "path", "duration"}
            and isinstance(entry["id"], str)
            and entry["id"]
            and isinstance(entry["path"], str)
            and _integral_ms(entry["duration"])
            and entry["id"] not in ids
        ):
            return None
        ids.add(entry["id"])
    return value


def _video_file(path, sources):
    """The id of the video a speaker video clip's `src` is a file of, matched by stem."""
    stem = _source_stem(path)
    matches = [entry["id"] for entry in sources if stem and _source_stem(entry["path"]) == stem]
    if len(matches) != 1:
        raise ValueError("editing_script_clip_file_unplaced")
    return matches[0]


def _voice_file(path, sources):
    """The id of the video whose recorded voice a speaker audio clip plays: the project's
    first video's `public/source.mp3` (or its isolated swap), else `<stem>.mp3` beside a
    later video's file. None for the spliced voice, which plays each clip's own picture."""
    if SPLICED_VOICE.fullmatch(path):
        return None
    path = _voice_path(path)
    if path in RAW_AUDIO:
        return sources[0]["id"]
    if not path.endswith(VOICE_EXTENSION):
        raise ValueError("editing_script_clip_file_unplaced")
    stem = path[: -len(VOICE_EXTENSION)]
    stem = stem.removesuffix(ENHANCED_VOICE_SUFFIX)
    return _video_file(stem + SOURCE_VIDEO_EXTENSION, sources)


def _media_paths(sources):
    """Every media path a multi-source document may name: each video and its voice."""
    paths = set(RAW_AUDIO)
    for entry in sources:
        path = _source_path(entry["path"])
        paths.add(path)
        if path.endswith(SOURCE_VIDEO_EXTENSION):
            stem = path[: -len(SOURCE_VIDEO_EXTENSION)]
            paths.add(stem + VOICE_EXTENSION)
            paths.add(stem + ENHANCED_VOICE_SUFFIX + VOICE_EXTENSION)
    return paths
