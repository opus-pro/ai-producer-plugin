"""The cut as an ordered list of clip instances: fresh ids, per-instance ordered tombstones and source reuse.

A removal is recorded against the instance it came from, never against a sorted union of source time:
removed(X) = X minus every clip of X's file after the edit, so a clip that still plays X's material keeps it out of
any tombstone whatever its id. A whole instance removed keeps its id; a partial removal takes a fresh opaque
`c_<8 base36>` id. Each tombstone waits in front of the clip that now holds the material it sat before (the output
successor chain), or at the end of the cut; a cut-away piece of a clip that still plays waits in front of the part
kept after it in source, or just behind the part kept before it. The persisted order of `av.items` is the only record of order among
tombstones on one slot, except a slot whose tombstones all carry self-describing legacy ids of one file, which was
written while every cut was monotonic and is read in source order.
"""

import secrets
from contextlib import contextmanager
from decimal import Decimal

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
BODY_LENGTH = 8


def _random_body():
    return "".join(secrets.choice(ALPHABET) for _ in range(BODY_LENGTH))


def _random_ids():
    return _random_body


# The factory of id sources, in a one-slot list so `cut_id_source` can swap it: each transaction mints from a source
# of its own.
_ID_FACTORY = [_random_ids]


def _base36(number):
    digits = ""
    while True:
        number, digit = divmod(number, len(ALPHABET))
        digits = ALPHABET[digit] + digits
        if not number:
            return digits


def counter_cut_ids():
    """A deterministic source of ids: 00000001, 00000002, ... in mint order. As a factory
    (`cut_id_source(counter_cut_ids)`) every transaction counts from 1 again."""
    state = {"next": 0}

    def body():
        state["next"] += 1
        return _base36(state["next"]).rjust(BODY_LENGTH, "0")

    return body


@contextmanager
def cut_id_source(factory):
    """Mint every transaction run inside from `factory()`, a source of eight-character bodies."""
    previous = _ID_FACTORY[0]
    _ID_FACTORY[0] = factory
    try:
        yield
    finally:
        _ID_FACTORY[0] = previous


def fresh_cut_id(taken, source):
    while True:
        identifier = "c_" + source()
        if identifier not in taken:
            taken.add(identifier)
            return identifier


class SpanIdError(ValueError):
    """An explicit span id that names no older instance of its file containing the span, or one already claimed."""

    def __init__(self, index, identifier):
        super().__init__("span_id_mismatch")
        self.index = index
        self.identifier = identifier


def assign_ids(previous, planned, taken=(), tolerance=1):
    """The id of each planned instance: inherited from the cut before where the rule below allows, else fresh.

    `previous` is the cut before, `planned` the cut after in output order: each a dict with `start` and `end` (source
    milliseconds) and optionally `file`; a planned entry may carry an explicit `id`. An explicit id must name an older
    instance of the same file that contains the span (any anchor) and that no other span claims, else SpanIdError. A
    span without one inherits the first unclaimed older instance of its file it is anchored on the left edge of and
    ends inside (|N.start - X.start| <= tolerance and N.end <= X.end + tolerance): unchanged, moved or tail-trimmed.
    Every other span takes a fresh `c_<8 base36>` id that neither the cut before nor `taken` holds.
    """
    by_id = {}
    for old in previous:
        by_id.setdefault(old["id"], old)
    claimed, ids = set(), [None] * len(planned)
    for index, span in enumerate(planned):
        identifier = span.get("id")
        if identifier is None:
            continue
        old = by_id.get(identifier)
        if (
            old is None
            or identifier in claimed
            or old.get("file") != span.get("file")
            or span["start"] < old["start"] - tolerance
            or span["end"] > old["end"] + tolerance
        ):
            raise SpanIdError(index, identifier)
        claimed.add(identifier)
        ids[index] = identifier
    for index, span in enumerate(planned):
        if ids[index] is not None:
            continue
        parent = next(
            (
                old
                for old in previous
                if old["id"] not in claimed
                and old.get("file") == span.get("file")
                and abs(span["start"] - old["start"]) <= tolerance
                and span["end"] <= old["end"] + tolerance
            ),
            None,
        )
        if parent is not None:
            claimed.add(parent["id"])
            ids[index] = parent["id"]
    used = {old["id"] for old in previous} | set(taken) | {identifier for identifier in ids if identifier}
    source = _ID_FACTORY[0]()
    return [identifier or fresh_cut_id(used, source) for identifier in ids]


def union_intervals(ranges):
    union = []
    for start, end in sorted((start, end) for start, end in ranges if end > start):
        if union and start <= union[-1][1]:
            union[-1][1] = max(union[-1][1], end)
        else:
            union.append([start, end])
    return [(start, end) for start, end in union]


def subtract_intervals(window, covered):
    start, end = window
    remaining = []
    cursor = start
    for low, high in union_intervals(covered):
        if high <= cursor or low >= end:
            continue
        if low > cursor:
            remaining.append((cursor, low))
        cursor = max(cursor, high)
    if cursor < end:
        remaining.append((cursor, end))
    return remaining


def _window(item):
    return item["srcStart"], item["srcEnd"]


def _plays(item):
    return item.get("state") is None


def _self_describing(item):
    start = str(item["srcStart"])
    identifier = item["id"]
    return (
        identifier == "cut-" + start
        or identifier.startswith("cut-" + start + "-")
        or (item.get("sourceId") is not None and identifier == "cut-{}-{}".format(item["sourceId"], start))
    )


def ordered_tombstones(items):
    waiting = [item for item in items if not _plays(item)]
    slots = {}
    for item in waiting:
        slots.setdefault(item["timelineIn"], []).append(item)
    legacy = {
        slot: sorted(group, key=lambda item: item["srcStart"])
        for slot, group in slots.items()
        if all(_self_describing(item) for item in group) and len({item.get("sourceId") for item in group}) == 1
    }
    taken = {}
    ordered = []
    for item in waiting:
        group = legacy.get(item["timelineIn"])
        if group is None:
            ordered.append(item)
            continue
        index = taken.get(item["timelineIn"], 0)
        taken[item["timelineIn"]] = index + 1
        ordered.append(group[index])
    return ordered


def fold_tombstones(before, after, file_of, removal):
    """The tombstones after the edit, each seated in front of its anchor, by slot and then by order within the slot."""
    return _Fold(before, after, file_of, removal).seat()


class _Fold:
    """One fold: what each instance of the cut before lost, and the clip after the edit it now waits in front of."""

    def __init__(self, before, after, file_of, removal):
        self.after = after
        self.file_of = file_of
        self.removal = removal
        self.source = _ID_FACTORY[0]()
        self.played = sorted((item for item in before if _plays(item)), key=lambda item: item["timelineIn"])
        self.tombstones = ordered_tombstones(before)
        self.taken = {clip["id"] for clip in after}
        self.after_ids = set(self.taken)
        for item in self.tombstones:
            if item["id"] not in self.after_ids and self.overlapping(item) is None:
                self.taken.add(item["id"])
        self.waiting = []

    def own_after(self, file):
        return [clip for clip in self.after if self.file_of(clip) == file]

    def holder(self, file, at):
        return next((clip for clip in self.own_after(file) if clip["srcStart"] <= at < clip["srcEnd"]), None)

    def overlapping(self, item):
        return next(
            (
                clip
                for clip in self.own_after(self.file_of(item))
                if item["srcStart"] < clip["srcEnd"] and clip["srcStart"] < item["srcEnd"]
            ),
            None,
        )

    def removed_of(self, item):
        return subtract_intervals(_window(item), [_window(clip) for clip in self.own_after(self.file_of(item))])

    def kept_of(self, item):
        return subtract_intervals(_window(item), self.removed_of(item))

    def entry_anchor(self, index):
        for position in range(index, len(self.played)):
            kept = self.kept_of(self.played[position])
            if kept:
                return self.holder(self.file_of(self.played[position]), kept[0][0])
        return None

    def piece_anchor(self, clip, piece, kept):
        # In front of what is kept after the piece in source, or else just behind what is kept before it.
        following = next((part for part in kept if part[0] >= piece[1]), None)
        if following is not None:
            return self.holder(self.file_of(clip), following[0])
        preceding = [part for part in kept if part[1] <= piece[0]][-1]
        behind = next(
            other for other in self.own_after(self.file_of(clip)) if other["srcStart"] < preceding[1] <= other["srcEnd"]
        )
        position = next(index for index, other in enumerate(self.after) if other is behind)
        return self.after[position + 1] if position + 1 < len(self.after) else None

    def keep_id(self, identifier):
        return fresh_cut_id(self.taken, self.source) if identifier in self.after_ids else identifier

    def queue(self, group, tail):
        pending = []
        for item in group:
            restored = self.overlapping(item)
            if restored is None:
                pending.append(item)
                continue
            self.waiting.extend((dict(held, id=self.keep_id(held["id"])), restored) for held in pending)
            pending = []
        self.waiting.extend((dict(held, id=self.keep_id(held["id"])), tail) for held in pending)

    def successor(self, item):
        return next(
            (index for index, clip in enumerate(self.played) if clip["timelineIn"] >= item["timelineIn"]),
            len(self.played),
        )

    def cut_away(self, index, clip):
        kept = self.kept_of(clip)
        if not kept:
            identifier = fresh_cut_id(self.taken, self.source) if clip["id"] in self.taken else clip["id"]
            self.taken.add(identifier)
            self.waiting.append((self.removal(clip, _window(clip), identifier), self.entry_anchor(index + 1)))
            return
        self.waiting.extend(
            (self.removal(clip, piece, fresh_cut_id(self.taken, self.source)), self.piece_anchor(clip, piece, kept))
            for piece in self.removed_of(clip)
        )

    def seat(self):
        groups = {}
        for item in self.tombstones:
            groups.setdefault(self.successor(item), []).append(item)
        for index, clip in enumerate(self.played):
            self.queue(groups.get(index, []), self.entry_anchor(index))
            self.cut_away(index, clip)
        self.queue(groups.get(len(self.played), []), None)
        end = self.after[-1]["timelineOut"] if self.after else 0
        seated = []
        for rank, (item, anchor) in enumerate(self.waiting):
            slot = end if anchor is None else anchor["timelineIn"]
            timeline_out = slot + item["srcEnd"] - item["srcStart"]
            seated.append((slot, rank, dict(item, timelineIn=slot, timelineOut=timeline_out)))
        return [item for _, _, item in sorted(seated, key=lambda row: row[:2])]


def new_source_reuse(before, after, tolerance=Decimal(1)):
    """The first run of source that more instances play after the edit than before, where at least two play it.

    `before` and `after` are (file, start, end) windows in exact milliseconds, one per instance; a run no longer than
    `tolerance` is rounding, not reuse. Returns (file, start, end) or None.
    """
    for file in dict.fromkeys(window[0] for window in after):
        own_before = [(start, end) for name, start, end in before if name == file]
        own_after = [(start, end) for name, start, end in after if name == file]
        edges = sorted({edge for window in own_before + own_after for edge in window})
        run = None
        for low, high in zip(edges, edges[1:]):
            now = sum(start <= low and high <= end for start, end in own_after)
            was = sum(start <= low and high <= end for start, end in own_before)
            if now >= 2 and now > was:
                run = (run[0], high) if run is not None and run[1] == low else (low, high)
                if run[1] - run[0] > tolerance:
                    return file, run[0], run[1]
            else:
                run = None
    return None
