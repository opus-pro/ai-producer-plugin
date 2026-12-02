"""Carry mounted caption moments through a change of the speaker cut, offline.

editing_script_sync.py calls this when a new cut of a project cut from several videos moves
caption words while caption moments are mounted; on one video any such cut is refused whole,
as before. A caption moment the cut does not land inside moves with its anchor, as the
editor moves it: its `data-start` becomes where its anchor plays on the new cut, and when a
cut now ends the hold after its last word, its `data-duration` ends there. A cut inside a
moment's speech is refused naming that moment (CaptionRebake), so only it is written again;
every other moment stays mounted. The service's own caption layer (`narrator-captions`)
follows every word and is refused whole, as before.

Spans are the sync's caption spans: one stretch of one file each, in milliseconds, with
`sourceId` on a project cut from several videos.
"""

from decimal import Decimal, InvalidOperation
import re

from cut_ripple_markup import DELETED_ATTR, Document, js_trim, sec_attr


REBAKE = "editing_script_mounted_captions_require_rebake"
CAPTION_NAME = re.compile(r"(?:^|[-_/])captions?(?:[-_/.]|$)", re.I)
# How far a caption host's written times may sit from the clip edges and anchor they were
# derived from: hosts carry seconds rounded to two or three decimals, clips milliseconds.
HOST_TOLERANCE_MS = Decimal(10)
# Two host times this close are the same time, so an unmoved host keeps its bytes.
SAME_TIME_MS = Decimal(1)


class CaptionRebake(ValueError):
    """A cut that mounted caption moments cannot follow. `captions` names each moment the cut
    lands inside; it is empty when every caption moment must be written again."""

    def __init__(self, captions=()):
        super().__init__(REBAKE)
        self.captions = list(captions)


def caption_refusal_fields(error):
    """The fields a refusal prints beside its code: the caption moments to write again."""
    return {"captions": error.captions} if isinstance(error, CaptionRebake) and error.captions else {}


def service_captions(attrs):
    path = attrs.get("data-composition-src") or ""
    return (attrs.get("data-composition-id") == "narrator-captions" or "narrator_captions" in path
            or "caption-word" in (attrs.get("class") or "").split())


def names_captions(attrs):
    return CAPTION_NAME.search((attrs.get("data-composition-id") or "") + "/"
                               + (attrs.get("data-composition-src") or "")) is not None


def _ms(element, name):
    try:
        value = Decimal(js_trim(element.get(name) or ""))
    except InvalidOperation:
        return None
    return value * 1000 if value.is_finite() else None


def _deleted(element):
    return (element.get(DELETED_ATTR) is not None
            or element.has_ancestor(lambda node: node.get(DELETED_ATTR) is not None))


def _file(span):
    return span.get("sourceId")


def _words(track):
    return [word for section in track["items"] for segment in section["segments"] for word in segment["words"]]


def carried_window(element, old_spans, new_spans, old_words, new_words):
    """Where a caption moment plays on the new cut, as (start, duration) in milliseconds, or
    None when the cut lands inside it.

    A moment is timed for the speech from its start to its last word. It is carried when its
    anchor still plays, the new cut plays that speech as one stretch of its file, and every word
    it shows keeps its time from the moment's start; only the hold after its last word may end
    early, at a cut. A moment that already crossed a cut, or whose anchor or video disagrees
    with the cut it was mounted on, is not carried."""
    start, duration = _ms(element, "data-start"), _ms(element, "data-duration")
    if start is None or duration is None or duration <= 0:
        return None
    end = start + duration
    shown = [word for word in old_words if word["timelineIn"] < end and word["timelineOut"] > start]
    content_end = max((min(Decimal(word["timelineOut"]), end) for word in shown), default=end)
    old = next((span for span in old_spans
                if span["timelineIn"] - HOST_TOLERANCE_MS <= start < span["timelineOut"]), None)
    if old is None or content_end > old["timelineOut"] + HOST_TOLERANCE_MS:
        return None
    file = _file(old)
    if element.get("data-source-id") not in (None, file):
        return None
    source_start = old["srcStart"] + max(Decimal(0), start - old["timelineIn"])
    anchor = _ms(element, "data-src-anchor")
    if anchor is not None:
        if abs(anchor - source_start) > HOST_TOLERANCE_MS:
            return None
        source_start = anchor
    spoken_end = source_start + content_end - start
    # The editor hides a moment whose anchor no clip plays, so the anchor must play exactly.
    new = next((span for span in new_spans if _file(span) == file
                and span["srcStart"] <= source_start < span["srcEnd"]
                and spoken_end <= span["srcEnd"] + HOST_TOLERANCE_MS), None)
    if new is None:
        return None
    new_start = new["timelineIn"] + source_start - new["srcStart"]
    shift = new_start - start
    for word in shown:
        placed = new_words.get(word["id"])
        if placed is None or any(abs(Decimal(after) - Decimal(before) - shift) > SAME_TIME_MS
                                 for before, after in zip((word["timelineIn"], word["timelineOut"]), placed)):
            return None
    # A hold that ended inside its stretch ends at a cut that now trims it; one authored across
    # a cut keeps its length.
    if source_start + duration > new["srcEnd"] + HOST_TOLERANCE_MS and end <= old["timelineOut"] + HOST_TOLERANCE_MS:
        duration = new["srcEnd"] - source_start
    return new_start, duration


def _times(spans):
    return [(_file(span), span["srcStart"], span["srcEnd"], span["timelineIn"], span["timelineOut"]) for span in spans]


def carry_captions(html, elements, old_spans, new_spans, old_captions, new_captions):
    """index.html with each mounted caption moment carried to the new cut of a project cut from
    several videos, byte for byte as given when none moves, and the ids of those that moved.

    `elements` are the sync's parsed (tag, attrs) pairs, `old_spans` and `old_captions` the
    document's cut and caption track before the sync, `new_spans` and `new_captions` after it.
    When the cut moves caption words it refuses (CaptionRebake) while the service's caption
    layer is mounted, or naming each moment the cut lands inside. A cut that moves no word
    only fits the moments it can carry, such as a hold a cut now ends, and refuses nothing."""
    moved_words = new_captions != old_captions
    if not moved_words and _times(old_spans) == _times(new_spans):
        return html, []
    if any(service_captions(attrs) for _, attrs in elements):
        if moved_words:
            raise CaptionRebake()
        return html, []
    markup = Document(html)
    old_words = [word for word in _words(old_captions) if word["timelineOut"] > word["timelineIn"]]
    new_words = {word["id"]: (word["timelineIn"], word["timelineOut"]) for word in _words(new_captions)}
    touched, moved = [], []
    for host in markup.elements():
        if not names_captions(host) or _deleted(host):
            continue
        name = host.get("data-composition-id") or host.get("data-composition-src")
        placed = carried_window(host, old_spans, new_spans, old_words, new_words)
        if placed is None:
            touched.append(name)
            continue
        changed = False
        for attribute, value in zip(("data-start", "data-duration"), placed):
            written = sec_attr(float(value) / 1000)
            if abs(_ms(host, attribute) - Decimal(written) * 1000) > SAME_TIME_MS:
                host.set(attribute, written)
                changed = True
        if changed:
            moved.append(name)
    if touched and moved_words:
        raise CaptionRebake(touched)
    return (markup.serialize() if moved else html), moved


def mounted_windows(html):
    """Each mounted caption moment as (id, start, end) in milliseconds on the cut."""
    windows = []
    for host in Document(html).elements():
        start, duration = _ms(host, "data-start"), _ms(host, "data-duration")
        if names_captions(host) and not _deleted(host) and start is not None and duration is not None:
            windows.append((host.get("data-composition-id") or "", start, start + duration))
    return windows
