"""Edit an HTML page in place, read its style rules by id, and write numbers as JavaScript does.

The cut ripple helper (cut_ripple.py) reads and writes index.html through this module, so it
changes only the attributes, rules and elements it means to and leaves every other byte as it
was, and it formats and parses times the way the editor's own JavaScript does.
"""

from decimal import Decimal
from html.parser import HTMLParser
import math
import re


DELETED_ATTR = "data-aip-deleted"
DELETED_STYLE_ATTR = "data-aip-deleted-rule"
DELETED_CSS_RULE = "[%s] { visibility: hidden !important; }" % DELETED_ATTR
# The editor's HTML parser builds the tree from these tables: the elements that never hold content,
# the open tags that close the elements they name, the roots of SVG and MathML where a self-closing
# tag closes, and the elements inside them where HTML resumes.
VOID_TAGS = frozenset({"area", "base", "basefont", "br", "col", "command", "embed", "frame", "hr", "img", "input",
                       "isindex", "keygen", "link", "meta", "param", "source", "track", "wbr"})
_P = frozenset({"p"})
_FORM = frozenset({"input", "option", "optgroup", "select", "button", "datalist", "textarea"})
OPEN_IMPLIES_CLOSE = {
    "tr": frozenset({"tr", "th", "td"}), "th": frozenset({"th"}), "td": frozenset({"thead", "th", "td"}),
    "body": frozenset({"head", "link", "script"}), "li": frozenset({"li"}),
    "option": frozenset({"option"}), "optgroup": frozenset({"optgroup", "option"}),
    "dd": frozenset({"dd", "dt"}), "dt": frozenset({"dd", "dt"}), "rt": frozenset({"rt", "rp"}),
    "rp": frozenset({"rt", "rp"}), "tbody": frozenset({"thead", "tbody"}), "tfoot": frozenset({"thead", "tbody"}),
    **{tag: _FORM for tag in ("select", "input", "output", "button", "datalist", "textarea")},
    **{tag: _P for tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "address", "article", "aside", "blockquote",
                           "details", "div", "dl", "fieldset", "figcaption", "figure", "footer", "form", "header",
                           "hr", "main", "nav", "ol", "pre", "section", "table", "ul")},
}
FOREIGN_ROOTS = frozenset({"svg", "math"})
HTML_INTEGRATION = frozenset({"mi", "mo", "mn", "ms", "mtext", "annotation-xml", "foreignobject", "desc", "title"})
GROUPING_AT_RULES = frozenset({"media", "supports", "layer", "container", "scope", "document"})

# The whitespace JavaScript's trim, \s and Number() strip, which the editor's readers use.
JS_SPACE = frozenset("\t\n\v\f\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff"
                     + "".join(chr(c) for c in range(0x2000, 0x200b)))
JS_SPACE_CLASS = "[" + "".join(sorted(JS_SPACE)).replace("\\", "\\\\").replace("]", "\\]") + "]"
_DECIMAL = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_FLOAT_PREFIX = re.compile(r"[+-]?(?:Infinity|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
_RADIX = {"x": 16, "o": 8, "b": 2}
_RADIX_LITERAL = re.compile(r"0(?:[xX][0-9a-fA-F]+|[oO][0-7]+|[bB][01]+)")


# --- JavaScript number semantics -------------------------------------------------------------


def js_trim(text):
    start, end = 0, len(text)
    while start < end and text[start] in JS_SPACE:
        start += 1
    while end > start and text[end - 1] in JS_SPACE:
        end -= 1
    return text[start:end]


def js_number(raw):
    """``Number(raw)`` for a string."""
    text = js_trim(raw)
    if text == "":
        return 0.0
    if _DECIMAL.fullmatch(text):
        return float(text)
    if text in ("Infinity", "+Infinity"):
        return math.inf
    if text == "-Infinity":
        return -math.inf
    if _RADIX_LITERAL.fullmatch(text):
        return float(int(text[2:], _RADIX[text[1].lower()]))
    return math.nan


def js_parse_float(raw):
    """``Number.parseFloat(raw)``: the longest number at the start, after leading whitespace."""
    start = 0
    while start < len(raw) and raw[start] in JS_SPACE:
        start += 1
    match = _FLOAT_PREFIX.match(raw, start)
    if match is None:
        return math.nan
    text = match.group(0)
    if text.lstrip("+-") == "Infinity":
        return -math.inf if text.startswith("-") else math.inf
    return float(text)


def js_round(value):
    """``Math.round``: the nearest integer, a half rounding toward positive infinity."""
    if not math.isfinite(value):
        return value
    floor = math.floor(value)
    return float(floor + 1) if value - floor >= 0.5 else float(floor)


def js_str(value):
    """``String(number)``: the shortest digits that read back as ``value``, as JavaScript lays them out."""
    if value != value:
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    _, digit_tuple, exponent = Decimal(repr(abs(value))).normalize().as_tuple()
    digits = "".join(str(digit) for digit in digit_tuple)
    k = len(digits)
    n = k + exponent
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * (-n) + digits
    power = n - 1
    mantissa = digits if k == 1 else digits[0] + "." + digits[1:]
    return "%s%se%s%d" % (sign, mantissa, "+" if power >= 0 else "-", abs(power))


def round_source_time(value):
    return js_round(value * 1000) / 1000


def sec_attr(value):
    """How the editor writes a time: rounded to the millisecond, never below 0."""
    return js_str(max(0.0, round_source_time(value)))


# --- A document edited in place --------------------------------------------------------------


_TAG_NAME = re.compile(r"<[^\s/>]+")
_ATTRIBUTE = re.compile(r"""([^\s"'>/=]+)(?:\s*=\s*("[^"]*"|'[^']*'|[^\s>]*))?""")


def _attribute_spans(raw):
    """Each attribute of a raw start tag: lower-cased name, its span, and its value's span (None without one)."""
    spans = []
    position = _TAG_NAME.match(raw).end()
    seen = set()
    while position < len(raw):
        char = raw[position]
        if char.isspace() or char == "/":
            position += 1
            continue
        if char == ">":
            break
        match = _ATTRIBUTE.match(raw, position)
        if match is None or match.end() == position:
            position += 1
            continue
        name = match.group(1).lower()
        if name not in seen:
            seen.add(name)
            value_span = match.span(2) if match.group(2) is not None else None
            spans.append((name, match.start(), match.end(), value_span))
        position = match.end()
    return spans


def _escape_attribute(value):
    return value.replace("&", "&amp;").replace('"', "&quot;")


def _render_start_tag(raw, changes):
    """``raw`` with each changed attribute rewritten in place, removed, or appended before the tag's close."""
    tag = raw
    for name, value in changes.items():
        current = {span[0]: span for span in _attribute_spans(tag)}
        if name in current:
            _, start, end, value_span = current[name]
            if value is None:
                while start > 0 and tag[start - 1].isspace():
                    start -= 1
                tag = tag[:start] + tag[end:]
            else:
                written = tag[start:value_span[0]] if value_span is not None else tag[start:end] + "="
                tag = tag[:start] + written + '"%s"' % _escape_attribute(value) + tag[end:]
        elif value is not None:
            close = len(tag) - 1
            if tag.endswith("/>"):
                close -= 1
            while close > 0 and tag[close - 1].isspace():
                close -= 1
            tag = tag[:close] + ' %s="%s"' % (name, _escape_attribute(value)) + tag[close:]
    return tag


class Element:
    def __init__(self, tag, raw, attrs, parent, start=None, start_end=None):
        self.tag = tag
        self.raw = raw
        self.attrs = attrs
        self.changes = {}
        self.parent = parent
        self.children = []
        self.start = start
        self.start_end = start_end
        self.outer_end = None
        self.content_end = None
        self.text = None
        self.text_changed = False
        self.inner = ""
        # Whether the element's end is in its own bytes: an end tag, a void element, or a self-closed SVG one.
        self.own_end = False
        self.in_template = parent is not None and (parent.in_template or parent.tag == "template")
        self.foreign = tag in FOREIGN_ROOTS or (tag not in HTML_INTEGRATION and parent is not None and parent.foreign)

    def get(self, name):
        if name in self.changes:
            return self.changes[name]
        return self.attrs.get(name)

    def set(self, name, value):
        self.changes[name] = value

    def classes(self):
        return (self.get("class") or "").split()

    def descendants(self):
        for child in self.children:
            yield child
            yield from child.descendants()

    def has_ancestor(self, predicate):
        node = self.parent
        while node is not None and node.tag != "#document":
            if predicate(node):
                return True
            node = node.parent
        return False

    def implied_close(self):
        """The end tags that close this element where its end is only implied: every element still open inside it there,
        innermost first, then its own. Empty when its end is in its own bytes."""
        if self.own_end:
            return ""
        chain = [node for node in self.descendants()
                 if node.start is not None and not node.own_end and node.outer_end == self.outer_end]
        return "".join("</%s>" % node.tag for node in reversed(chain)) + "</%s>" % self.tag

    def start_tag(self):
        return _render_start_tag(self.raw, self.changes) if self.changes else self.raw


class Document(HTMLParser):
    """An HTML text and its element tree, written back with only the edited bytes changed."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.source = text
        self.root = Element("#document", "", {}, None)
        self.root.foreign = False
        self._open = [self.root]
        self._line_starts = [0] + [match.end() for match in re.finditer("\n", text)]
        self._inserts = {}
        self._appended = {}
        self.feed(text)
        self.close()
        for element in self._open[1:]:
            element.outer_end = len(text)
            if element.tag in ("style", "script") and element.content_end is None:
                element.content_end = len(text)
        self._finish(self.root)

    def _offset(self):
        line, column = self.getpos()
        return self._line_starts[line - 1] + column

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs, self_closing=False)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, self_closing=True)

    def _start(self, tag, attrs, self_closing):
        start = self._offset()
        raw = self.get_starttag_text()
        closes = OPEN_IMPLIES_CLOSE.get(tag, ())
        while len(self._open) > 1 and self._open[-1].tag in closes:
            self._close(self._open.pop(), start)
        values = {}
        for name, value in attrs:
            values.setdefault(name, "" if value is None else value)
        parent = self._open[-1]
        element = Element(tag, raw, values, parent, start, start + len(raw))
        parent.children.append(element)
        # A self-closing tag closes only in SVG or MathML; elsewhere it opens the element, as in HTML.
        if tag in VOID_TAGS or (self_closing and element.foreign):
            element.outer_end = element.start_end
            element.own_end = True
        else:
            self._open.append(element)

    @staticmethod
    def _close(element, at):
        element.outer_end = at
        element.content_end = at

    def handle_endtag(self, tag):
        start = self._offset()
        close = self.source.find(">", start)
        end = len(self.source) if close < 0 else close + 1
        if tag in VOID_TAGS:
            if tag == "br":
                self._implied(tag, end)
            return
        for position in range(len(self._open) - 1, 0, -1):
            if self._open[position].tag == tag:
                for element in self._open[position + 1:]:
                    self._close(element, start)
                matched = self._open[position]
                matched.outer_end = end
                matched.content_end = start
                matched.own_end = True
                del self._open[position:]
                return
        if tag == "p":
            self._implied(tag, end)

    def _implied(self, tag, at):
        """The empty element a stray </p> or </br> stands for: in the tree, with no bytes of its own to rewrite."""
        parent = self._open[-1]
        element = Element(tag, "<%s>" % tag, {}, parent, None, at)
        element.outer_end = at
        parent.children.append(element)

    def _finish(self, element):
        for child in element.children:
            if child.tag in ("style", "script"):
                child.text = self.source[child.start_end:child.content_end]
            child.inner = self.source[child.start_end:child.outer_end]
            self._finish(child)

    # Queries, over the live tree and outside <template> contents, in document order.

    def elements(self):
        return (element for element in self.root.descendants() if not element.in_template)

    def by_id(self, element_id):
        return next((element for element in self.elements() if element.get("id") == element_id), None)

    def first(self, tag):
        return next((element for element in self.elements() if element.tag == tag), None)

    def stage_children(self):
        return [child for stage in self.elements() if stage.get("id") == "stage"
                for child in stage.children if not child.in_template]

    def style_elements(self):
        return [element for element in self.elements() if element.tag == "style"]

    # Edits.

    def set_text(self, element, text):
        element.text = text
        element.text_changed = True

    def insert_after(self, previous, element):
        """Place a new element right after ``previous``, in the tree and in the written text."""
        siblings = previous.parent.children
        siblings.insert(siblings.index(previous) + 1, element)
        element.parent = previous.parent
        anchor = previous
        while anchor.start is None:
            anchor = anchor.anchor
        element.anchor = anchor
        self._inserts.setdefault(id(anchor), (anchor, []))[1].append(element)

    def append_child(self, parent, element):
        parent.children.append(element)
        element.parent = parent
        self._appended.setdefault(id(parent), (parent, []))[1].append(element)

    def _outer(self, element):
        if element.start is None:
            body = element.inner if element.text is None else element.text + "</%s>" % element.tag
            return element.start_tag() + body + element.close_text
        return self.source[element.start:element.outer_end]

    def serialize(self):
        edits = []
        for element in self.root.descendants():
            if element.start is None:
                continue
            if element.changes:
                edits.append((element.start, 1, element.start_end, element.start_tag()))
            if element.text_changed:
                edits.append((element.start_end, 1, element.content_end, element.text))
        for anchor, elements in self._inserts.values():
            # An element whose end is implied would take what follows it as children, so it is closed first, as the
            # editor writes it once a piece follows it.
            closing = anchor.implied_close()
            edits.append((anchor.outer_end, 0, anchor.outer_end,
                          closing + "".join(self._outer(element) for element in elements)))
        for parent, elements in self._appended.values():
            offset = parent.content_end if parent.content_end is not None else parent.outer_end
            edits.append((offset, 0, offset, "".join(self._outer(element) for element in elements)))
        edits.sort(key=lambda edit: (edit[0], edit[1]))
        out = []
        cursor = 0
        for start, _, end, text in edits:
            out.append(self.source[cursor:start])
            out.append(text)
            cursor = end
        out.append(self.source[cursor:])
        return "".join(out)


def clone_element(original):
    """A copy of ``original`` as it is now, with its markup inside, not yet placed."""
    clone = Element(original.tag, original.raw, dict(original.attrs), None)
    clone.changes = dict(original.changes)
    clone.inner = original.inner
    clone.own_end = original.own_end
    clone.close_text = original.implied_close()
    clone.in_template = original.in_template
    clone.foreign = original.foreign
    return clone


def new_element(tag, attrs, text):
    raw = "<%s%s>" % (tag, "".join(' %s="%s"' % (name, _escape_attribute(value)) for name, value in attrs))
    element = Element(tag, raw, dict(attrs), None)
    element.text = text
    element.close_text = ""
    return element


# --- Style rules that name an id -------------------------------------------------------------


def _is_ident_char(char):
    # A character at or past U+00A0 continues an identifier, so #cam-1 does not name #cam-1x.
    return char.isascii() and (char.isalnum() or char in "_-\\") or ord(char) >= 0xA0


def _skip_string(css, i):
    quote = css[i]
    j = i + 1
    while j < len(css) and css[j] != quote:
        j += 2 if css[j] == "\\" else 1
    return min(j + 1, len(css))


def _skip_comment(css, i):
    close = css.find("*/", i + 2)
    return len(css) if close < 0 else close + 2


def _skip_opaque(css, i):
    char = css[i] if i < len(css) else ""
    if char in ('"', "'"):
        return _skip_string(css, i)
    return _skip_comment(css, i) if char == "/" and css[i + 1:i + 2] == "*" else i


def _next_depth(char, depth):
    if char in ("(", "["):
        return depth + 1
    return depth - 1 if char in (")", "]") and depth > 0 else depth


def _scan_prelude(css, i, to):
    depth = 0
    j = i
    while j < to:
        skipped = _skip_opaque(css, j)
        if skipped != j:
            j = skipped
            continue
        char = css[j]
        if depth == 0 and char in "{;}":
            return j
        depth = _next_depth(char, depth)
        j += 1
    return to


def _close_of(css, open_at, to):
    depth = 0
    j = open_at
    while j < to:
        skipped = _skip_opaque(css, j)
        if skipped != j:
            j = skipped
            continue
        if css[j] == "{":
            depth += 1
        elif css[j] == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return to


def _skip_blank(css, i, to):
    j = i
    while j < to:
        skipped = _skip_comment(css, j) if css[j] == "/" and css[j + 1:j + 2] == "*" else j
        if skipped != j:
            j = skipped
        elif css[j] in JS_SPACE:
            j += 1
        else:
            break
    return j


def _style_rules(css, start=0, to=None):
    """Every style rule in ``css[start:to]`` as (start, open, end), inside grouping at-rules too."""
    to = len(css) if to is None else to
    rules = []
    i = _skip_blank(css, start, to)
    while i < to:
        stop = _scan_prelude(css, i, to)
        if stop >= to or css[stop] != "{":
            i = _skip_blank(css, stop + 1, to)
            continue
        end = _close_of(css, stop, to)
        if css[i] == "@":
            match = re.match(r"@([A-Za-z-]+)", css[i:stop])
            if match is not None and match.group(1).lower() in GROUPING_AT_RULES:
                rules.extend(_style_rules(css, stop + 1, end - 1))
        else:
            rules.append((i, stop, end))
        i = _skip_blank(css, end, to)
    return rules


def _split_selectors(selector_list):
    out = []
    depth = 0
    start = 0
    j = 0
    while j < len(selector_list):
        skipped = _skip_opaque(selector_list, j)
        if skipped != j:
            j = skipped
            continue
        char = selector_list[j]
        if char == "," and depth == 0:
            out.append(js_trim(selector_list[start:j]))
            start = j + 1
        depth = _next_depth(char, depth)
        j += 1
    out.append(js_trim(selector_list[start:]))
    return [selector for selector in out if selector]


def _css_ident(element_id):
    return re.sub(r"[^A-Za-z0-9_-]", lambda match: "\\" + match.group(0), element_id)


def _id_mentions(selector, element_id):
    hits = []
    hashed = "#" + _css_ident(element_id)
    at = selector.find(hashed)
    while at >= 0:
        following = selector[at + len(hashed):at + len(hashed) + 1]
        if following == "" or not _is_ident_char(following):
            hits.append((at, len(hashed), False))
        at = selector.find(hashed, at + 1)
    space = JS_SPACE_CLASS + "*"
    pattern = r"\[" + space + "id" + space + "=" + space + r"([\"']?)" + re.escape(element_id) + r"\1" + space + r"\]"
    for match in re.finditer(pattern, selector):
        hits.append((match.start(), len(match.group(0)), True))
    return sorted(hits)


def _rename_id(selector, old, new):
    out = []
    cursor = 0
    for index, length, quoted in _id_mentions(selector, old):
        out.append(selector[cursor:index])
        out.append('[id="%s"]' % new if quoted else "#" + _css_ident(new))
        cursor = index + length
    out.append(selector[cursor:])
    return "".join(out)


def css_names_id(css, element_id):
    return any(_id_mentions(selector, element_id)
               for start, open_at, _ in _style_rules(css)
               for selector in _split_selectors(css[start:open_at]))


def _copied_rule_text(rule_text, old, new):
    rules = _style_rules(rule_text)
    if not rules:
        return None
    start, open_at, end = rules[0]
    named = [selector for selector in _split_selectors(rule_text[start:open_at]) if _id_mentions(selector, old)]
    if not named:
        return None
    return "%s %s" % (", ".join(_rename_id(selector, old, new) for selector in named), rule_text[open_at:end])


def _indent_at(css, index):
    line_start = css.rfind("\n", 0, index) + 1
    lead = css[line_start:index]
    return lead if all(char in JS_SPACE for char in lead) else ""


def copy_id_rules(css, old, new):
    """``css`` with a copy of every rule that names ``old``, right after it, naming ``new``."""
    if old == new or css_names_id(css, new):
        return css
    out = []
    cursor = 0
    for start, _, end in _style_rules(css):
        copy = _copied_rule_text(css[start:end], old, new)
        if copy is not None:
            out.append("%s\n%s%s" % (css[cursor:end], _indent_at(css, start), copy))
            cursor = end
    out.append(css[cursor:])
    return "".join(out)


def _style_blocks(doc):
    return [element for element in doc.style_elements() if element.get(DELETED_STYLE_ATTR) is None]


def _mounted(element):
    return element.has_ancestor(lambda node: "visual-host" in node.classes()
                                or node.get("data-composition-src") is not None)


def style_blocks_name_id(doc, element_id):
    return any(not _mounted(block) and css_names_id(block.text or "", element_id) for block in _style_blocks(doc))


def copy_style_block_id_rules(doc, old, new):
    for block in _style_blocks(doc):
        css = block.text or ""
        if css_names_id(css, old):
            copied = copy_id_rules(css, old, new)
            if copied != css:
                doc.set_text(block, copied)


def ensure_tombstone_rule(doc):
    existing = next((element for element in doc.style_elements() if element.get(DELETED_STYLE_ATTR) is not None), None)
    if existing is not None:
        if existing.text != DELETED_CSS_RULE:
            doc.set_text(existing, DELETED_CSS_RULE)
        return
    parent = doc.first("head") or doc.first("html")
    if parent is not None:
        doc.append_child(parent, new_element("style", [(DELETED_STYLE_ATTR, "1")], DELETED_CSS_RULE))


def linked_sheet_path(href):
    """A linked sheet's path relative to index.html and whether it is one of the project's own (under styles/)."""
    bare = re.split(r"[?#]", href)[0]
    if bare == "" or re.match(r"[a-z][a-z0-9+.-]*:", bare, re.I) or bare.startswith("/") or not bare.endswith(".css"):
        return None
    parts = []
    for part in bare.split("/"):
        if part == "..":
            return None
        if part not in ("", "."):
            parts.append(part)
    return (("/".join(parts), parts[0] == "styles" and len(parts) > 1)) if parts else None


def linked_sheets(doc):
    """Each style sheet index.html links, once, in document order: (path, writable)."""
    sheets = []
    for link in doc.elements():
        if link.tag != "link" or link.get("href") is None:
            continue
        if "stylesheet" not in re.split(JS_SPACE_CLASS + "+", (link.get("rel") or "").lower()):
            continue
        sheet = linked_sheet_path(link.get("href"))
        if sheet is not None and sheet[0] not in (path for path, _ in sheets):
            sheets.append(sheet)
    return sheets
