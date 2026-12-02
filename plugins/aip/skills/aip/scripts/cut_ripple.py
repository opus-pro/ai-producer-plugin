#!/usr/bin/env python3
"""Carry every other track through a rewritten speaker cut, offline.

Run it after rewriting the speaker lane in index.html, with a copy of index.html taken
before the rewrite. A change of cut is a map from the old output timeline to the new one:
an old instant plays a second of a file, and the new cut plays that second somewhere or
nowhere; an instant past the old end of the speech lands the same distance past the new end.
Every plain root clip (a direct child of #stage with a start and a duration that is not the
speaker, a visual host, an Omni cover or a derived audio item) is carried through that map,
the way the editor's ripple and the service's commit check carry it:

- A video clip after the change moves; one inside it is tombstoned (data-aip-deleted); one
  across it is cut and its in-point advances; one spanning a removed range splits in two,
  the second piece a copy with a new id that plays from further into its file.
- An image or element shows the same picture throughout, so it is never split: a clip
  spanning a removed range stays one clip, shorter by the range, and its data-media-start
  is never written.
- A clip on a track #stage[data-sync-off-tracks] lists keeps its output time, and so does a
  clip with no id, a shared id, or an id other than letters, digits, - and _ (180 at most).
- A clip whose timing differs from the copy, or that the copy does not hold, is the
  agent's own write and is left as it is.

A new piece takes the first <id>-<n>, n from 2, that no child of #stage carries and no
style rule names, and every rule naming the original's id is copied for it: in index.html's
style blocks and in the linked sheets under styles/. A clip a linked sheet outside styles/
styles by id keeps only its first piece, so the row shows a gap and never the wrong picture.
A cut that splits a clip while a sheet index.html links is not on disk writes nothing and
names the sheet (cut_ripple_missing_stylesheet): the rules a piece needs may live there.

index.html and the sheets are edited in place: only the attributes and rules that change
are rewritten. The report names what moved, and every clip the commit would still name in
cut_changed_clips_not_moved, which after a run is only a clip the agent wrote differently.
"""

import argparse
import json
import math
import os
from pathlib import Path
import re
import tempfile

from cut_ripple_markup import (
    DELETED_ATTR, JS_SPACE_CLASS, Document, clone_element, copy_id_rules, copy_style_block_id_rules, css_names_id,
    ensure_tombstone_rule, js_number, js_parse_float, js_trim, linked_sheets, round_source_time, sec_attr,
    style_blocks_name_id,
)


EDITING_SCRIPT = "compositions/editing-script.json"
INDEX = "index.html"
MAX_TEXT_BYTES = 32 * 1024 * 1024

SYNC_OFF_ATTR = "data-sync-off-tracks"
MEDIA_START = "data-media-start"
SINGLE_SOURCE_ID = "@single-source"
# The id the first cut gives a speaker that was never split.
UNCUT_SPEAKER_ID = "clip-0"
# An id the editor's Undo can name, short enough that a piece's -<n> suffix stays within its limit.
ROOT_CLIP_ID = re.compile(r"[A-Za-z0-9_-]{1,180}")

EPS = 1e-6
# A piece shorter than this is dropped, so a cut a rounding error from a clip's edge cannot orphan or split it.
MIN_PIECE_S = 0.001
# Two pieces closer than this in output time (and, for footage, in their file) are one stretch.
JOIN_TOLERANCE_S = 0.0005
# The commit check's tolerance: two times this close are the same frame at any rate the export renders.
SAME_TIME_S = 0.01

NON_CLIP_TAGS = frozenset({"script", "style", "template", "link", "meta", "noscript"})
RELEASED_FOOTAGE_SRC_ATTR = "data-render-engine-footage-src"
RELEASED_OMNI_SRC_ATTR = "data-render-engine-omni-src"
RELEASED_SPEAKER_SRC_ATTR = "data-render-engine-speaker-src"
CAPTION_SECTION_ID = re.compile(r"captions-\d+")
CAPTION_SECTION_SRC = re.compile(r"(?:^|/)captions-\d+\.html$")
NARRATOR_CAPTIONS_ID = "narrator-captions"



class Refusal(ValueError):
    """A workspace the script cannot carry; its message is the code it reports, with any detail beside it."""

    def __init__(self, code, **detail):
        super().__init__(code)
        self.detail = detail


def _require(condition, code):
    if not condition:
        raise Refusal(code)


# --- The clips a composition plays -----------------------------------------------------------


def _finite_attr(element, name):
    raw = element.get(name)
    if raw is None or js_trim(raw) == "":
        return None
    value = js_number(raw)
    return value if math.isfinite(value) else None


def read_num_attr(element, name, fallback=0.0):
    raw = element.get(name)
    value = math.nan if raw is None else js_parse_float(raw)
    return value if math.isfinite(value) else fallback


def project_relative_media_uri(uri):
    scheme = next((prefix for prefix in ("https://", "http://") if uri.startswith(prefix)), None)
    if scheme is None or "?" in uri or "#" in uri:
        return uri
    mount = "/media/public/"
    at = uri.rfind(mount, 0, max(0, len(uri) - len(mount) - 1) + len(mount))
    return uri if at < len(scheme) else "public/" + uri[at + len(mount):]


def _src_of(element):
    raw = next((element.get(name) for name in ("src", RELEASED_FOOTAGE_SRC_ATTR, RELEASED_OMNI_SRC_ATTR,
                                               "data-composition-src") if element.get(name) is not None), None)
    if not raw or raw.startswith("data:"):
        return None
    return project_relative_media_uri(re.split(r"[?#]", raw)[0])


def _is_caption_host(element, composition_id):
    return (composition_id == NARRATOR_CAPTIONS_ID or element.get("id") == NARRATOR_CAPTIONS_ID
            or element.get("data-caption-host") is not None
            or CAPTION_SECTION_ID.fullmatch(composition_id or "") is not None
            or CAPTION_SECTION_SRC.search(element.get("data-composition-src") or "") is not None)


def root_owner(element):
    """Who edits a direct child of #stage, most specific first; one nobody claims is plain."""
    classes = element.classes()
    element_id = element.get("id")
    tag = element.tag
    if "speaker-clip" in classes or element_id in ("speaker", "speaker-audio"):
        return "speaker"
    if tag == "video" and ((element_id or "").startswith("omni-") or element.get(RELEASED_OMNI_SRC_ATTR) is not None
                           or "omni/" in (element.get("src") or "")):
        return "omni"
    if ((element_id or "").startswith("uclip-") or element.get("data-boundary-role") is not None
            or element.get("data-clip-treatment-source") is not None or element.get("data-pip-src") is not None):
        return "hostMedia"
    composition_id = element.get("data-composition-id")
    if ("visual-host" in classes or "aip-boundary-host" in classes or "aip-clip-treatment-host" in classes
            or composition_id is not None or _is_caption_host(element, composition_id)):
        if _is_caption_host(element, composition_id):
            return "caption"
        return "omni" if element.get("data-omni") == "1" else "moment"
    if tag == "audio":
        return "audioTrack" if "track-audio" in classes else "plainAudio"
    return "plainVideo" if tag == "video" else "plainElement"


class Clip:
    def __init__(self, element, owner):
        self.element = element
        self.owner = owner
        self.id = element.get("id")
        track = _finite_attr(element, "data-track-index")
        self.track = int(track) if track is not None and track.is_integer() else None
        self.start = _finite_attr(element, "data-start")
        self.duration = _finite_attr(element, "data-duration")
        self.media_start = _finite_attr(element, MEDIA_START)
        self.src = _src_of(element)


def _to_clip(element, owner, include_deleted=False):
    if element.tag in NON_CLIP_TAGS or (not include_deleted and element.get(DELETED_ATTR) is not None):
        return None
    clip = Clip(element, owner)
    if clip.start is None or clip.duration is None or not clip.duration > 0:
        return None
    return clip


def read_stage_clips(doc):
    """Every clip the composition plays: #stage's timed children in document order, then the derived audio block."""
    clips = [clip for clip in (_to_clip(element, root_owner(element)) for element in doc.stage_children()) if clip]
    for element in doc.elements():
        if element.tag == "audio" and "track-audio" in element.classes():
            if any(clip.owner == "audioTrack" and clip.id is not None and clip.id == element.get("id")
                   for clip in clips):
                continue
            clip = _to_clip(element, "audioTrack")
            if clip:
                clips.append(clip)
    return clips


def carries(clip):
    """Whether a clip follows the cut, when its track does: a plain video clip, image or element."""
    return clip.owner in ("plainVideo", "plainElement")


def read_sync_off_tracks(doc):
    stage = doc.by_id("stage")
    raw = (stage.get(SYNC_OFF_ATTR) if stage is not None else None) or ""
    tracks = set()
    for part in re.split("(?:%s|,)+" % JS_SPACE_CLASS, raw):
        if part:
            value = js_number(part)
            if math.isfinite(value) and value.is_integer():
                tracks.add(int(value))
    return tracks


def _stage_children_by_id(doc):
    by_id = {}
    repeated = set()
    for element in doc.stage_children():
        element_id = element.get("id")
        if not element_id:
            continue
        if element_id in by_id:
            repeated.add(element_id)
        by_id[element_id] = element
    for element_id in repeated:
        del by_id[element_id]
    return by_id


def stage_child(doc, element_id):
    """#stage's direct child with this id, when exactly one carries it."""
    matches = [element for element in doc.stage_children() if element.get("id") == element_id]
    return matches[0] if len(matches) == 1 else None


# --- The speaker cut -------------------------------------------------------------------------


class Segment:
    def __init__(self, segment_id, source_id, media_start, duration):
        self.id = segment_id
        self.source_id = source_id
        self.media_start = media_start
        self.duration = duration


class Placed(Segment):
    def __init__(self, segment, out_start):
        super().__init__(segment.id, segment.source_id, segment.media_start, segment.duration)
        self.out_start = out_start
        self.out_end = out_start + segment.duration
        self.src_end = segment.media_start + segment.duration


def layout(segments):
    cursor = 0.0
    placed = []
    for segment in segments:
        placed.append(Placed(segment, cursor))
        cursor += segment.duration
    return placed


def _normalize_source_path(src):
    if not isinstance(src, str):
        return ""
    path = js_trim(src)
    path = re.split(r"[?#]", path)[0]
    while path.startswith("./"):
        path = path[2:]
    return path.lstrip("/")


def _source_media_stem(src):
    path = _normalize_source_path(src)
    if not path.endswith(".mp4"):
        return ""
    stem = path[:-len(".mp4")]
    return stem[:-len("_full")] if stem.endswith("_full") else stem


def source_id_of_media_path(src, sources):
    stem = _source_media_stem(src)
    if stem == "" or not isinstance(sources, list):
        return None
    matches = []
    for entry in sources:
        if not isinstance(entry, dict):
            continue
        entry_id, path = entry.get("id"), entry.get("path")
        if isinstance(entry_id, str) and entry_id and isinstance(path, str) and path and _source_media_stem(path) == stem:
            matches.append(entry_id)
    return matches[0] if len(matches) == 1 else None


def _multi_source(sources, srcs):
    header = len(sources) if isinstance(sources, list) else 0
    distinct = {path for path in (_normalize_source_path(src) for src in srcs) if path}
    return header >= 2 or len(distinct) >= 2


def _resolve_source_id(named, multi):
    if not (isinstance(named, str) and named):
        _require(not multi, "cut_ripple_unplaced_source")
        return SINGLE_SOURCE_ID
    _require(named != SINGLE_SOURCE_ID, "cut_ripple_unplaced_source")
    return named


def _speaker_clip_src(element):
    src = element.get("src") or element.get(RELEASED_SPEAKER_SRC_ATTR) or ""
    bare = re.split(r"[?#]", src)[0]
    relative = project_relative_media_uri(bare)
    return src if relative == bare else relative


def _lane(doc, tag):
    return [element for element in doc.elements() if element.tag == tag and "speaker-clip" in element.classes()
            and element.get("data-hf-id") is not None]


def speaker_edl(doc, sources):
    """The speaker lane as the editor reads it: video clips in document order, each on the file it plays."""
    clips = _lane(doc, "video")
    srcs = [_speaker_clip_src(element) for element in clips]
    multi = _multi_source(sources, srcs)
    named = {}
    if multi:
        for element, src in zip(clips, srcs):
            source_id = source_id_of_media_path(src, sources)
            hf_id = element.get("data-hf-id")
            if source_id is not None and hf_id not in named:
                named[hf_id] = source_id
    segments = []
    for element in clips:
        hf_id = element.get("data-hf-id")
        segments.append(Segment(hf_id, _resolve_source_id(named.get(hf_id), multi),
                                read_num_attr(element, MEDIA_START), read_num_attr(element, "data-duration")))
    return segments


def ripple_cut_of(doc, sources):
    """The cut a ripple maps from and to: the lane, or the one #speaker before its first cut."""
    edl = speaker_edl(doc, sources)
    speaker = None if edl else doc.by_id("speaker")
    if speaker is None:
        return edl
    duration = read_num_attr(speaker, "data-duration")
    if not duration > 0:
        return []
    src = _speaker_clip_src(speaker)
    multi = _multi_source(sources, [src])
    source_id = _resolve_source_id(source_id_of_media_path(src, sources), True) if multi else SINGLE_SOURCE_ID
    return [Segment(UNCUT_SPEAKER_ID, source_id, read_num_attr(speaker, MEDIA_START), duration)]


def same_cut(before, after):
    return len(before) == len(after) and all(
        a.source_id == b.source_id and abs(a.media_start - b.media_start) <= EPS and abs(a.duration - b.duration) <= EPS
        for a, b in zip(before, after))


def _keeps_lineage(before, after):
    by_id = {segment.id: segment for segment in before}
    for segment in after:
        was = by_id.get(segment.id)
        if was is not None and not (
                was.source_id == segment.source_id
                and min(was.media_start + was.duration, segment.media_start + segment.duration)
                - max(was.media_start, segment.media_start) > 0):
            return False
    return True


def after_for_map(before, after):
    """The new cut as the map reads it: when its ids no longer follow their clips, every segment is matched by the
    seconds it plays, so a renumbered lane is not read as a deleted one."""
    if _keeps_lineage(before, after):
        return list(after)
    taken = {segment.id for segment in before}
    renamed = []
    for index, segment in enumerate(after):
        segment_id = "recut-%d" % index
        while segment_id in taken:
            segment_id = "_" + segment_id
        renamed.append(Segment(segment_id, segment.source_id, segment.media_start, segment.duration))
    return renamed


# --- The old-to-new output map ---------------------------------------------------------------


def _subtract(ranges, lo, hi):
    out = []
    for a, b in ranges:
        if hi <= a + EPS or lo >= b - EPS:
            out.append([a, b])
            continue
        if lo > a + EPS:
            out.append([a, lo])
        if hi < b - EPS:
            out.append([hi, b])
    return out


def _open_range(segment, claimed, unclaimed_only):
    open_ranges = [[segment.media_start, segment.src_end]]
    for lo, hi in (claimed if unclaimed_only else []):
        open_ranges = _subtract(open_ranges, lo, hi)
    return open_ranges


def _overlap_pieces(old, new, open_ranges, remaining, claimed):
    pieces = []
    for open_lo, open_hi in open_ranges:
        for lo, hi in remaining:
            a = max(lo, open_lo)
            b = min(hi, open_hi)
            if b - a > EPS:
                pieces.append((old.out_start + (a - old.media_start), old.out_start + (b - old.media_start),
                               new.out_start + (a - new.media_start)))
                claimed.append([a, b])
    return pieces


def _pieces_of(old, candidates, claims, remaining_from=None):
    pieces = []
    remaining = remaining_from if remaining_from is not None else [[old.media_start, old.src_end]]
    for new in candidates:
        if new.source_id != old.source_id or not remaining:
            continue
        claimed = claims.get(new, [])
        open_ranges = _open_range(new, claimed, remaining_from is not None)
        pieces.extend(_overlap_pieces(old, new, open_ranges, remaining, claimed))
        for lo, hi in open_ranges:
            remaining = _subtract(remaining, lo, hi)
        claims[new] = claimed
    return pieces, remaining


def cut_map(before, after):
    """Stretches ``(from, to, at)`` of the old output timeline and where the new cut plays each from, in old output
    order; the last runs to infinity. An old segment is matched by lineage first: the new segment with its own id,
    then the segments the cut minted (a split's tail), in output order and always on its own file. What lineage
    leaves goes, last, to any new segment of its file that plays it and that no old segment already maps onto: the
    head an Undo of a split re-extends over its tail. What nothing plays was removed and has no stretch."""
    placed_after = layout(after)
    placed_before = layout(before)
    old_ids = {segment.id for segment in before}
    minted = [segment for segment in placed_after if segment.id not in old_ids]
    claims = {}
    left = []
    for old in placed_before:
        found, remaining = _pieces_of(old, [s for s in placed_after if s.id == old.id] + minted, claims)
        left.append((old, found, remaining))
    pieces = []
    for old, found, remaining in left:
        pieces.extend(found)
        pieces.extend(_pieces_of(old, placed_after, claims, remaining)[0])
    pieces.sort(key=lambda piece: piece[0])
    pieces.append((placed_before[-1].out_end if placed_before else 0.0, math.inf,
                   placed_after[-1].out_end if placed_after else 0.0))
    return pieces


def _raw_pieces(span, pieces):
    start, duration, media_start = span
    end = start + duration
    raw = []
    for frm, to, at in pieces:
        lo = max(start, frm)
        hi = min(end, to)
        if hi - lo > EPS:
            raw.append([at + (lo - frm), hi - lo, media_start + (lo - start)])
    raw.sort(key=lambda piece: (piece[0], piece[2]))
    return raw


def _join_pieces(pieces, joins):
    merged = []
    for piece in pieces:
        if merged and joins(merged[-1], piece):
            last = merged[-1]
            last[1] = max(last[1], piece[0] + piece[1] - last[0])
        else:
            merged.append(list(piece))
    return merged


def _on_grid(pieces):
    out = []
    for start, duration, media_start in pieces:
        rounded = round_source_time(start)
        piece = (rounded, round_source_time(round_source_time(start + duration) - rounded),
                 round_source_time(media_start))
        if piece[1] >= MIN_PIECE_S - EPS:
            out.append(piece)
    return out


def _leaves_span(pieces, span, in_file):
    return (len(pieces) == 1 and abs(pieces[0][0] - span[0]) <= EPS and abs(pieces[0][1] - span[1]) <= EPS
            and (not in_file or abs(pieces[0][2] - span[2]) <= EPS))


def _footage_pieces(span, pieces):
    return _join_pieces(_raw_pieces(span, pieces), lambda last, nxt: (
        abs(last[0] + last[1] - nxt[0]) <= JOIN_TOLERANCE_S and abs(last[2] + last[1] - nxt[2]) <= JOIN_TOLERANCE_S))


def _only_new_time(pieces, frm, to):
    """Whether no old instant plays inside ``(frm, to)`` of the new output: time the cut added, such as recovered speech."""
    return all(at + (old_to - old_from) <= frm + JOIN_TOLERANCE_S or at >= to - JOIN_TOLERANCE_S
               for old_from, old_to, at in pieces)


def _block_pieces(span, pieces):
    def joins(last, nxt):
        last_end = last[0] + last[1]
        gap = nxt[0] - last_end
        return abs(gap) <= JOIN_TOLERANCE_S or (gap > 0 and _only_new_time(pieces, last_end, nxt[0]))
    return _join_pieces(_raw_pieces(span, pieces), joins)


def carry_span(span, pieces):
    """The pieces a video clip's ``(start, duration, media_start)`` becomes, on the millisecond grid."""
    return _on_grid(_footage_pieces(span, pieces))


def carry_block(span, pieces):
    """The one window an image or element becomes: the stretch that plays first, or None when the cut removes it."""
    grid = _on_grid(_block_pieces(span, pieces))
    return (grid[0][0], grid[0][1], span[2]) if grid else None


def _unmoved(span, pieces, in_file):
    joined = _footage_pieces(span, pieces) if in_file else _block_pieces(span, pieces)
    return _leaves_span(joined, span, in_file)


# --- The ripple ------------------------------------------------------------------------------


def _write_span(element, span, media_start_was):
    element.set("data-start", sec_attr(span[0]))
    element.set("data-duration", sec_attr(span[1]))
    if media_start_was is not None or abs(span[2]) > EPS:
        element.set(MEDIA_START, sec_attr(span[2]))


def _free_id(taken, element_id, named):
    n = 2
    while "%s-%d" % (element_id, n) in taken or named("%s-%d" % (element_id, n)):
        n += 1
    free = "%s-%d" % (element_id, n)
    taken.add(free)
    return free


def _following_clips(doc, exempt):
    sync_off = read_sync_off_tracks(doc)
    by_id = _stage_children_by_id(doc)
    out = []
    for clip in read_stage_clips(doc):
        element = by_id.get(clip.id) if clip.id is not None else None
        synced = clip.track is None or clip.track not in sync_off
        if (carries(clip) and clip.id is not None and ROOT_CLIP_ID.fullmatch(clip.id) and element is not None
                and synced and clip.id not in exempt):
            out.append((element, clip.id, (clip.start, clip.duration, clip.media_start or 0.0),
                        clip.owner == "plainVideo"))
    return out


def ripple_root_clips(doc, before, after, exempt=frozenset(), can_split=None, named_by_sheet=None):
    """Carry every plain clip that follows the cut from ``before`` to ``after``, in place. Returns each changed clip's
    id, in document order, and each piece minted, as ``(original id, piece id)``."""
    changed, clones = [], []
    if not before or same_cut(before, after):
        return changed, clones
    pieces = cut_map(before, after)
    taken = {element.get("id") for element in doc.stage_children() if element.get("id")}

    def named(candidate):
        return style_blocks_name_id(doc, candidate) or (named_by_sheet is not None and named_by_sheet(candidate))

    for element, clip_id, span, in_file in _following_clips(doc, exempt):
        if _unmoved(span, pieces, in_file):
            continue
        changed.append(clip_id)
        media_start_was = element.get(MEDIA_START)
        carried = carry_span(span, pieces) if in_file else [piece for piece in [carry_block(span, pieces)] if piece]
        if not carried:
            element.set(DELETED_ATTR, "1")
            ensure_tombstone_rule(doc)
        elif not in_file:
            element.set("data-start", sec_attr(carried[0][0]))
            element.set("data-duration", sec_attr(carried[0][1]))
        else:
            _write_span(element, carried[0], media_start_was)
            if can_split is None or can_split(clip_id):
                previous = element
                for piece in carried[1:]:
                    clone = clone_element(element)
                    clone_id = _free_id(taken, clip_id, named)
                    clone.set("id", clone_id)
                    _write_span(clone, piece, "0")
                    doc.insert_after(previous, clone)
                    previous = clone
                    copy_style_block_id_rules(doc, clip_id, clone_id)
                    clones.append((clip_id, clone_id))
    return changed, clones


# --- What the commit still names -------------------------------------------------------------


def _span_of(clip):
    return (clip.start, clip.duration, 0.0 if clip.owner == "plainElement" else (clip.media_start or 0.0))


def _same_file(clip, was):
    return clip.owner == "plainElement" if was.owner == "plainElement" else clip.src == was.src


def _same_span(a, b):
    return all(abs(x - y) <= SAME_TIME_S for x, y in zip(a, b))


def _adopt_rows(expected, committed):
    """The tracks that follow the cut, and each clip's row, are what the round committed: the agent meant them."""
    stage = expected.by_id("stage")
    if stage is None:
        return
    now = committed.by_id("stage")
    stage.set(SYNC_OFF_ATTR, now.get(SYNC_OFF_ATTR) if now is not None else None)
    for element in expected.stage_children():
        element_id = element.get("id")
        if element_id is None:
            continue
        current = stage_child(committed, element_id)
        if current is not None:
            element.set("data-track-index", current.get("data-track-index"))


def clips_not_moved(previous_html, committed_html, sources, read_only_sheets=()):
    """Every plain clip the change of cut from ``previous_html`` to ``committed_html`` moves or cuts that the
    committed tree does not hold where the editor's ripple puts it, in document order: the commit check
    ``cut_changed_clips_not_moved``. Empty when both play the same cut or a lane names a file it cannot place."""
    expected_tree = Document(previous_html)
    committed = Document(committed_html)
    try:
        before = ripple_cut_of(expected_tree, sources)
        after = ripple_cut_of(committed, sources)
    except Refusal:
        return []
    if not before or same_cut(before, after):
        return []
    previous = {clip.id: clip for clip in read_stage_clips(expected_tree) if clip.id is not None}
    plain = [clip for clip in read_stage_clips(committed) if carries(clip)]
    committed_clips = {clip.id: clip for clip in plain if clip.id is not None}
    added = [clip for clip in plain if clip.id is None or clip.id not in previous]
    _adopt_rows(expected_tree, committed)
    changed, clones = ripple_root_clips(expected_tree, before, after_for_map(before, after),
                                        can_split=lambda clip_id: not any(css_names_id(css, clip_id)
                                                                          for css in read_only_sheets))
    expected_clips = {clip.id: clip for clip in read_stage_clips(expected_tree)}
    claimed = []
    named = []
    for clip_id in changed:
        was = previous.get(clip_id)
        if was is None:
            continue
        if _tombstoned(stage_child(expected_tree, clip_id)):
            expected = []
        else:
            ids = [clip_id] + [to for frm, to in clones if frm == clip_id]
            expected = sorted((_span_of(expected_clips[piece]) for piece in ids if piece in expected_clips),
                              key=lambda span: span[0])
        if len(expected) == 1 and _same_span(expected[0], _span_of(was)):
            continue
        element = stage_child(committed, clip_id)
        own = None
        if element is None:
            state = None
        elif element.get(DELETED_ATTR) is not None:
            state = "deleted"
        else:
            own = committed_clips.get(clip_id)
            state = None if own is None else _span_of(own)
        left_behind = own is not None and _same_file(own, was) and _same_span(_span_of(own), _span_of(was))
        if left_behind or not _carried(expected, own, was, added, claimed):
            named.append({"id": clip_id, "left_behind": left_behind, "committed": _span_json(state),
                          "expected": [_span_json(span) for span in expected],
                          **({"no_file_time": True} if was.owner == "plainElement" else {})})
    return named


def _carried(expected, own, was, added, claimed):
    if not expected:
        return own is None
    if own is not None and not _same_file(own, was):
        return False
    pool = ([own] if own is not None else []) + [clip for clip in added if _same_file(clip, was)
                                                  and not any(clip is taken for taken in claimed)]
    matched = []
    for piece in expected:
        match = next((clip for clip in pool if not any(clip is m for m in matched)
                      and _same_span(_span_of(clip), piece)), None)
        if match is None:
            return False
        matched.append(match)
    if own is not None and not any(own is m for m in matched):
        return False
    claimed.extend(matched)
    return True


def _tombstoned(element):
    return element is not None and element.get(DELETED_ATTR) is not None


def _span_json(span):
    if span is None or span == "deleted":
        return span
    return {"start": span[0], "duration": span[1], "media_start": span[2]}


# --- The workspace ---------------------------------------------------------------------------


def _clip_state(clip):
    return (clip.start, clip.duration, clip.media_start, clip.src, clip.element.get(DELETED_ATTR) is not None)


def _same_state(a, b):
    def same(x, y):
        if isinstance(x, float) and isinstance(y, float):
            return abs(x - y) <= EPS
        return x == y
    return all(same(x, y) for x, y in zip(a, b))


def agent_written(before_doc, doc):
    """The clips the agent wrote itself: a #stage child the copy does not hold, or whose timing, file or tombstone
    differs from the copy's."""
    def states(tree):
        out = {}
        for element in tree.stage_children():
            clip = _to_clip(element, root_owner(element), include_deleted=True)
            if clip is not None and clip.id:
                out.setdefault(clip.id, []).append(_clip_state(clip))
        return out
    was = states(before_doc)
    now = states(doc)
    return {clip_id for clip_id, state in now.items()
            if len(state) != 1 or len(was.get(clip_id, [])) != 1 or not _same_state(state[0], was[clip_id][0])}


def _read_text(path):
    try:
        _require(path.stat().st_size <= MAX_TEXT_BYTES, "cut_ripple_file_too_large")
        with open(str(path), encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeError):
        raise Refusal("cut_ripple_unreadable_file") from None


def _inside(root, relative):
    path = (root / relative).resolve()
    return path if path.is_relative_to(root) else None


def _sources(root):
    path = root / EDITING_SCRIPT
    if not path.is_file():
        return None
    try:
        document = json.loads(_read_text(path))
    except ValueError:
        raise Refusal("cut_ripple_unreadable_editing_script") from None
    return document.get("sources") if isinstance(document, dict) else None


def _sheet_texts(root, sheets):
    texts = {}
    for path, _ in sheets:
        file = _inside(root, path)
        texts[path] = _read_text(file) if file is not None and file.is_file() else None
    return texts


def ripple(root, before_html, write=True):
    """Carry the workspace's plain clips from the cut ``before_html`` plays to the one its index.html plays."""
    root = Path(root).resolve()
    index = root / INDEX
    _require(index.is_file(), "cut_ripple_missing_index")
    html = _read_text(index)
    sources = _sources(root)
    before_doc = Document(before_html)
    doc = Document(html)
    _require(doc.by_id("stage") is not None, "cut_ripple_missing_stage")
    before = ripple_cut_of(before_doc, sources)
    after = ripple_cut_of(doc, sources)
    _require(bool(before), "cut_ripple_no_cut_before")
    _require(not same_cut(before, after), "cut_ripple_cut_unchanged")
    sheets = linked_sheets(doc)
    texts = _sheet_texts(root, sheets)
    read_only = [texts[path] for path, writable in sheets if not writable and texts[path] is not None]
    every = [text for text in texts.values() if text is not None]
    changed, clones = ripple_root_clips(
        doc, before, after_for_map(before, after), exempt=agent_written(before_doc, doc),
        can_split=lambda clip_id: not any(css_names_id(css, clip_id) for css in read_only),
        named_by_sheet=lambda clip_id: any(css_names_id(css, clip_id) for css in every))
    missing = [path for path, _ in sheets if texts[path] is None]
    # Without every linked sheet the piece's id and the rules it must take are unknown, so a split waits for them.
    _require_sheets(not (clones and missing), missing)
    rewritten = {}
    for frm, to in clones:
        for path, writable in sheets:
            css = rewritten.get(path, texts[path])
            if writable and css is not None and css_names_id(css, frm):
                copied = copy_id_rules(css, frm, to)
                if copied != css:
                    rewritten[path] = copied
    result = doc.serialize()
    files = {}
    if result != html:
        files[INDEX] = result
    files.update(rewritten)
    if write:
        _write_files(root, files)
    deleted = [clip_id for clip_id in changed if _tombstoned(stage_child(doc, clip_id))]
    before_sheets = linked_sheets(before_doc)
    before_texts = _sheet_texts(root, before_sheets)
    warnings = clips_not_moved(before_html, result, sources,
                               [before_texts[path] for path, writable in before_sheets
                                if not writable and before_texts[path] is not None])
    return {"changed": bool(files), "files": sorted(files),
            "moved": [clip_id for clip_id in changed if clip_id not in deleted],
            "deleted": deleted,
            "split": [{"id": frm, "piece": to} for frm, to in clones],
            "cut_changed_clips_not_moved": warnings}, files


def _require_sheets(condition, missing):
    if not condition:
        raise Refusal("cut_ripple_missing_stylesheet", paths=missing)


def _write_files(root, files):
    staged = []
    try:
        for relative, text in files.items():
            target = _inside(root, relative)
            _require(target is not None, "cut_ripple_path_outside_workspace")
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=str(target.parent),
                                             prefix=".cut-ripple-", suffix=".tmp", delete=False) as output:
                staged.append((Path(output.name), target))
                output.write(text)
                output.flush()
                os.fsync(output.fileno())
        for temporary, target in staged:
            os.replace(str(temporary), str(target))
    finally:
        for temporary, _ in staged:
            if temporary.exists():
                temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workspace", type=Path, help="the render-engine root whose index.html has the new speaker lane")
    parser.add_argument("--before", type=Path, required=True,
                        help="a copy of index.html taken before the speaker lane was rewritten")
    parser.add_argument("--check", action="store_true", help="report what would move and write nothing")
    args = parser.parse_args()
    try:
        report, _ = ripple(args.workspace, _read_text(args.before), write=not args.check)
    except Refusal as exc:
        print(json.dumps({"ok": False, "code": str(exc), **exc.detail}))
        return 1
    print(json.dumps({"ok": True, **report}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
