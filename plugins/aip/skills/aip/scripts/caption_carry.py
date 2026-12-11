import re
from decimal import Decimal, InvalidOperation

from cut_ripple_markup import DELETED_ATTR, Document, js_trim, sec_attr

REBAKE = "editing_script_mounted_captions_require_rebake"
CAPTION_NAME = re.compile(r"(?:^|[-_/])captions?(?:[-_/.]|$)", re.IGNORECASE)
HOST_TOLERANCE_MS = Decimal(10)
SAME_TIME_MS = Decimal(1)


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
    return new_start, duration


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
        raise CaptionRebakeError(touched)
    return (markup.serialize() if moved else html), moved


def mounted_windows(html):
    windows = []
    for host in Document(html).elements():
        start, duration = _ms(host, "data-start"), _ms(host, "data-duration")
        if names_captions(host) and not _deleted(host) and start is not None and duration is not None:
            windows.append((host.get("data-composition-id") or "", start, start + duration))
    return windows
