#!/usr/bin/env python3
"""Caption word ids two words of a fetched EditingScript share.

A source word's id is its start (`w-<seconds>`, or `<sourceId>:w-<seconds>` for a later
video), so a transcript stored before the service gave every word its own start can hold
a zero-length word at the next word's start under the same id. editing_script_sync.py
repairs such a document as it reads it, and refuses, by name, a shared id it cannot explain.
"""

from copy import deepcopy


class DuplicateWordId(ValueError):
    """`editing_script_duplicate_word_id`, naming the id two caption words share. The message stays the bare code."""

    def __init__(self, word_id):
        super().__init__("editing_script_duplicate_word_id")
        self.word_id = word_id


def refusal_fields(error):
    """The fields a refusal prints beside its code."""
    return {"word_id": error.word_id} if isinstance(error, DuplicateWordId) else {}


def caption_words(doc):
    """Every caption word dict of a document, or [] when its shape is not one the sync admits."""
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
    """The id a source word starting at `start_ms` carries under its file's prefix."""
    seconds = round(start_ms / 1000, 3)
    return prefix + "w-" + (str(int(seconds)) if seconds.is_integer() else repr(seconds))


def _derived_prefix(word):
    """The file prefix (`<sourceId>:` or "") of a word whose id is the one its source start derives, else None."""
    identifier, start, end = word.get("id"), _milliseconds(word.get("srcStart")), _milliseconds(word.get("srcEnd"))
    if not (isinstance(identifier, str) and start is not None and end is not None and 0 <= start <= end):
        return None
    prefix = identifier[:identifier.rfind(":") + 1]
    return prefix if source_word_id(prefix, start) == identifier else None


def with_unique_word_ids(doc):
    """(`doc`, no ids) when no caption word id repeats, else (a repaired copy, the ids it gave).

    Only the stored shape is repaired: at most one of the words sharing the id has a span, and it keeps the id. Each
    zero-length word moves to the nearest millisecond its file's ids leave free, earlier first and later only when none
    is left before it, and stays zero-length, so no word a viewer sees moves. Any other shared id (two words with
    speech, a minted id, or one that is not its words' start) is refused by name.
    """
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
    # Where the last search from each start stopped, so many words on one start cross the held run once.
    below, above = {}, {}

    def free(prefix, start):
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

    groups = {identifier: [] for identifier in shared}
    for word in words:
        if isinstance(word.get("id"), str) and word["id"] in groups:
            groups[word["id"]].append(word)
    moved = set()
    for identifier in shared:
        group = groups[identifier]
        if (any(_derived_prefix(word) is None for word in group)
                or sum(word["srcEnd"] > word["srcStart"] for word in group) > 1):
            raise DuplicateWordId(identifier)
        keeper = max(range(len(group)), key=lambda n: (group[n]["srcEnd"] - group[n]["srcStart"], n))
        for word in (word for n, word in enumerate(group) if n != keeper):
            prefix = _derived_prefix(word)
            slot = free(prefix, word["srcStart"])
            # Its output time moves with it, so a word placed against it as the segment's anchor keeps its time.
            shift = slot - word["srcStart"]
            word.update(id=source_word_id(prefix, slot), srcStart=slot, srcEnd=slot)
            for key in ("timelineIn", "timelineOut"):
                if _milliseconds(word.get(key)) is not None:
                    word[key] = max(0, word[key] + shift)
            held.add(word["id"])
            moved.add(word["id"])
    return result, moved

