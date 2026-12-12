import re
from decimal import Decimal, InvalidOperation

DELETED_ATTR = "data-aip-deleted"
EXTENDS_END_ATTR = "data-extends-end"
AXIS_TOLERANCE_MS = Decimal(100)
_NON_CLIP_TAGS = frozenset({"script", "style", "template", "link", "meta", "noscript"})
_CAPTION_SECTION_ID = re.compile(r"^captions-\d+$")
_CAPTION_SECTION_SRC = re.compile(r"(?:^|/)captions-\d+\.html$")
_DISPLAY_NONE = re.compile(r"(?:^|;)\s*display\s*:\s*none\s*(?=;|$)", re.IGNORECASE)


def is_recording_file(src):
    return src.startswith("public/source") and not src.startswith("public/sources/")


def _attr_ms(value):
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError):
        return None
    return number * 1000 if number.is_finite() else None


def _classes(attrs):
    return (attrs.get("class") or "").split()


def _is_caption_host(attrs):
    identifier = attrs.get("data-composition-id")
    return (
        identifier == "narrator-captions"
        or attrs.get("id") == "narrator-captions"
        or "data-caption-host" in attrs
        or bool(_CAPTION_SECTION_ID.match(identifier or ""))
        or bool(_CAPTION_SECTION_SRC.search(attrs.get("data-composition-src") or ""))
    )


def _picture_kind(tag, attrs):
    classes, identifier = _classes(attrs), attrs.get("id") or ""
    if tag in _NON_CLIP_TAGS or "speaker-clip" in classes or identifier in ("speaker", "speaker-audio"):
        return None
    if identifier.startswith("uclip-") or any(
        key in attrs for key in ("data-boundary-role", "data-clip-treatment-source", "data-pip-src")
    ):
        return None
    hosts = {"visual-host", "aip-boundary-host", "aip-clip-treatment-host"}
    if hosts & set(classes) or "data-composition-id" in attrs or _is_caption_host(attrs):
        visual = not _is_caption_host(attrs) and not {
            "aip-boundary-host",
            "aip-clip-treatment-host",
        } & set(classes)
        return "card" if visual and "data-aip-effect" not in attrs else None
    if tag == "audio":
        return None
    return "video" if tag == "video" else "element"


def _usable_src(raw):
    text = raw.strip() if isinstance(raw, str) else ""
    return "" if not text or text.lower().startswith("data:") else text


def video_src(attrs, video_sources=None):
    if "data-pip-src" in attrs:
        return (attrs.get("src") or "").strip()
    parent = _usable_src(attrs.get("src"))
    if parent:
        return parent
    for ref in (video_sources or {}).get(id(attrs), ()):
        usable = _usable_src(ref)
        if usable:
            return usable
    return ""


def _speech_end(elements, video_sources=None):
    lane = Decimal(0)
    for tag, attrs in elements:
        if tag != "video" or "speaker-clip" not in _classes(attrs) or "data-hf-id" not in attrs:
            continue
        duration = _attr_ms(attrs.get("data-duration", "0"))
        if (
            _attr_ms(attrs.get("data-media-start", "0")) is not None
            and duration is not None
            and duration > 0
            and video_src(attrs, video_sources)
        ):
            lane += duration
    if lane > 0:
        return lane
    for key in ("speaker-audio", "speaker"):
        for _, attrs in elements:
            if attrs.get("id") == key:
                authored = _attr_ms(attrs.get("data-duration"))
                if authored is not None and authored > 0:
                    return authored
                break
    return None


def _lane_back_to_back(elements):
    total = end = Decimal(0)
    for tag, attrs in elements:
        if tag != "video" or "speaker-clip" not in _classes(attrs) or "data-hf-id" not in attrs:
            continue
        start, duration = (
            _attr_ms(attrs.get("data-start")),
            _attr_ms(attrs.get("data-duration")),
        )
        if start is None or duration is None:
            return False
        total += duration
        end = max(end, start + duration)
    return abs(end - total) <= AXIS_TOLERANCE_MS


def _old_footage_end(root_videos, speaker_sources, video_sources=None):
    end = Decimal(0)
    for attrs in root_videos:
        src = video_src(attrs, video_sources)
        if (
            "clip" not in _classes(attrs)
            or "data-hf-id" in attrs
            or DELETED_ATTR in attrs
            or not src
            or src in speaker_sources
            or is_recording_file(src)
        ):
            continue
        start, duration = (
            _attr_ms(attrs.get("data-start")),
            _attr_ms(attrs.get("data-duration")),
        )
        if start is not None and duration is not None and start >= 0 and duration > 0:
            end = max(end, start + duration)
    return end


def appended_footage_end(document, speaker_sources):
    stages = [attrs for _, attrs in document.elements if attrs.get("id") == "stage"]
    cap = _attr_ms(stages[0].get("data-duration")) if stages else None
    if cap is None or cap <= 0 or not _lane_back_to_back(document.elements):
        return Decimal(0)
    video_sources = getattr(document, "video_sources", None)
    sources = {(src or "").strip() for src in speaker_sources if (src or "").strip()}
    footage = min(_old_footage_end(document.root_videos, sources, video_sources), cap)
    speech = _speech_end(document.elements, video_sources)
    if speech is None:
        return footage
    pictures = []
    for tag, attrs in document.stage_children:
        kind = _picture_kind(tag, attrs)
        start, duration = (
            _attr_ms(attrs.get("data-start")),
            _attr_ms(attrs.get("data-duration")),
        )
        src = video_src(attrs, video_sources) if kind == "video" else ""
        if (
            kind is None
            or DELETED_ATTR in attrs
            or _DISPLAY_NONE.search(attrs.get("style") or "")
            or start is None
            or duration is None
            or start < 0
            or duration <= 0
            or (kind == "video" and (not src or "data-hf-id" in attrs))
        ):
            continue
        recording = kind == "video" and (src in sources or is_recording_file(src))
        pictures.append((start, start + duration, recording, EXTENDS_END_ATTR in attrs))
    anchors = [speech] + ([footage] if footage >= speech - AXIS_TOLERANCE_MS else [])
    counted, end, grew = set(), Decimal(0), True
    while grew:
        grew = False
        for index, (start, stop, recording, marked) in enumerate(pictures):
            follows = not recording and any(abs(start - anchor) <= AXIS_TOLERANCE_MS for anchor in anchors)
            if index in counted or not (marked or follows):
                continue
            counted.add(index)
            grew = True
            end = max(end, stop)
            if stop >= speech - AXIS_TOLERANCE_MS:
                anchors.append(stop)
    holds = [
        max(start, speech)
        for start, stop, recording, marked in pictures
        if recording and not marked and stop > speech + AXIS_TOLERANCE_MS
    ]
    hold = min(holds) if holds else None
    if hold is not None and end > hold:
        end = hold if hold > speech + AXIS_TOLERANCE_MS else Decimal(0)
    return max(footage, end)
