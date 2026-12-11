"""SVG stroke heuristics and pre-render visibility rule evaluators."""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import stroke_visibility_dom as dom

if TYPE_CHECKING:
    from collections.abc import Callable

PARTIAL_SELECTOR_HIDE_CODE = "partial_selector_hide"
UNHIDDEN_SVG_STROKE_CODE = "unhidden_svg_stroke"
STROKE_VISIBLE_BEFORE_DRAW_CODE = "stroke_visible_before_draw"
ROUND_LINECAP_STRAY_DOT_CODE = "round_linecap_stray_dot"

_MIN_MATCHED_SIBLINGS = 2
_MIN_SVG_CANDIDATE_SHAPES = 2
_MIN_REVEALED_OPACITY_STROKES = 2
_HEX_ALPHA_FULL_NIBBLE = 15
_HEX_ALPHA_FULL_BYTE = 255
_PERCENT_DIVISOR = 100.0

_RGBA_ALPHA_RE = re.compile(r"^(?:rgba|hsla)\([^,]+,[^,]+,[^,]+,\s*([^)]+)\)$", re.IGNORECASE)
_HEX_ALPHA_RE = re.compile(r"^#(?:[0-9a-f]{3}([0-9a-f])|[0-9a-f]{6}([0-9a-f]{2}))$", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    code: str
    element: str
    message: str
    repair_hint: str
    details: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AnalysisState:
    scope: dom.DomNode
    style_of: Callable[[dom.DomNode], dict[str, str]]
    initially_hidden: set[int]
    box_hidden: set[int]
    js_hidden: set[int]
    js_animated: set[int]
    js_stroke_drawn: set[int]
    unresolved_helper_targets: set[int]
    singular_vars: dict[str, tuple[str, list[dom.DomNode], dom.DomNode]]
    singular_used_for_vis: set[str]
    inline_singular_vis: list[tuple[str, list[dom.DomNode]]]
    delayed_stroke_draws: list[tuple[dom.DomNode, str, bool]]
    delayed_dashoffset_draws: list[tuple[dom.DomNode, str]]


def has_hidden_ancestor(node: dom.DomNode, initially_hidden: set[int]) -> bool:
    return any(anc.index in initially_hidden for anc in node.ancestors())


def _parse_alpha(val: str) -> float | None:
    s = val.strip()
    with contextlib.suppress(ValueError):
        return float(s[:-1]) / _PERCENT_DIVISOR if s.endswith("%") else float(s)
    return None


def _is_low_alpha_color(color: str) -> bool:
    s = color.strip()
    m = _RGBA_ALPHA_RE.match(s)
    if m:
        alpha = _parse_alpha(m.group(1))
        return alpha is not None and alpha < 1.0
    hm = _HEX_ALPHA_RE.match(s)
    if hm:
        if hm.group(1) is not None:
            return int(hm.group(1), 16) < _HEX_ALPHA_FULL_NIBBLE
        if hm.group(2) is not None:
            return int(hm.group(2), 16) < _HEX_ALPHA_FULL_BYTE
    return False


def _node_has_hint(node: dom.DomNode) -> bool:
    return any(dom.STATIC_STROKE_HINT.search(c) for c in node.classes) or bool(
        node.id and dom.STATIC_STROKE_HINT.search(node.id)
    )


def _has_static_hint(node: dom.DomNode) -> bool:
    if _node_has_hint(node):
        return True
    for anc in node.ancestors():
        if anc.tag == "svg":
            break
        if anc.tag == "g" and _node_has_hint(anc):
            return True
    return False


def _is_dim_opacity(val: str | None) -> bool:
    return val is not None and (alpha := _parse_alpha(val)) is not None and 0.0 < alpha < 1.0


def _has_dim_opacity(
    shape: dom.DomNode, style: dict[str, str], style_of: Callable[[dom.DomNode], dict[str, str]]
) -> bool:
    if _is_dim_opacity(style.get("stroke-opacity")) or _is_dim_opacity(style.get("opacity")):
        return True
    for anc in shape.ancestors():
        if anc.tag == "svg":
            break
        if anc.tag == "g" and _is_dim_opacity(style_of(anc).get("opacity")):
            return True
    return _is_low_alpha_color(style.get("stroke") or "")


def is_static_stroke(
    shape: dom.DomNode,
    style: dict[str, str],
    stroke_drawn: set[int],
    style_of: Callable[[dom.DomNode], dict[str, str]],
) -> bool:
    if shape.index in stroke_drawn:
        return _has_static_hint(shape)
    return (
        dom.is_closed_path(shape)
        or _has_static_hint(shape)
        or dom.is_static_dashed(style.get("stroke-dasharray") or "")
        or _has_dim_opacity(shape, style, style_of)
    )


def _stroke_signature(style: dict[str, str]) -> tuple[str, float]:
    color = (style.get("stroke") or "").strip().lower()
    raw_w = (style.get("stroke-width") or "1").strip().lower().removesuffix("px")
    width = 1.0
    with contextlib.suppress(ValueError):
        width = float(raw_w)
    return color, width


def is_unrelated_chart_gridline(
    node: dom.DomNode, active_nodes: list[dom.DomNode], style_of: Callable[[dom.DomNode], dict[str, str]]
) -> bool:
    """Return True for an unnamed axis-aligned <line> styled differently from drawn <path> series."""
    if node.tag != "line" or node.id or node.classes or not any(a.tag == "path" for a in active_nodes):
        return False
    try:
        x1, y1 = float(node.attrs.get("x1") or 0.0), float(node.attrs.get("y1") or 0.0)
        x2, y2 = float(node.attrs.get("x2") or 0.0), float(node.attrs.get("y2") or 0.0)
    except ValueError:
        return False
    if x1 != x2 and y1 != y2:
        return False
    sig = _stroke_signature(style_of(node))
    return all(_stroke_signature(style_of(a)) != sig for a in active_nodes if a.tag == "path")


def svg_stroke_candidates(
    svg: dom.DomNode,
    initially_hidden: set[int],
    stroke_drawn: set[int],
    style_of: Callable[[dom.DomNode], dict[str, str]],
) -> list[dom.DomNode]:
    shapes = [n for n in svg.walk_rendered() if n is not svg and n.tag in dom.SVG_ALL_SHAPES]
    if len(shapes) < _MIN_SVG_CANDIDATE_SHAPES:
        return []
    candidates: list[dom.DomNode] = []
    for shape in shapes:
        st = style_of(shape)
        if shape.tag not in dom.SVG_OPEN_STROKES:
            if shape.index not in initially_hidden and not has_hidden_ancestor(shape, initially_hidden):
                return []
            continue
        fill = (st.get("fill") or "").lower()
        stroke = (st.get("stroke") or "").lower()
        if shape.tag != "line" and fill not in ("none", "transparent"):
            return []
        if not stroke or stroke in ("none", "transparent") or is_static_stroke(shape, st, stroke_drawn, style_of):
            continue
        candidates.append(shape)
    return candidates


def check_partial_selector_hide(state: AnalysisState, flagged_nodes: set[int]) -> list[Finding]:
    candidates: list[tuple[str, list[dom.DomNode]]] = [
        (sel, matched)
        for var in state.singular_used_for_vis
        for sel, matched, _ in (state.singular_vars[var],)
        if len(matched) >= _MIN_MATCHED_SIBLINGS
        and (matched[0].index in state.js_hidden or matched[0].index in state.js_stroke_drawn)
    ]
    candidates.extend(
        (sel, matched)
        for sel, matched in state.inline_singular_vis
        if len(matched) >= _MIN_MATCHED_SIBLINGS
        and (matched[0].index in state.js_hidden or matched[0].index in state.js_stroke_drawn)
    )
    findings: list[Finding] = []
    seen: set[str] = set()
    for sel, matched in candidates:
        if sel in seen:
            continue
        skipped = [
            n
            for n in matched[1:]
            if not n.in_non_rendering_svg()
            and n.index not in state.initially_hidden
            and not has_hidden_ancestor(n, state.initially_hidden)
            and n.index not in state.js_animated
            and n.index not in state.unresolved_helper_targets
        ]
        if not skipped:
            continue
        seen.add(sel)
        flagged_nodes.update(n.index for n in skipped)
        findings.append(
            Finding(
                code=PARTIAL_SELECTOR_HIDE_CODE,
                element=skipped[0].label(),
                message=(
                    f"querySelector({sel!r}) matches only the first of {len(matched)} elements in the DOM, "
                    f"leaving {len(skipped)} sibling element(s) ({skipped[0].label()}) unhidden and visible "
                    "before the animation starts."
                ),
                repair_hint=(
                    f"Replace querySelector({sel!r}) with root.querySelectorAll({sel!r}) and hide and animate "
                    "every matching element uniformly (or hide all matching elements in their initial CSS state)."
                ),
                details={"selector": sel, "matched": len(matched), "skipped": len(skipped)},
            )
        )
    return findings


def check_unhidden_svg_strokes(state: AnalysisState, flagged_nodes: set[int]) -> list[Finding]:
    findings: list[Finding] = []
    for svg in state.scope.walk_rendered():
        if svg.tag != "svg" or svg.index in state.initially_hidden or has_hidden_ancestor(svg, state.initially_hidden):
            continue
        candidates = svg_stroke_candidates(svg, state.initially_hidden, state.js_stroke_drawn, state.style_of)
        if len(candidates) < _MIN_MATCHED_SIBLINGS:
            continue
        drawn = [n for n in candidates if n.index in state.js_stroke_drawn]
        hidden_animated = [n for n in candidates if n.index in state.initially_hidden and n.index in state.js_animated]
        if not drawn and len(hidden_animated) < _MIN_REVEALED_OPACITY_STROKES:
            continue
        active_nodes = drawn or hidden_animated
        leaked = [
            n
            for n in candidates
            if n.index not in state.initially_hidden
            and not has_hidden_ancestor(n, state.initially_hidden)
            and n.index not in state.js_animated
            and n.index not in state.unresolved_helper_targets
            and n.index not in flagged_nodes
            and not is_unrelated_chart_gridline(n, active_nodes, state.style_of)
        ]
        if not leaked:
            continue
        flagged_nodes.update(n.index for n in leaked)
        svg_label = svg.label()
        findings.append(
            Finding(
                code=UNHIDDEN_SVG_STROKE_CODE,
                element=leaked[0].label(),
                message=(
                    f"{svg_label} hides and animates {len(active_nodes)} of its {len(candidates)} strokes, "
                    f"but {len(leaked)} sibling stroke(s) ({leaked[0].label()}) are never hidden initially and "
                    "stay visible from frame 0."
                ),
                repair_hint=(
                    f"Hide every stroke in {svg_label} uniformly before its draw time (for example using "
                    "root.querySelectorAll on all strokes in the SVG or CSS initial stroke-dashoffset/opacity: 0)."
                ),
                details={"svg": svg_label, "unhidden": len(leaked), "total_strokes": len(candidates)},
            )
        )
    return findings


def check_delayed_stroke_draws(state: AnalysisState, flagged_nodes: set[int]) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[int] = set()
    for node, target_expr, imm_false in state.delayed_stroke_draws:
        if (
            node.tag not in dom.SVG_STROKE_DRAWABLE
            or node.in_non_rendering_svg()
            or node.index in seen
            or node.index in flagged_nodes
            or node.index in state.unresolved_helper_targets
        ):
            continue
        if node.index in state.initially_hidden or has_hidden_ancestor(node, state.initially_hidden):
            continue
        seen.add(node.index)
        flagged_nodes.add(node.index)
        reason = (
            "uses immediateRender: false without hiding the stroke in CSS, SVG attributes, or gsap.set first"
            if imm_false
            else "animates strokeDashoffset after time 0 without hiding the stroke initially"
        )
        findings.append(
            Finding(
                code=STROKE_VISIBLE_BEFORE_DRAW_CODE,
                element=node.label(),
                message=f"{node.label()} ({target_expr}) {reason}, leaving the full stroke visible before it draws.",
                repair_hint=(
                    "Set initial stroke-dasharray and stroke-dashoffset (or opacity: 0) in CSS/attributes or "
                    "gsap.set before the timeline starts, or remove immediateRender: false on tl.fromTo."
                ),
                details={"target": target_expr},
            )
        )
    return findings


def check_round_linecap_stray_dot(state: AnalysisState, flagged_nodes: set[int]) -> list[Finding]:
    """Catch delayed stroke-dashoffset draw-on paths using stroke-linecap: round without initial box hide."""
    findings: list[Finding] = []
    seen: set[int] = set()
    for node, target_expr in state.delayed_dashoffset_draws:
        if (
            node.tag not in dom.SVG_STROKE_DRAWABLE
            or node.in_non_rendering_svg()
            or node.index in seen
            or node.index in flagged_nodes
            or node.index in state.unresolved_helper_targets
        ):
            continue
        if node.index in state.box_hidden or has_hidden_ancestor(node, state.box_hidden):
            continue
        if (state.style_of(node).get("stroke-linecap") or "").strip().lower() != "round":
            continue
        seen.add(node.index)
        flagged_nodes.add(node.index)
        findings.append(
            Finding(
                code=ROUND_LINECAP_STRAY_DOT_CODE,
                element=node.label(),
                message=(
                    f"{node.label()} ({target_expr}) uses stroke-linecap: round on a delayed stroke-dashoffset "
                    "draw-on without initial opacity: 0 or visibility: hidden, so Chromium paints a stray dot "
                    "at the path origin before draw time."
                ),
                repair_hint=(
                    "Set initial opacity: 0 (or visibility: hidden) on the stroke and reveal it at draw start, "
                    "or switch stroke-linecap to butt."
                ),
                details={"target": target_expr},
            )
        )
    return findings


def evaluate_findings(state: AnalysisState) -> list[Finding]:
    flagged_nodes: set[int] = set()
    return (
        check_partial_selector_hide(state, flagged_nodes)
        + check_unhidden_svg_strokes(state, flagged_nodes)
        + check_delayed_stroke_draws(state, flagged_nodes)
        + check_round_linecap_stray_dot(state, flagged_nodes)
    )
