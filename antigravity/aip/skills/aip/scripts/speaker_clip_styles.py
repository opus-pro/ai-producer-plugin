"""Static CSS checks for speaker-clip authored ID selectors and root videos stacked behind multi-source cuts."""

import re
from urllib.parse import urlsplit

import root_boxes

RULE_SPEAKER_CLIP_ID = "style_selects_speaker_clip_id"
RULE_BEHIND_SPEAKER_CUT = "root_video_behind_speaker_cut"

SPEAKER_CLIP_ID_MESSAGE = (
    'Both preview and export rename the active speaker clip to id="speaker" while it plays, '
    "so a style rule keyed on a speaker clip's own id never applies. Put per-clip object-fit "
    "or object-position in the <video> element's inline style, or set track-wide framing on "
    '#stage > video[data-track-index="0"].'
)
BEHIND_SPEAKER_CUT_MESSAGE = (
    "A several-video speaker cut bakes opaque black bars into the speaker video at z-index: 1, "
    "which hides any z-index: 0 fill or backdrop in export. Use plain object-fit: contain on "
    "the speaker clip, or build a blurred backdrop inside a visual moment above the speaker "
    "(z-index: 10)."
)

_CANONICAL_SPEAKER_ID = "speaker"
_OFF_SCREEN_MEDIA = {"print", "speech"}
_SPACES = re.compile(r"\s+")
_COMBINATOR_SPACES = re.compile(r"\s*([>+~])\s*")
_SINGLE_QUOTED = re.compile(r"'([^']*)'")
_ID_TOKEN = re.compile(r"#([\w-]+)")
_ID_ATTR = re.compile(r"\[\s*id\s*=\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s\]]+))\s*\]", re.IGNORECASE)
_INTEGER = re.compile(r"^[+-]?\d+$")


def split_selector_list(text):
    parts = []
    depth, quote, start = 0, "", 0
    for index, char in enumerate(text):
        if quote:
            if char == quote and text[index - 1] != "\\":
                quote = ""
        elif char in "\"'":
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth = max(depth - 1, 0)
        elif char == "," and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return tuple(part.strip() for part in parts if part.strip())


def _normalized(selector):
    collapsed = _COMBINATOR_SPACES.sub(r"\1", _SPACES.sub(" ", selector.strip()))
    return _SINGLE_QUOTED.sub(r'"\1"', collapsed)


def _iter_rules(css, *, conditional=False):
    index = 0
    while index < len(css):
        brace = css.find("{", index)
        if brace == -1:
            return
        semicolon = css.find(";", index, brace)
        prelude = css[index:brace].strip()
        if semicolon != -1 and css[index:semicolon].strip().startswith("@"):
            index = semicolon + 1
            continue
        end = root_boxes.close(css, brace)
        inner = css[brace + 1 : end]
        if prelude.startswith("@"):
            if root_boxes.CONDITIONAL_AT.match(prelude):
                yield from _iter_rules(inner, conditional=True)
        elif prelude:
            nested = inner.find("{")
            cut = len(inner) if nested == -1 else inner.rfind(";", 0, nested) + 1
            yield split_selector_list(prelude), inner[:cut], conditional
            if nested != -1:
                yield from _iter_rules(inner[cut:], conditional=True)
        index = end + 1


def _style_sources(root, tree):
    for node in tree.walk():
        if node.tag not in ("style", "link"):
            continue
        media = " ".join((node.attrs.get("media") or "").lower().split())
        if media in _OFF_SCREEN_MEDIA:
            continue
        if node.tag == "style":
            yield "index.html", "".join(node.text)
            continue
        if "stylesheet" not in (node.attrs.get("rel") or "").lower().split():
            continue
        href = node.attrs.get("href") or ""
        sheet = root_boxes.linked_sheet(root, href)
        if sheet is not None:
            try:
                text = sheet.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = urlsplit(href).path.lstrip("./")
            yield rel or sheet.name, text


def _speaker_clip_authored_ids(tree):
    ids = set()
    for node in tree.walk():
        if node.tag != "video" or "speaker-clip" not in node.classes():
            continue
        ident = (node.attrs.get("id") or "").strip()
        if ident and ident != _CANONICAL_SPEAKER_ID:
            ids.add(ident)
    return ids


def _selector_ids(selector):
    found = {
        match.group(1) or match.group(2) or match.group(3)
        for match in _ID_ATTR.finditer(selector)
        if (match.group(1) or match.group(2) or match.group(3))
    }
    stripped = root_boxes.QUOTED.sub('""', selector)
    found.update(_ID_TOKEN.findall(stripped))
    return found


def speaker_clip_id_selectors(root, html):
    tree = root_boxes.Tree()
    tree.feed(html)
    tree.close()
    authored_ids = _speaker_clip_authored_ids(tree)
    if not authored_ids:
        return []
    found = [
        f"{_normalized(selector)} in {where}"
        for where, css in _style_sources(root, tree)
        for selectors, _body, _conditional in _iter_rules(root_boxes.blank_strings(css))
        for selector in selectors
        if _selector_ids(selector) & authored_ids
    ]
    return list(dict.fromkeys(found))


def _video_src_key(node):
    raw = (node.attrs.get("src") or "").strip()
    if not raw:
        source = next((c for c in node.children if c.tag == "source"), None)
        raw = (source.attrs.get("src") or "").strip() if source is not None else ""
    if not raw or raw.startswith("data:"):
        return None
    path = urlsplit(raw).path.removeprefix("./")
    return path.strip() or None


def _z_index_declarations(body):
    found = []
    for part in body.split(";"):
        name, colon, raw_value = part.partition(":")
        if not colon or name.strip().lower() != "z-index":
            continue
        value = raw_value.strip()
        important = root_boxes.IMPORTANT.search(value) is not None
        value = root_boxes.IMPORTANT.sub("", value).strip()
        found.append((_SPACES.sub(" ", value).lower(), important))
    return found


def _resolved_z_index(node, z_rules):
    inline_decls = _z_index_declarations(root_boxes.blank_strings(node.attrs.get("style") or ""))
    has_inline = bool(inline_decls)
    winner = None

    def offer(decls, spec, order):
        nonlocal winner
        for pos, (value, important) in enumerate(decls):
            rank = (important, spec, order, pos)
            if winner is None or rank > winner[0]:
                winner = (rank, value)

    for order, (selectors, decls, conditional) in enumerate(z_rules):
        spec, _own = root_boxes.selected_by(selectors, node)
        if spec is None:
            continue
        if spec == root_boxes.UNREADABLE or conditional:
            if any(imp for _, imp in decls) or not has_inline:
                return None
            continue
        offer(decls, spec, order)
    offer(inline_decls, root_boxes.INLINE_SPECIFICITY, len(z_rules))
    if winner is None or not _INTEGER.match(winner[1]):
        return None
    return int(winner[1])


def root_videos_behind_speaker_cut(root, html):
    tree = root_boxes.Tree()
    tree.feed(html)
    tree.close()
    stage = next((node for node in tree.walk() if node.attrs.get("id") == "stage"), None)
    if stage is None:
        return []
    speaker_srcs = {
        src
        for node in tree.walk()
        if node.tag == "video" and root_boxes.in_speaker_lane(node)
        for src in (_video_src_key(node),)
        if src
    }
    if len(speaker_srcs) < 2:
        return []
    candidates = [
        child
        for child in stage.children
        if child.tag == "video" and "data-aip-deleted" not in child.attrs and not root_boxes.in_speaker_lane(child)
    ]
    if not candidates:
        return []
    z_rules = []
    for _where, css in _style_sources(root, tree):
        for selectors, body, conditional in _iter_rules(root_boxes.blank_strings(css)):
            decls = _z_index_declarations(body)
            if decls:
                z_rules.append((selectors, decls, conditional))
    found = []
    for candidate in candidates:
        z_index = _resolved_z_index(candidate, z_rules)
        if z_index is not None and z_index < 1:
            found.append(candidate.attrs.get("id") or "video")
    return found
