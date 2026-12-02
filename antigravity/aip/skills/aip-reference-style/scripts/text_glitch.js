// Text glitch for a composition's own text: slice (horizontal strips sliding sideways), RGB split (two coloured
// copies offset to either side) and shatter (the word breaking into pieces that fly apart). Paste this function
// into the composition's <script>, before the timeline is built, and call it once per word:
//
//   textGlitch(tl, root.querySelector(".over"), { at: 0.2, dur: 0.8, slices: 7, shift: 40,
//              rgb: 10, colors: ["#ff1e2d", "#ffffff"], shatter: 1.0, pieces: 14 });
//
// The element is absolutely positioned and already on screen (or set visible by the timeline) when the glitch
// starts. Strip offsets change every frame from a seeded generator, so every render and every seek draw the same
// frames. Take every number from the reference: how many strips it cuts the word into, how far they slide (px at
// 1080 wide), how far its coloured copies sit from the word and in which colours, when it starts, how long it runs
// and when it breaks apart.
function textGlitch(tl, el, o) {
  const fps = o.fps || 30, at = o.at || 0, dur = o.dur || 0.6, slices = o.slices || 6, shift = o.shift || 30;
  const rate = o.rate == null ? 0.45 : o.rate;  // share of strips that slide on a glitching frame
  let s = (o.seed || 7) >>> 0;
  const rand = () => {  // mulberry32
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const host = el.parentNode;
  const copy = (clip, extra) => {
    const c = el.cloneNode(true);
    c.removeAttribute("data-hook-role");
    c.setAttribute("aria-hidden", "true");
    c.style.clipPath = clip;
    c.style.visibility = "hidden";
    Object.assign(c.style, extra || {});
    host.insertBefore(c, el.nextSibling);
    return c;
  };
  const end = at + dur;
  const steps = Math.max(1, Math.round(dur * fps));
  const colors = o.colors || [];
  const rgb = o.rgb || 0;
  const tints = rgb ? colors.slice(0, 2).map((col, k) => copy("none", {
    color: col, textShadow: "none", mixBlendMode: o.blend || "screen", webkitTextFillColor: col })) : [];
  const strips = [];
  for (let k = 0; k < slices; k++) {
    const top = (100 * k) / slices, bottom = 100 - (100 * (k + 1)) / slices;
    strips.push(copy(`inset(${top.toFixed(3)}% -50% ${bottom.toFixed(3)}% -50%)`));
  }
  tl.set(el, { visibility: "hidden" }, at);
  tl.set([...strips, ...tints], { visibility: "visible", x: 0 }, at);
  for (let f = 0; f < steps; f++) {
    const t = at + f / fps;
    const on = rand() < (o.density == null ? 0.7 : o.density);  // a frame that glitches
    strips.forEach((st) => tl.set(st, { x: on && rand() < rate ? Math.round((rand() * 2 - 1) * shift) : 0 }, t));
    tints.forEach((tn, k) => tl.set(tn, { x: on ? (k ? -1 : 1) * Math.round(rgb * (0.5 + rand())) : 0,
                                         opacity: on ? 1 : 0 }, t));
  }
  if (o.shatter == null) {
    tl.set([...strips, ...tints], { visibility: "hidden" }, end);
    tl.set(el, { visibility: "visible" }, end);
    return;
  }
  if (o.shatter > end) tl.set([...strips, ...tints], { x: 0, opacity: (i) => (i < strips.length ? 1 : 0) }, end);
  // shatter: pieces cut from a jittered grid, each flying out from the word's centre with a spin
  const n = o.pieces || 12, cols = Math.ceil(Math.sqrt(n * 2)), rows = Math.ceil(n / cols);
  const fly = o.fly || 260, spin = o.spin == null ? 120 : o.spin, sd = o.shatterDur || 0.6;
  const pieces = [];
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const j = () => (rand() - 0.5) * (60 / cols);
      const x0 = (100 * c) / cols, x1 = (100 * (c + 1)) / cols, y0 = (100 * r) / rows, y1 = (100 * (r + 1)) / rows;
      const pts = [[x0 + j(), y0], [x1 + j(), y0], [x1 + j(), y1], [x0 + j(), y1]];
      const p = copy(`polygon(${pts.map(([a, b]) => `${a.toFixed(2)}% ${b.toFixed(2)}%`).join(",")})`);
      const cx = (x0 + x1) / 2 - 50, cy = (y0 + y1) / 2 - 50, len = Math.hypot(cx, cy) || 1;
      pieces.push([p, cx / len, cy / len]);
    }
  }
  tl.set([...strips, ...tints], { visibility: "hidden" }, o.shatter);
  tl.set(el, { visibility: "hidden" }, o.shatter);
  pieces.forEach(([p, dx, dy]) => {
    const d = fly * (0.5 + rand());
    tl.set(p, { visibility: "visible", x: 0, y: 0, rotation: 0, opacity: 1 }, o.shatter);
    tl.to(p, { x: dx * d, y: dy * d + (o.fall || 0), rotation: (rand() * 2 - 1) * spin, opacity: o.fade === false ? 1 : 0,
               duration: sd, ease: "power2.out", immediateRender: false }, o.shatter);
  });
}
