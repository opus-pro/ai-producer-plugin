"""Root videos that play together in one box, run offline: the commit's `root_clips_share_box` warning.

Two or more `<video>` elements directly under `#stage` that play at the same time for at least
`MIN_SHARED_S` and resolve to the same box, a box that is not the whole stage, are drawn on top
of each other: the top one shows and the layout's other tiles stay empty, in preview and in
export. The usual cause is a class rule written as `#stage > video.<class>`: its specificity
(1,1,1) outranks a bare `#<id>` rule (1,0,0), and so does the scaffold's `#stage > video` (1,0,1).

The box is the cascade's answer for the properties that place or clip an absolutely positioned
element, from the index's style blocks, the style sheets it links, and each element's `style`.
An element whose answer cannot be trusted is left unjudged, never warned: a value read through
`var()`, a rule inside an at-rule or a nested rule that sets its geometry, a local `@import` or
an unreadable sheet, a selector this matcher cannot read, a position other than absolute or fixed, a name a script in the index
uses, and a full-stage box (a cutaway over the speaker is two full-stage videos by design)
unless a placement written for that clip alone (a rule naming its id, or its `style`) lost the
cascade, as bare `#<id>` tile rules do to the scaffold's full-stage rule; such a clip is compared
with the exempt full-stage clips too, so a PIP spread over the speaker is named with it. Only clips that play
beside another are judged, at most `MAX_JUDGED_CLIPS`, and a linked sheet outside the workspace
is never read.
The service's commit runs the same rule with a full selector engine, so a selector this file
cannot read may still earn the warning there.
"""

from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

RULE = "root_clips_share_box"
# Two clips that share a box for less than this are a transition (a crossfade or a wipe), not a layout.
MIN_SHARED_S = 1.0
# The overlapping clips judged, in document order; the cascade costs rules x clips.
MAX_JUDGED_CLIPS = 24

GEOMETRY = (
    "position", "display", "visibility", "top", "right", "bottom", "left", "width", "height",
    "aspect-ratio", "margin-top", "margin-right", "margin-bottom", "margin-left", "transform",
    "transform-origin",
    "translate", "scale", "rotate", "zoom", "clip-path", "-webkit-clip-path", "mask", "-webkit-mask",
    "mask-image", "-webkit-mask-image",
)
BOX_SHORTHANDS = {
    "inset": ("top", "right", "bottom", "left"),
    "margin": ("margin-top", "margin-right", "margin-bottom", "margin-left"),
}
# Logical shorthands read for a horizontal, left-to-right stage, which is what the scaffold builds.
AXIS_SHORTHANDS = {
    "inset-block": ("top", "bottom"),
    "inset-inline": ("left", "right"),
    "margin-block": ("margin-top", "margin-bottom"),
    "margin-inline": ("margin-left", "margin-right"),
}
# Logical longhands, read for the same left-to-right horizontal stage.
LOGICAL = {
    "inset-block-start": "top", "inset-block-end": "bottom",
    "inset-inline-start": "left", "inset-inline-end": "right",
    "margin-block-start": "margin-top", "margin-block-end": "margin-bottom",
    "margin-inline-start": "margin-left", "margin-inline-end": "margin-right",
}
DEFAULTS = {"position": "static", "display": "inline", "visibility": "visible"}
ABSOLUTE = {"absolute", "fixed"}
ZERO = {"0", "0px", "0%"}
FULL = {"100%", "auto"}
UNMOVED = {"none", "", "0", "0px", "0%", "auto"}
MOVERS = (
    "transform", "translate", "scale", "rotate", "clip-path", "-webkit-clip-path", "mask",
    "-webkit-mask", "mask-image", "-webkit-mask-image", "margin-top", "margin-right",
    "margin-bottom", "margin-left",
)
INLINE_SPECIFICITY = (1, 0, 0, 0)
UNREADABLE = (-1, -1, -1, -1)
# The properties a rule sets to place a clip somewhere other than where it ends up; a losing one is a planned layout.
PLACEMENT = {"top", "right", "bottom", "left", "width", "height", "transform", "translate", "scale", "clip-path"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
        "source", "track", "wbr"}

COMMENT = re.compile(r"/\*.*?\*/", re.S)
QUOTED = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'")
IMPORTANT = re.compile(r"!\s*important\s*$", re.I)
SPACES = re.compile(r"\s+")
FUNCTIONAL_PSEUDO = re.compile(r":(not|is|matches|where|has)\(", re.I)
ID = re.compile(r"#(?:\\.|[\w-])+")
CLASS_ATTR_PSEUDO = re.compile(r"\.(?:\\.|[\w-])+|\[[^\]]*\]|(?<!:):(?!:)[\w-]+(?:\([^)]*\))?")
ELEMENT = re.compile(r"(?:^|(?<=[\s>+~(,]))(?:[a-zA-Z][\w-]*)|::[\w-]+")
# A zero length in any unit is zero, so `left: 0px` and `left: 0` resolve to the same place.
ZERO_LENGTH = re.compile(r"(?<![\w.])[+-]?0+(?:\.0+)?(?:px|%|em|rem|vw|vh|vmin|vmax|pt|cm|mm|in)?(?![\w.%])")
CONDITIONAL_AT = re.compile(r"^@(media|supports|container|layer|scope|document|starting-style)\b", re.I)

# One simple selector of a compound, and the combinator between compounds.
SIMPLE = re.compile(
    r"\*|[a-zA-Z][\w-]*|#[\w-]+|\.[\w-]+"
    r"|\[\s*([\w-]+)\s*(?:([~|^$*]?=)\s*(\"[^\"]*\"|'[^']*'|[^\s\]]+)\s*(i|s)?\s*)?\]"
    r"|:[\w-]+(?:\(([^()]*)\))?")
COMBINATOR = re.compile(r"\s*([>+~])\s*|\s+")
NTH = re.compile(r"^(?:([+-]?\d*)n\s*(?:([+-])\s*(\d+))?|([+-]?\d+))$")


class Unreadable(Exception):
    """A selector this matcher does not read."""


class Inconclusive(Exception):
    """CSS this check does not follow, such as a local @import, or a sheet it cannot read."""


SCREEN_MEDIA = {"", "all", "screen"}
LOCAL_IMPORT = re.compile(r"@import\s+(?!(?:url\(\s*)?[\"']?(?:[a-z][\w+.-]*:|//))", re.I)


def without_local_imports(css):
    if LOCAL_IMPORT.search(COMMENT.sub(" ", css)):
        raise Inconclusive("a local @import")
    return css


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children = []
        self.text = []

    def classes(self):
        return (self.attrs.get("class") or "").split()


class Tree(HTMLParser):
    """The index as a tree, without `<template>` content, which is inert until a script clones it."""

    def __init__(self):
        super().__init__()
        self.root = Node("#document", {}, None)
        self.stack = [self.root]
        self.template_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.template_depth += 1
            return
        if self.template_depth:
            return
        node = Node(tag, {name: value or "" for name, value in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and tag != "template" and not self.template_depth:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag == "template":
            self.template_depth = max(0, self.template_depth - 1)
            return
        if self.template_depth:
            return
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].tag == tag:
                del self.stack[depth:]
                return

    def handle_data(self, data):
        if not self.template_depth:
            self.stack[-1].text.append(data)

    def walk(self, node=None):
        """Every element under `node` in document order, without recursion: markup may nest deeply."""
        pending = list(reversed((node or self.root).children))
        while pending:
            child = pending.pop()
            yield child
            pending.extend(reversed(child.children))


def blank_strings(css):
    """Comments removed, and braces and semicolons inside quoted text blanked."""
    return QUOTED.sub(lambda match: re.sub(r"[{};]", " ", match.group()), COMMENT.sub(" ", css))


def close(css, open_at):
    depth = 0
    for index in range(open_at, len(css)):
        if css[index] == "{":
            depth += 1
        elif css[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    return len(css)


def declarations(body):
    found = []
    for part in body.split(";"):
        name, colon, value = part.partition(":")
        if not colon:
            continue
        value = value.strip()
        important = IMPORTANT.search(value) is not None
        value = IMPORTANT.sub("", value).strip()
        found.append((name.strip().lower(), ZERO_LENGTH.sub("0", SPACES.sub(" ", value).lower()), important))
    return found


def rules(css, uncertain=False):
    """Each style rule as (selectors, declarations, uncertain), rules inside at-rules marked."""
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
        end = close(css, brace)
        inner = css[brace + 1:end]
        if prelude.startswith("@"):
            if CONDITIONAL_AT.match(prelude):
                yield from rules(inner, True)
        elif prelude:
            nested = inner.find("{")
            cut = len(inner) if nested == -1 else inner.rfind(";", 0, nested) + 1
            selectors = [part.strip() for part in prelude.split(",") if part.strip()]
            yield selectors, declarations(inner[:cut]), uncertain
            if nested != -1:
                yield from rules(inner[cut:], True)
        index = end + 1


def longhands(name, value):
    if name in BOX_SHORTHANDS:
        sides = BOX_SHORTHANDS[name]
        parts = value.split(" ")
        if not 1 <= len(parts) <= 4:
            return [(side, "var(") for side in sides]
        top = parts[0]
        right = parts[1] if len(parts) > 1 else top
        bottom = parts[2] if len(parts) > 2 else top
        left = parts[3] if len(parts) > 3 else right
        return list(zip(sides, (top, right, bottom, left)))
    if name in AXIS_SHORTHANDS:
        parts = value.split(" ")
        return list(zip(AXIS_SHORTHANDS[name], (parts[0], parts[1] if len(parts) > 1 else parts[0])))
    if name in LOGICAL:
        return [(LOGICAL[name], value)]
    return [(name, value)] if name in GEOMETRY else []


def specificity(selector):
    a = b = c = 0
    rest = selector
    match = FUNCTIONAL_PSEUDO.search(rest)
    while match is not None:
        open_at = match.end() - 1
        depth, close_at = 0, len(rest)
        for index in range(open_at, len(rest)):
            depth += {"(": 1, ")": -1}.get(rest[index], 0)
            if depth == 0:
                close_at = index
                break
        if match.group(1).lower() != "where":
            inner = [specificity(part) for part in rest[open_at + 1:close_at].split(",") if part.strip()]
            _, ia, ib, ic = max(inner, default=(0, 0, 0, 0))
            a, b, c = a + ia, b + ib, c + ic
        rest = rest[:match.start()] + " " + rest[close_at + 1:]
        match = FUNCTIONAL_PSEUDO.search(rest)
    rest = QUOTED.sub('""', rest)
    a += len(ID.findall(rest))
    rest = ID.sub(" ", rest)
    b += len(CLASS_ATTR_PSEUDO.findall(rest))
    rest = CLASS_ATTR_PSEUDO.sub(" ", rest)
    c += len(ELEMENT.findall(rest))
    return (0, a, b, c)


def parse_selector(selector):
    """[(combinator, [simple selectors])] from left to right; the first combinator is empty."""
    parts, combinator, index, compound = [], "", 0, []
    text = selector.strip()
    while index < len(text):
        simple = SIMPLE.match(text, index)
        if simple and simple.end() > index:
            compound.append(simple)
            index = simple.end()
            continue
        between = COMBINATOR.match(text, index)
        if not between or not compound:
            raise Unreadable(selector)
        parts.append((combinator, compound))
        combinator, compound = (between.group(1) or " "), []
        index = between.end()
    if not compound:
        raise Unreadable(selector)
    parts.append((combinator, compound))
    return parts


def nth(argument, position):
    argument = argument.strip().lower().replace(" ", "")
    if argument == "odd":
        argument = "2n+1"
    elif argument == "even":
        argument = "2n"
    match = NTH.match(argument)
    if not match:
        raise Unreadable(argument)
    if match.group(4) is not None:
        return position == int(match.group(4))
    step = {"": 1, "+": 1, "-": -1}.get(match.group(1), None)
    step = int(match.group(1)) if step is None else step
    offset = int(match.group(3) or 0) * (-1 if match.group(2) == "-" else 1)
    if step == 0:
        return position == offset
    return (position - offset) % step == 0 and (position - offset) // step >= 0


def siblings(node):
    return [child for child in node.parent.children] if node.parent else [node]


def simple_matches(simple, node):
    token = simple.group(0)
    if token == "*":
        return True
    if token[0] == "#":
        return node.attrs.get("id") == token[1:]
    if token[0] == ".":
        return token[1:] in node.classes()
    if token[0] == "[":
        name, operator, raw, flag = simple.group(1, 2, 3, 4)
        if name.lower() not in node.attrs:
            return False
        if operator is None:
            return True
        actual = node.attrs[name.lower()]
        wanted = raw[1:-1] if raw[:1] in "\"'" else raw
        if flag == "i":
            actual, wanted = actual.lower(), wanted.lower()
        return {
            "=": actual == wanted,
            "~=": wanted in actual.split(),
            "|=": actual == wanted or actual.startswith(wanted + "-"),
            "^=": bool(wanted) and actual.startswith(wanted),
            "$=": bool(wanted) and actual.endswith(wanted),
            "*=": bool(wanted) and wanted in actual,
        }[operator]
    if token[0] == ":":
        name = token[1:].split("(", 1)[0].lower()
        argument = simple.group(5)
        peers = siblings(node)
        typed = [peer for peer in peers if peer.tag == node.tag]
        position = {
            "first-child": (peers, "1"), "last-child": (peers[::-1], "1"),
            "first-of-type": (typed, "1"), "last-of-type": (typed[::-1], "1"),
            "nth-child": (peers, argument), "nth-last-child": (peers[::-1], argument),
            "nth-of-type": (typed, argument), "nth-last-of-type": (typed[::-1], argument),
        }.get(name)
        if name == "only-child":
            return len(peers) == 1
        if name == "only-of-type":
            return len(typed) == 1
        if position is None or position[1] is None:
            raise Unreadable(token)
        return nth(position[1], position[0].index(node) + 1)
    return node.tag == token.lower()


def compound_matches(compound, node):
    return all(simple_matches(simple, node) for simple in compound)


def selector_matches(parts, node, index=None):
    index = len(parts) - 1 if index is None else index
    combinator, compound = parts[index]
    if not compound_matches(compound, node):
        return False
    if index == 0:
        return True
    if combinator == ">":
        return node.parent is not None and node.parent.tag != "#document" and selector_matches(parts, node.parent, index - 1)
    if combinator == " ":
        ancestor = node.parent
        while ancestor is not None and ancestor.tag != "#document":
            if selector_matches(parts, ancestor, index - 1):
                return True
            ancestor = ancestor.parent
        return False
    peers = siblings(node)
    before = peers[:peers.index(node)]
    if combinator == "+":
        return bool(before) and selector_matches(parts, before[-1], index - 1)
    return any(selector_matches(parts, peer, index - 1) for peer in before)


def selected_by(selectors, node):
    """The specificity of the most specific selector that selects `node` (None when none does,
    UNREADABLE when one cannot be read), and whether a selector that selects it names its id."""
    best, own = None, False
    ident = node.attrs.get("id") or ""
    named = re.compile("#" + re.escape(ident) + r"(?![\w-])") if ident else None
    for selector in selectors:
        try:
            hit = selector_matches(parse_selector(selector), node)
        except Unreadable:
            return UNREADABLE, False
        if hit:
            spec = specificity(selector)
            best = spec if best is None or spec > best else best
            own = own or (named is not None and named.search(selector) is not None)
    return best, own


def geometry(declared):
    return [(longhand, part, important) for name, value, important in declared
            for longhand, part in longhands(name, value)]


def box(node, style_rules):
    """The cascaded geometry of `node` in GEOMETRY order, and whether a placement written for this
    clip alone (a rule naming its id, or its style attribute) lost the cascade to a different value;
    None when the geometry cannot be trusted. A shared rule that loses is no plan of its own."""
    winners = {}
    planned = []

    def offer(declared, spec, order, own):
        for position, (name, value, important) in enumerate(declared):
            if own:
                planned.append((name, value))
            rank = (important, spec, order, position)
            if name not in winners or rank > winners[name][0]:
                winners[name] = (rank, value, own)

    for order, (selectors, declared, uncertain) in enumerate(style_rules):
        placing = geometry(declared)
        if not placing:
            continue
        spec, own = selected_by(selectors, node)
        if spec is None:
            continue
        if spec == UNREADABLE or uncertain:
            return None
        offer(placing, spec, order, own)
    offer(geometry(declarations(blank_strings(node.attrs.get("style") or ""))), INLINE_SPECIFICITY, len(style_rules), True)
    result = tuple(winners[name][1] if name in winners else DEFAULTS.get(name, "") for name in GEOMETRY)
    if any("var(" in value or "attr(" in value or value in {"inherit", "unset", "revert"} for value in result):
        return None
    # Undone only when what won is not the clip's own: a clip-specific full-stage style over an
    # older PIP rule is a cutaway on purpose.
    overridden = any(name in PLACEMENT and value != winners[name][1] and not winners[name][2]
                     for name, value in planned)
    return result, overridden


def full_stage(result):
    value = dict(zip(GEOMETRY, result))

    def spans(start, end, size):
        both_pinned = value[start] in ZERO and value[end] in ZERO and value[size] in FULL | {""}
        sized = value[size] == "100%" and value[start] in ZERO | {"auto", ""} and value[end] in ZERO | {"auto", ""}
        return both_pinned or sized

    moved = any(value[name] not in UNMOVED for name in MOVERS)
    return not moved and spans("left", "right", "width") and spans("top", "bottom", "height")


def named_by_script(node, scripts):
    names = [node.attrs.get("id") or ""] + [name for name in node.classes() if name != "clip"]
    return any(name and re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", scripts) for name in names)


def in_speaker_lane(node):
    return ("speaker-clip" in node.classes() or node.attrs.get("id") == "speaker"
            or node.attrs.get("data-track-index") == "0")


def timing(node):
    try:
        start = float(node.attrs.get("data-start"))
        duration = float(node.attrs.get("data-duration"))
    except (TypeError, ValueError):
        return None
    if not (start >= 0 and duration > 0) or start + duration == float("inf"):
        return None
    return start, start + duration


def linked_sheet(root, href):
    parts = urlsplit(href)
    if parts.scheme or parts.netloc or not parts.path:
        return None
    rel = unquote(parts.path)
    if rel.startswith("./"):
        rel = rel[2:]
    if rel.startswith("/") or ".." in Path(rel).parts:
        return None
    base = Path(root).resolve()
    path = (base / rel).resolve()
    # The scan refuses a file whose link leaves the workspace; this check never reads one either.
    try:
        path.relative_to(base)
    except ValueError:
        return None
    return path if path.is_file() else None


def style_sources(root, tree):
    for node in tree.walk():
        if node.tag in ("style", "link") and (node.attrs.get("media") or "all").strip().lower() not in SCREEN_MEDIA:
            if node.tag == "style" or "stylesheet" in (node.attrs.get("rel") or "").lower().split():
                raise Inconclusive("a style sheet with a media condition")
        if node.tag == "style":
            yield without_local_imports("".join(node.text))
        elif node.tag == "link" and "stylesheet" in (node.attrs.get("rel") or "").lower().split():
            sheet = linked_sheet(root, node.attrs.get("href") or "")
            if sheet is not None:
                try:
                    text = sheet.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    raise Inconclusive("an unreadable style sheet")
                yield without_local_imports(text)


def shared_boxes(root, html):
    """Each group of root videos that play together in one box that is not the whole stage, as
    their ids in document order; groups in the order their first member appears."""
    tree = Tree()
    tree.feed(html)
    tree.close()
    stage = next((node for node in tree.walk() if node.attrs.get("id") == "stage"), None)
    if stage is None:
        return []
    scripts = "\n".join("".join(node.text) for node in tree.walk() if node.tag == "script")
    # A clip a script names may move at run time, so it is never judged on its own placement; it
    # still counts as a full-stage partner, which is what the scaffold's speaker is.
    timed, scripted = [], set()
    for node in stage.children:
        span = timing(node) if node.tag == "video" else None
        if span is not None:
            timed.append((node, span[0], span[1]))
            if named_by_script(node, scripts):
                scripted.add(id(node))
    # Up to MAX_JUDGED_CLIPS clips off the speaker lane that play beside another, and up to as many
    # lane clips beside one of them: a cut lane must not spend the layout's budget, and clips
    # played in turn parse no CSS.
    def beside(one, others):
        return any(other is not one and min(one[2], other[2]) - max(one[1], other[1]) >= MIN_SHARED_S
                   for other in others)

    off_lane = [one for one in timed if not in_speaker_lane(one[0])]
    paired = [one for one in off_lane if beside(one, off_lane)]
    covering = [one for one in off_lane if one not in paired and beside(one, timed)]
    layout = (paired + covering)[:MAX_JUDGED_CLIPS]
    partners = [one for one in timed if in_speaker_lane(one[0]) and beside(one, layout)][:MAX_JUDGED_CLIPS]
    chosen = {id(one[0]) for one in layout + partners}
    candidates = [one for one in timed if id(one[0]) in chosen]
    if len(candidates) < 2:
        return []
    try:
        style_rules = [rule for css in style_sources(root, tree) for rule in rules(blank_strings(css))]
    except Inconclusive:
        return []
    clips = []
    for node, start, end in candidates:
        judged = box(node, style_rules)
        if judged is None:
            continue
        result, overridden = judged
        value = dict(zip(GEOMETRY, result))
        if value["position"] not in ABSOLUTE or value["display"] == "none" or value["visibility"] == "hidden":
            continue
        # A full-stage clip is a cutaway unless its own placement lost: then it is a tile the cascade
        # undid, and a cutaway or the speaker it now covers shares its box.
        exempt = full_stage(result) and not overridden
        if id(node) in scripted and not exempt:
            continue
        clips.append((node.attrs.get("id") or "video", start, end, result, exempt))
    parent = list(range(len(clips)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i, one in enumerate(clips):
        for j in range(i + 1, len(clips)):
            other = clips[j]
            if (one[3] == other[3] and min(one[2], other[2]) - max(one[1], other[1]) >= MIN_SHARED_S
                    and not (one[4] and other[4])):
                parent[find(j)] = find(i)
    groups = {}
    for index, clip in enumerate(clips):
        groups.setdefault(find(index), []).append(clip[0])
    return [names for names in groups.values() if len(names) > 1]
