#!/usr/bin/env python3
"""Print the caption moments of the current cut, timed from the EditingScript.

Run on the render-engine workspace once the speaker cut is final. It first
synchronizes compositions/editing-script.json with index.html exactly as preflight
--sync-editing-script does, on a project cut from several videos carrying each mounted
caption moment the cut does not land inside (caption_carry.py), then groups the words the cut keeps into moments and cues:

- A moment never spans a speaker cut, a sentence end, a long pause or
  MAX_MOMENT_SECONDS, so a later cut between moments moves each one whole with
  its source anchor.
- A cue holds at most --max-words words and ends at a clause mark or a pause.

Times are seconds: a moment's start on the cut and its source anchor, and each
cue's and word's in and out from the moment's start. On a project cut from several
videos each moment also names its video, `source_id`: a moment plays within one
video's clips, and its anchor is a second of that video.
"""

import argparse
import json
from pathlib import Path
import sys

from caption_carry import caption_refusal_fields, mounted_windows
from editing_script_sync import EDITING_SCRIPT, _sources, refusal_fields, sync_workspace


DEFAULT_MAX_WORDS = 4
MAX_WORDS_LIMIT = 16
MAX_MOMENT_SECONDS = 8
# The caption timing rules version this script implements. Pinned snapshots may select an earlier version;
# the plugin always times by the newest.
CUT_RULES_VERSION = 2
# A pause longer than this ends the moment, so the caption is off while nobody speaks.
MOMENT_PAUSE_MS = 1000
# A cue stays up until the next one across a pause shorter than this, so the
# caption does not flicker between phrases; across a longer one it holds briefly.
CUE_JOIN_MS = 500
CUE_HOLD_MS = 200
SPAN_TOLERANCE_MS = 1
SENTENCE_END = tuple(".!?。！？…")
CLAUSE_END = tuple(",;:、，；：")
CLOSERS = "\"')]}”’」』）"


def _spans(document):
    av = next((track for track in document["tracks"] if track["type"] == "av"), None)
    clips = sorted((item for item in (av or {}).get("items", []) if item.get("state") is None),
                   key=lambda item: item["timelineIn"])
    # On several videos a span is one video's: seconds of two videos that meet are two clocks.
    multi = _sources(document) is not None
    spans = []
    for clip in clips:
        file = clip.get("sourceId") if multi else None
        # A speaker split alone does not cut speech; adjacent spans share one clock.
        if (spans and spans[-1]["file"] == file
                and abs(clip["srcStart"] - spans[-1]["srcEnd"]) <= SPAN_TOLERANCE_MS):
            spans[-1]["srcEnd"], spans[-1]["timelineOut"] = clip["srcEnd"], clip["timelineOut"]
        else:
            span = {key: clip[key] for key in ("srcStart", "srcEnd", "timelineIn", "timelineOut")}
            spans.append(dict(span, file=file))
    return spans


def _words(document, spans, cut_rules_version):
    captions = next(track for track in document["tracks"] if track["type"] == "captions")
    # On several videos the fold writes an empty, source-anchored fill where a clip has no transcribed word. It is no
    # caption; an authored blank (no source anchor) or an emptied spoken word (text override, source unit) still is.
    # Cut rules 1 timed fills as moments, and a snapshot bound to them keeps that.
    skip_fills = cut_rules_version >= 2 and _sources(document) is not None
    kept = []
    for number, section in enumerate(captions["items"]):
        for segment in section["segments"]:
            for word in segment["words"]:
                if (word.get("state") is not None or word["timelineOut"] <= word["timelineIn"]
                        or (skip_fills and _is_fill(word))):
                    continue
                span = next((index for index, item in enumerate(spans)
                             if item["timelineIn"] <= word["timelineIn"] < item["timelineOut"]), None)
                if span is None:
                    continue
                kept.append({"text": word["text"], "in": word["timelineIn"], "out": word["timelineOut"],
                             "src": word["srcStart"], "span": span, "section": number})
    return sorted(kept, key=lambda word: word["in"])


def _is_fill(word):
    return (word["text"] == "" and word.get("sourceId") is not None and word.get("srcStart") is not None
            and "textOverride" not in word and "sourceUnitId" not in word)


def _ends(text, marks):
    return text.rstrip().rstrip(CLOSERS).endswith(marks)


def _group(words, max_words):
    moments = []
    for word in words:
        current = moments[-1] if moments else None
        previous = current[-1][-1] if current else None
        if (previous is None or word["span"] != previous["span"] or word["section"] != previous["section"]
                or _ends(previous["text"], SENTENCE_END) or word["in"] - previous["out"] > MOMENT_PAUSE_MS
                or word["out"] - current[0][0]["in"] > MAX_MOMENT_SECONDS * 1000):
            moments.append([[word]])
        elif (len(current[-1]) >= max_words or _ends(previous["text"], CLAUSE_END)
              or word["in"] - previous["out"] > CUE_JOIN_MS):
            current.append([word])
        else:
            current[-1].append(word)
    return moments


def _seconds(milliseconds):
    return round(milliseconds / 1000, 3)


def cue_moments(document, max_words=DEFAULT_MAX_WORDS, cut_rules_version=CUT_RULES_VERSION, *, kept=()):
    """Return the caption moments of a synchronized EditingScript, timed by the given cut rules.

    `kept` are mounted caption moments as (id, start, end) in milliseconds: the words they
    cover get no row, a row never spans one, and its last cue holds only up to the next."""
    spans = _spans(document)
    kept = [(identifier, float(start), float(end)) for identifier, start, end in kept]
    groups, run = [], []
    for word in _words(document, spans, cut_rules_version) + [None]:
        if word is None or any(start < word["out"] and word["in"] < end for _, start, end in kept):
            groups += _group(run, max_words)
            run = []
        else:
            run.append(word)
    width = max(2, len(str(len(groups))))
    moments = []
    for number, cues in enumerate(groups):
        first = cues[0][0]
        span = spans[first["span"]]
        following = groups[number + 1][0][0]["in"] if number + 1 < len(groups) else span["timelineOut"]
        ceiling = min([following, span["timelineOut"]] + [start for _, start, _ in kept if start > first["in"]])
        source = first["src"] if first["src"] is not None else span["srcStart"] + first["in"] - span["timelineIn"]
        timed = []
        for index, cue in enumerate(cues):
            last = cue[-1]["out"]
            upcoming = cues[index + 1][0]["in"] if index + 1 < len(cues) else None
            if upcoming is not None and upcoming - last <= CUE_JOIN_MS:
                out = upcoming
            else:
                # Never into the next moment, which shares the track.
                out = max(min(last + CUE_HOLD_MS, ceiling), cue[0]["in"] + 1)
            timed.append({"in": _seconds(cue[0]["in"] - first["in"]), "out": _seconds(out - first["in"]),
                          "words": [[word["text"], _seconds(word["in"] - first["in"]),
                                     _seconds(word["out"] - first["in"])] for word in cue]})
        identifier = "captions-{:0{}d}".format(number + 1, width)
        moment = {"id": identifier, "src": "compositions/{}.html".format(identifier),
                  "start": _seconds(first["in"]), "duration": timed[-1]["out"],
                  "src_anchor": _seconds(source)}
        if span["file"] is not None:
            moment["source_id"] = span["file"]
        moment["cues"] = timed
        moments.append(moment)
    return moments

def missing_moments(rows, mounted):
    """The rows timed around the mounted caption moments, renamed in order to the `captions-<n>`
    ids no mounted moment uses, so writing them never replaces a kept one."""
    taken = {identifier for identifier, _, _ in mounted}
    width = max(2, len(str(len(rows) + len(taken))))
    number, renamed = 0, []
    for moment in rows:
        number += 1
        while "captions-{:0{}d}".format(number, width) in taken:
            number += 1
        identifier = "captions-{:0{}d}".format(number, width)
        renamed.append(dict(moment, id=identifier, src="compositions/{}.html".format(identifier)))
    return renamed


OUTPUT_SHAPE = (
    "Output: one JSON object, {\"ok\": true, \"synced\": <bool>, \"moments\": [row, ...]}, or "
    "{\"ok\": false, \"code\": <string>} with exit 1, plus \"captions\" (the moments a cut lands inside, "
    "to write again) when it names them. With --missing, \"moments\" holds only the rows for speech no mounted "
    "caption moment covers, under ids no mounted moment uses, and \"kept\" the mounted ids. Each row is {\"id\", \"src\" (the composition file), "
    "\"start\" (on the cut), \"duration\", \"src_anchor\" (the source second at start), \"source_id\" "
    "(on a project cut from several videos, the video that second is in), \"cues\": "
    "[{\"in\", \"out\", \"words\": [[text, in, out], ...]}, ...]}, in seconds, cue and word times "
    "from the moment's start."
)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=OUTPUT_SHAPE,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workspace", type=Path, help="the render-engine directory")
    parser.add_argument("--max-words", type=int, default=DEFAULT_MAX_WORDS,
                        help="most words a cue shows at once (default %(default)s)")
    parser.add_argument("--missing", action="store_true",
                        help="print only the moments for speech no mounted caption moment covers, each under an "
                             "id no mounted moment uses, and the mounted ones as kept")
    args = parser.parse_args()
    if not 1 <= args.max_words <= MAX_WORDS_LIMIT:
        print(json.dumps({"ok": False, "code": "caption_cues_invalid_max_words"}))
        return 1
    try:
        report = sync_workspace(args.workspace)
        document = json.loads((args.workspace / EDITING_SCRIPT).read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        code = str(exc) if isinstance(exc, ValueError) and str(exc).startswith("editing_script_") else "editing_script_unreadable_workspace"
        print(json.dumps({"ok": False, "code": code, **refusal_fields(exc), **caption_refusal_fields(exc)}))
        return 1
    answer = {"ok": True, "synced": report["changed"], "moments": cue_moments(document, args.max_words)}
    if args.missing:
        mounted = mounted_windows((args.workspace / "index.html").read_text(encoding="utf-8"))
        answer["moments"] = missing_moments(cue_moments(document, args.max_words, kept=mounted), mounted)
        answer["kept"] = [identifier for identifier, _, _ in mounted]
    print(json.dumps(answer, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
