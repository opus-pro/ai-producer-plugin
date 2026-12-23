"""Find CSS rules that sit in visible page text instead of a <style> block.

A rule written outside <style> (a missing <style>, a premature </style>, or CSS typed straight into <template>, <head>
or <body>) renders as literal text at the top of the frame. The check reads only text the page can show, and reports a
block only when its selector and every declaration in it read as CSS, so prose with braces is never reported.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

RAW_CSS_CODE = "raw_css_in_visible_text"
REPAIR_HINT = (
    "Move these CSS rules inside a <style>...</style> block, or fix the missing or premature <style> or </style> "
    "tag around them, then save and commit again."
)

# Elements whose text never renders as page copy, and code samples that show CSS on purpose.
_SKIP = frozenset(
    {"pre", "code", "style", "script", "title", "noscript", "textarea", "xmp", "iframe", "noembed", "noframes"}
)
_SVG_SKIP = frozenset({"desc", "metadata"})
_SPACE = " \t\n\r\f"
_SNIPPET_CHARS = 120
_COMPOSITION_MARKER = "[data-composition-id"
_AT_RULE = re.compile(r"@(?:-webkit-)?(?:keyframes|media|font-face|supports|layer|container)(?![A-Za-z0-9_-])")
_SELECTOR = re.compile(r"(?:[A-Za-z0-9_ \t\n\r\f.#:>+~,*()%-]|\[\])+")
_BRACKETS = re.compile(r"\[[^\[\]{}]*\]")
_BARE_COLON = re.compile(r":(?![:A-Za-z-])")
_SIGIL = re.compile(r"[.#][A-Za-z_-]|\[\]|:[A-Za-z-]")
_DECLARATION = re.compile(r"(--[A-Za-z0-9_-]+|-?[A-Za-z][A-Za-z0-9-]*)[ \t\n\r\f]*:[ \t\n\r\f]*[^ \t\n\r\f]")
_VENDOR = re.compile(r"^-(?:webkit|moz|ms|o)-")
_BOUNDARY = re.compile(r"[{};]")
_PROPERTY_NAMES = (
    "accent-color align-content align-items align-self all animation appearance aspect-ratio backdrop-filter "
    "backface-visibility background bottom box-shadow box-sizing caret-color clear clip clip-path color columns "
    "contain container content counter-increment counter-reset cursor direction display fill filter float gap "
    "height hyphens inset isolation left letter-spacing line-height margin mask max-height max-width min-height "
    "min-width mix-blend-mode object-fit object-position offset opacity order outline overflow padding perspective "
    "perspective-origin place-content place-items place-self pointer-events position quotes resize right rotate "
    "scale src stroke tab-size top transform transform-origin transform-style transition translate user-select "
    "unicode-range vertical-align visibility white-space width will-change word-break word-spacing writing-mode "
    "z-index zoom"
)
_PROPERTIES = frozenset(_PROPERTY_NAMES.split())
_FAMILIES = (
    "align-",
    "animation-",
    "background-",
    "block-",
    "border",
    "break-",
    "column-",
    "flex",
    "font",
    "grid",
    "inline-",
    "inset-",
    "justify-",
    "list-style",
    "margin-",
    "mask-",
    "outline-",
    "overflow-",
    "overscroll-",
    "padding-",
    "row-",
    "scroll-",
    "shape-",
    "stroke-",
    "text-",
    "transition-",
    "word-",
)


def _strip(text):
    return text.strip(_SPACE)


def _blank_comments(text):
    """Replaces each /* */ comment (an unclosed one runs to the end) with spaces, keeping newlines and offsets."""
    out, at = [], 0
    while True:
        start = text.find("/*", at)
        if start < 0:
            out.append(text[at:])
            return "".join(out)
        end = text.find("*/", start + 2)
        end = len(text) if end < 0 else end + 2
        out.append(text[at:start])
        out.append(re.sub(r"[^\n]", " ", text[start:end]))
        at = end


def _known_property(name):
    if name.startswith("--"):
        return True
    name = _VENDOR.sub("", name.lower())
    return name in _PROPERTIES or name.startswith(_FAMILIES)


def _declarations(body):
    """The declarations in a block body and how many name a known property, or (0, 0) when any part of it is not a
    property: value pair."""
    count = known = 0
    for raw in body.split(";"):
        part = _strip(raw)
        if not part:
            continue
        match = _DECLARATION.match(part)
        if match is None:
            return 0, 0
        count += 1
        known += _known_property(match[1])
    return count, known


def _selector_needs(selector):
    """How many declarations a block under *selector* needs to read as CSS, or 0 when it is not a selector."""
    outside = _BRACKETS.sub("[]", selector)
    if not outside or _SELECTOR.fullmatch(outside) is None or _BARE_COLON.search(outside):
        return 0
    if _SIGIL.search(outside):
        return 1
    return 2 if re.search(r"[A-Za-z*]", outside) else 0


def _at_rule(text, prelude, brace):
    """The offset of the at-rule that opens the block at *brace*, or -1."""
    at = text.rfind("@", prelude, brace)
    return at if at >= 0 and _AT_RULE.match(text, at) else -1


def _plain_rule(text, prelude, brace, close):
    """The offset of the rule whose innermost block spans *brace* to *close*, or -1 when it is not CSS."""
    count, known = _declarations(text[brace + 1 : close])
    if not count:
        return -1
    at = _at_rule(text, prelude, brace)
    if at >= 0:
        return at
    marker = text.rfind(_COMPOSITION_MARKER, prelude, brace)
    start = marker if marker >= 0 else prelude
    selector = text[start:brace]
    needs = _selector_needs(_strip(selector))
    # A composition-scoped selector is CSS with any one declaration; prose never names one.
    if not needs or (marker < 0 and known < needs):
        return -1
    return start + len(selector) - len(selector.lstrip(_SPACE))


def _closed_rule(text, outer, inner, close):
    """The rule the innermost open block closes at *close*, as its offset and text, or None when it is not CSS."""
    if inner is None:
        return None
    start = _plain_rule(text, inner[0], inner[1], close)
    if start < 0 and outer is not None and _declarations(text[inner[1] + 1 : close])[0]:
        start = _at_rule(text, *outer)
    return (start, text[start : close + 1]) if start >= 0 else None


def _find_rule(text):
    """The offset and text of the first CSS rule in *text*, or None."""
    text = _blank_comments(text)
    prelude, outer, inner = 0, None, None
    for match in _BOUNDARY.finditer(text):
        at, char = match.start(), match[0]
        if char == "{":
            outer, inner = inner, (prelude, at)
        elif char == "}":
            found = _closed_rule(text, outer, inner, at)
            if found is not None:
                return found
            outer, inner = None, None
        prelude = at + 1
    return None


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = []
        self.open = {}
        self.svg = 0
        self.runs = []
        self.buffer = []
        self.line = 1

    def flush(self):
        if self.buffer:
            self.runs.append((self.line, "".join(self.buffer)))
            self.buffer = []

    def handle_starttag(self, tag, _attrs):
        self.flush()
        if tag == "svg":
            self.svg += 1
        if tag in _SKIP or (self.svg and tag in _SVG_SKIP):
            self.skip.append(tag)
            self.open[tag] = self.open.get(tag, 0) + 1

    def handle_startendtag(self, _tag, _attrs):
        self.flush()

    def handle_endtag(self, tag):
        self.flush()
        if self.open.get(tag):
            while True:
                top = self.skip.pop()
                self.open[top] -= 1
                if top == tag:
                    break
        if tag == "svg":
            self.svg = max(0, self.svg - 1)

    def handle_comment(self, _data):
        self.flush()

    def handle_data(self, data):
        if self.skip:
            return
        if not self.buffer:
            self.line = self.getpos()[0]
        self.buffer.append(data)


def check_html(source):
    """One finding for the first CSS rule in the document's visible text, else none."""
    parser = _VisibleText()
    parser.feed(source)
    parser.close()
    parser.flush()
    for line, text in parser.runs:
        found = _find_rule(text)
        if found is None:
            continue
        at, rule = found
        snippet = " ".join(rule.split())
        if len(snippet) > _SNIPPET_CHARS:
            snippet = snippet[: _SNIPPET_CHARS - 3] + "..."
        number = line + text.count("\n", 0, at)
        return [
            {
                "code": RAW_CSS_CODE,
                "line": number,
                "actual": snippet,
                "message": f"CSS rules render as visible text at line {number}: {snippet}",
                "repair_hint": REPAIR_HINT,
            }
        ]
    return []
