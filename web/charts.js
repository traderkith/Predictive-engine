/* Tiny dependency-free SVG charts. */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs = {}) => {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    return n;
  };
  const fmt = (v) => Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1) + "M" : Math.abs(v) >= 1e4 ? (v / 1e3).toFixed(Math.abs(v) >= 1e5 ? 0 : 1) + "k" : Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1);

  /**
   * lineChart(container, series, opts)
   * series: [{ points: [[x, y], ...], color, label, area, dash }]
   * x can be epoch seconds, a "YYYY-MM-DD" string, or a number.
   */
  function lineChart(container, series, opts = {}) {
    const W = container.clientWidth || 500, H = opts.height || 180;
    const pad = { l: 46, r: 10, t: 10, b: 22 };
    const toX = (x) => typeof x === "string" ? Date.parse(x) / 1000 : x;
    const all = series.flatMap((s) => s.points.map((p) => [toX(p[0]), p[1]])).filter((p) => p[1] != null);
    container.innerHTML = "";
    if (!all.length) { container.innerHTML = '<div class="empty">No data yet</div>'; return; }
    let [x0, x1] = [Math.min(...all.map((p) => p[0])), Math.max(...all.map((p) => p[0]))];
    let [y0, y1] = [Math.min(...all.map((p) => p[1])), Math.max(...all.map((p) => p[1]))];
    if (opts.zero) { y0 = Math.min(0, y0); y1 = Math.max(0, y1); }
    if (y0 === y1) { y0 -= 1; y1 += 1; }
    const yr = (y1 - y0) * 0.08; y0 -= yr; y1 += yr;
    if (x0 === x1) x1 = x0 + 1;
    const sx = (x) => pad.l + ((x - x0) / (x1 - x0)) * (W - pad.l - pad.r);
    const sy = (y) => H - pad.b - ((y - y0) / (y1 - y0)) * (H - pad.t - pad.b);
    const svg = el("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, height: H });
    const g = el("g", { class: "grid" });
    for (let i = 0; i <= 4; i++) {
      const y = y0 + ((y1 - y0) * i) / 4;
      g.appendChild(el("line", { x1: pad.l, x2: W - pad.r, y1: sy(y), y2: sy(y) }));
      const t = el("text", { x: pad.l - 6, y: sy(y) + 3, "text-anchor": "end" });
      t.textContent = opts.yfmt ? opts.yfmt(y) : fmt(y);
      g.appendChild(t);
    }
    const ticks = 4;
    for (let i = 0; i <= ticks; i++) {
      const x = x0 + ((x1 - x0) * i) / ticks;
      const d = new Date(x * 1000);
      const t = el("text", { x: sx(x), y: H - 6, "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" });
      t.textContent = opts.xfmt ? opts.xfmt(d) : (x1 - x0 < 3 * 86400 ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString([], { month: "short", year: "2-digit" }));
      g.appendChild(t);
    }
    svg.appendChild(g);
    if (opts.zero && y0 < 0 && y1 > 0) svg.appendChild(el("line", { x1: pad.l, x2: W - pad.r, y1: sy(0), y2: sy(0), stroke: "#5b6b80", "stroke-dasharray": "3 3" }));
    for (const s of series) {
      const pts = s.points.filter((p) => p[1] != null).map((p) => [sx(toX(p[0])), sy(p[1])]);
      if (!pts.length) continue;
      const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1)).join("");
      if (s.area) {
        svg.appendChild(el("path", { d: d + `L${pts[pts.length - 1][0]},${sy(Math.max(y0, 0))}L${pts[0][0]},${sy(Math.max(y0, 0))}Z`, fill: s.color, opacity: 0.12 }));
      }
      svg.appendChild(el("path", { d, fill: "none", stroke: s.color, "stroke-width": s.width || 1.6, "stroke-dasharray": s.dash || "" }));
    }
    if (opts.band) { // [{y, color, label}]
      for (const b of opts.band) svg.appendChild(el("line", { x1: pad.l, x2: W - pad.r, y1: sy(b.y), y2: sy(b.y), stroke: b.color, "stroke-dasharray": "4 3", opacity: 0.8 }));
    }
    container.appendChild(svg);
  }

  function sparkline(values, color = "#4cc2ff", w = 90, h = 24) {
    const v = values.filter((x) => x != null);
    if (v.length < 2) return "";
    const lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1;
    const d = v.map((y, i) => `${i ? "L" : "M"}${((i / (v.length - 1)) * w).toFixed(1)},${(h - 2 - ((y - lo) / r) * (h - 4)).toFixed(1)}`).join("");
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><path d="${d}" fill="none" stroke="${color}" stroke-width="1.4"/></svg>`;
  }

  window.Charts = { lineChart, sparkline };
})();
