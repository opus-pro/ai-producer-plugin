"""Name the speaker clips in index.html as the editor names them.

Matches the editor's speaker-clip naming rule. The edit is byte-preserving:
only the `id` attributes it gives change.
"""

import re

from cut_ripple_markup import Document, style_blocks_name_id


# The id the first clip of each speaker lane carries, and the pattern a later clip's id fits
# to match the editor's clip naming rules.
SPEAKER_LANE_ID = {"video": "speaker", "audio": "speaker-audio"}
PIECE_ID = re.compile(r"[A-Za-z0-9_-]{1,180}")


def _free_piece_id(markup, name):
    """The first `<name>-<n>`, n from 2, that no child of #stage carries and no style rule names."""
    taken = {child.get("id") for child in markup.stage_children() if child.get("id")}
    n = 2
    while "%s-%d" % (name, n) in taken or style_blocks_name_id(markup, "%s-%d" % (name, n)):
        n += 1
    return "%s-%d" % (name, n)


def _piece_id(markup, tag, hf_id):
    """The id a speaker clip that is not its lane's first takes: `<lane id>-<data-hf-id>`, or the
    next free one when the name is a lane id, is taken, does not fit an id, or a rule names it."""
    lane_id = SPEAKER_LANE_ID[tag]
    name = "%s-%s" % (lane_id, hf_id)
    if not hf_id or not PIECE_ID.fullmatch(name):
        return _free_piece_id(markup, lane_id + "-clip")
    if (name in SPEAKER_LANE_ID.values() or any(child.get("id") == name for child in markup.stage_children())
            or style_blocks_name_id(markup, name)):
        return _free_piece_id(markup, name)
    return name


def name_speaker_clips(html):
    """Give each speaker clip the id the editor gives it: the first clip of each lane carries
    the lane's id, and a later clip with no id, or with the lane's id, takes `_piece_id`. An id
    a later clip already has is kept, so a rule naming it still applies. Returns the html, byte
    for byte as given when nothing changed, and whether it changed."""
    markup = Document(html)
    changed = False
    for tag, lane_id in SPEAKER_LANE_ID.items():
        clips = [element for element in markup.elements() if element.tag == tag
                 and "speaker-clip" in element.classes() and element.get("data-hf-id") is not None]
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
