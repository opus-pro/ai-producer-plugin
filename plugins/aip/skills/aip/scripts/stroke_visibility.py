"""Static pre-render visibility checks for composition HTML files.

Detects SVG strokes and animated sibling elements left visible before their
animation starts:

- ``partial_selector_hide``: ``root/document.querySelector(sel)`` hides or stroke-draws only the first of 2+ matching
  DOM elements, leaving sibling elements visible from frame 0.
- ``unhidden_svg_stroke``: a pure stroke-drawn ``<svg>`` hides and draws some of its open stroke paths while a sibling
  open stroke path in the same ``<svg>`` has no initial hidden state.
- ``stroke_visible_before_draw``: a delayed ``strokeDashoffset`` / ``drawSVG`` draw-on tween starts after time 0 on an
  SVG stroke that is never hidden initially (or uses ``immediateRender: false`` without an initial hidden state).
- ``round_linecap_stray_dot``: a delayed ``strokeDashoffset`` draw-on path uses ``stroke-linecap: round`` without
  initial ``opacity: 0`` or ``visibility: hidden``, so Chromium paints a stray dot at the path origin before draw time.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field

import stroke_visibility_dom as dom
import stroke_visibility_js as js
import stroke_visibility_rules as sv_rules

PARTIAL_SELECTOR_HIDE_CODE = sv_rules.PARTIAL_SELECTOR_HIDE_CODE
UNHIDDEN_SVG_STROKE_CODE = sv_rules.UNHIDDEN_SVG_STROKE_CODE
STROKE_VISIBLE_BEFORE_DRAW_CODE = sv_rules.STROKE_VISIBLE_BEFORE_DRAW_CODE
ROUND_LINECAP_STRAY_DOT_CODE = sv_rules.ROUND_LINECAP_STRAY_DOT_CODE

_MIN_MATCHED_SIBLINGS = 2
_MIN_QUOTED_LEN = 2
_MIN_GSAP_ARGS = 2
_FROM_TO_MIN_ARGS = 3
_FROM_TO_POS_ARGS = 4
_TWEEN_POS_ARGS = 3


@dataclass(frozen=True)
class _GsapCall:
    callee: str
    method: str
    target_expr: str
    nodes: list[dom.DomNode]
    p1: dict[str, str]
    p2: dict[str, str]
    pos: str | None


@dataclass
class _ScriptAnalyzer:
    scope: dom.DomNode
    rules: list[dom.CompiledRule]
    code: str
    constants: dict[str, float] = field(default_factory=dict)
    str_constants: dict[str, str] = field(default_factory=dict)
    root_scopes: dict[str, dom.DomNode] = field(default_factory=dict)
    helpers: dict[str, tuple[str, dom.DomNode]] = field(default_factory=dict)
    local_fn_effects: js.LocalFnMap = field(default_factory=dict)
    local_fn_names: set[str] = field(default_factory=set)
    shadow_spans: list[tuple[int, int, frozenset[str]]] = field(default_factory=list)
    singular_vars: dict[str, tuple[str, list[dom.DomNode], dom.DomNode]] = field(default_factory=dict)
    plural_vars: dict[str, tuple[str, list[dom.DomNode]]] = field(default_factory=dict)
    own_styles: dict[int, dict[str, str]] = field(default_factory=dict)
    node_styles: dict[int, dict[str, str]] = field(default_factory=dict)
    css_hidden: set[int] = field(default_factory=set)
    css_box_hidden: set[int] = field(default_factory=set)
    js_hidden: set[int] = field(default_factory=set)
    js_box_hidden: set[int] = field(default_factory=set)
    js_animated: set[int] = field(default_factory=set)
    js_stroke_drawn: set[int] = field(default_factory=set)
    unresolved_helper_targets: set[int] = field(default_factory=set)
    delayed_stroke_draws: list[tuple[dom.DomNode, str, bool]] = field(default_factory=list)
    delayed_dashoffset_draws: list[tuple[dom.DomNode, str]] = field(default_factory=list)
    singular_used_for_vis: set[str] = field(default_factory=set)
    inline_singular_vis: list[tuple[str, list[dom.DomNode]]] = field(default_factory=list)

    def style_of(self, node: dom.DomNode) -> dict[str, str]:
        st = self.node_styles.get(node.index)
        if st is None:
            st = dom.node_style(node, self.rules, self.own_styles)
            self.node_styles[node.index] = st
        return st

    def _is_shadowed(self, var: str, offset: int) -> bool:
        return any(start <= offset < end and var in names for start, end, names in self.shadow_spans)

    def _by_id(self, raw_id: str) -> list[dom.DomNode]:
        target_id = js.unquote(raw_id)
        return [n for n in self.scope.walk() if n.id == target_id and n.tag not in dom.SKIPPED_DOM_TAGS]

    def _bind_helpers(self) -> None:
        for m in js.HELPER_BIND_RE.finditer(self.code):
            if m.group(3) in self.root_scopes:
                self.helpers[m.group(1)] = (m.group(4), self.root_scopes[m.group(3)])
        for m in js.ES5_HELPER_BIND_RE.finditer(self.code):
            name = m.group(1) or m.group(2)
            if name and m.group(4) in self.root_scopes:
                self.helpers[name] = (m.group(5), self.root_scopes[m.group(4)])

    def _bind_queries(self) -> None:
        self.constants = {m.group(1): float(m.group(2)) for m in js.NUM_CONST_RE.finditer(self.code)}
        self.str_constants = {m.group(1): js.unquote(m.group(2)) for m in js.STR_CONST_RE.finditer(self.code)}
        self.root_scopes = {"document": self.scope}
        for m in js.ROOT_BIND_RE.finditer(self.code):
            arg = m.group(2)
            if "data-composition-id" in self.str_constants.get(arg, arg):
                self.root_scopes[m.group(1)] = self.scope
        for m in js.VAR_BY_ID_RE.finditer(self.code):
            nodes = self._by_id(m.group(2))
            if nodes:
                self.singular_vars[m.group(1)] = (f"#{js.unquote(m.group(2))}", nodes, self.scope)
                if len(nodes) == 1:
                    self.root_scopes[m.group(1)] = nodes[0]
        self._bind_helpers()
        for _ in range(3):
            self._bind_var_pass()
        self._bind_local_functions()
        for node in self.scope.walk():
            if node.tag in dom.SKIPPED_DOM_TAGS:
                continue
            st = self.style_of(node)
            if dom.is_css_box_hidden(st):
                self.css_box_hidden.add(node.index)
                self.css_hidden.add(node.index)
            elif dom.is_css_hidden(st):
                self.css_hidden.add(node.index)

    def _bind_var_pass(self) -> None:
        for m in js.VAR_QUERY_RE.finditer(self.code):
            if m.group(2) in self.root_scopes:
                self._record_var(m.group(1), m.group(3), js.unquote(m.group(4)), self.root_scopes[m.group(2)])
        for m in js.VAR_BY_ID_QUERY_RE.finditer(self.code):
            nodes = self._by_id(m.group(2))
            if len(nodes) == 1:
                self._record_var(m.group(1), m.group(3), js.unquote(m.group(4)), nodes[0])
        for m in js.VAR_HELPER_RE.finditer(self.code):
            if m.group(2) in self.helpers:
                method, q_scope = self.helpers[m.group(2)]
                self._record_var(m.group(1), method, js.unquote(m.group(3)), q_scope)
        for m in js.VAR_ARRAY_RE.finditer(self.code):
            inner, _ = js.extract_balanced(self.code, m.end() - 1, "[", "]")
            resolved_nodes = [n for item in js.split_top_level(inner) for n in self._eval_target(item)[0]]
            if resolved_nodes:
                self.plural_vars[m.group(1)] = (f"[{inner}]", resolved_nodes)

    def _extract_local_functions(self) -> list[tuple[str, list[str], str, int, int]]:
        out: list[tuple[str, list[str], str, int, int]] = []
        for m in js.FUNC_DECL_RE.finditer(self.code):
            if m.group(1) not in self.helpers:
                body, close_idx = js.extract_balanced(self.code, m.end() - 1, "{", "}")
                out.append((m.group(1), js.parse_param_names(m.group(2)), body, m.end(), close_idx))
        for m in js.ARROW_FN_DECL_RE.finditer(self.code):
            name = m.group(1)
            if name in self.helpers:
                continue
            raw_p = m.group(2) if m.group(2) is not None else (m.group(3) or "")
            params = js.parse_param_names(raw_p)
            rest = m.end()
            if rest < len(self.code) and self.code[rest] == "{":
                body, close_idx = js.extract_balanced(self.code, rest, "{", "}")
                out.append((name, params, body, rest + 1, close_idx))
            else:
                end = js.find_expr_end(self.code, rest)
                out.append((name, params, self.code[rest:end], rest, end))
        return out

    def _bind_local_functions(self) -> None:
        extracted = self._extract_local_functions()
        for name, params, body, start, end in extracted:
            self.local_fn_names.add(name)
            names = frozenset(params) | frozenset(js.LOCAL_VAR_RE.findall(body))
            if names:
                self.shadow_spans.append((start, end, names))
            self.local_fn_effects[name] = [js.body_effects(p, body)[0] for p in params]
        for name, params, body, _s, _e in extracted:
            self.local_fn_effects[name] = [js.body_effects(p, body, local_fns=self.local_fn_effects)[0] for p in params]

    def _record_var(self, var: str, method: str, sel: str, q_scope: dom.DomNode) -> None:
        if "${" in sel:
            return
        if method == "getElementById":
            nodes = self._by_id(sel)
            if nodes:
                self.singular_vars[var] = (f"#{sel}", nodes, q_scope)
                if len(nodes) == 1:
                    self.root_scopes[var] = nodes[0]
            return
        matched = dom.query_all(q_scope, sel)
        if matched is None:
            return
        if method == "querySelector":
            self.singular_vars[var] = (sel, matched, q_scope)
            if len(matched) == 1:
                self.root_scopes[var] = matched[0]
        else:
            self.plural_vars[var] = (sel, matched)

    def _resolve_inline_query(self, s: str) -> tuple[str, str, list[dom.DomNode]] | None:
        by_id_m = js.INLINE_BY_ID_QUERY_RE.fullmatch(s)
        if by_id_m:
            parents = self._by_id(by_id_m.group(1))
            sel = js.unquote(by_id_m.group(3))
            if len(parents) == 1 and "${" not in sel:
                return by_id_m.group(2), sel, dom.query_all(parents[0], sel) or []
        m = js.INLINE_QUERY_RE.fullmatch(s)
        if m and m.group(1) in self.root_scopes and "${" not in (sel := js.unquote(m.group(3))):
            return m.group(2), sel, dom.query_all(self.root_scopes[m.group(1)], sel) or []
        hm = js.INLINE_HELPER_RE.fullmatch(s)
        if hm and hm.group(1) in self.helpers and "${" not in (sel := js.unquote(hm.group(2))):
            kind, q_scope = self.helpers[hm.group(1)]
            if kind == "getElementById":
                return "querySelector", f"#{sel}", self._by_id(sel)
            return kind, sel, dom.query_all(q_scope, sel) or []
        return None

    def _eval_scalar_target(self, s: str) -> list[dom.DomNode]:
        if len(s) >= _MIN_QUOTED_LEN and s[0] in ("'", '"', "`") and s[-1] == s[0]:
            return dom.query_all(self.scope, s[1:-1]) or []
        if s in self.plural_vars:
            return list(self.plural_vars[s][1])
        idx_m = js.INDEX_EXPR_RE.match(s)
        if idx_m and idx_m.group(1) in self.plural_vars:
            matched = self.plural_vars[idx_m.group(1)][1]
            idx = int(idx_m.group(2))
            return [matched[idx]] if idx < len(matched) else []
        inline = self._resolve_inline_query(s)
        if inline is not None:
            method, _, matched = inline
            return matched[:1] if method == "querySelector" else matched
        return []

    def _eval_target(self, expr: str) -> tuple[list[dom.DomNode], list[str]]:
        s = expr.strip()
        if s.startswith("..."):
            s = s[3:].strip()
        if s.startswith("[") and s.endswith("]"):
            nodes: list[dom.DomNode] = []
            used: list[str] = []
            for item in js.split_top_level(s[1:-1]):
                n, u = self._eval_target(item)
                nodes.extend(n)
                used.extend(u)
            return nodes, used
        if s in self.singular_vars:
            return self.singular_vars[s][1][:1], [s]
        return self._eval_scalar_target(s), []

    def _apply_effects(self, nodes: list[dom.DomNode], effects: js.EffectFlags) -> None:
        hides, hides_or_reveals, draws, box_hides = effects
        for n in nodes:
            if hides:
                self.js_hidden.add(n.index)
            if box_hides:
                self.js_box_hidden.add(n.index)
            if hides_or_reveals:
                self.js_animated.add(n.index)
            if draws:
                self.js_stroke_drawn.add(n.index)

    def _mark_target(self, item: str, effects: js.EffectFlags, *, unresolved_fn: bool = False) -> None:
        nodes, used_s = self._eval_target(item)
        if unresolved_fn:
            self.unresolved_helper_targets.update(n.index for n in nodes)
        if any(effects):
            if effects[1]:
                self.singular_used_for_vis.update(used_s)
            self._apply_effects(nodes, effects)

    def _foreach_effects(self, paren_idx: int) -> tuple[js.EffectFlags | None, bool]:
        cb = js.foreach_callback(self.code, paren_idx)
        if cb is not None:
            param, body, b_start, b_end, names = cb
            self.shadow_spans.append((b_start, b_end, names))
            return js.body_effects(param, body, local_fns=self.local_fn_effects)
        inner, _ = js.extract_balanced(self.code, paren_idx, "(", ")")
        fn = inner.strip()
        if fn in self.local_fn_names:
            pe = self.local_fn_effects.get(fn, [])
            if pe and any(pe[0]):
                return pe[0], False
            if not any(any(x) for x in pe):
                return None, True
        return None, False

    def _for_of_effects(self, param: str, brace_idx: int) -> tuple[js.EffectFlags, bool]:
        body, close_idx = js.extract_balanced(self.code, brace_idx, "{", "}")
        self.shadow_spans.append(
            (brace_idx + 1, close_idx, frozenset({param}) | frozenset(js.LOCAL_VAR_RE.findall(body)))
        )
        return js.body_effects(param, body, local_fns=self.local_fn_effects)

    def _scan_loops(self) -> None:
        for inner, paren_idx in js.iter_array_foreach(self.code):
            effects, unresolved = self._foreach_effects(paren_idx)
            if effects is not None or unresolved:
                for item in js.split_top_level(inner):
                    self._mark_target(item, effects or js.NO_EFFECTS, unresolved_fn=unresolved)
        for param, inner, brace_idx in js.iter_for_of_array(self.code):
            effects, unresolved = self._for_of_effects(param, brace_idx)
            for item in js.split_top_level(inner):
                self._mark_target(item, effects, unresolved_fn=unresolved)
        self._scan_collection_loops()
        self._scan_inline_query_loops()

    def _scan_collection_loops(self) -> None:
        for m in js.VAR_FOREACH_RE.finditer(self.code):
            var = m.group(1)
            if var not in self.plural_vars:
                continue
            effects, unresolved = self._foreach_effects(m.end() - 1)
            if effects is not None or unresolved:
                self._mark_target(var, effects or js.NO_EFFECTS, unresolved_fn=unresolved)
        for m in js.FOR_OF_VAR_RE.finditer(self.code):
            param, var = m.group(1), m.group(2)
            if var in self.plural_vars:
                effects, unresolved = self._for_of_effects(param, m.end() - 1)
                self._mark_target(var, effects, unresolved_fn=unresolved)
        for m in js.CLASSIC_FOR_VAR_RE.finditer(self.code):
            idx_var, var = m.group(1), m.group(2)
            brace_idx = self.code.find("{", m.end()) if var in self.plural_vars else -1
            if brace_idx < 0:
                continue
            body, close_idx = js.extract_balanced(self.code, brace_idx, "{", "}")
            self.shadow_spans.append((brace_idx + 1, close_idx, frozenset(js.LOCAL_VAR_RE.findall(body))))
            alias_m = re.search(
                r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                + re.escape(var)
                + r"\s*\[\s*"
                + re.escape(idx_var)
                + r"\s*\]",
                body,
            )
            normalized = body.replace(f"{var}[{idx_var}]", "__elem__")
            effects, unresolved = js.body_effects(
                alias_m.group(1) if alias_m else "__elem__", normalized, local_fns=self.local_fn_effects
            )
            self._mark_target(var, effects, unresolved_fn=unresolved)

    def _apply_loop_nodes(self, nodes: list[dom.DomNode], effects: js.EffectFlags | None, *, unresolved: bool) -> None:
        if unresolved:
            self.unresolved_helper_targets.update(n.index for n in nodes)
        if effects is not None and any(effects):
            self._apply_effects(nodes, effects)

    def _scan_inline_query_loops(self) -> None:
        for m in js.QUERY_FOREACH_RE.finditer(self.code):
            recv, sel = m.group(1), js.unquote(m.group(2))
            if recv in self.root_scopes and "${" not in sel:
                effects, unresolved = self._foreach_effects(m.end() - 1)
                self._apply_loop_nodes(dom.query_all(self.root_scopes[recv], sel) or [], effects, unresolved=unresolved)
        for m in js.HELPER_FOREACH_RE.finditer(self.code):
            helper, sel = m.group(1), js.unquote(m.group(2))
            if helper in self.helpers and self.helpers[helper][0] == "querySelectorAll" and "${" not in sel:
                effects, unresolved = self._foreach_effects(m.end() - 1)
                self._apply_loop_nodes(
                    dom.query_all(self.helpers[helper][1], sel) or [], effects, unresolved=unresolved
                )
        for m in js.FOR_OF_QUERY_RE.finditer(self.code):
            param, recv, sel = m.group(1), m.group(2), js.unquote(m.group(3))
            if recv in self.root_scopes and "${" not in sel:
                effects, unresolved = self._for_of_effects(param, m.end() - 1)
                self._apply_loop_nodes(dom.query_all(self.root_scopes[recv], sel) or [], effects, unresolved=unresolved)
        for m in js.FOR_OF_HELPER_RE.finditer(self.code):
            param, helper, sel = m.group(1), m.group(2), js.unquote(m.group(3))
            if helper in self.helpers and self.helpers[helper][0] == "querySelectorAll" and "${" not in sel:
                effects, unresolved = self._for_of_effects(param, m.end() - 1)
                self._apply_loop_nodes(
                    dom.query_all(self.helpers[helper][1], sel) or [], effects, unresolved=unresolved
                )

    def _scan_local_fn_calls(self) -> None:
        for name in self.local_fn_names:
            param_effects = self.local_fn_effects.get(name, [])
            has_any = any(any(pe) for pe in param_effects)
            for m in re.finditer(r"(?<![.\w$])" + re.escape(name) + r"\s*\(", self.code):
                if re.search(r"\bfunction\s+$", self.code[max(0, m.start() - 12) : m.start()]):
                    continue
                arg_str, _ = js.extract_balanced(self.code, m.end() - 1, "(", ")")
                for idx, raw_arg in enumerate(js.split_top_level(arg_str)):
                    target_expr = raw_arg.strip()
                    if js.IDENT_RE.match(target_expr) and self._is_shadowed(target_expr, m.start()):
                        continue
                    eff = param_effects[idx] if idx < len(param_effects) else js.NO_EFFECTS
                    if any(eff):
                        self._mark_target(target_expr, eff)
                    elif not has_any:
                        self._mark_target(target_expr, js.NO_EFFECTS, unresolved_fn=True)

    def _scan_direct_writes(self) -> None:
        for m in js.STYLE_ASSIGN_RE.finditer(self.code):
            if not self._is_shadowed(m.group(1), m.start()):
                p, v = m.group(2), m.group(3).strip()
                self._record_direct_write(
                    m.group(1), (js.style_write_hides(p, v), True, False, js.style_write_box_hides(p, v))
                )
        for m in js.SET_PROP_RE.finditer(self.code):
            if not self._is_shadowed(m.group(1), m.start()):
                p, v = js.unquote(m.group(2)), m.group(3).strip()
                self._record_direct_write(
                    m.group(1), (js.style_write_hides(p, v), True, False, js.style_write_box_hides(p, v))
                )
        for m in js.SET_ATTR_RE.finditer(self.code):
            if not self._is_shadowed(m.group(1), m.start()):
                p, v = m.group(3), m.group(4).strip()
                self._record_direct_write(
                    m.group(1), (js.style_write_hides(p, v), True, False, js.style_write_box_hides(p, v))
                )
        for m in js.OBJ_ASSIGN_STYLE_RE.finditer(self.code):
            if not self._is_shadowed(m.group(1), m.start()):
                inner, _ = js.extract_balanced(self.code, m.end() - 1, "{", "}")
                props = js.parse_js_object_props("{" + inner + "}")
                self._record_direct_write(
                    m.group(1), (js.props_hide(props), js.props_hide_or_reveal(props), False, js.props_box_hide(props))
                )
        for m in js.CSS_TEXT_RE.finditer(self.code):
            if not self._is_shadowed(m.group(1), m.start()):
                self._record_direct_write(m.group(1), js.css_text_effects(m.group(2)))

    def _record_direct_write(self, var: str, effects: js.EffectFlags) -> None:
        if not any(effects):
            return
        if var in self.singular_vars:
            if effects[1]:
                self.singular_used_for_vis.add(var)
            nodes = self.singular_vars[var][1][:1]
        elif var in self.plural_vars:
            nodes = self.plural_vars[var][1]
        else:
            return
        self._apply_effects(nodes, effects)

    def _scan_gsap_calls(self) -> None:
        for callee, method, arg_str, offset in js.iter_gsap_calls(self.code):
            args = js.split_top_level(arg_str)
            if len(args) < _MIN_GSAP_ARGS or (method == "fromTo" and len(args) < _FROM_TO_MIN_ARGS):
                continue
            target_expr = args[0].strip()
            if js.IDENT_RE.match(target_expr) and self._is_shadowed(target_expr, offset):
                continue
            nodes, used_s = self._eval_target(target_expr)
            p1 = js.parse_js_object_props(args[1])
            p2 = js.parse_js_object_props(args[2]) if method == "fromTo" else {}
            pos = (
                args[3]
                if method == "fromTo" and len(args) >= _FROM_TO_POS_ARGS
                else (args[2] if method != "fromTo" and len(args) >= _TWEEN_POS_ARGS else None)
            )
            if js.props_hide_or_reveal(p1) or js.props_hide_or_reveal(p2):
                self.singular_used_for_vis.update(used_s)
                inline = self._resolve_inline_query(target_expr)
                if inline is not None and inline[0] == "querySelector" and len(inline[2]) >= _MIN_MATCHED_SIBLINGS:
                    self.inline_singular_vis.append((inline[1], inline[2]))
                self._apply_effects(nodes, (False, True, False, False))
            self._record_gsap_timing(_GsapCall(callee, method, target_expr, nodes, p1, p2, pos))

    def _record_gsap_timing(self, call: _GsapCall) -> None:
        imm_false = (
            call.p1.get("immediateRender", "").lower() == "false"
            or call.p2.get("immediateRender", "").lower() == "false"
        )
        delayed = (
            js.is_delayed_pos(call.pos, self.constants)
            or js.is_delayed_pos(call.p1.get("delay"), self.constants)
            or js.is_delayed_pos(call.p2.get("delay"), self.constants)
        )
        hides = False
        box_hides = False
        if call.method == "set":
            at_start = call.callee == "gsap" or call.pos is None or not delayed
            hides = at_start and js.props_hide(call.p1)
            box_hides = at_start and js.props_box_hide(call.p1)
        elif call.method in ("from", "fromTo"):
            hides = (not imm_false) and js.props_hide(call.p1)
            box_hides = (not imm_false) and js.props_box_hide(call.p1)
        draws = js.call_draws_stroke(call.method, call.p1, call.p2)
        self._apply_effects(call.nodes, (hides, False, draws, box_hides))
        if draws and delayed and (call.method == "to" or imm_false):
            for n in call.nodes:
                self.delayed_stroke_draws.append((n, call.target_expr, imm_false))
        if delayed and js.call_draws_dashoffset(call.method, call.p1, call.p2):
            for n in call.nodes:
                self.delayed_dashoffset_draws.append((n, call.target_expr))

    def run(self) -> list[sv_rules.Finding]:
        self._bind_queries()
        self._scan_loops()
        self._scan_local_fn_calls()
        self._scan_direct_writes()
        self._scan_gsap_calls()
        state = sv_rules.AnalysisState(
            scope=self.scope,
            style_of=self.style_of,
            initially_hidden=self.css_hidden | self.js_hidden,
            box_hidden=self.css_box_hidden | self.js_box_hidden,
            js_hidden=self.js_hidden,
            js_animated=self.js_animated,
            js_stroke_drawn=self.js_stroke_drawn,
            unresolved_helper_targets=self.unresolved_helper_targets,
            singular_vars=self.singular_vars,
            singular_used_for_vis=self.singular_used_for_vis,
            inline_singular_vis=self.inline_singular_vis,
            delayed_stroke_draws=self.delayed_stroke_draws,
            delayed_dashoffset_draws=self.delayed_dashoffset_draws,
        )
        return sv_rules.evaluate_findings(state)


def check_html(source: str) -> list[dict[str, object]]:
    """Return pre-render visibility leak findings for a single composition HTML document."""
    if not source or (
        "querySelector" not in source
        and "getElementById" not in source
        and "strokeDashoffset" not in source
        and "stroke-dashoffset" not in source
        and "drawSVG" not in source
        and "gsap" not in source
    ):
        return []
    builder = dom.DomBuilder()
    with contextlib.suppress(Exception):
        builder.feed(source)
        builder.close()
    if not builder.scripts:
        return []
    scope = builder.template_root
    if scope is None:
        comp_roots = [n for n in builder.root.walk() if "data-composition-id" in n.attrs]
        scope = comp_roots[0] if comp_roots else builder.root
    rules = dom.css_rules(builder.styles)
    return [
        {
            "code": finding.code,
            "element": finding.element,
            **finding.details,
            "message": f"{finding.message} {finding.repair_hint}",
        }
        for script in builder.scripts
        for finding in _ScriptAnalyzer(scope, rules, js.strip_js_comments(script)).run()
    ]
