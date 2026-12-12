from copy import deepcopy


class DuplicateWordIdError(ValueError):
    def __init__(self, word_id):
        super().__init__("editing_script_duplicate_word_id")
        self.word_id = word_id


DuplicateWordId = DuplicateWordIdError


def refusal_fields(error):
    return {"word_id": error.word_id} if isinstance(error, DuplicateWordIdError) else {}


def caption_words(doc):
    tracks = doc.get("tracks") if isinstance(doc, dict) else None
    words = []
    for track in tracks if isinstance(tracks, list) else []:
        if not (isinstance(track, dict) and track.get("type") == "captions" and isinstance(track.get("items"), list)):
            continue
        for section in track["items"]:
            segments = section.get("segments") if isinstance(section, dict) else None
            for segment in segments if isinstance(segments, list) else []:
                found = segment.get("words") if isinstance(segment, dict) else None
                words.extend(word for word in (found if isinstance(found, list) else []) if isinstance(word, dict))
    return words


def _milliseconds(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def source_word_id(prefix, start_ms):
    seconds = round(start_ms / 1000, 3)
    return prefix + "w-" + (str(int(seconds)) if seconds.is_integer() else repr(seconds))


def _derived_prefix(word):
    identifier, start, end = (
        word.get("id"),
        _milliseconds(word.get("srcStart")),
        _milliseconds(word.get("srcEnd")),
    )
    if not (isinstance(identifier, str) and start is not None and end is not None and 0 <= start <= end):
        return None
    prefix = identifier[: identifier.rfind(":") + 1]
    return prefix if source_word_id(prefix, start) == identifier else None


def _find_free_slot(prefix, start, held, below, above):
    slot = below.get((prefix, start), start) - 1
    while slot >= 0 and source_word_id(prefix, slot) in held:
        slot -= 1
    below[(prefix, start)] = max(slot, 0)
    if slot >= 0:
        return slot
    slot = above.get((prefix, start), start) + 1
    while source_word_id(prefix, slot) in held:
        slot += 1
    above[(prefix, start)] = slot
    return slot


def _shift_duplicate_word(word, slot):
    prefix = _derived_prefix(word)
    shift = slot - word["srcStart"]
    word.update(id=source_word_id(prefix, slot), srcStart=slot, srcEnd=slot)
    for key in ("timelineIn", "timelineOut"):
        if _milliseconds(word.get(key)) is not None:
            word[key] = max(0, word[key] + shift)


def with_unique_word_ids(doc):
    counts = {}
    for word in caption_words(doc):
        if isinstance(word.get("id"), str):
            counts[word["id"]] = counts.get(word["id"], 0) + 1
    shared = sorted(identifier for identifier, count in counts.items() if count > 1)
    if not shared:
        return doc, set()
    result = deepcopy(doc)
    words = caption_words(result)
    held = {word["id"] for word in words if isinstance(word.get("id"), str)}
    below, above = {}, {}
    groups = {identifier: [] for identifier in shared}
    for word in words:
        if isinstance(word.get("id"), str) and word["id"] in groups:
            groups[word["id"]].append(word)
    moved = set()
    for identifier in shared:
        group = groups[identifier]
        if (
            any(_derived_prefix(word) is None for word in group)
            or sum(word["srcEnd"] > word["srcStart"] for word in group) > 1
        ):
            raise DuplicateWordIdError(identifier)
        keeper = max(
            range(len(group)),
            key=lambda n: (group[n]["srcEnd"] - group[n]["srcStart"], n),
        )
        for n, word in enumerate(group):
            if n == keeper:
                continue
            prefix = _derived_prefix(word)
            slot = _find_free_slot(prefix, word["srcStart"], held, below, above)
            _shift_duplicate_word(word, slot)
            held.add(word["id"])
            moved.add(word["id"])
    return result, moved
