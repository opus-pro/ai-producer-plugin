#!/usr/bin/env python3
"""Synchronize a fetched EditingScript with the speaker cut in index.html, offline.

Only the AV and caption projections change, and the caption moments a cut carries
(caption_carry.py). Unsupported media clocks are refused before any file is written.

A project cut from several videos (a valid `sources` list of two or more) is synced
file by file: each speaker clip's file is the video its `src` names, every bound and
order rule holds within that file, each AV clip records its file as `sourceId`, and a
caption word is placed only on its own file's clips. Seconds of two files never compare.
A single-video document is synced on its one clock, and keeps its mounted captions only
through a trim of about a frame.
"""

import argparse
import json
import math
import os
import re
import stat
import tempfile
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from baked_mix import check_mix_file
from caption_carry import (
    REBAKE,
    caption_refusal_fields,
    carry_captions,
    names_captions,
    retrim_captions,
    service_captions,
)
from caption_seams import in_output_order, monotonic, spanning, split_at_seams
from caption_word_ids import DuplicateWordId, refusal_fields, with_unique_word_ids
from cut_sequence import fold_tombstones, new_source_reuse
from export_length import (
    DELETED_ATTR,
)
from export_length import (
    appended_footage_end as _appended_footage_end,
)
from export_length import (
    video_src as _video_src,
)
from speaker_clip_ids import name_speaker_clips
from sync_sources import (
    RAW_AUDIO,
    SPLICED_VOICE,
    VOICE_MIX,
    _media_paths,
    _source_stem,
    _sources,
    _video_file,
    _voice_file,
    _voice_path,
)

EDITING_SCRIPT = "compositions/editing-script.json"
AV_TRACK_ID = "t-av"
REMOVAL_REASON = {"kind": "agent", "by": "lui"}
TIMES = ("srcStart", "srcEnd", "timelineIn", "timelineOut")
MAX_WORKSPACE_TEXT_BYTES = 32 * 1024 * 1024
TIMING_TOLERANCE_MS = Decimal(1)
# Two clips this close in one file play it without a break: cut times are written to the microsecond.
CONTINUOUS_SOURCE_MS = Decimal("0.01")
LANE_TIMES = ("data-start", "data-media-start", "data-duration")


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _local_path(value):
    _require(isinstance(value, str) and bool(value), "editing_script_unsupported_source")
    parsed = urlsplit(value)
    _require(
        not (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment),
        "editing_script_unsupported_source",
    )
    path = unquote(parsed.path)
    while path.startswith("./"):
        path = path[2:]
    _require(
        not path.startswith("/") and ".." not in path.split("/"),
        "editing_script_unsupported_source",
    )
    return path


def _decimal_milliseconds(value):
    try:
        number = Decimal(str(value))
        _require(number.is_finite() and number >= 0, "editing_script_invalid_timing")
        return number * 1000
    except (InvalidOperation, TypeError, OverflowError):
        raise ValueError("editing_script_invalid_timing") from None


def _round_milliseconds(value):
    try:
        return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except (InvalidOperation, OverflowError):
        raise ValueError("editing_script_invalid_timing") from None


def _milliseconds(value):
    return _round_milliseconds(_decimal_milliseconds(value))


def _own_video_uri(uri, file, sources):
    stem = _source_stem(_local_path(uri))
    own = next(entry for entry in sources if entry["id"] == file)
    return bool(stem) and stem == _source_stem(own["path"])


def _source_duration(file, sources):
    return Decimal(int(next(entry["duration"] for entry in sources if entry["id"] == file)))


VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }
)


class _Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []
        self.templates = 0
        self.open = []
        self.root_videos = []
        self.stage_children = []
        self.video_sources = {}

    def handle_starttag(self, tag, attrs):
        keys = [key for key, _ in attrs]
        _require(len(set(keys)) == len(keys), "editing_script_duplicate_attribute")
        if tag == "template":
            self.templates += 1
        attrs = dict(attrs)
        if not self.templates:
            self.elements.append((tag, attrs))
            if tag == "video" and self._in_stage_outside_hosts():
                self.root_videos.append(attrs)
            if self.open and self.open[-1][1]:
                self.stage_children.append((tag, attrs))
            if tag == "source" and self.open and self.open[-1][0] == "video" and self.open[-1][3] is not None:
                self.video_sources.setdefault(id(self.open[-1][3]), []).append(attrs.get("src"))
        if tag not in VOID_TAGS:
            self.open.append(
                (
                    tag,
                    attrs.get("id") == "stage",
                    "visual-host" in (attrs.get("class") or "").split()
                    or "data-composition-src" in attrs
                    or DELETED_ATTR in attrs,
                    None if self.templates else attrs,
                )
            )

    def _in_stage_outside_hosts(self):
        for _, is_stage, is_host, _ in reversed(self.open):
            if is_stage:
                return True
            if is_host:
                return False
        return False

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "template":
            self.templates = max(0, self.templates - 1)
        for position in range(len(self.open) - 1, -1, -1):
            if self.open[position][0] == tag:
                del self.open[position:]
                break


def _timing(attrs, single):
    for key in (
        "data-playback-rate",
        "data-playbackrate",
        "data-speed",
        "playbackrate",
    ):
        if key in attrs:
            _require(attrs[key] in {"1", "1.0"}, "editing_script_unsupported_speed")
    _require("data-duration" in attrs, "editing_script_invalid_timing")
    if not single:
        _require(
            "data-start" in attrs and "data-media-start" in attrs,
            "editing_script_invalid_timing",
        )
    start = _decimal_milliseconds(attrs.get("data-start", "0"))
    source = _decimal_milliseconds(attrs.get("data-media-start", "0"))
    duration = _decimal_milliseconds(attrs["data-duration"])
    _require(duration > 0, "editing_script_invalid_timing")
    return start, source, duration


def _read_speaker_lane(elements, tag, video_path, sources):
    key = "speaker" if tag == "video" else "speaker-audio"
    candidates = [
        attrs
        for item_tag, attrs in elements
        if item_tag == tag and (attrs.get("id") == key or "speaker-clip" in (attrs.get("class") or "").split())
    ]
    _require(bool(candidates), "editing_script_missing_speaker_lane")
    _require(candidates[0].get("id") == key, "editing_script_speaker_order")
    ids = [attrs.get("id") for attrs in candidates]
    _require(
        all(ids) and len(set(ids)) == len(ids),
        "editing_script_duplicate_speaker_id",
    )
    single = len(candidates) == 1 and "speaker-clip" not in candidates[0].get("class", "").split()
    lane, lane_files = [], []
    for attrs in candidates:
        _require(
            single or "speaker-clip" in (attrs.get("class") or "").split(),
            "editing_script_ambiguous_speaker_lane",
        )
        path = _local_path(attrs.get("src"))
        if sources is None:
            mixed = tag == "audio" and bool(VOICE_MIX.fullmatch(path))
            _require(
                mixed or (path == video_path if tag == "video" else _voice_path(path) in RAW_AUDIO),
                "editing_script_unsupported_source",
            )
            if tag == "audio":
                # The mix is baked on the cut's clock, so its in-point is the clip's place on the cut.
                lane_files.append(None if mixed else path)
        else:
            lane_files.append(_video_file(path, sources) if tag == "video" else _voice_file(path, sources))
        identifier = attrs.get("data-hf-id") or ("clip-0" if single else None)
        _require(
            isinstance(identifier, str) and bool(identifier),
            "editing_script_missing_clip_id",
        )
        lane.append((identifier, *_timing(attrs, single)))
    _require(
        len({row[0] for row in lane}) == len(lane),
        "editing_script_duplicate_clip_id",
    )
    return lane, lane_files, single


def _speaker_cut(html, source, sources=None):
    clips, elements, _ = _read_speaker_cut(html, source, sources)
    return clips, elements


def _check_lane_pairs(lanes, audio_files, elements, sources):
    """Each speaker audio plays its video's window: on the source clock, on the cut, or as a slice of one baked mix."""
    mix = sources is None and _mix_slices(audio_files, elements)
    spliced = [file is None for file in audio_files] or [False] * len(lanes["audio"])
    for video, audio, on_cut in zip(lanes["video"], lanes["audio"], spliced):
        if mix:
            # Every clip plays a slice of one baked voice: a split, trim or reorder leaves each slice where it sat in
            # that mix, so its in-point is a second of the mix, which `_check_mix` bounds by the mix's length.
            _require(
                video[0] == audio[0]
                and abs(video[1] - audio[1]) <= TIMING_TOLERANCE_MS
                and abs(video[3] - audio[3]) <= TIMING_TOLERANCE_MS,
                "editing_script_av_lane_mismatch",
            )
            continue
        # The spliced voice's in-point is the clip's place on the cut, not a source second.
        expected = (*video[:2], video[1], *video[3:]) if on_cut else video
        _require(
            expected[0] == audio[0] and all(abs(a - b) <= TIMING_TOLERANCE_MS for a, b in zip(expected[1:], audio[1:])),
            "editing_script_av_lane_mismatch",
        )
    if mix:
        # Slices of one mix never overlap: a split, trim or reorder only moves where each plays.
        slices = sorted((audio[2], audio[3]) for audio in lanes["audio"])
        _require(
            all(
                start + length <= after + TIMING_TOLERANCE_MS for (start, length), (after, _) in zip(slices, slices[1:])
            ),
            "editing_script_av_lane_mismatch",
        )


def _read_speaker_cut(html, source, sources):
    _require(not re.search(r"\.playbackRate\s*=", html), "editing_script_unsupported_speed")
    document = _Document()
    document.feed(html)
    elements = document.elements
    stages = [attrs for _, attrs in elements if attrs.get("id") == "stage"]
    _require(len(stages) == 1, "editing_script_missing_stage")
    stage = stages[0]
    _require(
        stage.get("data-composition-id") == "finecut-root" and _milliseconds(stage.get("data-start", "0")) == 0,
        "editing_script_invalid_stage",
    )
    total = _decimal_milliseconds(stage.get("data-duration"))
    video_path = _local_path(source["path"])
    lanes, files, unsplit = {}, {}, {}
    for tag in ("video", "audio"):
        lanes[tag], files[tag], unsplit[tag] = _read_speaker_lane(elements, tag, video_path, sources)
    _require(len(lanes["video"]) == len(lanes["audio"]), "editing_script_av_lane_mismatch")
    _check_lane_pairs(lanes, files["audio"], elements, sources)
    if sources is not None:
        _require(
            all(voice in (None, picture) for picture, voice in zip(files["video"], files["audio"])),
            "editing_script_audio_other_file",
        )
    cursor, raw_cursor = 0, Decimal(0)
    previous_source_end = {}
    clips, windows = [], []
    for position, (identifier, start, source_start, duration) in enumerate(lanes["video"]):
        file = None if sources is None else files["video"][position]
        limit = source["duration"] if sources is None else _source_duration(file, sources)
        _require(
            abs(start - raw_cursor) <= TIMING_TOLERANCE_MS,
            "editing_script_noncontiguous_output",
        )
        # A cut from one video may play its clips in any order (reuse is refused against the document instead). A
        # cut from several videos keeps each file's source order: hand-made multi-video cuts still rely on it.
        _require(
            sources is None or source_start + TIMING_TOLERANCE_MS >= previous_source_end.get(file, Decimal(0)),
            "editing_script_unsupported_source_order",
        )
        if limit is not None:
            _require(
                source_start + duration <= limit + TIMING_TOLERANCE_MS,
                "editing_script_source_out_of_bounds",
            )
        # Each edge is rounded from its exact place on the cut. Rounded lengths would add up away from the document.
        end = _round_milliseconds(raw_cursor + duration)
        duration_ms = end - cursor
        source_ms = _round_milliseconds(source_start)
        # Only the clip right before: carried past another file's clip, each return would add that file's rounding.
        if (
            clips
            and clips[-1].get("sourceId") == file
            and abs(source_start - previous_source_end[file]) <= CONTINUOUS_SOURCE_MS
        ):
            source_ms = clips[-1]["srcEnd"]
        _require(duration_ms > 0, "editing_script_invalid_timing")
        clip = {"id": identifier}
        if file is not None:
            clip["sourceId"] = file
        clip.update(
            {
                "srcStart": source_ms,
                "srcEnd": source_ms + duration_ms,
                "timelineIn": cursor,
                "timelineOut": end,
            }
        )
        clips.append(clip)
        # The clip's source as both lanes and the document write it, for the reuse check.
        edges = [(Decimal(source_ms), Decimal(source_ms + duration_ms)), (source_start, source_start + duration)]
        if files["audio"][position] is not None:
            audio = lanes["audio"][position]
            edges.append((audio[2], audio[2] + audio[3]))
        windows.append((file, min(low for low, _ in edges), max(high for _, high in edges)))
        cursor = end
        raw_cursor += duration
        previous_source_end[file] = source_start + duration
    speaker_sources = {
        _video_src(attrs, document.video_sources)
        for tag, attrs in elements
        if tag == "video" and (attrs.get("id") == "speaker" or "speaker-clip" in (attrs.get("class") or "").split())
    }
    extended = (
        total > raw_cursor + TIMING_TOLERANCE_MS
        and _appended_footage_end(document, speaker_sources) + TIMING_TOLERANCE_MS >= total
    )
    _require(total > 0, "editing_script_duration_mismatch")
    _require(
        not unsplit["video"] or abs(raw_cursor - total) <= TIMING_TOLERANCE_MS or extended,
        "editing_script_duration_mismatch",
    )
    return clips, elements, windows


def _source_clock(doc):
    if "source" not in doc:
        return {"path": "public/source.mp4", "duration": None}
    source = doc["source"]
    _require(
        isinstance(source, dict) and _integer(source.get("duration")) and source["duration"] > 0,
        "editing_script_unsupported_source",
    )
    _local_path(source.get("path"))
    return source


def _validate_av_track(track, files, av_media, sources):
    _require(
        isinstance(track.get("speakerVolume"), (int, float))
        and not isinstance(track["speakerVolume"], bool)
        and math.isfinite(track["speakerVolume"])
        and track["speakerVolume"] >= 0,
        "editing_script_invalid_document",
    )
    _require(
        all(isinstance(item, dict) for item in track["items"]),
        "editing_script_invalid_document",
    )
    identifiers = [item.get("id") for item in track["items"]]
    _require(
        all(isinstance(identifier, str) for identifier in identifiers) and len(set(identifiers)) == len(identifiers),
        "editing_script_duplicate_clip_id",
    )
    for item in track["items"]:
        _validate_timed(item, nullable=False)
        _require(item["srcEnd"] > item["srcStart"], "editing_script_invalid_document")
        if files is not None:
            _require(
                item.get("sourceId") in files,
                "editing_script_record_file_unplaced",
            )
        if item.get("sourceUri") and sources is None:
            _require(
                _local_path(item["sourceUri"]) in av_media,
                "editing_script_unsupported_source",
            )
        elif item.get("sourceUri"):
            _require(
                _own_video_uri(item["sourceUri"], item["sourceId"], sources),
                "editing_script_source_uri_other_file",
            )


def _validate_captions_track(track, files, word_media):
    seen = set()
    for section in track["items"]:
        _require(
            isinstance(section, dict)
            and isinstance(section.get("id"), str)
            and isinstance(section.get("segments"), list),
            "editing_script_invalid_document",
        )
        for segment in section["segments"]:
            _require(
                isinstance(segment, dict)
                and isinstance(segment.get("id"), str)
                and isinstance(segment.get("words"), list)
                and _integer(segment.get("timelineIn"))
                and _integer(segment.get("timelineOut")),
                "editing_script_invalid_document",
            )
            for word in segment["words"]:
                _validate_timed(word, nullable=True)
                _require(
                    isinstance(word.get("text"), str),
                    "editing_script_invalid_document",
                )
                if word.get("sourceUri"):
                    _require(
                        _voice_path(_local_path(word["sourceUri"])) in word_media,
                        "editing_script_unsupported_source",
                    )
                if files is not None:
                    _require(
                        word.get("sourceId") in files,
                        "editing_script_record_file_unplaced",
                    )
                if word["id"] in seen:
                    raise DuplicateWordId(word["id"])
                seen.add(word["id"])


def _validate_document(doc):
    _require(
        isinstance(doc, dict)
        and _integer(doc.get("schemaVersion"))
        and doc["schemaVersion"] == 1
        and _integer(doc.get("rev"))
        and doc["rev"] >= 0,
        "editing_script_invalid_document",
    )
    source = _source_clock(doc)
    sources = _sources(doc)
    av_media = {_local_path(source["path"])}
    word_media = RAW_AUDIO | (av_media if sources is None else _media_paths(sources))
    files = None if sources is None else {entry["id"] for entry in sources}
    tracks = doc.get("tracks")
    _require(
        isinstance(tracks, list) and all(isinstance(track, dict) for track in tracks),
        "editing_script_invalid_document",
    )
    _require(
        all(
            isinstance(track.get("items"), list)
            and isinstance(track.get("type"), str)
            and isinstance(track.get("id"), str)
            for track in tracks
        ),
        "editing_script_invalid_document",
    )
    _require(
        sum(track.get("type") == "captions" for track in tracks) == 1
        and sum(track.get("type") == "av" for track in tracks) <= 1,
        "editing_script_ambiguous_tracks",
    )
    _require(
        len({track["id"] for track in tracks}) == len(tracks),
        "editing_script_ambiguous_tracks",
    )
    for track in tracks:
        if track.get("type") == "av":
            _validate_av_track(track, files, av_media, sources)
        if track.get("type") == "captions":
            _validate_captions_track(track, files, word_media)


def _validate_timed(item, nullable):
    _require(
        isinstance(item, dict) and isinstance(item.get("id"), str) and bool(item["id"]),
        "editing_script_invalid_document",
    )
    for key in TIMES:
        valid = _integer(item.get(key))
        if nullable and key in ("srcStart", "srcEnd") and key in item:
            valid = valid or item[key] is None
        _require(valid, "editing_script_invalid_document")
    _require(
        (item["srcStart"] is None) == (item["srcEnd"] is None),
        "editing_script_invalid_document",
    )
    if item["srcStart"] is not None:
        _require(0 <= item["srcStart"] <= item["srcEnd"], "editing_script_invalid_document")
    _require(
        item["timelineIn"] <= item["timelineOut"] and item.get("state") in (None, "hidden", "deleted"),
        "editing_script_invalid_document",
    )


def _playing(track):
    return sorted(
        (item for item in track["items"] if item.get("state") is None),
        key=lambda item: item["timelineIn"],
    )


def _geometry(items, multi):
    keys = ("id", "sourceId", *TIMES) if multi else ("id", *TIMES)
    return [{key: item[key] for key in keys} for item in items]


def _file(item, *, multi):
    return item.get("sourceId") if multi else None


def _same_file(item, clip, multi):
    return _file(item, multi=multi) == _file(clip, multi=multi)


def _seam(file, source_time, clips, multi):
    own = [clip for clip in clips if _file(clip, multi=multi) == file]
    next_clip = next((clip for clip in own if clip["srcStart"] >= source_time), None)
    if next_clip is not None:
        return next_clip["timelineIn"]
    return own[-1]["timelineOut"] if own else clips[-1]["timelineOut"]


def _sync_av(track, clips, *, multi=False):
    if track is None:
        track = {"id": AV_TRACK_ID, "type": "av", "speakerVolume": 1, "items": []}
    old = _playing(track)
    if _geometry(old, multi) == clips and not track.get("ledgerAhead"):
        return deepcopy(track)
    updated = deepcopy(track)
    updated.pop("ledgerAhead", None)
    playable = []
    for clip in clips:
        prior = next(
            (
                item
                for item in old
                if item["id"] == clip["id"]
                and _same_file(item, clip, multi)
                and item["srcStart"] == clip["srcStart"]
                and item["srcEnd"] == clip["srcEnd"]
            ),
            None,
        )
        value = deepcopy(prior) if prior else {}
        value.update(clip)
        if prior is None and len(clips) > 1:
            value["origin"] = {"kind": "split", "from": "av-source"}
        playable.append(value)

    def removal(clip, piece, identifier):
        item = {"id": identifier}
        if multi and clip.get("sourceId") is not None:
            item["sourceId"] = clip["sourceId"]
        item.update(
            {
                "srcStart": piece[0],
                "srcEnd": piece[1],
                "state": "deleted",
                "stateReason": dict(REMOVAL_REASON),
                "origin": {"kind": "split", "from": "av-source"},
                "timelineIn": 0,
                "timelineOut": 0,
            }
        )
        return item

    waiting = fold_tombstones(deepcopy(track["items"]), playable, lambda clip: _file(clip, multi=multi) or "", removal)
    updated["items"] = playable + waiting
    return updated


def _covering(clips, source_time):
    return next(
        (clip for clip in clips if clip["srcStart"] <= source_time < clip["srcEnd"]),
        None,
    )


def _collapsed(clips, source_time):
    return max(
        (clip["timelineOut"] for clip in clips if clip["srcStart"] < source_time),
        default=0,
    )


def _segment_file(segment):
    files = {_file(word, multi=True) for word in segment["words"]}
    _require(len(files) <= 1, "editing_script_segment_spans_files")
    return next(iter(files), None)


def _project_segment(segment, clips, *, multi=False):
    words = segment["words"]
    file = _segment_file(segment) if multi else None
    timeline = clips
    if multi:
        clips = [clip for clip in clips if _file(clip, multi=True) == file]
    anchor = next(
        (word for word in words if word["srcStart"] is not None and _covering(clips, word["srcStart"]) is not None),
        None,
    )
    anchor_output = None
    if anchor:
        clip = _covering(clips, anchor["srcStart"])
        anchor_output = clip["timelineIn"] + anchor["srcStart"] - clip["srcStart"]
    projected = []
    for word in words:
        updated = deepcopy(word)
        if word["srcStart"] is None:
            if anchor is None:
                start = end = word["timelineIn"]
            else:
                start = anchor_output + word["timelineIn"] - anchor["timelineIn"]
                end = start + word["timelineOut"] - word["timelineIn"]
        else:
            clip = _covering(clips, word["srcStart"])
            if clip is None:
                start = end = (
                    _seam(file, word["srcStart"], timeline, multi=True)
                    if multi
                    else _collapsed(clips, word["srcStart"])
                )
            else:
                intersections = sum(
                    word["srcStart"] < item["srcEnd"] and item["srcStart"] < word["srcEnd"] for item in clips
                )
                _require(intersections <= 1, "editing_script_word_spans_cut")
                start = clip["timelineIn"] + word["srcStart"] - clip["srcStart"]
                end = min(
                    clip["timelineOut"],
                    clip["timelineIn"] + word["srcEnd"] - clip["srcStart"],
                )
        updated.update(timelineIn=start, timelineOut=max(start, end))
        projected.append(updated)
    result = deepcopy(segment)
    result["words"] = projected
    return spanning(result)


def _caption_spans(clips, multi):
    spans = []
    for clip in clips:
        if (
            spans
            and _same_file(clip, spans[-1], multi)
            and abs(clip["srcStart"] - spans[-1]["srcEnd"]) <= TIMING_TOLERANCE_MS
        ):
            spans[-1]["srcEnd"] = clip["srcEnd"]
            spans[-1]["timelineOut"] = clip["timelineOut"]
        else:
            spans.append(dict(clip))
    return spans


def _sync_captions(track, clips, *, multi=False):
    clips = _caption_spans(clips, multi=multi)
    # Within one file a cut keeps source order unless it is a reordered single-video cut.
    reordered = not multi and not monotonic(clips)
    taken = {segment["id"] for section in track["items"] for segment in section["segments"]}
    updated = deepcopy(track)
    for section in updated["items"]:
        # Split first, so an authored word after a seam keeps to the words of its own piece.
        pieces = section["segments"]
        if reordered:
            pieces = [piece for segment in pieces for piece in split_at_seams(segment, clips, taken)]
        projected = [_project_segment(segment, clips, multi=multi) for segment in pieces]
        section["segments"] = sorted(projected, key=lambda segment: segment["timelineIn"])
    if multi or reordered:
        updated["items"] = in_output_order(updated["items"])
    else:
        updated["items"].sort(key=lambda section: section["segments"][0]["timelineIn"] if section["segments"] else 0)
    segments = [segment for section in updated["items"] for segment in section["segments"]]
    for index, segment in enumerate(segments):
        segment["timelineIn"] = segments[index - 1]["timelineOut"] if index else 0
        if index + 1 < len(segments):
            segment["timelineOut"] = segments[index + 1]["timelineIn"]
    if segments and clips[-1]["timelineOut"] >= segments[-1]["timelineOut"]:
        segments[-1]["timelineOut"] = clips[-1]["timelineOut"]
    return updated


def _speaker_audio(elements):
    return [
        attrs
        for tag, attrs in elements
        if tag == "audio"
        and (attrs.get("id") == "speaker-audio" or "speaker-clip" in (attrs.get("class") or "").split())
    ]


def _speaker_audio_srcs(elements):
    return [_local_path(attrs.get("src")) for attrs in _speaker_audio(elements)]


def _mix_slices(audio_files, elements):
    """Whether every speaker audio plays a slice of one stamped baked voice: a lane on the mix's clock."""
    stamps = {attrs.get("data-mix-sha256") for attrs in _speaker_audio(elements)}
    return (
        bool(audio_files)
        and all(file is None for file in audio_files)
        and len(set(_speaker_audio_srcs(elements))) == 1
        and len(stamps) == 1
        and bool(stamps.pop())
    )


def _baked_voices(elements, multi):
    # The lane's own reading of each src (`_speaker_cut` has already admitted it), so no spelling escapes.
    baked = SPLICED_VOICE if multi else VOICE_MIX
    return [attrs for attrs in _speaker_audio(elements) if baked.fullmatch(_local_path(attrs.get("src")))]


def _moved_slice_end(voices):
    """Where the latest slice moved off the cut's clock ends in the mix; 0 when every slice sits on the cut."""
    ends = [Decimal(0)]
    for attrs in voices:
        at, start, duration = (_decimal_milliseconds(attrs.get(key, "0")) for key in LANE_TIMES)
        if abs(start - at) > TIMING_TOLERANCE_MS:
            ends.append(start + duration)
    return max(ends)


def _check_mix(root, voices):
    """Fetched media is optional. A mix that is not on this machine is checked at export."""
    files = {_local_path(attrs["src"]) for attrs in voices}
    digests = {attrs.get("data-mix-sha256") for attrs in voices}
    _require(len(files) == len(digests) == 1, "editing_script_stale_mix")
    if root is not None:
        check_mix_file(root, files.pop(), digests.pop(), _moved_slice_end(voices) - TIMING_TOLERANCE_MS)


def _played(clips):
    """The seconds of each file a cut plays and where, whatever its clips are called or however they split."""
    return [(span.get("sourceId"), *(span[key] for key in TIMES)) for span in _caption_spans(clips, multi=True)]


def _mounted_captions(elements):
    return any(service_captions(attrs) or names_captions(attrs) for _, attrs in elements)


def synchronize(html, existing_doc, *, repair_word_ids=True, carry=False, workspace=None):
    received = existing_doc
    existing_doc, moved = with_unique_word_ids(existing_doc) if repair_word_ids else (existing_doc, ())
    _validate_document(existing_doc)
    sources = _sources(existing_doc)
    multi = sources is not None
    clips, elements, windows = _read_speaker_cut(html, _source_clock(existing_doc), sources)
    av = next((track for track in existing_doc["tracks"] if track["type"] == "av"), None)
    documented = [(_file(item, multi=multi), item["srcStart"], item["srcEnd"]) for item in (_playing(av) if av else [])]
    _require(new_source_reuse(documented, windows) is None, "editing_script_source_reused")
    captions = next(track for track in existing_doc["tracks"] if track["type"] == "captions")
    voices = _baked_voices(elements, multi)
    if voices:
        # A baked voice holds the seconds of the cut it was baked from; under another cut it plays the wrong ones.
        _require(
            av is not None and _played(_playing(av)) == _played(clips),
            "editing_script_unsupported_source",
        )
        _check_mix(workspace, voices)
    new_av = _sync_av(av, clips, multi=multi)
    new_captions = _sync_captions(captions, clips, multi=multi)
    old_words = [word for section in captions["items"] for segment in section["segments"] for word in segment["words"]]
    new_words = [
        word for section in new_captions["items"] for segment in section["segments"] for word in segment["words"]
    ]
    if old_words == new_words:
        new_captions = deepcopy(captions)
    carried = (html, [])
    if carry and multi and av is not None and not moved:
        carried = carry_captions(
            html,
            elements,
            _caption_spans(_playing(av), multi=multi),
            _caption_spans(clips, multi=multi),
            captions,
            new_captions,
        )
    elif (new_captions != captions or moved) and _mounted_captions(elements):
        _require(carry and av is not None and not moved, REBAKE)
        carried = retrim_captions(
            html, elements, _caption_spans(_playing(av), multi), _caption_spans(clips, multi), captions, new_captions
        )
    result = deepcopy(existing_doc)
    result["tracks"] = [
        new_av if track["type"] == "av" else new_captions if track["type"] == "captions" else deepcopy(track)
        for track in existing_doc["tracks"]
    ]
    if av is None:
        result["tracks"].append(new_av)
    if result != received:
        result["rev"] += 1
    return (result, *carried) if carry else result


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "editing_script_duplicate_json_key")
        result[key] = value
    return result


def _read_workspace(root):
    root = Path(root).resolve()
    path = root / EDITING_SCRIPT
    _require(path.is_file(), "editing_script_missing_document")
    _require(path.resolve().is_relative_to(root), "editing_script_path_outside_workspace")
    index = root / "index.html"
    _require(index.resolve().is_relative_to(root), "editing_script_path_outside_workspace")
    try:
        _require(
            path.stat().st_size <= MAX_WORKSPACE_TEXT_BYTES and index.stat().st_size <= MAX_WORKSPACE_TEXT_BYTES,
            "editing_script_workspace_too_large",
        )
        with index.open(encoding="utf-8", newline="") as source:
            html = source.read()
        document = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid JSON number")),
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise ValueError("editing_script_unreadable_workspace") from None
    return path, html, document


def _report(document, files):
    av = next(track for track in document["tracks"] if track["type"] == "av")
    captions = next(track for track in document["tracks"] if track["type"] == "captions")
    return {
        "changed": bool(files),
        "files": files,
        "av_clips": len(_playing(av)),
        "caption_words": sum(len(segment["words"]) for section in captions["items"] for segment in section["segments"]),
    }


def validate_workspace(root):
    _, html, document = _read_workspace(root)
    named_html, named = name_speaker_clips(html)
    result, carried, _ = synchronize(named_html, document, carry=True, workspace=root)
    _require(not named, "editing_script_missing_speaker_id")
    _require(result == document and carried == named_html, "editing_script_out_of_sync")
    return _report(document, [])


def _process_umask():
    try:
        with Path("/proc/self/status").open(encoding="ascii") as status:
            for line in status:
                if line.startswith("Umask:"):
                    return int(line.split(":", 1)[1].strip(), 8)
    except (OSError, ValueError):
        pass
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


def _staged_file_mode(target):
    mask = _process_umask()
    try:
        existing = stat.S_IMODE(target.stat().st_mode)
    except OSError:
        return 0o666 & ~mask
    group_share = 0o060 if (mask & 0o070) == 0 else 0
    return (existing | group_share) & ~(mask & 0o007)


def stage_text(path, text, newline):
    temporary = None
    mode = _staged_file_mode(path)
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline=newline,
            dir=path.parent,
            prefix="." + path.stem + "-",
            suffix=".part",
            delete=False,
        ) as output:
            temporary = Path(output.name)
            output.write(text)
            output.flush()
            if hasattr(os, "fchmod"):
                os.fchmod(output.fileno(), mode)
            os.fsync(output.fileno())
        if not hasattr(os, "fchmod"):
            temporary.chmod(mode)
    except BaseException:
        if temporary is not None and temporary.exists():
            temporary.unlink()
        raise
    return temporary


# The earlier name of `stage_text`, kept for existing callers.
_staged = stage_text


def sync_workspace(root):
    path, html, document = _read_workspace(root)
    named_html, _named = name_speaker_clips(html)
    result, carried, moved = synchronize(named_html, document, carry=True, workspace=root)
    writes = []
    if result != document:
        text = json.dumps(result, allow_nan=False, separators=(",", ":"), ensure_ascii=False) + "\n"
        writes.append((EDITING_SCRIPT, path, text, None))
    if carried != html:
        writes.append(("index.html", Path(root).resolve() / "index.html", carried, ""))
    staged = []
    try:
        for _, target, text, newline in writes:
            staged.append((stage_text(target, text, newline), target))
        for temporary, target in reversed(staged):
            temporary.replace(target)
    finally:
        for temporary, _ in staged:
            if temporary.exists():
                temporary.unlink()
    report = _report(result, [name for name, _, _, _ in writes])
    return dict(report, moved_captions=moved) if moved else report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        report = validate_workspace(args.workspace) if args.check else sync_workspace(args.workspace)
    except ValueError as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": str(exc),
                    **refusal_fields(exc),
                    **caption_refusal_fields(exc),
                },
                separators=(",", ":"),
                ensure_ascii=False,
            )
        )
        return 1
    print(json.dumps({"ok": True, **report}, separators=(",", ":"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
