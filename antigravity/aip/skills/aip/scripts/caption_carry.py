import re
from decimal import Decimal, InvalidOperation

from cut_ripple_markup import DELETED_ATTR, Document, js_trim, sec_attr

REBAKE = "editing_script_mounted_captions_require_rebake"
CAPTION_NAME = re.compile(r"(?:^|[-_/])captions?(?:[-_/.]|$)", re.IGNORECASE)
HOST_TOLERANCE_MS = Decimal(10)
SAME_TIME_MS = Decimal(1)
# One frame at 24 fps, the longest frame of a common rate: a caption this far off its word still reads as in sync.
RETRIM_LIMIT_MS = Decimal(42)


class CaptionRebakeError(ValueError):
    def __init__(self, captions=()):
        super().__init__(REBAKE)
        self.captions = list(captions)


CaptionRebake = CaptionRebakeError


def caption_refusal_fields(error):
    return {"captions": error.captions} if isinstance(error, CaptionRebakeError) and error.captions else {}


def service_captions(attrs):
    path = attrs.get("data-composition-src") or ""
    return (
        attrs.get("data-composition-id") == "narrator-captions"
        or "narrator_captions" in path
        or "caption-word" in (attrs.get("class") or "").split()
    )


def names_captions(attrs):
    return (
        CAPTION_NAME.search((attrs.get("data-composition-id") or "") + "/" + (attrs.get("data-composition-src") or ""))
        is not None
    )


def _ms(element, name):
    try:
        value = Decimal(js_trim(element.get(name) or ""))
    except InvalidOperation:
        return None
    return value * 1000 if value.is_finite() else None


def _deleted(element):
    return element.get(DELETED_ATTR) is not None or element.has_ancestor(
        lambda node: node.get(DELETED_ATTR) is not None
    )


def _file(span):
    return span.get("sourceId")


def _words(track):
    return [word for section in track["items"] for segment in section["segments"] for word in segment["words"]]


def _resolve_source_start(element, old, start):
    source_start = old["srcStart"] + max(Decimal(0), start - old["timelineIn"])
    anchor = _ms(element, "data-src-anchor")
    if anchor is None:
        return source_start
    if abs(anchor - source_start) > HOST_TOLERANCE_MS:
        return None
    return anchor


def _words_shifted_consistently(shown, new_words, shift):
    for word in shown:
        placed = new_words.get(word["id"])
        if placed is None or any(
            abs(Decimal(after) - Decimal(before) - shift) > SAME_TIME_MS
            for before, after in zip((word["timelineIn"], word["timelineOut"]), placed)
        ):
            return False
    return True


def carried_window(element, old_spans, new_spans, old_words, new_words):
    start, duration = _ms(element, "data-start"), _ms(element, "data-duration")
    if start is None or duration is None or duration <= 0:
        return None
    end = start + duration
    shown = [word for word in old_words if word["timelineIn"] < end and word["timelineOut"] > start]
    content_end = max((min(Decimal(word["timelineOut"]), end) for word in shown), default=end)
    old = next(
        (span for span in old_spans if span["timelineIn"] - HOST_TOLERANCE_MS <= start < span["timelineOut"]),
        None,
    )
    if (
        old is None
        or content_end > old["timelineOut"] + HOST_TOLERANCE_MS
        or element.get("data-source-id") not in (None, _file(old))
    ):
        return None
    source_start = _resolve_source_start(element, old, start)
    if source_start is None:
        return None
    file = _file(old)
    spoken_end = source_start + content_end - start
    new = next(
        (
            span
            for span in new_spans
            if _file(span) == file
            and span["srcStart"] <= source_start < span["srcEnd"]
            and spoken_end <= span["srcEnd"] + HOST_TOLERANCE_MS
        ),
        None,
    )
    if new is None:
        return None
    new_start = new["timelineIn"] + source_start - new["srcStart"]
    if not _words_shifted_consistently(shown, new_words, new_start - start):
        return None
    if source_start + duration > new["srcEnd"] + HOST_TOLERANCE_MS and end <= old["timelineOut"] + HOST_TOLERANCE_MS:
        duration = new["srcEnd"] - source_start
    # A restored word or a second phrase moved under the hold would otherwise inherit an unrelated edited cue.
    members = {
        ident
        for ident, (left, right) in new_words.items()
        if left < new_start + duration and right > new_start and right > left
    }
    return (new_start, duration) if members == {word["id"] for word in shown} else None


def _times(spans):
    return [
        (
            _file(span),
            span["srcStart"],
            span["srcEnd"],
            span["timelineIn"],
            span["timelineOut"],
        )
        for span in spans
    ]


def carry_captions(html, elements, old_spans, new_spans, old_captions, new_captions):
    moved_words = new_captions != old_captions
    if not moved_words and _times(old_spans) == _times(new_spans):
        return html, []
    if any(service_captions(attrs) for _, attrs in elements):
        if moved_words:
            raise CaptionRebakeError
        return html, []
    old_words, new_words = visible_word_times(old_captions, new_captions)
    markup = Document(html)
    hosts = _caption_hosts(markup)
    windows = [carried_window(host, old_spans, new_spans, old_words, new_words) for host in hosts]
    moved = _write_windows(hosts, windows, SAME_TIME_MS)
    touched = [_host_name(host) for host, window in zip(hosts, windows) if window is None]
    if touched and moved_words:
        raise CaptionRebakeError(touched)
    return (markup.serialize() if moved else html), moved


def visible_word_times(old_captions, new_captions):
    def visible(track):
        return [
            word
            for section in track["items"]
            for segment in section["segments"]
            if segment.get("state") is None
            for word in segment["words"]
            if word.get("state") is None and not word.get("hidden") and word["timelineOut"] > word["timelineIn"]
        ]

    return visible(old_captions), {w["id"]: (w["timelineIn"], w["timelineOut"]) for w in visible(new_captions)}


def _word_times(old_captions, new_captions):
    old_words = [word for word in _words(old_captions) if word["timelineOut"] > word["timelineIn"]]
    return old_words, {word["id"]: (word["timelineIn"], word["timelineOut"]) for word in _words(new_captions)}


def _caption_hosts(markup):
    return [host for host in markup.elements() if names_captions(host) and not _deleted(host)]


def _host_name(host):
    return host.get("data-composition-id") or host.get("data-composition-src")


def _written(milliseconds):
    """The milliseconds a host holds once `milliseconds` is written to its attribute."""
    return Decimal(sec_attr(float(milliseconds) / 1000)) * 1000


def _write_windows(hosts, windows, tolerance):
    """Writes each host's window where it differs by more than `tolerance`; the names of the hosts that moved."""
    moved = []
    for host, window in zip(hosts, windows):
        changed = False
        for attribute, value in zip(("data-start", "data-duration"), window or ()):
            if abs(_ms(host, attribute) - _written(value)) > tolerance:
                host.set(attribute, sec_attr(float(value) / 1000))
                changed = True
        if changed:
            moved.append(_host_name(host))
    return moved


def _span_at(spans, time, start="timelineIn", end="timelineOut"):
    return next((span for span in spans if span[start] <= time < span[end]), None)


def _plays_at(spans, second):
    span = _span_at(spans, second, "srcStart", "srcEnd")
    return None if span is None else span["timelineIn"] + second - span["srcStart"]


class _Moment:
    """A one-video caption moment: where it is mounted, and where its anchor plays on the new cut.

    Its file shows each word at a fixed offset from the moment's start. `caption_cues.py` starts a new moment at
    every jump in the source, so that offset is the word's source time less the anchor. Every check measures from
    it, because a check against the previous cut would let small trims add up."""

    def __init__(self, host, old_spans, new_spans):
        times = [_ms(host, name) for name in ("data-start", "data-duration", "data-src-anchor")]
        self.start, self.duration, self.anchor = times
        self.carried = None not in times and self.duration > 0
        if not self.carried:
            return
        self.end = self.start + self.duration
        self.mounted, self.plays = _plays_at(old_spans, self.anchor), _plays_at(new_spans, self.anchor)
        self.carried = None not in (self.mounted, self.plays) and abs(self.mounted - self.start) <= HOST_TOLERANCE_MS
        if self.carried:
            self.new_start = _written(self.plays)

    def offsets(self, word):
        if word["srcStart"] is None:
            return word["timelineIn"] - self.mounted, word["timelineOut"] - self.mounted
        return word["srcStart"] - self.anchor, word["srcEnd"] - self.anchor

    def shows(self, word):
        begins, ends = self.offsets(word)
        return (begins < self.duration and ends > 0) or (
            word["timelineIn"] < self.end and word["timelineOut"] > self.start
        )

    def in_sync(self, word, placed):
        """Whether the file still shows `word` within the limit of where it is spoken."""
        before = (word["timelineIn"], word["timelineOut"])
        if word["srcStart"] is None:
            return all(new - old == self.plays - self.mounted for old, new in zip(before, placed))
        begins, ends = self.offsets(word)
        return abs(placed[0] - self.new_start - begins) <= RETRIM_LIMIT_MS and (
            placed[1] - placed[0] == before[1] - before[0] or abs(placed[1] - self.new_start - ends) <= RETRIM_LIMIT_MS
        )

    def keeps(self, word, placed, duration, reach, old_reach):
        """Whether a window of `duration`, of which `reach` is on the cut, still holds `word` to its end.

        It may end at most the limit before the word does, on the file's clock and the cut's, and leaves the word
        at least a frame on screen. A window already shorter than that when mounted may not get any shorter."""
        uncovered = placed[1] - self.new_start - duration
        if uncovered > max(RETRIM_LIMIT_MS, word["timelineOut"] - self.end):
            return False
        begins, ends = self.offsets(word)
        needed = max(ends - RETRIM_LIMIT_MS, min(ends, begins + RETRIM_LIMIT_MS))
        return reach >= old_reach or begins >= self.duration or reach >= needed


def retrimmed_window(moment, moments, old_spans, new_spans, old_words, new_words):
    """Where a one-video moment plays after a retrim, or None when it has to be written again."""
    shown = [(word, new_words[word["id"]]) for word in old_words if moment.shows(word)]
    if not all(moment.in_sync(word, placed) for word, placed in shown):
        return None
    # The window keeps its length, except that it still ends where its footage does and where the next moment starts.
    # Both are places on the new cut, so undoing a trim never leaves a window shorter than the trim needed.
    ends = [moment.new_start + moment.duration]
    ends += [
        other.new_start for other in moments if other is not moment and other.start >= moment.end - HOST_TOLERANCE_MS
    ]
    if shown:
        last, placed = max(shown, key=lambda pair: pair[0]["timelineOut"])
        old, new = _span_at(old_spans, last["timelineIn"]), _span_at(new_spans, placed[0])
        if old is not None and new is not None and moment.end <= old["timelineOut"] + HOST_TOLERANCE_MS:
            ends.append(new["timelineOut"])
    duration = _written(min(ends) - moment.new_start)
    old_reach = min(moment.duration, old_spans[-1]["timelineOut"] - moment.start)
    reach = min(duration, new_spans[-1]["timelineOut"] - moment.new_start)
    if duration <= 0 or not all(moment.keeps(word, placed, duration, reach, old_reach) for word, placed in shown):
        return None
    return moment.new_start, duration


def retrim_captions(html, elements, old_spans, new_spans, old_captions, new_captions):
    """Keep a one-video project's mounted captions through a trim of about a frame, or refuse the whole layer.

    A cut that moves, drops or restores any word by more than that is a new cut of the speech."""
    old_words, new_words = _word_times(old_captions, new_captions)
    for word in _words(old_captions):
        before, after = (word["timelineIn"], word["timelineOut"]), new_words[word["id"]]
        if (before[1] > before[0]) != (after[1] > after[0]) or any(
            abs(new - old) > RETRIM_LIMIT_MS for old, new in zip(before, after)
        ):
            raise ValueError(REBAKE)
    markup = Document(html)
    hosts = _caption_hosts(markup)
    moments = [_Moment(host, old_spans, new_spans) for host in hosts]
    if any(service_captions(attrs) for _, attrs in elements) or not all(moment.carried for moment in moments):
        raise ValueError(REBAKE)
    windows = [retrimmed_window(moment, moments, old_spans, new_spans, old_words, new_words) for moment in moments]
    if None in windows:
        raise ValueError(REBAKE)
    moved = _write_windows(hosts, windows, 0)
    return (markup.serialize() if moved else html), moved


def mounted_windows(html):
    windows = []
    for host in Document(html).elements():
        start, duration = _ms(host, "data-start"), _ms(host, "data-duration")
        if names_captions(host) and not _deleted(host) and start is not None and duration is not None:
            windows.append((host.get("data-composition-id") or "", start, start + duration))
    return windows
