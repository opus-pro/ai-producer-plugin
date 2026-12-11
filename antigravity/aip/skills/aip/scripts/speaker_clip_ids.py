import re

from cut_ripple_markup import Document, style_blocks_name_id

SPEAKER_LANE_ID = {"video": "speaker", "audio": "speaker-audio"}
PIECE_ID = re.compile(r"[A-Za-z0-9_-]{1,180}")


def _free_piece_id(markup, name):
    taken = {child.get("id") for child in markup.stage_children() if child.get("id")}
    n = 2
    while f"{name}-{n}" in taken or style_blocks_name_id(markup, f"{name}-{n}"):
        n += 1
    return f"{name}-{n}"


def _piece_id(markup, tag, hf_id):
    lane_id = SPEAKER_LANE_ID[tag]
    name = f"{lane_id}-{hf_id}"
    if not hf_id or not PIECE_ID.fullmatch(name):
        return _free_piece_id(markup, lane_id + "-clip")
    if (
        name in SPEAKER_LANE_ID.values()
        or any(child.get("id") == name for child in markup.stage_children())
        or style_blocks_name_id(markup, name)
    ):
        return _free_piece_id(markup, name)
    return name


def name_speaker_clips(html):
    markup = Document(html)
    changed = False
    for tag, lane_id in SPEAKER_LANE_ID.items():
        clips = [
            element
            for element in markup.elements()
            if element.tag == tag and "speaker-clip" in element.classes() and element.get("data-hf-id") is not None
        ]
        for position, clip in enumerate(clips):
            current = clip.get("id")
            if position == 0:
                wanted = lane_id
            elif current and current != lane_id:
                continue
            else:
                wanted = _piece_id(markup, tag, clip.get("data-hf-id"))
            if wanted != current:
                clip.set("id", wanted)
                changed = True
    return (markup.serialize() if changed else html), changed
