"""JS comment stripping, balanced call parsing, and GSAP/style effect helpers for stroke visibility checks."""

from __future__ import annotations

import contextlib
import re

from stroke_visibility_dom import (
    is_clip_hidden,
    is_css_box_hidden,
    is_css_hidden,
    is_nonzero_offset,
    is_transform_hidden,
    is_zero,
    parse_decls,
)

JS_STR = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"""
_JS_STR_CONCAT = JS_STR + r"(?:\s*\+\s*(?:" + JS_STR + r"|[A-Za-z_$][\w$]*))*"
JS_STRING_OR_COMMENT = re.compile(
    r"(?P<str>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"
    r"|(?P<block>/\*.*?\*/)|(?P<line>//[^\n]*)",
    re.DOTALL,
)
NUM_CONST_RE = re.compile(
    r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*(-?(?:\d+\.?\d*|\.\d+))\s*(?=[,;\n])"
)
STR_CONST_RE = re.compile(r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*(" + JS_STR + r")\s*(?=[,;\n])")
ROOT_BIND_RE = re.compile(
    r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*document\s*\.\s*querySelector\s*\(\s*"
    r"(" + _JS_STR_CONCAT + r"|[A-Za-z_$][\w$]*)\s*\)"
)
VAR_BY_ID_RE = re.compile(
    r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*document\s*\.\s*getElementById\s*\(\s*("
    + JS_STR
    + r")\s*\)"
)
HELPER_BIND_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*\(\s*([A-Za-z_$][\w$]*)\s*\)\s*=>\s*"
    r"(?:Array\s*\.\s*from\s*\(\s*|\[\s*\.\.\.\s*)?"
    r"([A-Za-z_$][\w$]*)\s*\.\s*(querySelector(?:All)?|getElementById)\s*\(\s*\2\s*\)"
)
ES5_HELPER_BIND_RE = re.compile(
    r"(?:\bfunction\s+([A-Za-z_$][\w$]*)|\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*function)"
    r"\s*\(\s*([A-Za-z_$][\w$]*)\s*\)\s*\{\s*return\s+"
    r"(?:Array\s*\.\s*from\s*\(\s*|\[\s*\.\.\.\s*)?"
    r"([A-Za-z_$][\w$]*)\s*\.\s*(querySelector(?:All)?|getElementById)\s*\(\s*\3\s*\)"
)
VAR_QUERY_RE = re.compile(
    r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:Array\.from\(\s*)?"
    r"([A-Za-z_$][\w$]*)\s*\.\s*(querySelector(?:All)?)\s*\(\s*(" + JS_STR + r")\s*\)"
)
VAR_BY_ID_QUERY_RE = re.compile(
    r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:Array\.from\(\s*)?"
    r"document\s*\.\s*getElementById\s*\(\s*(" + JS_STR + r")\s*\)\s*\.\s*"
    r"(querySelector(?:All)?)\s*\(\s*(" + JS_STR + r")\s*\)"
)
VAR_HELPER_RE = re.compile(
    r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:Array\.from\(\s*)?"
    r"([A-Za-z_$][\w$]*)\s*\(\s*(" + JS_STR + r")\s*\)"
)
VAR_ARRAY_RE = re.compile(r"(?:\b(?:const|let|var)\s+|,\s*)([A-Za-z_$][\w$]*)\s*=\s*\[")
INLINE_QUERY_RE = re.compile(r"^([A-Za-z_$][\w$]*)\s*\.\s*(querySelector(?:All)?)\s*\(\s*(" + JS_STR + r")\s*\)$")
INLINE_BY_ID_QUERY_RE = re.compile(
    r"^document\s*\.\s*getElementById\s*\(\s*(" + JS_STR + r")\s*\)\s*\.\s*"
    r"(querySelector(?:All)?)\s*\(\s*(" + JS_STR + r")\s*\)$"
)
INLINE_HELPER_RE = re.compile(r"^([A-Za-z_$][\w$]*)\s*\(\s*(" + JS_STR + r")\s*\)$")
VAR_FOREACH_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\.\s*forEach\s*\(")
FOR_OF_VAR_RE = re.compile(r"\bfor\s*\(\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s+of\s+([A-Za-z_$][\w$]*)\s*\)\s*\{")
CLASSIC_FOR_VAR_RE = re.compile(
    r"\bfor\s*\(\s*(?:let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*0\s*;\s*\1\s*<\s*([A-Za-z_$][\w$]*)\s*\.\s*length\s*;"
)
QUERY_FOREACH_RE = re.compile(
    r"(?:Array\s*\.\s*from\s*\(\s*|\[\s*\.\.\.\s*)?"
    r"\b([A-Za-z_$][\w$]*)\s*\.\s*querySelectorAll\s*\(\s*(" + JS_STR + r")\s*\)\s*(?:\)|\])?\s*\.\s*forEach\s*\("
)
HELPER_FOREACH_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\(\s*(" + JS_STR + r")\s*\)\s*\.\s*forEach\s*\(")
FOR_OF_QUERY_RE = re.compile(
    r"\bfor\s*\(\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s+of\s+"
    r"([A-Za-z_$][\w$]*)\s*\.\s*querySelectorAll\s*\(\s*(" + JS_STR + r")\s*\)\s*\)\s*\{"
)
FOR_OF_HELPER_RE = re.compile(
    r"\bfor\s*\(\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s+of\s+"
    r"([A-Za-z_$][\w$]*)\s*\(\s*(" + JS_STR + r")\s*\)\s*\)\s*\{"
)
FUNC_DECL_RE = re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*\{")
ARROW_FN_DECL_RE = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:\(([^)]*)\)|([A-Za-z_$][\w$]*))\s*=>\s*"
)
STYLE_ASSIGN_RE = re.compile(
    r"\b([A-Za-z_$][\w$]*)\s*\.\s*style\s*\.\s*"
    r"(strokeDashoffset|strokeDasharray|strokeOpacity|opacity|visibility|display|clipPath|transform)\s*=\s*("
    + JS_STR
    + r"|[^;,\n}]+)"
)
SET_PROP_RE = re.compile(
    r"\b([A-Za-z_$][\w$]*)\s*\.\s*style\s*\.\s*setProperty\s*\(\s*(" + JS_STR + r")\s*,\s*([^,)]+)"
)
SET_ATTR_RE = re.compile(
    r"\b([A-Za-z_$][\w$]*)\s*\.\s*setAttribute\s*\(\s*(['\"`])(stroke-dashoffset|stroke-dasharray|stroke-opacity|opacity|visibility)\2\s*,\s*([^)]+)\)"
)
OBJ_ASSIGN_STYLE_RE = re.compile(r"\bObject\s*\.\s*assign\s*\(\s*([A-Za-z_$][\w$]*)\s*\.\s*style\s*,\s*\{")
CSS_TEXT_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\.\s*style\s*\.\s*cssText\s*\+?=\s*(" + JS_STR + r")")
INDEX_EXPR_RE = re.compile(r"^([A-Za-z_$][\w$]*)\s*\[\s*(\d+)\s*\]$")
IDENT_RE = re.compile(r"^[A-Za-z_$][\w$]*$")
LOCAL_VAR_RE = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\b")

_DOT_FOREACH_RE = re.compile(r"\s*\.\s*forEach\s*\(")
_FOR_OF_ARRAY_HEAD_RE = re.compile(r"\bfor\s*\(\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s+of\s+\[")
_FOR_OF_ARRAY_TAIL_RE = re.compile(r"\s*\)\s*\{")
_GSAP_ROOT_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\s*\.\s*(set|to|from|fromTo|timeline|add|addLabel|addPause|call)\s*\(")
_GSAP_CHAIN_RE = re.compile(r"\s*\.\s*([A-Za-z_$][\w$]*)\s*\(")
_GSAP_METHODS = frozenset({"set", "to", "from", "fromTo"})
_CALLBACK_HEAD_RE = re.compile(r"^\s*(?:function\s*\(\s*([^)]*)\)\s*|(?:\(\s*([^)]*)\)|([A-Za-z_$][\w$]*))\s*=>\s*)")
_ARITH_POS_RE = re.compile(r"^([A-Za-z_$][\w$]*)\s*([+-])\s*(\d+\.?\d*|\.\d+)$")
_DRAWSVG_EQ_PAIR_RE = re.compile(r"^(\d+(?:\.\d+)?%?)\s+\1$")
_VIS_CSS_PROPS = frozenset(
    [
        "stroke-dashoffset",
        "stroke-dasharray",
        "stroke-opacity",
        "opacity",
        "visibility",
        "display",
        "clip-path",
        "transform",
    ]
)
_VIS_JS_PROPS = frozenset(
    [
        "strokeDashoffset",
        "strokeDasharray",
        "strokeOpacity",
        "drawSVG",
        "opacity",
        "autoAlpha",
        "visibility",
        "display",
        "clipPath",
        "transform",
    ]
)
_VIS_ATTR_PROPS = frozenset(["stroke-dashoffset", "stroke-dasharray", "stroke-opacity", "opacity", "visibility"])
_MIN_QUOTED_LEN = 2
_MIN_GSAP_ARGS = 2
_FROM_TO_MIN_ARGS = 3

EffectFlags = tuple[bool, bool, bool, bool]
LocalFnMap = dict[str, list[EffectFlags]]
NO_EFFECTS: EffectFlags = (False, False, False, False)


def unquote(js_str: str) -> str:
    s = js_str.strip()
    if len(s) >= _MIN_QUOTED_LEN and s[0] in ("'", '"', "`") and s[-1] == s[0]:
        return s[1:-1]
    return s


def strip_js_comments(source: str) -> str:
    return JS_STRING_OR_COMMENT.sub(lambda m: m.group("str") or " ", source)


def _skip_js_str(text: str, start: int) -> int:
    quote = text[start]
    i = start + 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == quote:
            return i
        i += 1
    return n - 1


def extract_balanced(text: str, open_idx: int, open_ch: str, close_ch: str) -> tuple[str, int]:
    depth, i, n = 1, open_idx + 1, len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"', "`"):
            i = _skip_js_str(text, i)
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i], i
        i += 1
    return text[open_idx + 1 :], n


def split_top_level(text: str) -> list[str]:
    args: list[str] = []
    start, depth, i, n = 0, 0, 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"', "`"):
            i = _skip_js_str(text, i)
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            if tok := text[start:i].strip():
                args.append(tok)
            start = i + 1
        i += 1
    if tail := text[start:].strip():
        args.append(tail)
    return args


def find_expr_end(text: str, start: int) -> int:
    """Return index of the first top-level semicolon or newline ending an expression."""
    depth, i, n = 0, start, len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"', "`"):
            i = _skip_js_str(text, i)
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and ch in (";", "\n"):
            return i
        i += 1
    return n


def iter_array_foreach(code: str) -> list[tuple[str, int]]:
    """Return [(array_inner, foreach_open_paren_idx), ...] using quote-aware balanced brackets."""
    out: list[tuple[str, int]] = []
    stack: list[int] = []
    i, n = 0, len(code)
    while i < n:
        ch = code[i]
        if ch in ("'", '"', "`"):
            i = _skip_js_str(code, i)
        elif ch == "[":
            stack.append(i)
        elif ch == "]" and stack:
            open_idx = stack.pop()
            if (fm := _DOT_FOREACH_RE.match(code, i + 1)) is not None:
                out.append((code[open_idx + 1 : i], fm.end() - 1))
        i += 1
    return out


def iter_for_of_array(code: str) -> list[tuple[str, str, int]]:
    """Return [(param, array_inner, body_brace_idx), ...] using quote-aware balanced brackets."""
    out: list[tuple[str, str, int]] = []
    for m in _FOR_OF_ARRAY_HEAD_RE.finditer(code):
        inner, close_idx = extract_balanced(code, m.end() - 1, "[", "]")
        tm = _FOR_OF_ARRAY_TAIL_RE.match(code, close_idx + 1)
        if tm is not None:
            out.append((m.group(1), inner, tm.end() - 1))
    return out


def iter_gsap_calls(code: str) -> list[tuple[str, str, str, int]]:
    """Return [(root_callee, method, arg_str, offset), ...] including fluent chained calls."""
    calls: list[tuple[str, str, str, int]] = []
    consumed_parens: set[int] = set()
    for m in _GSAP_ROOT_RE.finditer(code):
        open_idx = m.end() - 1
        if open_idx in consumed_parens:
            continue
        root_callee, method = m.group(1), m.group(2)
        arg_str, close_idx = extract_balanced(code, open_idx, "(", ")")
        consumed_parens.add(open_idx)
        if method in _GSAP_METHODS:
            calls.append((root_callee, method, arg_str, m.start()))
        elif method == "timeline":
            root_callee = "__timeline__"
        pos = close_idx + 1
        while pos < len(code):
            cm = _GSAP_CHAIN_RE.match(code, pos)
            if cm is None:
                break
            c_open = cm.end() - 1
            c_method = cm.group(1)
            c_args, c_close = extract_balanced(code, c_open, "(", ")")
            if c_method in _GSAP_METHODS and c_open not in consumed_parens:
                consumed_parens.add(c_open)
                calls.append((root_callee, c_method, c_args, cm.start()))
            pos = c_close + 1
    return calls


def parse_js_object_props(expr: str) -> dict[str, str]:
    s = expr.strip()
    if not (s.startswith("{") and s.endswith("}")):
        return {}
    props: dict[str, str] = {}
    for entry in split_top_level(s[1:-1]):
        if ":" in entry:
            key, val = entry.split(":", 1)
            k = key.strip().strip("'\"")
            if k:
                props[k] = val.strip()
        elif IDENT_RE.match(entry):
            props[entry] = entry
    return props


def is_drawsvg_hidden(value: str) -> bool:
    low = value.strip().strip("'\"").lower()
    return low in ("0", "0%", "0% 0%", "0 0", "false") or bool(_DRAWSVG_EQ_PAIR_RE.match(low))


def _attr_props_box_hide(attr_raw: str) -> bool:
    attr_props = parse_js_object_props(attr_raw)
    return any(k in attr_props and is_zero(attr_props[k]) for k in ("opacity", "stroke-opacity")) or (
        "visibility" in attr_props and attr_props["visibility"].strip("'\"").lower() in ("hidden", "collapse")
    )


def _attr_props_hide(attr_raw: str) -> bool:
    if _attr_props_box_hide(attr_raw):
        return True
    attr_props = parse_js_object_props(attr_raw)
    return "stroke-dashoffset" in attr_props and is_nonzero_offset(attr_props["stroke-dashoffset"])


def props_box_hide(props: dict[str, str]) -> bool:
    """Return True if GSAP/style props hide the element completely (not just via stroke-dashoffset)."""
    return (
        any(
            k in props and is_zero(props[k])
            for k in ("opacity", "autoAlpha", "strokeOpacity", "scale", "scaleX", "scaleY")
        )
        or ("visibility" in props and props["visibility"].strip("'\"").lower() in ("hidden", "collapse"))
        or ("display" in props and props["display"].strip("'\"").lower() == "none")
        or ("clipPath" in props and is_clip_hidden(props["clipPath"]))
        or ("transform" in props and is_transform_hidden(props["transform"]))
        or ("attr" in props and _attr_props_box_hide(props["attr"]))
    )


def props_hide(props: dict[str, str]) -> bool:
    return (
        props_box_hide(props)
        or ("strokeDashoffset" in props and is_nonzero_offset(props["strokeDashoffset"]))
        or ("drawSVG" in props and is_drawsvg_hidden(props["drawSVG"]))
        or ("attr" in props and _attr_props_hide(props["attr"]))
    )


def props_hide_or_reveal(props: dict[str, str]) -> bool:
    if props.keys() & _VIS_JS_PROPS:
        return True
    return "attr" in props and bool(parse_js_object_props(props["attr"]).keys() & _VIS_ATTR_PROPS)


def call_draws_dashoffset(method: str, p1: dict[str, str], p2: dict[str, str]) -> bool:
    if method == "to":
        attr_draw = "attr" in p1 and (
            "stroke-dashoffset" in (ap := parse_js_object_props(p1["attr"])) and is_zero(ap["stroke-dashoffset"])
        )
        return ("strokeDashoffset" in p1 and is_zero(p1["strokeDashoffset"])) or attr_draw
    if method == "from":
        return "strokeDashoffset" in p1 and is_nonzero_offset(p1["strokeDashoffset"])
    if method == "fromTo":
        return (
            "strokeDashoffset" in p1
            and is_nonzero_offset(p1["strokeDashoffset"])
            and "strokeDashoffset" in p2
            and is_zero(p2["strokeDashoffset"])
        )
    return False


def call_draws_stroke(method: str, p1: dict[str, str], p2: dict[str, str]) -> bool:
    if call_draws_dashoffset(method, p1, p2):
        return True
    if method == "to":
        return "drawSVG" in p1 and not is_drawsvg_hidden(p1["drawSVG"])
    if method == "from":
        return "drawSVG" in p1 and is_drawsvg_hidden(p1["drawSVG"])
    if method == "fromTo":
        return (
            "drawSVG" in p1
            and is_drawsvg_hidden(p1["drawSVG"])
            and "drawSVG" in p2
            and not is_drawsvg_hidden(p2["drawSVG"])
        )
    return False


def _parse_pos_seconds(token: str, constants: dict[str, float]) -> float | None:
    if token.endswith("s"):
        with contextlib.suppress(ValueError):
            return float(token[:-1])
    with contextlib.suppress(ValueError):
        return float(token)
    if token in constants:
        return constants[token]
    m = _ARITH_POS_RE.match(token)
    if m and m.group(1) in constants:
        base, delta = constants[m.group(1)], float(m.group(3))
        return base + delta if m.group(2) == "+" else base - delta
    return None


def is_delayed_pos(pos_expr: str | None, constants: dict[str, float]) -> bool:
    if pos_expr is None:
        return False
    s = pos_expr.strip().strip("'\"")
    if not s or s.startswith(("<", ">")):
        return False
    val = _parse_pos_seconds(s, constants)
    return val is not None and val > 0.0


def parse_param_names(raw: str) -> list[str]:
    names: list[str] = []
    for part in raw.split(","):
        tok = part.split("=", 1)[0].strip().lstrip(".")
        if IDENT_RE.match(tok):
            names.append(tok)
    return names


def foreach_callback(code: str, paren_idx: int) -> tuple[str, str, int, int, frozenset[str]] | None:
    """Return (first_param, body, body_start, body_end, all_param_and_local_names) or None."""
    inner, close_idx = extract_balanced(code, paren_idx, "(", ")")
    m = _CALLBACK_HEAD_RE.match(inner)
    if not m:
        return None
    raw_params = (
        m.group(1) if m.group(1) is not None else (m.group(2) if m.group(2) is not None else (m.group(3) or ""))
    )
    params = parse_param_names(raw_params)
    if not params:
        return None
    body_raw = inner[m.end() :]
    body_start = paren_idx + 1 + m.end()
    body = body_raw.strip()
    if body.startswith("{") and body.endswith("}"):
        body = body[1:-1]
    locals_set = frozenset(params) | frozenset(LOCAL_VAR_RE.findall(body))
    return params[0], body, body_start, close_idx, locals_set


def style_write_box_hides(prop: str, val: str) -> bool:
    low = val.strip("'\"").lower()
    if prop in ("opacity", "strokeOpacity", "stroke-opacity"):
        return is_zero(val)
    if prop == "visibility":
        return low in ("hidden", "collapse")
    if prop in ("clipPath", "clip-path"):
        return is_clip_hidden(val)
    if prop == "transform":
        return is_transform_hidden(val)
    return prop == "display" and low == "none"


def style_write_hides(prop: str, val: str) -> bool:
    if prop in ("strokeDashoffset", "stroke-dashoffset"):
        return is_nonzero_offset(val)
    return style_write_box_hides(prop, val)


def css_text_effects(raw_css: str) -> EffectFlags:
    decls = parse_decls(unquote(raw_css))
    return is_css_hidden(decls), bool(decls.keys() & _VIS_CSS_PROPS), False, is_css_box_hidden(decls)


def _merge_effects(a: EffectFlags, b: EffectFlags) -> EffectFlags:
    return (a[0] or b[0], a[1] or b[1], a[2] or b[2], a[3] or b[3])


def _param_gsap_effects(param: str, body: str) -> EffectFlags:
    hides, hides_or_reveals, draws, box_hides = False, False, False, False
    for _callee, method, arg_str, _off in iter_gsap_calls(body):
        args = split_top_level(arg_str)
        if len(args) < _MIN_GSAP_ARGS or args[0].strip() != param:
            continue
        p1 = parse_js_object_props(args[1])
        p2 = parse_js_object_props(args[2]) if method == "fromTo" and len(args) >= _FROM_TO_MIN_ARGS else {}
        hides_or_reveals = hides_or_reveals or props_hide_or_reveal(p1) or props_hide_or_reveal(p2)
        draws = draws or call_draws_stroke(method, p1, p2)
        imm_false = p1.get("immediateRender", "").lower() == "false" or p2.get("immediateRender", "").lower() == "false"
        if method == "set" or (method in ("from", "fromTo") and not imm_false):
            hides = hides or props_hide(p1)
            box_hides = box_hides or props_box_hide(p1)
    return hides, hides_or_reveals, draws, box_hides


def _param_style_effects(param: str, body: str) -> EffectFlags:
    effects: EffectFlags = NO_EFFECTS
    for regex, prop_g, val_g, unq in (
        (STYLE_ASSIGN_RE, 2, 3, False),
        (SET_PROP_RE, 2, 3, True),
        (SET_ATTR_RE, 3, 4, False),
    ):
        for m in regex.finditer(body):
            if m.group(1) == param:
                p = unquote(m.group(prop_g)) if unq else m.group(prop_g)
                v = m.group(val_g).strip()
                effects = _merge_effects(effects, (style_write_hides(p, v), True, False, style_write_box_hides(p, v)))
    for m in OBJ_ASSIGN_STYLE_RE.finditer(body):
        if m.group(1) == param:
            inner, _ = extract_balanced(body, m.end() - 1, "{", "}")
            props = parse_js_object_props("{" + inner + "}")
            effects = _merge_effects(
                effects, (props_hide(props), props_hide_or_reveal(props), False, props_box_hide(props))
            )
    for m in CSS_TEXT_RE.finditer(body):
        if m.group(1) == param:
            effects = _merge_effects(effects, css_text_effects(m.group(2)))
    return effects


def _param_local_fn_effects(param: str, body: str, local_fns: LocalFnMap) -> tuple[EffectFlags, bool]:
    effects: EffectFlags = NO_EFFECTS
    unresolved = False
    for fn_name, param_effects in local_fns.items():
        has_any = any(any(pe) for pe in param_effects)
        for m in re.finditer(r"(?<![.\w$])" + re.escape(fn_name) + r"\s*\(", body):
            arg_str, _ = extract_balanced(body, m.end() - 1, "(", ")")
            for idx, arg in enumerate(split_top_level(arg_str)):
                if arg.strip() != param:
                    continue
                if idx < len(param_effects) and any(param_effects[idx]):
                    effects = _merge_effects(effects, param_effects[idx])
                elif not has_any:
                    unresolved = True
    return effects, unresolved


def _param_nested_loop_effects(param: str, body: str, local_fns: LocalFnMap | None) -> tuple[EffectFlags, bool]:
    effects: EffectFlags = NO_EFFECTS
    unresolved = False
    for m in VAR_FOREACH_RE.finditer(body):
        if m.group(1) != param:
            continue
        cb = foreach_callback(body, m.end() - 1)
        if cb is not None:
            sub_eff, sub_unres = body_effects(cb[0], cb[1], depth=1, local_fns=local_fns)
            effects, unresolved = _merge_effects(effects, sub_eff), unresolved or sub_unres
        elif local_fns and (fn := extract_balanced(body, m.end() - 1, "(", ")")[0].strip()) in local_fns:
            pe = local_fns[fn]
            if pe and any(pe[0]):
                effects = _merge_effects(effects, pe[0])
            elif not any(any(x) for x in pe):
                unresolved = True
    for m in FOR_OF_VAR_RE.finditer(body):
        if m.group(2) == param:
            inner, _ = extract_balanced(body, m.end() - 1, "{", "}")
            sub_eff, sub_unres = body_effects(m.group(1), inner, depth=1, local_fns=local_fns)
            effects, unresolved = _merge_effects(effects, sub_eff), unresolved or sub_unres
    return effects, unresolved


def body_effects(
    param: str, body: str, depth: int = 0, local_fns: LocalFnMap | None = None
) -> tuple[EffectFlags, bool]:
    effects = _merge_effects(_param_style_effects(param, body), _param_gsap_effects(param, body))
    unresolved = False
    if local_fns:
        fn_eff, fn_unres = _param_local_fn_effects(param, body, local_fns)
        effects, unresolved = _merge_effects(effects, fn_eff), unresolved or fn_unres
    if depth == 0:
        sub_eff, sub_unres = _param_nested_loop_effects(param, body, local_fns)
        effects, unresolved = _merge_effects(effects, sub_eff), unresolved or sub_unres
    return effects, unresolved
