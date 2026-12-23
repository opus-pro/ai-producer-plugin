"""Find a full cover whose opaque ground fades in from opacity 0 at t = 0.

While that ground is still translucent, the untouched speaker footage under the cover shows through. The check
fails open: a target, timeline position, or colour it cannot resolve is never reported.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

FULL_COVER_GROUND_FADE_CODE = "full_cover_ground_fade_in"
REPAIR_HINT = (
    "Keep the full cover's opaque ground (the composition root or its full-bleed backdrop) at opacity 1 from "
    "t = 0, animate only the foreground payload in, and fade the ground only on exit."
)

_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"})
_ZERO = frozenset({"0", "0px", "0%"})
_FULL = frozenset({"100%", "100vw", "100vh"})
_STATIC = frozenset({"", "static"})
_NEW_CONTAINING_BLOCK = ("transform", "filter", "contain", "perspective", "will-change")
_NAMED_OPAQUE = frozenset({"black", "white", "gray", "grey"})
_ALPHA_ARG = 3
_DEFAULT_DURATION = "0.5"
_POSITION_ARG = {"fromTo": 3, "from": 2, "to": 2, "set": 2}

_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_RULE = re.compile(r"(?:^|(?<=[{}]))([^{}]+)\{([^{}]*)\}")
_CSS_VAR = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,([^()]*))?\)")
_COMPOUND = re.compile(r"([#.]?)([\w-]+)|\[([\w-]+)(?:\s*=\s*['\"]?([^'\"\]]*)['\"]?)?\]")
_HEX = re.compile(r"#([0-9a-f]+)\b")
_COLOR_FN = re.compile(r"\b(?:rgba?|hsla?)\(([^)]*)\)")
_JS_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\\'\"])//[^\n]*", re.DOTALL)
_NUM_CONST = re.compile(r"\b(\w+)\s*=\s*(-?\d*\.?\d+)\s*[;,\n)]")
_QUERY = re.compile(r"\b(\w+)\.(?:querySelector(?:All)?|getElementById)\(\s*(['\"`])(.+?)\2\s*\)")
_BINDING = re.compile(r"\b(\w+)\s*=\s*(?=\w+\.(?:querySelector|getElementById))")
_CALL = re.compile(r"(\w+|\))\s*\.\s*(fromTo|from|to|set)\s*\(")


class _Node:
    def __init__(self, tag: str, attrs: dict[str, str], parent: _Node | None) -> None:
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.style: dict[str, str] = {}

    def lineage(self) -> list[_Node]:
        chain: list[_Node] = []
        node: _Node | None = self
        while node is not None:
            chain.append(node)
            node = node.parent
        return chain

    def label(self) -> str:
        if self.attrs.get("id"):
            return f"{self.tag}#{self.attrs['id']}"
        classes = self.attrs.get("class", "").split()
        return f"{self.tag}.{classes[0]}" if classes else f"{self.tag}[data-composition-id]"


class _Doc(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.nodes: list[_Node] = []
        self.raw: dict[str, list[str]] = {"style": [], "script": []}
        self._stack: list[_Node] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _Node(tag, {k: v or "" for k, v in attrs}, self._stack[-1] if self._stack else None)
        self.nodes.append(node)
        if tag not in _VOID:
            self._stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if self._stack and self._stack[-1].tag in self.raw:
            self.raw[self._stack[-1].tag].append(data)


def _declarations(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in text.split(";"):
        name, sep, value = part.partition(":")
        if sep:
            out[name.strip().lower()] = value.replace("!important", "").strip().lower()
    return out


def _matches(node: _Node, selector: str) -> bool:
    compounds = [c for c in re.split(r"\s*>\s*|\s+", selector.strip()) if c]
    if not compounds or re.search(r"[+~]", selector) or not _compound_matches(node, compounds[-1]):
        return False
    ancestors = node.lineage()[1:]
    for compound in reversed(compounds[:-1]):
        while ancestors and not _compound_matches(ancestors[0], compound):
            ancestors = ancestors[1:]
        if not ancestors:
            return False
        ancestors = ancestors[1:]
    return True


def _compound_matches(node: _Node, compound: str) -> bool:
    tokens = list(_COMPOUND.finditer(compound))
    if sum(len(t[0]) for t in tokens) != len(compound):
        return False
    return all(_token_matches(node, *t.groups()) for t in tokens)


def _token_matches(node: _Node, prefix: str | None, name: str | None, attr: str | None, value: str | None) -> bool:
    if attr:
        return attr in node.attrs and (value is None or node.attrs[attr] == value)
    if prefix == "#":
        return node.attrs.get("id") == name
    if prefix == ".":
        return name in node.attrs.get("class", "").split()
    return node.tag == (name or "").lower()


def _apply_styles(doc: _Doc, scope: list[_Node]) -> None:
    rules = _CSS_RULE.findall(_CSS_COMMENT.sub("", "\n".join(doc.raw["style"])))
    custom: dict[str, str] = {}
    for selectors, body in rules:
        decls = _declarations(body)
        custom.update({k: v for k, v in decls.items() if k.startswith("--")})
        for node in scope:
            if any(_matches(node, s) for s in selectors.split(",")):
                node.style.update(decls)
    for node in scope:
        node.style.update(_declarations(node.attrs.get("style", "")))
        node.style = {k: _resolve(v, custom) for k, v in node.style.items()}


def _resolve(value: str, custom: dict[str, str]) -> str:
    for _ in range(4):
        value = _CSS_VAR.sub(lambda m: custom.get(m[1], m[2] or ""), value)
    return value


def _opaque_hex(digits: str) -> bool:
    return len(digits) in {3, 6} or (len(digits) == 4 and digits[3] == "f") or (len(digits) == 8 and digits[6:] == "ff")


def _opaque(value: str) -> bool:
    value = re.sub(r"url\([^)]*\)", "", value)
    if "transparent" in value or "var(" in value:
        return False
    verdicts = [_opaque_hex(h) for h in _HEX.findall(value)]
    for args in _COLOR_FN.findall(value):
        parts = [p for p in re.split(r"[\s,/]+", args.strip()) if p]
        alpha = parts[_ALPHA_ARG] if len(parts) > _ALPHA_ARG else "1"
        verdicts.append(alpha in {"1", "1.0", "100%"})
    verdicts += [True for word in re.findall(r"[a-z]+", _COLOR_FN.sub("", value)) if word in _NAMED_OPAQUE]
    return bool(verdicts) and all(verdicts)


def _paints_opaque(node: _Node) -> bool:
    return any(_opaque(node.style.get(k, "")) for k in ("background", "background-color", "background-image"))


def _full_bleed(node: _Node, *, is_root: bool) -> bool:
    style = node.style
    full = {k: _FULL | {f"{node.attrs.get(f'data-{k}')}px"} for k in ("width", "height")}
    sized = all(style.get(k) in full[k] for k in full)
    if is_root and sized:
        return True
    if style.get("position") not in {"absolute", "fixed"}:
        return False
    unsized = all(style.get(k, "auto") in full[k] | {"auto"} for k in full)
    inset = style.get("inset", "").split()
    if unsized and inset and all(p in _ZERO for p in inset):
        return True
    if unsized and all(style.get(k) in _ZERO for k in ("top", "right", "bottom", "left")):
        return True
    return sized and all(style.get(k, "0") in _ZERO for k in ("top", "left"))


def _solid_or_hidden(node: _Node) -> bool:
    try:
        return float(node.style.get("opacity", "1")) in {0.0, 1.0}
    except ValueError:
        return False


def _passes_through(node: _Node, *, is_root: bool) -> bool:
    if not _solid_or_hidden(node):
        return False
    if _full_bleed(node, is_root=is_root):
        return True
    return node.style.get("position", "") in _STATIC and not any(k in node.style for k in _NEW_CONTAINING_BLOCK)


def _up_to(node: _Node, root: _Node) -> list[_Node]:
    lineage = node.lineage()
    return lineage[: lineage.index(root) + 1]


def _is_ground(node: _Node, root: _Node) -> bool:
    if not _paints_opaque(node) or not _solid_or_hidden(node) or not _full_bleed(node, is_root=node is root):
        return False
    return all(_passes_through(a, is_root=a is root) for a in _up_to(node, root)[1:])


def _args(code: str, start: int) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth, quote = 0, ""
    for char in code[start:]:
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    parts.append("".join(current).strip())
    return parts


def _vars(text: str) -> dict[str, str]:
    if not text.startswith("{"):
        return {}
    pairs = (p.partition(":") for p in _args(text[1:], 0))
    return {k.strip().strip("'\""): v.strip() for k, sep, v in pairs if sep}


def _number(expr: str | None, consts: dict[str, float]) -> float | None:
    if expr is None:
        return None
    expr = expr.strip().strip("'\"`")
    try:
        return float(expr)
    except ValueError:
        return consts.get(expr)


def _alpha(values: dict[str, str], consts: dict[str, float]) -> float | None:
    for key in ("opacity", "autoAlpha"):
        if key in values:
            return _number(values[key], consts)
    return None


class _Script:
    def __init__(self, code: str, scope: list[_Node]) -> None:
        self.code, self.scope = _JS_COMMENT.sub("", code), scope
        self.consts: dict[str, float] = {}
        for name, value in _NUM_CONST.findall(self.code):
            self.consts.setdefault(name, float(value))
        self.bindings: dict[str, list[_Node]] = {}
        for match in _BINDING.finditer(self.code):
            nodes = self._query(self.code[match.end() :])
            if nodes is not None:
                self.bindings.setdefault(match[1], nodes)

    def _query(self, expr: str) -> list[_Node] | None:
        match = _QUERY.match(expr.strip())
        if match is None:
            return None
        selector = f"#{match[3]}" if "getElementById" in match[0] else match[3]
        return [n for n in self.scope if any(_matches(n, s) for s in selector.split(","))]

    def targets(self, expr: str) -> list[_Node] | None:
        if expr.startswith("["):
            found = [self.targets(e) for e in _args(expr[1:], 0) if e]
            return None if None in found else [n for nodes in found for n in nodes or []]
        if expr[:1] in "'\"`":
            selector = expr.strip("'\"`")
            return [n for n in self.scope if any(_matches(n, s) for s in selector.split(","))]
        return self.bindings.get(expr) if expr in self.bindings else self._query(expr)

    def tweens(self) -> Iterator[tuple[str, list[_Node] | None, list[dict[str, str]], float | None]]:
        seen_timeline_call = False
        for match in _CALL.finditer(self.code):
            callee, method = match[1], match[2]
            args = _args(self.code, match.end())
            index = _POSITION_ARG[method]
            start: float | None
            if callee == "gsap":
                start = 0.0
            elif len(args) > index:
                start = _number(args[index], self.consts)
            else:
                start = None if seen_timeline_call else 0.0
            seen_timeline_call = seen_timeline_call or callee != "gsap"
            yield method, self.targets(args[0]), [_vars(a) for a in args[1:index]], start


def _hidden_and_fading(script: _Script) -> tuple[set[int], list[_Node], list[_Node]]:
    hidden: set[int] = set()
    fading: list[_Node] = []
    revealed: list[_Node] = []
    for method, targets, values, start in script.tweens():
        if not targets or not values:
            continue
        last = values[-1]
        delay = _number(last.get("delay", "0"), script.consts)
        at_zero = start is not None and delay is not None and start + delay == 0
        moving = _number(last.get("duration", _DEFAULT_DURATION), script.consts) != 0
        first = _alpha(values[0], script.consts)
        if method in {"from", "fromTo"} and first == 0 and last.get("immediateRender") != "false":
            hidden.update(id(n) for n in targets)
            if at_zero and moving and (method == "from" or (_alpha(last, script.consts) or 0) > 0):
                fading += targets
        elif method == "set" and at_zero and first == 0:
            hidden.update(id(n) for n in targets)
        elif method == "to" and at_zero and moving and (first or 0) > 0:
            revealed += targets
    return hidden, fading, revealed


def find_ground_fades(html: str) -> list[_Node]:
    """Return the elements whose t = 0 fade-in leaves every opaque full-cover ground translucent."""
    if "data-pip-src" in html or ("opacity" not in html.lower() and "autoalpha" not in html.lower()):
        return []
    doc = _Doc()
    doc.feed(html)
    doc.close()
    root = next((n for n in doc.nodes if "data-composition-id" in n.attrs), None)
    if root is None:
        return []
    scope = [n for n in doc.nodes if root in n.lineage()]
    _apply_styles(doc, scope)
    grounds = [n for n in scope if _is_ground(n, root)]
    if not grounds:
        return []
    hidden = {id(n) for n in scope if n.style.get("opacity") in {"0", "0.0"}}
    fading: list[_Node] = []
    revealed: list[_Node] = []
    for code in doc.raw["script"]:
        part = _hidden_and_fading(_Script(code, scope))
        hidden |= part[0]
        fading += part[1]
        revealed += part[2]
    fading += [n for n in revealed if id(n) in hidden]
    if any(all(id(a) not in hidden for a in _up_to(g, root)) for g in grounds):
        return []
    covering = {id(a) for g in grounds for a in _up_to(g, root)}
    return list({id(n): n for n in fading if id(n) in covering}.values())


def check_html(source: str) -> list[dict[str, object]]:
    """Return preflight findings for one composition document."""
    return [
        {
            "code": FULL_COVER_GROUND_FADE_CODE,
            "element": node.label(),
            "message": f"{node.label()} fades a full-cover ground in from opacity 0 at t = 0, so the source video "
            f"shows through until it is opaque. {REPAIR_HINT}",
        }
        for node in find_ground_fades(source)
    ]
