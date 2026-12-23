"""HTML/DOM parsing, CSS selector matching, and initial hidden-state helpers for stroke visibility checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

SVG_OPEN_STROKES = frozenset({"path", "line", "polyline"})
SVG_ALL_SHAPES = frozenset({"path", "line", "polyline", "polygon", "circle", "ellipse", "rect", "text"})
SVG_STROKE_DRAWABLE = SVG_OPEN_STROKES | frozenset({"circle", "ellipse", "rect", "polygon"})
SVG_NON_RENDERING = frozenset({"defs", "marker", "clippath", "mask", "pattern", "symbol", "metadata", "title", "desc"})
SKIPPED_DOM_TAGS = frozenset({"#root", "template", "style", "script"})
STATIC_STROKE_HINT = re.compile(
    r"(?:^|[-_])(?:track|rail|grid|gridline|gridlines|axis|axes|guide|bg|back|background|base|baseline|divider|"
    r"separator|rule|ghost|frame|border|outline|tick|ticks|ring|box|halo|underlay)(?:$|[-_])",
    re.IGNORECASE,
)

_VOID_TAGS = frozenset(
    [
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
        "path",
        "line",
        "polyline",
        "polygon",
        "circle",
        "ellipse",
        "rect",
        "use",
        "stop",
    ]
)
_EXECUTABLE_SCRIPT_TYPES = frozenset(
    [
        "",
        *[
            "module",
            "application/ecmascript",
            "application/javascript",
            "application/x-ecmascript",
            "application/x-javascript",
            "text/ecmascript",
            "text/javascript",
            "text/javascript1.0",
            "text/javascript1.1",
            "text/javascript1.2",
            "text/javascript1.3",
            "text/javascript1.4",
            "text/javascript1.5",
            "text/jscript",
            "text/livescript",
            "text/x-ecmascript",
            "text/x-javascript",
        ],
    ]
)
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_KEYFRAMES = re.compile(r"@keyframes\s[^{]", re.IGNORECASE)
_CSS_BRACE = re.compile(r"[{}]")
_CSS_RULE = re.compile(r"(?:^|(?<=[{}@]))([^{}@]+)\{([^{}]*)\}")
_SIMPLE_PART_RE = re.compile(
    r"^(?P<tag>[A-Za-z][A-Za-z0-9_-]*|\*)?"
    r"(?P<rest>(?:[.#][A-Za-z_-][\w-]*|\[[^\]]+\])*)$"
)
_ATTR_SEL_RE = re.compile(
    r"""\[\s*([A-Za-z_:][\w:.-]*)(?:\s*([~|^$*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\s\]]+))(?:\s+([isIS]))?)?\s*\]"""
)
_CLASS_OR_ID_RE = re.compile(r"([.#])([A-Za-z_-][\w-]*)")
_NONZERO_NUMBER_RE = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:px|%)?$")
_SCALE_ZERO_RE = re.compile(r"\bscale[xy]?\(\s*0(?:\.0+)?\s*(?:,|\))|\bscale\(\s*[^,)]+,\s*0(?:\.0+)?\s*\)")
_CLIP_CIRCLE_ZERO_RE = re.compile(r"\bcircle\(\s*0(?:\.0+)?(?:px|%)?(?=[\s),]|$)")
_CLOSED_PATH_RE = re.compile(r"[Zz]")
_STYLE_ATTRS = (
    "fill",
    "stroke",
    "stroke-opacity",
    "stroke-dasharray",
    "stroke-dashoffset",
    "stroke-width",
    "stroke-linecap",
    "opacity",
    "visibility",
    "display",
    "transform",
)
_SVG_INHERITED_PROPS = ("fill", "stroke", "stroke-opacity", "stroke-dasharray", "stroke-width", "stroke-linecap")
_SVG_CONTAINER_TAGS = frozenset({"svg", "g", "a"})
_DASH_PAIR_LEN = 2


@dataclass(frozen=True)
class _AttrCheck:
    name: str
    op: str | None
    expected: str
    case_insensitive: bool


@dataclass(frozen=True)
class _CompiledCompound:
    tag: str | None
    node_id: str | None
    classes: frozenset[str]
    attrs: tuple[_AttrCheck, ...]


CompiledBranch = tuple[tuple[str, _CompiledCompound], ...]
CompiledRule = tuple[tuple[CompiledBranch, ...], dict[str, str]]


class DomNode:
    __slots__ = ("attrs", "children", "classes", "id", "index", "parent", "tag")

    def __init__(self, tag: str, attrs: dict[str, str], parent: DomNode | None, index: int) -> None:
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[DomNode] = []
        self.classes = frozenset((attrs.get("class") or "").split())
        self.id = attrs.get("id") or ""
        self.index = index

    def walk(self) -> Iterator[DomNode]:
        yield self
        for child in self.children:
            yield from child.walk()

    def walk_rendered(self) -> Iterator[DomNode]:
        if self.tag in SVG_NON_RENDERING:
            return
        yield self
        for child in self.children:
            yield from child.walk_rendered()

    def ancestors(self) -> Iterator[DomNode]:
        cur = self.parent
        while cur is not None and cur.tag != "#root":
            yield cur
            cur = cur.parent

    def in_non_rendering_svg(self) -> bool:
        return self.tag in SVG_NON_RENDERING or any(anc.tag in SVG_NON_RENDERING for anc in self.ancestors())

    def label(self) -> str:
        parts = [self.tag]
        if self.id:
            parts.append(f"#{self.id}")
        if self.classes:
            parts.append("." + ".".join(sorted(self.classes)))
        return "".join(parts)


class DomBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = DomNode("#root", {}, None, 0)
        self.at = self.root
        self.count = 0
        self.styles: list[str] = []
        self.scripts: list[str] = []
        self.in_style = False
        self.in_script = False
        self.template_root: DomNode | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        values = {k.lower(): (v or "") for k, v in attrs}
        self.count += 1
        node = DomNode(tag, values, self.at, self.count)
        self.at.children.append(node)
        if tag == "template" and self.template_root is None:
            self.template_root = node
        if tag not in _VOID_TAGS:
            self.at = node
        if tag == "style":
            self.in_style = True
        elif tag == "script" and "src" not in values:
            declared = (values.get("type") or "").split(";", 1)[0].strip().lower()
            self.in_script = declared in _EXECUTABLE_SCRIPT_TYPES

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        values = {k.lower(): (v or "") for k, v in attrs}
        self.count += 1
        self.at.children.append(DomNode(tag, values, self.at, self.count))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "style":
            self.in_style = False
        elif tag == "script":
            self.in_script = False
        node: DomNode | None = self.at
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.at = node.parent

    def handle_data(self, data: str) -> None:
        if self.in_style:
            self.styles.append(data)
        elif self.in_script:
            self.scripts.append(data)


def parse_decls(decls: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for chunk in decls.split(";"):
        if ":" not in chunk:
            continue
        key, value = chunk.split(":", 1)
        k = key.strip().lower()
        v = re.sub(r"\s*!important\s*$", "", value.strip(), flags=re.IGNORECASE).strip()
        if k and v:
            out[k] = v
    return out


def _match_attr_op(actual: str, op: str, expected: str) -> bool:
    if op == "=":
        return actual == expected
    if op == "^=":
        return bool(expected) and actual.startswith(expected)
    if op == "$=":
        return bool(expected) and actual.endswith(expected)
    if op == "*=":
        return bool(expected) and expected in actual
    if op == "~=":
        return bool(expected) and expected in actual.split()
    return actual == expected or actual.startswith(f"{expected}-")


def _compile_compound(compound: str) -> _CompiledCompound | None:
    m = _SIMPLE_PART_RE.match(compound)
    if not m:
        return None
    rest = m.group("rest")
    without_attrs = _ATTR_SEL_RE.sub("", rest)
    if any(ch in without_attrs for ch in ("[", "]", ":")):
        return None
    raw_tag = m.group("tag")
    tag = raw_tag.lower() if raw_tag and raw_tag != "*" else None
    attrs: list[_AttrCheck] = []
    for attr_m in _ATTR_SEL_RE.finditer(rest):
        op = attr_m.group(2)
        expected = ""
        if op is not None:
            expected = (
                attr_m.group(3)
                if attr_m.group(3) is not None
                else (attr_m.group(4) if attr_m.group(4) is not None else (attr_m.group(5) or ""))
            )
        ci = (attr_m.group(6) or "").lower() == "i"
        attrs.append(_AttrCheck(attr_m.group(1).lower(), op, expected.lower() if ci else expected, ci))
    node_id: str | None = None
    classes: list[str] = []
    for kind, ident in _CLASS_OR_ID_RE.findall(without_attrs):
        if kind == "#":
            if node_id is not None and node_id != ident:
                return None
            node_id = ident
        else:
            classes.append(ident)
    return _CompiledCompound(tag, node_id, frozenset(classes), tuple(attrs))


def _split_selector_tokens(sel: str) -> list[str] | None:
    tokens: list[str] = []
    buf: list[str] = []
    bracket_depth = 0
    for ch in sel:
        if ch == "[":
            bracket_depth += 1
            buf.append(ch)
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            buf.append(ch)
        elif bracket_depth == 0 and ch in ("+", "~", ":"):
            return None
        elif bracket_depth == 0 and (ch == ">" or ch.isspace()):
            if buf:
                tokens.append("".join(buf).strip())
                buf = []
            if ch == ">":
                tokens.append(">")
        else:
            buf.append(ch)
    if bracket_depth != 0:
        return None
    if buf:
        tokens.append("".join(buf).strip())
    return tokens


def _compile_branch(branch: str) -> CompiledBranch | None:
    sel = branch.strip()
    raw_tokens = _split_selector_tokens(sel) if sel else None
    if not raw_tokens:
        return None
    parts: list[tuple[str, _CompiledCompound]] = []
    comb = ""
    for tok in raw_tokens:
        if tok == ">":
            comb = ">"
            continue
        comp = _compile_compound(tok)
        if comp is None:
            return None
        parts.append((comb, comp))
        comb = " "
    return tuple(parts) if parts else None


def compile_selector(selector: str) -> tuple[CompiledBranch, ...] | None:
    branches: list[CompiledBranch] = []
    for raw in selector.split(","):
        compiled = _compile_branch(raw)
        if compiled is None:
            return None
        branches.append(compiled)
    return tuple(branches) if branches else None


def _keyframes_end(css: str, body: int) -> int:
    """The offset behind the `}` closing the @keyframes body that starts at `body`, or -1 without one. Its frames nest
    no further block."""
    in_frame = False
    for brace in _CSS_BRACE.finditer(css, body):
        opens = brace.group(0) == "{"
        if opens and in_frame:
            return -1
        if not opens and not in_frame:
            return brace.end()
        in_frame = opens
    return -1


def without_keyframes(css: str) -> str:
    parts: list[str] = []
    kept, rule = 0, _CSS_KEYFRAMES.search(css)
    while rule and (opened := css.find("{", rule.end())) >= 0:
        end = _keyframes_end(css, opened + 1)
        if end >= 0:
            parts.append(css[kept : rule.start()])
            kept = end
        rule = _CSS_KEYFRAMES.search(css, max(end, opened + 1))
    return "".join([*parts, css[kept:]])


def css_rules(styles: list[str]) -> list[CompiledRule]:
    rules: list[CompiledRule] = []
    for style in styles:
        cleaned = without_keyframes(_CSS_COMMENT.sub("", style))
        for raw_sel, raw_decls in _CSS_RULE.findall(cleaned):
            parsed = parse_decls(raw_decls)
            if not parsed:
                continue
            branches = [b for part in raw_sel.split(",") if (b := _compile_branch(part)) is not None]
            if branches:
                rules.append((tuple(branches), parsed))
    return rules


def _match_compiled_compound(node: DomNode, comp: _CompiledCompound) -> bool:
    if comp.tag is not None and node.tag != comp.tag:
        return False
    if comp.node_id is not None and node.id != comp.node_id:
        return False
    if comp.classes and not comp.classes.issubset(node.classes):
        return False
    for check in comp.attrs:
        if check.name not in node.attrs:
            return False
        if check.op is not None:
            actual = node.attrs[check.name].lower() if check.case_insensitive else node.attrs[check.name]
            if not _match_attr_op(actual, check.op, check.expected):
                return False
    return True


def _matches_branch(node: DomNode, branch: CompiledBranch, idx: int, scope: DomNode | None) -> bool:
    comb, comp = branch[idx]
    if not _match_compiled_compound(node, comp):
        return False
    if idx == 0:
        return True
    if comb == ">":
        parent = node.parent
        if parent is None or parent.tag == "#root" or (scope is not None and parent is scope.parent):
            return False
        return _matches_branch(parent, branch, idx - 1, scope)
    cur = node.parent
    while cur is not None and cur.tag != "#root":
        if _matches_branch(cur, branch, idx - 1, scope):
            return True
        if cur is scope:
            break
        cur = cur.parent
    return False


def matches_compiled(node: DomNode, branches: tuple[CompiledBranch, ...], scope: DomNode | None = None) -> bool:
    return any(_matches_branch(node, branch, len(branch) - 1, scope) for branch in branches)


def query_all(scope: DomNode, selector: str) -> list[DomNode] | None:
    compiled = compile_selector(selector)
    if compiled is None:
        return None
    return [
        node
        for node in scope.walk()
        if node is not scope and node.tag not in SKIPPED_DOM_TAGS and matches_compiled(node, compiled, scope)
    ]


def is_zero(value: str) -> bool:
    v = value.strip().strip("'\"").lower()
    if v in ("0", "0.0", "0px", "0%"):
        return True
    try:
        return float(v) == 0.0
    except ValueError:
        return False


def is_nonzero_offset(value: str) -> bool:
    v = value.strip().strip("'\"").lower()
    if not v or v in ("none", "inherit", "initial", "unset", "auto") or is_zero(v):
        return False
    if v.startswith(("+=", "-=")):
        return False
    if _NONZERO_NUMBER_RE.match(v):
        return float(v.rstrip("px%")) != 0.0
    return True


def is_static_dashed(dasharray: str) -> bool:
    parts = [p for p in re.split(r"[\s,]+", dasharray.strip()) if p]
    return len(parts) >= _DASH_PAIR_LEN and not (len(parts) == _DASH_PAIR_LEN and parts[0] == parts[1])


def is_closed_path(node: DomNode) -> bool:
    return node.tag == "path" and bool(_CLOSED_PATH_RE.search(node.attrs.get("d") or ""))


def _own_node_style(
    node: DomNode, rules: list[CompiledRule], own_cache: dict[int, dict[str, str]] | None = None
) -> dict[str, str]:
    if own_cache is not None and node.index in own_cache:
        return own_cache[node.index]
    merged = {attr: node.attrs[attr].strip() for attr in _STYLE_ATTRS if attr in node.attrs}
    for branches, decls in rules:
        if matches_compiled(node, branches):
            merged.update(decls)
    if "style" in node.attrs:
        merged.update(parse_decls(node.attrs["style"]))
    if own_cache is not None:
        own_cache[node.index] = merged
    return merged


def node_style(
    node: DomNode, rules: list[CompiledRule], own_cache: dict[int, dict[str, str]] | None = None
) -> dict[str, str]:
    merged: dict[str, str] = {}
    if node.tag in SVG_ALL_SHAPES or node.tag in _SVG_CONTAINER_TAGS:
        svg_ancs = [anc for anc in node.ancestors() if anc.tag in _SVG_CONTAINER_TAGS]
        for anc in reversed(svg_ancs):
            anc_st = _own_node_style(anc, rules, own_cache)
            for prop in _SVG_INHERITED_PROPS:
                if prop in anc_st:
                    merged[prop] = anc_st[prop]
    merged.update(_own_node_style(node, rules, own_cache))
    return merged


def is_transform_hidden(value: str) -> bool:
    return bool(_SCALE_ZERO_RE.search(value.strip().strip("'\"").lower()))


def is_clip_hidden(value: str) -> bool:
    low = value.strip().strip("'\"").lower()
    return ("inset(" in low and "100%" in low) or bool(_CLIP_CIRCLE_ZERO_RE.search(low))


def is_css_box_hidden(style: dict[str, str]) -> bool:
    """Return True if CSS/SVG hides the element completely (not just via stroke-dashoffset)."""
    opacity = style.get("opacity")
    clip = style.get("clip-path") or ""
    if (
        (opacity is not None and is_zero(opacity))
        or (style.get("visibility") or "").lower() in ("hidden", "collapse")
        or (style.get("display") or "").lower() == "none"
        or is_transform_hidden(style.get("transform") or "")
        or is_clip_hidden(clip)
    ):
        return True
    s_op = style.get("stroke-opacity")
    return s_op is not None and is_zero(s_op) and (style.get("fill") or "").lower() in ("", "none")


def is_css_hidden(style: dict[str, str]) -> bool:
    if is_css_box_hidden(style):
        return True
    dash = (style.get("stroke-dasharray") or "").lower()
    offset = style.get("stroke-dashoffset")
    return bool(dash and dash != "none" and offset is not None and is_nonzero_offset(offset))


def composition_id(scope: DomNode) -> str | None:
    for node in scope.walk():
        cid = node.attrs.get("data-composition-id")
        if cid:
            return cid
    return None
