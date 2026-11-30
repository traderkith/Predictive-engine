/* Oil geopolitics portal: front end. Plain JavaScript, no build step. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 2) => (v == null || isNaN(v) ? "–" : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }));
  const int = (v) => (v == null ? "–" : Math.round(v).toLocaleString());
  const signed = (v, d = 1, unit = "") => (v == null ? "–" : (v > 0 ? "+" : "") + num(v, d) + unit);
  const cls = (v) => (v == null ? "" : v > 0 ? "up" : v < 0 ? "down" : "");
  const COLORS = { red: "#ff4d4f", orange: "#ffa940", green: "#52c41a", unknown: "#8b9bb0" };
  const ago = (ts) => {
    if (!ts) return "never";
    const s = Date.now() / 1000 - ts;
    if (s < 90) return "just now";
    if (s < 3600) return Math.round(s / 60) + " min ago";
    if (s < 86400 * 2) return Math.round(s / 3600) + " h ago";
    return Math.round(s / 86400) + " days ago";
  };
  const dtLocal = (ts) => new Date(ts * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const api = async (path) => {
    const r = await fetch(path);
    if (!r.ok) throw new Error(path + " " + r.status);
    return r.json();
  };
  const srcLine = (p) => `<div class="srcline">${esc(p.source || "")}${p.latency ? " · " + esc(p.latency) : ""} · updated ${ago(p.updated)}${p.error ? ` · <span class="down">last refresh failed: ${esc(p.error)}</span>` : ""}</div>`;
  const levelPill = (l) => `<span class="pill ${l}">${l === "unknown" ? "NO DATA" : l.toUpperCase()}</span>`;

  /* ---------------- clock ---------------- */
  function tickClock() {
    const d = new Date();
    $("#clock").textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    $("#clock-utc").textContent = "UTC " + d.toISOString().slice(11, 16) + " · " + Intl.DateTimeFormat().resolvedOptions().timeZone;
  }
  setInterval(tickClock, 1000); tickClock();

  /* ---------------- tabs ---------------- */
  const renderers = {};
  let current = "map";
  $$("#tabs button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
  function show(view) {
    current = view;
    $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === "v-" + view));
    if (view === "map" && map) setTimeout(() => map.resize(), 50);
    renderers[view] && renderers[view]().catch((e) => console.error(view, e));
    history.replaceState(null, "", "#" + view);
  }

  /* ---------------- header: prices ---------------- */
  let prices = null;
  async function loadPrices() {
    try {
      const p = await api("/api/prices");
      prices = p.data;
      if (!prices) return;
      for (const k of ["brent", "wti"]) {
        const q = prices[k];
        if (!q) continue;
        $("#t-" + k).textContent = "$" + num(q.price);
        const c = $("#t-" + k + "-c");
        c.textContent = signed(q.change_pct, 2, "%") + " today";
        c.className = "sub " + cls(q.change_pct);
      }
      $("#t-spread").textContent = prices.spread != null ? "$" + num(prices.spread) : "–";
      $("#t-feed").textContent = (prices.brent && prices.brent.feed) || "";
    } catch (e) { console.warn(e); }
    try {
      const c = await api("/api/curve");
      const b = c.data && c.data.brent;
      if (b) {
        $("#t-curve").textContent = b.shape === "backwardation" ? "Backwardation" : "Contango";
        $("#t-curve").style.color = b.shape === "backwardation" ? "var(--orange)" : "var(--wti)";
        $("#t-curve-s").textContent = "M1–M6 " + signed(b.m1_m6, 2, " $");
      }
    } catch (e) { /* optional */ }
  }

  /* ---------------- alerts feed ---------------- */
  let alerts = [], feedFilter = "all";
  $$("#feed-filters button").forEach((b) => b.addEventListener("click", () => {
    feedFilter = b.dataset.f;
    $$("#feed-filters button").forEach((x) => x.classList.toggle("on", x === b));
    drawFeed();
  }));
  async function loadAlerts() {
    try {
      alerts = (await api("/api/alerts")).items;
      drawFeed();
      const day = Date.now() / 1000 - 86400;
      const recent = alerts.filter((a) => a.time >= day);
      const red = recent.filter((a) => a.level === "red").length, orange = recent.filter((a) => a.level === "orange").length;
      $("#t-risk").innerHTML = `<span class="pill red">${red} red</span><span class="pill orange">${orange} orange</span>`;
      const nred = recent.filter((a) => a.kind === "news" && a.level === "red").length;
      const c = $("#c-news"); c.hidden = !nred; c.textContent = nred;
    } catch (e) { console.warn(e); }
  }
  function brainNote(b) {
    if (!b || !b.length) return "";
    const r = b[0];
    return `<div class="book">From the books: <b>${esc(r.name)}</b> (${esc(r.book)}, ${esc(r.id)}). ${esc(r.effect || "")}</div>`;
  }
  function drawFeed() {
    const list = alerts.filter((a) => feedFilter === "all" || (feedFilter === "red" ? a.level === "red" : a.kind === feedFilter));
    $("#feed").innerHTML = list.length ? list.map((a, i) => `
      <div class="item ${a.level} ${a.lon != null ? "clickable" : ""}" data-i="${alerts.indexOf(a)}">
        <div class="t">${a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a>` : esc(a.title)}</div>
        <div class="m"><span>${esc(a.category)}</span><span>${ago(a.time)}</span>${a.publisher ? `<span>${esc(a.publisher)}</span>` : ""}<span class="bias ${a.bias}">${a.bias === "bullish" ? "▲ bullish oil" : a.bias === "bearish" ? "▼ bearish oil" : ""}</span></div>
        ${a.reason ? `<div class="why">${esc(a.reason)}</div>` : ""}
        ${brainNote(a.brain)}
      </div>`).join("") : '<div class="empty">No red or orange alerts right now. That is good news.</div>';
    $$("#feed .item.clickable").forEach((n) => n.addEventListener("click", (ev) => {
      if (ev.target.tagName === "A") return;
      const a = alerts[+n.dataset.i];
      if (map && a.lon != null) map.flyTo({ center: [a.lon, a.lat], zoom: 5, speed: 0.8 });
    }));
  }

  /* ---------------- map ---------------- */
  let map = null;
  const LAYERS = [
    { id: "lanes", label: "Tanker routes", color: "#2ec4b6", on: true, layers: ["lanes-glow", "lanes"] },
    { id: "pipelines", label: "Pipelines", color: "#b388eb", on: true, layers: ["pipelines"] },
    { id: "fields", label: "Oil fields", color: "#f5b041", on: true, layers: ["fields"] },
    { id: "terminals", label: "Export terminals and hubs", color: "#e6edf3", on: true, layers: ["terminals"] },
    { id: "straits", label: "Straits (traffic vs normal)", color: "#52c41a", on: true, layers: ["straits-halo", "straits", "straits-label"] },
    { id: "events", label: "Conflicts and strikes", color: "#ff4d4f", on: true, layers: ["events"] },
    { id: "sanctions", label: "Sanctions pressure", color: "#ff4d4f80", on: true, layers: ["sanctions-fill"] },
    { id: "ships", label: "Live tankers (coastal AIS)", color: "#4cc2ff", on: true, layers: ["ships"] },
  ];
  const counts = {};
  function drawLayerPanel() {
    $("#layers").innerHTML = LAYERS.map((l) => `
      <label class="layer"><input type="checkbox" data-l="${l.id}" ${l.on ? "checked" : ""}>
      <span class="sw" style="background:${l.color}"></span>${esc(l.label)}<span class="meta">${counts[l.id] ?? ""}</span></label>`).join("");
    $$("#layers input").forEach((c) => c.addEventListener("change", () => {
      const l = LAYERS.find((x) => x.id === c.dataset.l);
      l.on = c.checked;
      l.layers.forEach((id) => map.getLayer(id) && map.setLayoutProperty(id, "visibility", l.on ? "visible" : "none"));
    }));
  }
  const fc = (features) => ({ type: "FeatureCollection", features });
  const pt = (coord, props) => ({ type: "Feature", geometry: { type: "Point", coordinates: coord }, properties: props });
  const ln = (path, props) => ({ type: "Feature", geometry: { type: "LineString", coordinates: path }, properties: props });

  function initMap() {
    map = new maplibregl.Map({
      container: "map",
      style: "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json",
      center: [45, 27], zoom: 1.7, minZoom: 1, maxZoom: 12, attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
    map.on("style.load", async () => {
      try { map.setProjection({ type: "globe" }); } catch (e) { /* older browsers: flat map */ }
      const empty = fc([]);
      ["sanctions", "lanes", "pipelines", "fields", "terminals", "straits", "events", "ships"].forEach((s) => map.addSource(s, { type: "geojson", data: empty }));
      const before = map.getLayer("place_label_city") ? undefined : undefined;
      map.addLayer({ id: "sanctions-fill", type: "fill", source: "sanctions", paint: {
        "fill-color": ["match", ["get", "level"], "red", "#ff4d4f", "orange", "#ffa940", "#52c41a"], "fill-opacity": 0.16 } }, before);
      map.addLayer({ id: "lanes-glow", type: "line", source: "lanes", layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#2ec4b6", "line-opacity": 0.12, "line-width": ["interpolate", ["linear"], ["get", "mbd"], 1, 6, 14, 16], "line-blur": 4 } });
      map.addLayer({ id: "lanes", type: "line", source: "lanes", layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#2ec4b6", "line-opacity": 0.75, "line-width": ["interpolate", ["linear"], ["get", "mbd"], 1, 1, 14, 4] } });
      map.addLayer({ id: "pipelines", type: "line", source: "pipelines", layout: { "line-cap": "round" },
        paint: { "line-color": "#b388eb", "line-width": ["interpolate", ["linear"], ["get", "mbd"], 0.2, 1, 5, 3], "line-dasharray": [2, 1.5], "line-opacity": 0.9 } });
      map.addLayer({ id: "fields", type: "circle", source: "fields", paint: {
        "circle-color": ["match", ["get", "benchmark"], "brent", "#f5b041", "wti", "#5dade2", "#aab4c3"],
        "circle-radius": ["interpolate", ["linear"], ["get", "mbd"], 0.1, 4, 6, 13], "circle-opacity": 0.55,
        "circle-stroke-color": ["match", ["get", "benchmark"], "brent", "#f5b041", "wti", "#5dade2", "#aab4c3"], "circle-stroke-width": 1.2 } });
      map.addLayer({ id: "terminals", type: "circle", source: "terminals", paint: {
        "circle-color": "#0b0f14", "circle-radius": 3.5, "circle-stroke-color": "#e6edf3", "circle-stroke-width": 1.6 } });
      map.addLayer({ id: "events", type: "circle", source: "events", paint: {
        "circle-color": ["match", ["get", "level"], "red", "#ff4d4f", "orange", "#ffa940", "#52c41a"],
        "circle-radius": ["interpolate", ["linear"], ["get", "mentions"], 1, 3, 30, 8], "circle-opacity": 0.85,
        "circle-stroke-color": "#000", "circle-stroke-width": 0.6 } });
      map.addLayer({ id: "straits-halo", type: "circle", source: "straits", paint: {
        "circle-color": ["match", ["get", "alert"], "red", "#ff4d4f", "orange", "#ffa940", "green", "#52c41a", "#8b9bb0"],
        "circle-radius": ["interpolate", ["linear"], ["get", "oil_mbd"], 2, 16, 23, 34],
        "circle-opacity": ["match", ["get", "alert"], "red", 0.45, "orange", 0.35, 0.14], "circle-blur": 0.5 } });
      map.addLayer({ id: "straits", type: "circle", source: "straits", paint: {
        "circle-color": ["match", ["get", "level"], "red", "#ff4d4f", "orange", "#ffa940", "green", "#52c41a", "#8b9bb0"],
        "circle-radius": ["interpolate", ["linear"], ["get", "oil_mbd"], 2, 6, 23, 12], "circle-opacity": 0.9,
        "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 } });
      map.addLayer({ id: "straits-label", type: "symbol", source: "straits", layout: {
        "text-field": ["get", "label"], "text-size": 11, "text-offset": [0, 1.6], "text-anchor": "top", "text-font": ["Noto Sans Regular"] },
        paint: { "text-color": "#e6edf3", "text-halo-color": "#000", "text-halo-width": 1.4 } });
      map.addLayer({ id: "ships", type: "circle", source: "ships", paint: {
        "circle-color": "#4cc2ff", "circle-radius": 2.6, "circle-stroke-color": "#001b2b", "circle-stroke-width": 0.5 } });
      drawLayerPanel();
      await loadStatic();
      await loadDynamicMap();
      setInterval(loadDynamicMap, 120000);
      bindPopups();
    });
  }

  async function loadStatic() {
    const a = await api("/api/assets");
    map.getSource("lanes").setData(fc(a.sea_lanes.map((l) => ln(l.path, { name: l.name, mbd: l.mbd, kind: "Tanker route" }))));
    map.getSource("pipelines").setData(fc(a.pipelines.map((p) => ln(p.path, { name: p.name, mbd: p.mbd, note: p.note || "", kind: "Pipeline" }))));
    map.getSource("fields").setData(fc(a.fields.map((f) => pt(f.coord, { ...f, kind: "Oil field" }))));
    map.getSource("terminals").setData(fc(a.terminals.map((t) => pt(t.coord, { ...t, kind: "Terminal / hub" }))));
    counts.fields = a.fields.length; counts.terminals = a.terminals.length; counts.lanes = a.sea_lanes.length; counts.pipelines = a.pipelines.length;
    try {
      const [geo, s] = await Promise.all([api("/data/countries.geojson"), api("/api/sanctions")]);
      geo.features = geo.features.filter((f) => s.countries[f.properties.iso3]).map((f) => {
        const progs = s.programs.filter((p) => p.countries.includes(f.properties.iso3));
        return { ...f, properties: { ...f.properties, level: s.countries[f.properties.iso3], kind: "Sanctions",
          programs: JSON.stringify(progs.map((p) => ({ t: p.target, by: p.imposed_by, end: p.end_date, s: p.status, l: p.impact }))) } };
      });
      map.getSource("sanctions").setData(geo);
      counts.sanctions = geo.features.length;
    } catch (e) { console.warn(e); }
    drawLayerPanel();
  }

  async function loadDynamicMap() {
    try {
      const st = await api("/api/straits");
      map.getSource("straits").setData(fc(st.data.map((s) => pt(s.coord, {
        ...s, series: JSON.stringify(s.series.slice(-60).map((x) => x[1])), ais: JSON.stringify(s.ais || null), kind: "Strait",
        news: JSON.stringify(s.news || null),
        alert: worst(s.level, s.news && s.news.level),
        label: s.name + (s.last7 != null ? ` · ${num(s.last7, 0)} tankers/day` : "") + (s.news && s.news.red ? ` · ${s.news.red} red news` : ""),
      }))));
      counts.straits = st.data.length;
    } catch (e) { console.warn(e); }
    try {
      const ev = await api("/api/events");
      const list = (ev.data && ev.data.events) || [];
      map.getSource("events").setData(fc(list.map((e) => pt([e.lon, e.lat], { ...e, kind: "Conflict event" }))));
      counts.events = list.length;
    } catch (e) { console.warn(e); }
    try {
      const sh = await api("/api/ships");
      const list = (sh.data && sh.data.ships) || [];
      map.getSource("ships").setData(fc(list.filter((s) => s.lat != null).map((s) => pt([s.lon, s.lat], { ...s, kind: "Tanker" }))));
      counts.ships = sh.data ? list.length : "off";
    } catch (e) { console.warn(e); }
    drawLayerPanel();
  }

  function worst(a, b) {
    const r = { red: 3, orange: 2, green: 1, unknown: 0 };
    return (r[a] || 0) >= (r[b] || 0) ? a || "unknown" : b;
  }
  function popupHtml(p) {
    const row = (k, v) => (v == null || v === "" ? "" : `<div class="row"><span>${k}</span><b>${v}</b></div>`);
    switch (p.kind) {
      case "Strait": {
        const series = JSON.parse(p.series || "[]"), ais = JSON.parse(p.ais || "null"), nw = JSON.parse(p.news || "null");
        return `<div class="pop"><h4>${esc(p.name)} ${levelPill(p.alert)}</h4>
          ${nw && nw.top ? `<p style="margin-top:0"><b style="color:var(--text)">News, last 24 h:</b> ${nw.red} red, ${nw.orange} orange.<br><a href="${esc(nw.top.url)}" target="_blank" rel="noopener">${esc(nw.top.title)}</a></p>` : ""}
          <div class="faint" style="margin:6px 0 2px">Ship traffic (IMF PortWatch): ${levelPill(p.level)}</div>
          ${row("Oil through it", p.oil_mbd + " mb/d (est.)")}
          ${row("Tankers per day, last 7 days", p.last7 != null ? num(p.last7, 1) : "–")}
          ${row("Normal (previous 90 days)", p.normal != null ? num(p.normal, 1) : "–")}
          ${row("Change", p.change_pct != null ? signed(p.change_pct, 0, "%") : "–")}
          ${row("Latest PortWatch day", p.latest_date || "–")}
          ${ais ? row("Live tankers in area now", ais.tankers_now + (ais.unknown_type ? ` (+${ais.unknown_type} unknown type)` : "")) + row("Heading in", ais.inbound) : ""}
          ${series.length ? `<div style="margin-top:6px">${Charts.sparkline(series, COLORS[p.level], 300, 40)}</div>` : ""}
          <p>${esc(p.reading)}</p><p>${esc(p.note)}</p></div>`;
      }
      case "Oil field":
        return `<div class="pop"><h4>${esc(p.name)}</h4>${row("Country", p.country)}${row("Benchmark", p.benchmark === "brent" ? "Brent-linked" : p.benchmark === "wti" ? "WTI-linked" : "Other")}${row("Output (approx.)", p.mbd + " mb/d")}${p.note ? `<p>${esc(p.note)}</p>` : ""}</div>`;
      case "Terminal / hub":
        return `<div class="pop"><h4>${esc(p.name)}</h4>${row("Country", p.country)}${row("Benchmark", p.benchmark)}${p.note ? `<p>${esc(p.note)}</p>` : ""}</div>`;
      case "Pipeline":
      case "Tanker route":
        return `<div class="pop"><h4>${esc(p.name)}</h4>${row("Type", p.kind)}${row("Volume (approx.)", p.mbd + " mb/d")}${p.note ? `<p>${esc(p.note)}</p>` : ""}${p.kind === "Tanker route" ? "<p>Schematic route.</p>" : ""}</div>`;
      case "Conflict event":
        return `<div class="pop"><h4>${esc(p.what)} ${levelPill(p.level)}</h4>
          ${row("Where", esc(p.place))}${row("Nearest oil asset", `${esc(p.near)} (${p.km} km)`)}
          ${row("Actors", esc([p.actor1, p.actor2].filter(Boolean).join(" vs ")))}${row("Reports", p.mentions)}
          ${p.headline ? `<p>${esc(p.headline)}</p>` : ""}<p><a href="${esc(p.url)}" target="_blank" rel="noopener">Open source article</a></p>
          <p class="faint">GDELT machine-coded event: treat one report as a lead, several as a signal.</p></div>`;
      case "Sanctions": {
        const progs = JSON.parse(p.programs || "[]");
        return `<div class="pop"><h4>${esc(p.name)}: sanctions</h4>${progs.map((x) => `<p>${levelPill(x.l)} ${esc(x.t)}<br><span class="faint">${esc(x.by)} · ${x.end ? "ends " + esc(x.end) + " (" + esc(x.s) + ")" : "open-ended"}</span></p>`).join("")}</div>`;
      }
      case "Tanker":
        return `<div class="pop"><h4>${esc(p.name || "Tanker " + p.mmsi)}</h4>${row("MMSI", p.mmsi)}${row("Speed", p.sog != null ? num(p.sog, 1) + " kn" : "–")}${row("Course", p.cog != null ? num(p.cog, 0) + "°" : "–")}${row("Destination", esc(p.destination))}${row("Type", p.tanker ? "Tanker" : "Type not yet received")}</div>`;
    }
    return "";
  }
  function bindPopups() {
    const clickable = ["ships", "events", "straits", "terminals", "fields", "pipelines", "lanes", "sanctions-fill"];
    map.on("click", (e) => {
      const f = map.queryRenderedFeatures(e.point, { layers: clickable.filter((l) => map.getLayer(l)) })[0];
      if (!f) return;
      new maplibregl.Popup({ maxWidth: "340px" }).setLngLat(e.lngLat).setHTML(popupHtml(f.properties)).addTo(map);
    });
    clickable.forEach((l) => {
      map.on("mouseenter", l, () => (map.getCanvas().style.cursor = "pointer"));
      map.on("mouseleave", l, () => (map.getCanvas().style.cursor = ""));
    });
  }

  /* ---------------- news ---------------- */
  let newsLevel = "all";
  $$("#news-level button").forEach((b) => b.addEventListener("click", () => {
    newsLevel = b.dataset.v; $$("#news-level button").forEach((x) => x.classList.toggle("on", x === b)); renderers.news();
  }));
  $("#news-q").addEventListener("input", () => renderers.news());
  function newsItem(n) {
    return `<div class="item ${n.level}">
      <div class="t"><a href="${esc(n.url)}" target="_blank" rel="noopener">${esc(n.title)}</a></div>
      <div class="m"><span>${levelPill(n.level)}</span><span>${esc(n.category)}</span><span>${ago(n.time)}</span><span>${esc(n.publisher)}</span>
      ${n.also > 1 ? `<span>${n.also} outlets</span>` : ""}<span class="bias ${n.bias}">${n.bias === "bullish" ? "▲ bullish oil" : n.bias === "bearish" ? "▼ bearish oil" : ""}</span></div>
      ${n.level !== "green" ? `<div class="why">${esc(n.reason)}</div>` : ""}${brainNote(n.brain)}</div>`;
  }
  renderers.news = async () => {
    const p = await api("/api/news");
    const items = (p.data && p.data.items) || [];
    const q = $("#news-q").value.trim().toLowerCase();
    const list = items.filter((n) => (newsLevel === "all" || n.level === newsLevel) && (!q || n.title.toLowerCase().includes(q)));
    const c = (p.data && p.data.counts) || {};
    $("#news-meta").innerHTML = `${c.red || 0} red · ${c.orange || 0} orange · ${c.green || 0} green · updated ${ago(p.updated)}`;
    $("#news-list").innerHTML = list.length ? list.map(newsItem).join("") : '<div class="empty">No headlines match.</div>';
  };

  /* ---------------- sanctions ---------------- */
  renderers.sanctions = async () => {
    const s = await api("/api/sanctions");
    $("#sanc-table").innerHTML = `<thead><tr><th>Impact</th><th>Programme</th><th>By</th><th>Since</th><th>Ends / renews</th><th>Why it matters for oil</th></tr></thead><tbody>${
      s.programs.map((p) => `<tr><td>${levelPill(p.impact)}</td><td><b>${esc(p.target)}</b><div class="faint" style="font-size:11.5px">${esc(p.renewal_rule)}</div></td>
        <td>${esc(p.imposed_by)}</td><td class="mono">${esc(p.started)}</td>
        <td class="mono">${p.end_date ? `<b>${esc(p.end_date)}</b><div class="${p.days_left < 45 ? "down" : "muted"}">${esc(p.status)}</div>${p.verify ? '<span class="tag">verify</span>' : ""}` : '<span class="muted">open-ended</span>'}</td>
        <td class="muted">${esc(p.why_it_matters)} <a href="${esc(p.source)}" target="_blank" rel="noopener">source</a></td></tr>`).join("")}</tbody>`;
    const o = s.ofac;
    $("#ofac-list").innerHTML = (o.data || []).length ? (o.data || []).map((a) => `<div class="ev"><span class="time">${esc(a.date)}</span><span class="title">${a.oil_relevant ? '<span class="dot orange"></span> ' : ""}<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a></span></div>`).join("") + srcLine(o) : '<div class="empty">Loading OFAC actions…</div>' + srcLine(o);
  };

  /* ---------------- calendar ---------------- */
  let calMode = "key";
  $$("#cal-filter button").forEach((b) => b.addEventListener("click", () => {
    calMode = b.dataset.v; $$("#cal-filter button").forEach((x) => x.classList.toggle("on", x === b)); renderers.calendar();
  }));
  renderers.calendar = async () => {
    const p = await api("/api/calendar");
    let evs = p.data || [];
    if (calMode === "key") evs = evs.filter((e) => e.impact !== "green" || e.category === "Central bank");
    const byDay = {};
    for (const e of evs) (byDay[e.date] = byDay[e.date] || []).push(e);
    const days = Object.keys(byDay).sort().slice(0, calMode === "key" ? 40 : 90);
    const today = new Date().toISOString().slice(0, 10);
    $("#cal-list").innerHTML = days.length ? days.map((d) => {
      const dd = new Date(d + "T12:00:00");
      const diff = Math.round((Date.parse(d) - Date.parse(today)) / 86400000);
      return `<div class="cal-day"><div class="d"><b>${dd.toLocaleDateString([], { day: "numeric", month: "short" })}</b>${dd.toLocaleDateString([], { weekday: "long" })}<div class="faint">${diff === 0 ? "today" : diff === 1 ? "tomorrow" : "in " + diff + " days"}</div></div>
        <div>${byDay[d].map((e) => `<div class="ev"><span class="time">${e.time_utc ? new Date(e.time_utc).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}</span>
          <span><span class="dot ${e.impact}"></span> <span class="title">${esc(e.title)}</span> <span class="tag">${esc(e.category)}</span>${e.confirmed === false ? ' <span class="tag" style="color:var(--orange)">estimate</span>' : ""}
          ${e.note ? `<div class="note">${esc(e.note)}${e.source ? ` <a href="${esc(e.source)}" target="_blank" rel="noopener">source</a>` : ""}</div>` : ""}</span></div>`).join("")}</div></div>`;
    }).join("") + srcLine(p) : '<div class="empty">Calendar loading…</div>' + srcLine(p);
  };

  /* ---------------- OPEC ---------------- */
  renderers.opec = async () => {
    const [prod, news, cal] = await Promise.all([api("/api/opec-production"), api("/api/news"), api("/api/calendar")]);
    const next = (cal.data || []).filter((e) => e.category === "OPEC").slice(0, 2);
    const rows = prod.data || [];
    const opecTotal = rows.filter((r) => r.group === "OPEC").reduce((a, r) => a + r.kbd, 0);
    const plusTotal = rows.reduce((a, r) => a + r.kbd, 0);
    $("#opec-top").innerHTML = `
      <div class="card stat"><div class="lbl">Next OPEC+ decision</div><div class="big" style="font-size:18px">${next[0] ? new Date(next[0].date + "T12:00").toLocaleDateString([], { day: "numeric", month: "long" }) : "–"}</div><div class="sub">${next[0] ? esc(next[0].title) : ""}</div></div>
      <div class="card stat"><div class="lbl">OPEC crude output</div><div class="big">${rows.length ? num(opecTotal / 1000, 2) + " mb/d" : "–"}</div><div class="sub">${rows[0] ? "month " + esc(rows[0].period) : "needs free EIA key"}</div></div>
      <div class="card stat"><div class="lbl">OPEC+ total (incl. Russia, Kazakhstan…)</div><div class="big">${rows.length ? num(plusTotal / 1000, 2) + " mb/d" : "–"}</div><div class="sub">crude incl. condensate, EIA</div></div>`;
    $("#opec-table").innerHTML = rows.length ? `<thead><tr><th>Country</th><th>Group</th><th class="num">Output kb/d</th><th class="num">vs a year ago</th><th>15 months</th></tr></thead><tbody>${
      rows.map((r) => `<tr><td>${esc(r.name)}</td><td class="muted">${esc(r.group)}</td><td class="num">${int(r.kbd)}</td><td class="num ${cls(r.yoy_kbd)}">${r.yoy_kbd == null ? "–" : signed(r.yoy_kbd, 0)}</td><td>${Charts.sparkline(r.history.map((h) => h[1]), "#f5b041")}</td></tr>`).join("")}</tbody>`
      : `<tbody><tr><td class="empty">${esc(prod.error || "Loading…")}<br>${esc(prod.note || "")}</td></tr></tbody>`;
    const on = ((news.data && news.data.items) || []).filter((n) => /opec/i.test(n.title)).slice(0, 25);
    $("#opec-news").innerHTML = on.length ? on.map(newsItem).join("") : '<div class="empty">No OPEC headlines in the last days.</div>';
  };

  /* ---------------- COT ---------------- */
  renderers.cot = async () => {
    const p = await api("/api/cot");
    const d = p.data || {};
    $("#cot-grid").innerHTML = ["wti", "brent"].map((k) => {
      const c = d[k];
      if (!c || !c.latest) return `<div class="card"><div class="empty">${k.toUpperCase()}: loading…</div></div>`;
      const L = c.latest;
      return `<div class="card"><h3>${esc(c.label)}</h3>
        <div class="grid g3"><div class="stat"><div class="lbl">Money managers net</div><div class="big ${cls(L.managed_money_net)}">${signed(L.managed_money_net, 0)}</div><div class="sub">contracts · ${esc(L.date)}</div></div>
        <div class="stat"><div class="lbl">Change on week</div><div class="big ${cls(c.change_week)}">${signed(c.change_week, 0)}</div></div>
        <div class="stat"><div class="lbl">3-year percentile</div><div class="big">${c.percentile_3y}%</div><div class="gauge"><span style="width:100%"></span><i style="left:${c.percentile_3y}%"></i></div></div></div>
        <div class="reading">${esc(c.reading)}</div>
        <div class="chart-box" id="cot-${k}" style="margin-top:10px"></div>
        <div class="faint" style="font-size:11.5px"><span style="color:#4cc2ff">━</span> money managers net &nbsp; <span style="color:#f5b041">━</span> producers net &nbsp; <span style="color:#8b9bb0">━</span> swap dealers net</div></div>`;
    }).join("") + `<div style="grid-column:span 2">${srcLine(p)}</div>`;
    for (const k of ["wti", "brent"]) {
      const c = d[k];
      if (!c || !c.history) continue;
      Charts.lineChart($("#cot-" + k), [
        { points: c.history.map((h) => [h.date, h.managed_money_net]), color: "#4cc2ff", width: 2 },
        { points: c.history.map((h) => [h.date, h.producer_net]), color: "#f5b041" },
        { points: c.history.map((h) => [h.date, h.swap_net]), color: "#8b9bb0" },
      ], { zero: true, height: 200 });
    }
  };

  /* ---------------- inventories ---------------- */
  renderers.inventories = async () => {
    const p = await api("/api/eia");
    const d = p.data || {};
    const order = ["crude", "cushing", "spr", "gasoline", "distillate", "production", "refinery_util"];
    $("#inv-grid").innerHTML = order.filter((k) => d[k]).map((k) => {
      const s = d[k], f = s.five_year;
      const unit = s.unit === "percent" ? "%" : s.unit.includes("per day") ? " kb/d" : "";
      const isStock = s.unit === "thousand barrels";
      return `<div class="card"><h3>${esc(s.label)}</h3>
        <div class="stat"><div class="big">${isStock ? num(s.value / 1000, 1) + " M bbl" : num(s.value, s.unit === "percent" ? 1 : 0) + unit}</div>
        <div class="sub"><span class="${cls(s.change)}">${isStock ? signed(s.change / 1000, 2, " M") : signed(s.change, 1, unit)}</span> on week · ${esc(s.date)}</div>
        ${f ? `<div class="sub">${signed(f.vs_avg_pct, 1, "%")} vs 5-year average for this week</div>` : ""}</div>
        <div id="inv-${k}" style="margin-top:8px"></div></div>`;
    }).join("") + `<div style="grid-column:1/-1">${srcLine(p)}</div>`;
    for (const k of order) {
      const s = d[k];
      if (!s || !s.history) continue;
      const pts = s.history.slice(-156);
      const band = s.five_year ? [{ y: s.five_year.avg, color: "#8b9bb0" }] : null;
      Charts.lineChart($("#inv-" + k), [{ points: pts, color: k === "cushing" ? "#5dade2" : "#f5b041", area: true }], { height: 140, band });
    }
  };

  /* ---------------- shock calculator ---------------- */
  let fear = "medium", shockTimer = null, shockMeta = null;
  const sliders = { lost: [" mb/d", 1], days: [" days", 0], spare: [" mb/d", 1], spr: [" mb/d", 1] };
  for (const k of Object.keys(sliders)) $("#s-" + k).addEventListener("input", () => { labelSliders(); queueShock(); });
  $$("#s-fear button").forEach((b) => b.addEventListener("click", () => { fear = b.dataset.v; $$("#s-fear button").forEach((x) => x.classList.toggle("on", x === b)); queueShock(); }));
  function labelSliders() { for (const [k, [u, d]] of Object.entries(sliders)) $("#s-" + k + "-v").textContent = num(+$("#s-" + k).value, d) + u; }
  function queueShock() { clearTimeout(shockTimer); shockTimer = setTimeout(runShock, 150); }
  async function runShock() {
    const q = new URLSearchParams({ lost: $("#s-lost").value, days: $("#s-days").value, spare: $("#s-spare").value, spr: $("#s-spr").value, fear });
    const r = await api("/api/shock?" + q);
    const m = r.move_pct, pr = r.price;
    $("#shock-result").innerHTML = `
      <div class="muted">Net loss after spare capacity and stocks: <b class="mono" style="color:var(--text)">${num(r.net_loss_mbd, 2)} mb/d</b> (${num(r.net_share_pct, 2)}% of world supply)</div>
      <div class="result-band">
        <div class="card"><div class="lbl muted">Low</div><div class="big mono up" style="font-size:20px">${signed(m.low, 0, "%")}</div>${pr ? `<div class="mono muted">$${num(pr.low)}</div>` : ""}</div>
        <div class="card" style="border-color:var(--accent)"><div class="lbl muted">Central (history)</div><div class="big mono up" style="font-size:26px">${signed(m.central, 0, "%")}</div>${pr ? `<div class="mono">Brent $${num(pr.central)}</div>` : ""}</div>
        <div class="card"><div class="lbl muted">High</div><div class="big mono up" style="font-size:20px">${signed(m.high, 0, "%")}</div>${pr ? `<div class="mono muted">$${num(pr.high)}</div>` : ""}</div>
      </div>
      ${pr ? `<div class="faint">From Brent at $${num(pr.now)} now. Peak move, typically reached within days to a few months.</div>` : ""}
      ${r.warnings.map((w) => `<div class="warn">${esc(w)}</div>`).join("")}
      <div class="faint" style="font-size:11.5px">Sensitivity fitted on ${shockMeta ? shockMeta.cases.length : ""} historical cases: ${num(r.sensitivity, 1)}% price move per 1% of world supply lost (net), before mood and duration.</div>`;
    $("#shock-cases").innerHTML = `<div class="grid g3">${r.analogues.map((c) => `<div class="card" style="background:var(--panel-2)">
      <b>${esc(c.name)}</b><div class="muted mono" style="margin:4px 0">${c.lost_mbd} mb/d lost (${c.share_pct}%) · spare ${c.spare_mbd} · peak <span class="up">+${c.peak_move_pct}%</span> in ~${c.days_to_peak} days</div>
      <div>${esc(c.lesson)}</div>${(c.book_rules || []).map((b) => `<div class="book" style="margin-top:6px;padding:6px 8px;background:var(--panel);border-radius:6px;color:var(--muted);font-size:11.5px"><b style="color:var(--text)">${esc(b.id)}</b> ${esc(b.book)}: ${esc(b.detail.slice(0, 220))}…</div>`).join("")}</div>`).join("")}</div>`;
  }
  renderers.shock = async () => {
    if (!shockMeta) {
      shockMeta = await api("/api/shock/meta");
      $("#presets").innerHTML = shockMeta.presets.map((p, i) => `<button data-i="${i}">${esc(p.name)}</button>`).join("");
      $$("#presets button").forEach((b) => b.addEventListener("click", () => {
        const p = shockMeta.presets[+b.dataset.i];
        $("#s-lost").value = p.lost_mbd; $("#s-days").value = p.days; fear = p.fear;
        $$("#s-fear button").forEach((x) => x.classList.toggle("on", x.dataset.v === fear));
        labelSliders(); runShock();
      }));
      $("#shock-all").innerHTML = `<thead><tr><th>Case</th><th class="num">Lost mb/d</th><th class="num">% of world</th><th class="num">Spare mb/d</th><th class="num">Peak move</th><th class="num">Days to peak</th><th>Mood</th><th>Book source</th></tr></thead><tbody>${
        shockMeta.cases.map((c) => `<tr><td>${esc(c.name)}</td><td class="num">${c.lost_mbd}</td><td class="num">${num(c.lost_mbd / c.world_mbd * 100, 1)}%</td><td class="num">${c.spare_mbd}</td><td class="num up">+${c.peak_move_pct}%</td><td class="num">${c.days_to_peak}</td><td>${esc(c.fear)}</td><td class="mono muted">${esc(c.sources.join(", "))}</td></tr>`).join("")}</tbody>`;
    }
    labelSliders();
    await runShock();
  };

  /* ---------------- mega brain ---------------- */
  let brainTimer = null;
  $("#brain-q").addEventListener("input", () => { clearTimeout(brainTimer); brainTimer = setTimeout(renderers.brain, 250); });
  renderers.brain = async () => {
    const q = $("#brain-q").value.trim();
    const r = await api("/api/brain?limit=25&q=" + encodeURIComponent(q));
    $("#brain-intro").textContent = `Search ${r.stats.items.toLocaleString()} oil and geopolitics items extracted from ${r.stats.books} books (rules, metrics, historical examples, claims). Phase 2 turns the testable ones into backtested signals.`;
    if (!q) return;
    $("#brain-list").innerHTML = r.results.length ? r.results.map((b) => `<div class="item">
      <div class="t">${esc(b.name)} <span class="tag">${esc(b.type)}</span> <span class="faint mono">${esc(b.id)}</span></div>
      <div class="m"><span>${esc(b.book)}</span><span>${esc(b.author)}</span>${b.horizon && b.horizon !== "n/a" ? `<span>horizon: ${esc(b.horizon)}</span>` : ""}${b.direction && b.direction !== "n/a" ? `<span class="bias bullish">${esc(b.direction)}</span>` : ""}</div>
      <div class="why">${esc(b.detail)}</div>
      ${b.trigger ? `<div class="m" style="margin-top:4px"><span>When: ${esc(b.trigger)}</span></div>` : ""}${b.effect ? `<div class="m"><span>Effect: ${esc(b.effect)}</span></div>` : ""}</div>`).join("")
      : '<div class="empty">Nothing found. Try other words.</div>';
  };

  /* ---------------- sources ---------------- */
  const NAMES = { prices: "Brent and WTI prices", curve: "Futures curve", events: "Conflict events (GDELT)", news: "News", cot: "COT positioning",
    eia: "US inventories (EIA)", calendar: "Calendar", ofac: "OFAC sanctions actions", straits: "Strait transits (IMF PortWatch)", ships: "Live tankers (aisstream)", opec_production: "OPEC+ production (EIA)" };
  renderers.sources = async () => {
    const s = await api("/api/status");
    $("#src-table").innerHTML = `<thead><tr><th></th><th>Feed</th><th>Source</th><th>Freshness</th><th>Last update</th><th>Notes</th></tr></thead><tbody>${
      Object.entries(s.sources).map(([k, v]) => `<tr><td><span class="dot ${v.error && !v.updated ? "red" : v.error ? "orange" : v.updated ? "green" : "grey"}"></span></td>
        <td>${esc(NAMES[k] || k)}</td><td class="muted">${esc(v.source)}</td><td class="muted">${esc(v.latency)}</td><td class="mono">${ago(v.updated)}</td>
        <td class="muted">${esc(v.error || v.note || "")}</td></tr>`).join("")}</tbody>`;
    const k = s.keys;
    const mark = (on) => on ? '<span class="up">✓ saved</span>' : '<span class="faint">not added</span>';
    $("#k-eia").innerHTML = mark(k.eia); $("#k-ais").innerHTML = mark(k.aisstream); $("#k-ig").innerHTML = mark(k.ig);
    $("#keys").innerHTML = `
      <div class="ev"><span class="dot ${k.eia ? "green" : "grey"}"></span><span><b>EIA key</b> ${k.eia ? "added" : "not added"}: unlocks OPEC+ production by country. Free in one minute at <a href="https://www.eia.gov/opendata/register.php" target="_blank" rel="noopener">eia.gov/opendata</a>.</span></div>
      <div class="ev"><span class="dot ${k.aisstream ? "green" : "grey"}"></span><span><b>aisstream.io key</b> ${k.aisstream ? "added" : "not added"}: live tankers near the straits. Free at <a href="https://aisstream.io" target="_blank" rel="noopener">aisstream.io</a>.</span></div>
      <div class="ev"><span class="dot ${k.ig ? "green" : "grey"}"></span><span><b>IG demo API</b> ${k.ig ? "added" : "not added"}: real-time Brent and WTI instead of 15-minute delayed prices.</span></div>
      <div class="faint" style="margin-top:6px">Paste keys in the box at the top of this page.</div>`;
  };

  $("#key-save").addEventListener("click", async () => {
    const body = {};
    $$(".keyform input").forEach((i) => { if (i.value.trim()) body[i.id.replace("key-", "")] = i.value.trim(); });
    const msg = $("#key-msg");
    if (!Object.keys(body).length) { msg.textContent = "Paste a key first."; return; }
    $("#key-save").disabled = true; msg.textContent = "Saving…";
    try {
      const r = await fetch("/api/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || r.status);
      $$(".keyform input").forEach((i) => (i.value = ""));
      msg.innerHTML = '<span class="up">Saved. Data with the new keys appears within a few minutes.</span>';
      renderers.sources();
      setTimeout(() => renderers.sources(), 5000);
    } catch (e) { msg.innerHTML = `<span class="down">Not saved: ${esc(e.message)}</span>`; }
    $("#key-save").disabled = false;
  });

  /* ---------------- boot ---------------- */
  initMap();
  loadPrices(); loadAlerts();
  setInterval(loadPrices, 60000);
  setInterval(loadAlerts, 120000);
  setInterval(() => current !== "map" && renderers[current] && renderers[current]().catch(() => {}), 300000);
  window.addEventListener("hashchange", () => { const v = location.hash.slice(1); if (v && v !== current && (renderers[v] || v === "map")) show(v); });
  const start = location.hash.slice(1);
  if (start && renderers[start]) show(start);
})();
