"""Caption order on a cut: a phrase's time span, seams where a reordered cut stops playing a phrase on, and sections
regrouped in output order."""


def spanning(segment):
    words = segment["words"]
    live = [word for word in words if word["timelineOut"] > word["timelineIn"]]
    spanning = live or words
    segment["timelineIn"] = min((word["timelineIn"] for word in spanning), default=0)
    segment["timelineOut"] = max((word["timelineOut"] for word in spanning), default=0)
    return segment


def monotonic(spans):
    return all(before["srcStart"] < after["srcStart"] for before, after in zip(spans, spans[1:]))


def split_at_seams(segment, spans, taken):
    """A phrase of a reordered cut, cut where its words stop playing on in output order.

    Two words play on when the second sits on the same span as the first, or on a later span reached only through
    spans that keep source order. Anything else (a word played earlier, or one past a span moved in between) starts a
    new phrase `<id>.<k>`, so a phrase never interleaves another's words or reads backwards.
    """
    runs, last = [[]], None
    for word in segment["words"]:
        at = None
        if word["srcStart"] is not None:
            at = next(
                (index for index, span in enumerate(spans) if span["srcStart"] <= word["srcStart"] < span["srcEnd"]),
                None,
            )
        if at is not None and last is not None and not (last <= at and monotonic(spans[last : at + 1])):
            runs.append([])
        runs[-1].append(word)
        last = at if at is not None else last
    pieces = []
    for number, words in enumerate(runs):
        piece = dict(segment, words=words)
        if number:
            identifier = "{}.{}".format(segment["id"], number)
            while identifier in taken:
                identifier += "-part"
            taken.add(identifier)
            piece["id"] = identifier
        pieces.append(spanning(piece))
    return pieces


def in_output_order(sections):
    taken = {section["id"] for section in sections}
    placed = sorted(
        (
            (segment["timelineIn"], order, number, section, segment)
            for order, section in enumerate(sections)
            for number, segment in enumerate(section["segments"])
        ),
        key=lambda row: row[:3],
    )
    result, current, parts = [], None, {}
    for _, order, _, section, segment in placed:
        if current is None or current[0] != order:
            part = parts.get(order, 0)
            parts[order] = part + 1
            identifier = section["id"]
            if part:
                identifier = "{}-{}".format(section["id"], part)
                while identifier in taken:
                    identifier += "-part"
                taken.add(identifier)
            fresh = dict(section, id=identifier, segments=[])
            result.append(fresh)
            current = (order, fresh)
        current[1]["segments"].append(segment)
    return result + [section for section in sections if not section["segments"]]
