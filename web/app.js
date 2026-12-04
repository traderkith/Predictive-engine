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
  const LEVEL_WORD = { red: "Big news", orange: "Worth watching", green: "Calm", unknown: "" };
  const levelPill = (l) => (LEVEL_WORD[l] ? `<span class="pill ${l}">${LEVEL_WORD[l]}</span>` : "");
  const arrow = (b) => (b === "bullish" || b === "up" ? '<span class="up">▲ up</span>' : b === "bearish" || b === "down" ? '<span class="down">▼ down</span>' : '<span class="muted">no clear direction</span>');
  const oilLine = (bias, level) => `Oil ${arrow(bias)}${bias !== "neutral" ? ` · ${level === "red" ? "could be a big move" : "small to medium move"}` : ""}`;
  const mbd = (v) => (v == null ? "" : v >= 1 ? `${num(v, v < 10 ? 1 : 0)} million barrels a day` : `${int(v * 1000)} thousand barrels a day`);
  const share = (v) => (v == null ? "" : v / 105 * 100 >= 1 ? `about ${Math.round(v / 105 * 100)}% of the world's oil` : "less than 1% of the world's oil");
  const COUNTRY = { AGO: "Angola", ARE: "the UAE", BRA: "Brazil", CAN: "Canada", CHN: "China", DZA: "Algeria", GBR: "the UK", GUY: "Guyana", IND: "India",
    IRN: "Iran", IRQ: "Iraq", KAZ: "Kazakhstan", KWT: "Kuwait", LBY: "Libya", NGA: "Nigeria", NLD: "the Netherlands", NOR: "Norway", RUS: "Russia",
    SAU: "Saudi Arabia", SGP: "Singapore", TUR: "Turkey", USA: "the US", VEN: "Venezuela", OMN: "Oman", QAT: "Qatar", EGY: "Egypt", YEM: "Yemen" };
  const country = (c) => COUNTRY[c] || c || "";

  /* ---------------- tabs ---------------- */
  const renderers = {};
  let current = "now";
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
  async function loadPrices() {
    try {
      const p = await api("/api/prices");
      const d = p.data;
      if (!d) return;
      for (const k of ["brent", "wti"]) {
        const q = d[k];
        if (!q) continue;
        $("#t-" + k).textContent = "$" + num(q.price);
        const c = $("#t-" + k + "-c");
        c.textContent = q.change_pct == null ? "" : (q.change_pct >= 0 ? "▲ " : "▼ ") + num(Math.abs(q.change_pct), 1) + "%";
        c.className = "chg " + cls(q.change_pct);
      }
      const live = d.brent && /IG/.test(d.brent.feed || "");
      const el = $("#t-live");
      el.textContent = live ? "Live" : "15 min delayed";
      el.classList.toggle("on", !!live);
    } catch (e) { console.warn(e); }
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
    } catch (e) { console.warn(e); }
    try {
      const n = await api("/api/now");
      $("#lean-strip").innerHTML = `<span class="lean-dot ${n.lean.tone}"></span><b>${esc(n.lean.word)}</b><span class="muted">${n.lean.up} signals up, ${n.lean.down} down</span><span class="go">Why ›</span>`;
    } catch (e) { /* optional */ }
  }
  function explainBox(x) {
    if (!x) return "";
    const lessons = (x.lessons || []).slice(0, 1).map((l) => `<div class="lesson"><b>From your books</b> ${esc(l.text)}</div>`).join("");
    return `<div class="explain"><p>${esc(x.plain)}</p><p><b>Watch next</b> ${esc(x.watch)}</p>${lessons}</div>`;
  }
  function feedItem(a, i) {
    const what = a.kind === "news" ? (a.explain ? a.explain.plain.split(". ")[0] + "." : a.reason)
      : a.kind === "event" ? a.plain : a.reason;
    const details = a.kind === "news" ? explainBox(a.explain)
      : `<div class="explain"><p>${esc(a.plain || a.reason || "")}</p>${a.headline ? `<p class="faint">Article: ${esc(a.headline)}</p>` : ""}</div>`;
    return `<div class="item ${a.level}" data-i="${i}">
      <div class="row1"><span class="dot ${a.level}"></span><div class="t">${esc(a.title)}</div></div>
      <div class="m">${oilLine(a.bias, a.level)}<span class="faint">${ago(a.time)}${a.outlets > 1 ? ` · ${a.outlets} outlets` : ""}</span></div>
      <div class="more">${details}
        <div class="links">${a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">Read the article</a>` : ""}${a.lon != null ? `<a href="#" data-fly="${i}">Show on map</a>` : ""}</div></div>
    </div>`;
  }
  function drawFeed() {
    const list = alerts.filter((a) => feedFilter === "all" || a.level === "red");
    $("#feed").innerHTML = list.length ? list.slice(0, 60).map((a) => feedItem(a, alerts.indexOf(a))).join("")
      : '<div class="empty">Nothing big right now. That is good news.</div>';
    $$("#feed .item").forEach((n) => n.addEventListener("click", (ev) => {
      const fly = ev.target.dataset && ev.target.dataset.fly;
      if (fly != null) {
        ev.preventDefault();
        const a = alerts[+fly];
        if (map) map.flyTo({ center: [a.lon, a.lat], zoom: 5, speed: 0.8 });
        return;
      }
      if (ev.target.tagName === "A") return;
      n.classList.toggle("open");
    }));
  }

  /* ---------------- map ---------------- */
  let map = null;
  const LAYERS = [
    { id: "straits", label: "Sea passages", sub: "Narrow straits tankers must pass. Colour shows the news there.", shape: "ring", color: "#e6edf3", on: true, layers: ["straits-halo", "straits", "straits-label"] },
    { id: "events", label: "Fighting near oil", sub: "Attacks or clashes reported near oil sites", shape: "dot", color: "#ff4d4f", on: true, layers: ["events"] },
    { id: "lanes", label: "Tanker routes", sub: "Thicker means more oil", shape: "line", color: "#2ec4b6", on: true, layers: ["lanes-glow", "lanes"] },
    { id: "fields", label: "Oil fields", sub: "Yellow: priced like Brent. Blue: priced like WTI (US).", shape: "dot", color: "#f5b041", on: true, layers: ["fields"] },
    { id: "sanctions", label: "Countries under sanctions", sub: "", shape: "area", color: "#ff4d4f55", on: true, layers: ["sanctions-fill"] },
    { id: "ships", label: "Tankers right now", sub: "Live positions near the straits and in the Baltic", shape: "dot", color: "#4cc2ff", on: true, layers: ["ships"] },
    { id: "pipelines", label: "Pipelines", sub: "", shape: "dash", color: "#b388eb", on: false, layers: ["pipelines"] },
    { id: "terminals", label: "Export ports", sub: "Where oil is loaded onto ships", shape: "ring", color: "#e6edf3", on: false, layers: ["terminals"] },
  ];
  const counts = {};
  function drawLayerPanel() {
    $("#layers").innerHTML = LAYERS.map((l) => `
      <label class="layer ${l.on ? "" : "off"}"><input type="checkbox" data-l="${l.id}" ${l.on ? "checked" : ""}>
      <span class="sw ${l.shape}" style="--c:${l.color}"></span><span class="txt">${esc(l.label)}${l.sub ? `<small>${esc(l.sub)}</small>` : ""}</span></label>`).join("");
    $$("#layers input").forEach((c) => c.addEventListener("change", () => {
      const l = LAYERS.find((x) => x.id === c.dataset.l);
      l.on = c.checked;
      c.closest(".layer").classList.toggle("off", !l.on);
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
    window.portalMap = map; // handy for debugging in the browser console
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
        "circle-opacity": ["match", ["get", "alert"], "red", 0.45, "orange", 0.35, 0], "circle-blur": 0.5 } });
      map.addLayer({ id: "straits", type: "circle", source: "straits", paint: {
        "circle-color": ["match", ["get", "alert"], "red", "#ff4d4f", "orange", "#ffa940", "#3a4655"],
        "circle-radius": ["interpolate", ["linear"], ["get", "oil_mbd"], 2, 6, 23, 12], "circle-opacity": 0.95,
        "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 } });
      map.addLayer({ id: "straits-label", type: "symbol", source: "straits", layout: {
        "text-field": ["get", "label"], "text-size": 11, "text-offset": [0, 1.6], "text-anchor": "top", "text-font": ["Noto Sans Regular"] },
        paint: { "text-color": "#e6edf3", "text-halo-color": "#000", "text-halo-width": 1.4, "text-opacity": ["interpolate", ["linear"], ["zoom"], 1.5, 0, 2.2, 1] } });
      map.addLayer({ id: "ships", type: "circle", source: "ships", paint: {
        "circle-color": "#4cc2ff", "circle-radius": 2.6, "circle-stroke-color": "#001b2b", "circle-stroke-width": 0.5 } });
      drawLayerPanel();
      LAYERS.filter((l) => !l.on).forEach((l) => l.layers.forEach((id) => map.setLayoutProperty(id, "visibility", "none")));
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
        label: s.name.replace(/^Strait of /, ""),
      }))));
      counts.straits = st.data.length;
    } catch (e) { console.warn(e); }
    try {
      const ev = await api("/api/events");
      const list = (ev.data && ev.data.events) || [];
      map.getSource("events").setData(fc(list.filter((e) => e.level !== "green").map((e) => pt([e.lon, e.lat], { ...e, kind: "Conflict event" }))));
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
  function pop(title, what, status, means, extra = "") {
    return `<div class="pop"><h4>${esc(title)}</h4><p class="what">${what}</p>
      ${status ? `<div class="status">${status}</div>` : ""}
      ${means ? `<p class="means"><b>For the oil price</b> ${means}</p>` : ""}${extra}</div>`;
  }
  const stat = (level, text) => `<span class="dot ${level}"></span><span>${text}</span>`;
  function popupHtml(p) {
    switch (p.kind) {
      case "Strait": {
        const ais = JSON.parse(p.ais || "null"), nw = JSON.parse(p.news || "null") || { red: 0, orange: 0 };
        const lines = [];
        if (nw.red) lines.push(stat("red", `<b>Under threat.</b> ${nw.red} big news ${nw.red === 1 ? "story" : "stories"} about it in the last 24 hours.`));
        else if (nw.orange) lines.push(stat("orange", `<b>Worth watching.</b> ${nw.orange} news ${nw.orange === 1 ? "story" : "stories"} about it in the last 24 hours.`));
        else lines.push(stat("green", "<b>Calm.</b> No important news about it today."));
        if (p.change_pct != null) {
          const c = Math.round(p.change_pct);
          lines.push(stat(c <= -15 ? (c <= -30 ? "red" : "orange") : "green",
            Math.abs(c) < 10 ? "Tanker traffic is normal." : `Tanker traffic is ${Math.abs(c)}% ${c < 0 ? "below" : "above"} normal.`));
        }
        if (ais && ais.tankers_now) lines.push(stat("grey", `${ais.tankers_now} tankers in the area right now${ais.inbound ? `, ${ais.inbound} heading in` : ""}.`));
        const means = nw.red || (p.change_pct != null && p.change_pct <= -15)
          ? "If ships are stopped or slowed here, less oil reaches buyers and prices usually rise. Even threats can lift prices, because shipping and insurance get more expensive."
          : "Nothing to act on now. This matters only if ships stop or slow down here.";
        const top = nw.top ? `<p class="faint">Top story: <a href="${esc(nw.top.url)}" target="_blank" rel="noopener">${esc(nw.top.title)}</a></p>` : "";
        return pop(p.name, `A narrow sea passage. About ${mbd(p.oil_mbd)} of oil sails through it. ${esc(p.note || "")}`,
          lines.join("<br>"), means, top);
      }
      case "Oil field": {
        const bench = p.benchmark === "brent" ? "Its oil is priced like Brent, the world price, so trouble here moves Brent most."
          : p.benchmark === "wti" ? "Its oil is priced like WTI, the US price, so trouble here moves WTI most." : "";
        return pop(p.name, `An oil field in ${esc(country(p.country))}. It pumps about ${mbd(p.mbd)}, ${share(p.mbd)}. ${bench}`, "",
          p.mbd >= 1 ? "A big field. If it stopped, the world would notice and prices would likely rise." : "A smaller field. On its own it rarely moves the world price.",
          p.note ? `<p class="faint">${esc(p.note)}</p>` : "");
      }
      case "Terminal / hub":
        return pop(p.name, `An oil port or hub in ${esc(country(p.country))}, where oil is stored or loaded onto tankers.`, "",
          "If it is attacked or closed, oil can't leave, and prices usually rise until it reopens.", p.note ? `<p class="faint">${esc(p.note)}</p>` : "");
      case "Pipeline":
        return pop(p.name, `A pipeline carrying about ${mbd(p.mbd)}.`, "", "If it is cut, that oil must find another way, which takes time and raises costs.", p.note ? `<p class="faint">${esc(p.note)}</p>` : "");
      case "Tanker route":
        return pop(p.name, `A main tanker route, carrying about ${mbd(p.mbd)}. The line is drawn roughly, not the exact path.`, "", "Delays on this route mean oil arrives later and costs more to ship.");
      case "Conflict event":
        return pop(`${p.what} near ${p.near}`, esc(p.plain || ""), stat(p.level, `<b>${p.level === "red" ? "Big news." : "Worth watching."}</b> ${p.mentions > 1 ? `Reported by ${p.mentions} sources.` : "One report so far."}`),
          "", `<p class="faint">${p.headline ? `Article: ${esc(p.headline)}. ` : ""}<a href="${esc(p.url)}" target="_blank" rel="noopener">Read it</a></p>`);
      case "Sanctions": {
        const progs = JSON.parse(p.programs || "[]");
        return pop(p.name, "This country's oil is under sanctions: rules that stop or limit who can buy, ship or insure it.",
          progs.map((x) => stat(x.l, `${esc(x.t)} <span class="faint">(${esc(x.by)}, ${x.end ? "ends " + esc(x.end) : "no end date"})</span>`)).join("<br>"),
          "Tougher sanctions can mean less oil on the market (prices up). Easing them means more oil (prices down). Often the oil still flows to China or India at a discount.");
      }
      case "Tanker":
        return pop(p.name || "Tanker", `An oil tanker${p.destination ? ` heading to ${esc(p.destination)}` : ""}${p.sog != null ? `, moving at ${num(p.sog, 0)} knots` : ""}.`, "", "One ship on its own does not move the price. Many ships stopping or turning around does.");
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

  /* ---------------- Now: the start page ---------------- */
  renderers.now = async () => {
    const n = await api("/api/now");
    const L = n.lean, P = n.price;
    const priceCard = P ? `<div class="card price">
        <div class="lbl">Brent oil <span class="live ${P.live ? "on" : ""}">${esc(P.delay_note)}</span></div>
        <div class="big">$${num(P.brent)} <span class="chg ${cls(P.brent_chg)}">${P.brent_chg == null ? "" : (P.brent_chg >= 0 ? "▲ " : "▼ ") + num(Math.abs(P.brent_chg), 1) + "% today"}</span></div>
        ${P.brent_series.length > 5 ? Charts.sparkline(P.brent_series, P.brent_chg >= 0 ? "#34c759" : "#ff453a", 520, 60) : ""}
        <div class="sub">US oil (WTI) $${num(P.wti)} ${P.wti_chg == null ? "" : `<span class="${cls(P.wti_chg)}">${P.wti_chg >= 0 ? "▲" : "▼"} ${num(Math.abs(P.wti_chg), 1)}%</span>`}</div>
      </div>` : "";
    const signal = (s) => `<div class="sig"><span class="arrow ${s.points}">${s.points === "up" ? "▲" : s.points === "down" ? "▼" : "●"}</span>
      <div><b>${esc(s.name)}</b><p>${esc(s.why)}</p>${s.tested && s.tested.label ? `<div class="tested ${s.tested.verdict}">${esc(s.tested.label)}. ${esc(s.tested.line)}</div>` : ""}</div></div>`;
    const O = n.odds;
    const PB = n.playbook || [];
    const pbBox = PB.length ? `<div class="pb-now"><div class="eyebrow">Playbook (tested setups)</div>${PB.map((x) => `<div class="row">${x.open
        ? `<span class="status ${x.open.dir > 0 ? "long" : "short"}">${x.open.dir > 0 ? "BUY" : "SELL"}</span>` : '<span class="status wait">No trade</span>'}<b>${esc(x.name)}</b></div>`).join("")}
        <p class="muted" style="margin:6px 0 0">These are the only signals that passed the full tests. <a href="#playbook">Details, stops and exits ›</a></p></div>` : "";
    const clash = O && O.p_up != null && L.tone !== "none" && (L.tone === "up") !== (O.p_up >= 0.5);
    const oddsBox = O ? `<div class="odds-box"><div class="eyebrow">History-tested odds</div>
        ${O.p_up != null ? `<div><b class="big">${O.pct}% chance Brent is ${O.word} in 4 weeks</b></div>
          <p>Based on past prices, using only the rules that passed the test (${esc(O.rules.join(", "))}).</p>`
        : `<div><b>No tested rule is pointing anywhere right now.</b></div>`}
        <p>${O.trusted ? "This method passed its own test" : "Be careful: this method has not proved itself yet"}. Tested month by month since ${esc(String(O.check.from).slice(0, 4))} without looking ahead, its clear calls were right ${O.check.right} of ${O.check.calls} times (${Math.round(O.check.hit * 100)}%), against ${Math.round(O.check.chance * 100)}% by chance. <a href="#lab">See the test lab ›</a></p>
        ${clash ? "<p><b>The simple count above and the tested odds disagree.</b> When that happens, the usual choice is to wait or trade smaller.</p>" : ""}
      </div>` : "";
    const story = (s) => `<details class="story ${s.level}"><summary><span class="dot ${s.level}"></span><div><div class="t">${esc(s.title)}</div>
        <div class="m">${oilLine(s.bias, s.level)}<span class="faint">${ago(s.time)}${s.outlets > 1 ? ` · ${s.outlets} outlets` : ""}</span></div></div></summary>
      <div class="explain"><p>${esc(s.plain)}</p>${s.watch ? `<p><b>Watch next</b> ${esc(s.watch)}</p>` : ""}${s.lesson ? `<div class="lesson"><b>From your books</b> ${esc(s.lesson.text)}</div>` : ""}
      <div class="links"><a href="${esc(s.url)}" target="_blank" rel="noopener">Read the article</a></div></div></details>`;
    const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "long", hour: "2-digit", minute: "2-digit" });
    $("#now-body").innerHTML = `
      <section class="hero ${L.tone}">
        <div class="eyebrow">Right now</div>
        <h1>${esc(L.word)}</h1>
        <p class="lead">${L.up} of ${L.total} signals point to higher oil prices, ${L.down} to lower. Agreement is ${esc(L.strength)}.</p>
        <p>${esc(L.idea)}</p>
        ${metersHtml(n.meters, n.high_prob)}
        ${pbBox}
        ${n.meters ? "" : oddsBox}
        ${n.warnings.map((w) => `<div class="warn">${esc(w)}</div>`).join("")}
      </section>
      <div class="grid g2 top-cards">
        ${priceCard}
        <div class="card"><h3>Why</h3>${n.signals.map(signal).join("")}</div>
      </div>
      <div class="grid g2">
        <div class="card"><h3>What's happening</h3>${n.stories.length ? n.stories.map(story).join("") : '<p class="muted">No big oil news in the last 24 hours.</p>'}
          <a class="more-link" href="#news">All news ›</a></div>
        <div class="card"><h3>Coming up</h3>${n.upcoming.length ? n.upcoming.map((e) => `<div class="up-ev"><span class="dot ${e.impact}"></span><div><b>${esc(e.title)}</b><div class="muted">${esc(when(e.time))}${e.estimate ? " (date is an estimate)" : ""}</div></div></div>`).join("") : '<p class="muted">Nothing important in the next 3 days.</p>'}
          <a class="more-link" href="#calendar">Full calendar ›</a></div>
      </div>
      <p class="fine">Not financial advice. The signals are simple rules taken from your books and the basics of the oil market. Under each one you can see how it did when tested on past prices. Most do no better than chance, so treat them as a summary, not a prediction. Updated ${ago(n.generated)}.</p>`;
  };

  /* ---------------- news ---------------- */
  let newsLevel = "all";
  $$("#news-level button").forEach((b) => b.addEventListener("click", () => {
    newsLevel = b.dataset.v; $$("#news-level button").forEach((x) => x.classList.toggle("on", x === b)); renderers.news();
  }));
  $("#news-q").addEventListener("input", () => renderers.news());
  function newsItem(n) {
    return `<details class="story ${n.level}"><summary><span class="dot ${n.level}"></span><div><div class="t">${esc(n.title)}</div>
      <div class="m">${n.level === "green" ? '<span class="muted">Background</span>' : oilLine(n.bias, n.level)}<span class="faint">${ago(n.latest || n.time)} · ${esc(n.publisher)}${n.also > 1 ? ` · ${n.also} outlets` : ""}</span></div></div></summary>
      ${explainBox(n.explain)}<div class="links"><a href="${esc(n.url)}" target="_blank" rel="noopener">Read the article</a></div></details>`;
  }
  renderers.news = async () => {
    const p = await api("/api/news");
    const items = (p.data && p.data.items) || [];
    const q = $("#news-q").value.trim().toLowerCase();
    const list = items.filter((n) => (newsLevel === "all" || n.level === newsLevel) && (!q || n.title.toLowerCase().includes(q)));
    const c = (p.data && p.data.counts) || {};
    $("#news-meta").innerHTML = `${c.red || 0} big · ${c.orange || 0} worth watching · ${c.green || 0} background · updated ${ago(p.updated)}`;
    $("#news-list").innerHTML = list.length ? list.slice(0, 120).map(newsItem).join("") : '<div class="empty">No headlines match.</div>';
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
        <div class="verdict">${L.managed_money_net >= 0 ? "Hedge funds hold more bets on oil going <b>up</b> than down" : "Hedge funds hold more bets on oil going <b>down</b> than up"}, by ${int(Math.abs(L.managed_money_net))} contracts (each is 1,000 barrels). Last week they ${c.change_week >= 0 ? "added bullish bets" : "cut bullish bets"}. ${esc(c.reading)}</div>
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
    const [p, apiPrev, cal] = await Promise.all([api("/api/eia"), api("/api/api-preview").catch(() => ({ items: [] })), api("/api/calendar").catch(() => ({ data: [] }))]);
    const d = p.data || {};
    const nextEia = (cal.data || []).find((e) => e.title.startsWith("EIA weekly") && e.time_utc && Date.parse(e.time_utc) > Date.now());
    const nextApi = (cal.data || []).find((e) => e.title.startsWith("API weekly") && e.time_utc && Date.parse(e.time_utc) > Date.now());
    const hrs = nextEia ? (Date.parse(nextEia.time_utc) - Date.now()) / 3600000 : null;
    const when = (e) => e ? new Date(e.time_utc).toLocaleString([], { weekday: "long", hour: "2-digit", minute: "2-digit" }) : "–";
    const cv = d.crude && d.crude.verdict;
    const apiTxt = (apiPrev.items || []).slice(0, 3).map((a) => `<div class="ev"><span class="time">${ago(a.time)}</span><span><a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a>${a.api_change_m != null ? ` <span class="tag">${a.api_change_m < 0 ? "draw" : "build"} ${Math.abs(a.api_change_m)} M</span>` : ""}</span></div>`).join("");
    $("#inv-top").innerHTML = `
      <div class="card"><h3>This week's crude number, in plain words</h3>
        ${cv ? `<div class="verdict"><b>${esc(cv.plain)}</b><br>${esc(cv.reading)} <span class="bias ${cv.bias}">${cv.bias === "bullish" ? "▲ bullish" : cv.bias === "bearish" ? "▼ bearish" : "● neutral"}</span></div>` : '<div class="empty">Loading…</div>'}
        <div class="faint" style="margin-top:8px;font-size:11.5px">"Normal" is the average change in the same week over the last 5 years. Analyst forecasts (the "consensus") are not available for free, so this is the portal's stand-in for "expected".</div></div>
      <div class="card"><h3>Next report</h3>
        <div class="countdown">${hrs == null ? "–" : hrs < 48 ? Math.floor(hrs) + " h " + Math.round((hrs % 1) * 60) + " min" : Math.round(hrs / 24) + " days"}</div>
        <div class="muted">EIA: ${esc(when(nextEia))}${nextEia && nextEia.title.includes("holiday") ? " (moved for a US holiday)" : ""} · API preview: ${esc(when(nextApi))}</div>
        ${hrs != null && hrs < 24 ? '<div class="warn">The report is close. Prices can jump within seconds and the first move often reverses. Consider not holding a position through it, or use a smaller size and a stop (fills can be worse than the screen price: slippage).</div>' : ""}
        <h3 style="margin-top:12px">Latest API preview headlines</h3>${apiTxt || '<div class="faint">None in the news yet this week.</div>'}</div>`;
    const order = ["crude", "cushing", "spr", "gasoline", "distillate", "production", "refinery_util"];
    $("#inv-grid").innerHTML = order.filter((k) => d[k]).map((k) => {
      const s = d[k], f = s.five_year;
      const unit = s.unit === "percent" ? "%" : s.unit.includes("per day") ? " kb/d" : "";
      const isStock = s.unit === "thousand barrels";
      return `<div class="card"><h3>${esc(s.label)}</h3>
        <div class="stat"><div class="big">${isStock ? num(s.value / 1000, 1) + " M bbl" : num(s.value, s.unit === "percent" ? 1 : 0) + unit}</div>
        <div class="sub"><span class="${cls(s.change)}">${isStock ? signed(s.change / 1000, 2, " M") : signed(s.change, 1, unit)}</span> on week · ${esc(s.date)}</div>
        ${f ? `<div class="sub">${signed(f.vs_avg_pct, 1, "%")} vs 5-year average for this week</div>` : ""}</div>
        ${s.verdict && s.verdict.reading ? `<div class="verdict">${k === "crude" ? "" : esc(s.verdict.plain) + " "}${esc(s.verdict.reading)}</div>` : ""}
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
  const sliders = { lost: [" million a day", 1], days: [" days", 0], spare: [" million a day", 1], spr: [" million a day", 1] };
  for (const k of Object.keys(sliders)) $("#s-" + k).addEventListener("input", () => { labelSliders(); queueShock(); });
  $$("#s-fear button").forEach((b) => b.addEventListener("click", () => { fear = b.dataset.v; $$("#s-fear button").forEach((x) => x.classList.toggle("on", x === b)); queueShock(); }));
  function labelSliders() { for (const [k, [u, d]] of Object.entries(sliders)) $("#s-" + k + "-v").textContent = num(+$("#s-" + k).value, d) + u; }
  function queueShock() { clearTimeout(shockTimer); shockTimer = setTimeout(runShock, 150); }
  async function runShock() {
    const q = new URLSearchParams({ lost: $("#s-lost").value, days: $("#s-days").value, spare: $("#s-spare").value, spr: $("#s-spr").value, fear });
    const r = await api("/api/shock?" + q);
    const m = r.move_pct, pr = r.price;
    $("#shock-result").innerHTML = `
      <div class="muted">Oil still missing after OPEC and reserves help: <b style="color:var(--text)">${num(r.net_loss_mbd, 1)} million barrels a day</b> (${num(r.net_share_pct, 1)}% of the world's oil)</div>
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


  /* ---------------- meters ---------------- */
  const gauge = (frac, label, tone) => {
    const a = Math.PI * (1 - Math.max(0, Math.min(1, frac)));
    const x = 60 + 46 * Math.cos(a), y = 60 - 46 * Math.sin(a);
    return `<svg viewBox="0 0 120 70" class="gauge" role="img" aria-label="${esc(label)}">
      <defs><linearGradient id="g-${tone}" x1="0" x2="1"><stop offset="0" stop-color="var(--red)"/><stop offset="0.5" stop-color="var(--muted)"/><stop offset="1" stop-color="var(--green)"/></linearGradient></defs>
      <path d="M14 60 A46 46 0 0 1 106 60" fill="none" stroke="url(#g-${tone})" stroke-width="9" stroke-linecap="round" opacity="0.85"/>
      <line x1="60" y1="60" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--text)" stroke-width="3" stroke-linecap="round"/>
      <circle cx="60" cy="60" r="4" fill="var(--text)"/></svg>`;
  };
  const spark = (vals) => {
    const v = vals.filter((x) => x != null); if (v.length < 2) return "";
    const pts = v.map((x, i) => `${(i / (v.length - 1) * 200).toFixed(1)},${(30 - Math.max(-20, Math.min(20, x)) * 1.4).toFixed(1)}`).join(" ");
    return `<svg viewBox="0 0 200 60" class="spark" preserveAspectRatio="none"><line x1="0" x2="200" y1="30" y2="30" stroke="var(--line)"/><polyline points="${pts}" fill="none" stroke="var(--accent, #0a84ff)" stroke-width="2"/></svg>`;
  };
  const metersHtml = (M, HP) => {
    if (!M || !M.direction) return "";
    const D = M.direction, T = M.momentum, pu = Math.round(D.p_up * 100);
    const word = pu >= 50 ? `${pu}% chance Brent is higher` : `${100 - pu}% chance Brent is lower`;
    const active = (HP || []).filter((x) => x.active);
    return `<div class="meters">
      <div class="meter"><div class="eyebrow">Direction meter (4 weeks)</div>${gauge(D.p_up, word, "d")}
        <div class="meter-val">${word}</div>
        <p class="muted">${D.vote > 0 ? D.vote : D.vote < 0 ? -D.vote : 0} of ${D.of} tested setups lean ${D.vote >= 0 ? "up" : "down"}. ${esc(D.note)}</p>
        <div class="leans">${D.leans.map((l) => `<span class="${l.dir > 0 ? "up" : l.dir < 0 ? "down" : "muted"}">${l.dir > 0 ? "▲" : l.dir < 0 ? "▼" : "●"} ${esc(l.name)}</span>`).join("")}</div>
        <p class="faint">How often this mix of setups was right since 1988, out of ${D.days} days.</p></div>
      <div class="meter"><div class="eyebrow">Momentum meter</div>${gauge((T.strength + 20) / 40, T.label, "m")}
        <div class="meter-val">${esc(T.label)}, ${esc(T.pace)}</div>
        ${spark(T.curve)}
        <p class="muted">Trend strength now (−20 to +20) and the last 3 months. Strength ${T.strength >= 0 ? "+" : ""}${num(T.strength, 1)}, a week ago ${T.week_ago >= 0 ? "+" : ""}${num(T.week_ago, 1)}.</p>
        <p class="faint">This shows how strong the trend is, not a forecast: momentum forecasts failed the team's tests.</p></div>
    </div>${active.length ? `<div class="hp-alert">High-probability setup active: ${active.map((x) => `<b>${esc(x.name)}</b>`).join(", ")}</div>` : ""}`;
  };
  /* ---------------- playbook ---------------- */
  const sideWord = (d) => (d > 0 ? "BUY" : "SELL");
  const setupStatus = (s) => s.open
    ? `<span class="status ${s.open.dir > 0 ? "long" : "short"}">${sideWord(s.open.dir)}${s.open.state ? " (in position)" : s.open.new_today ? " (new today)" : ` since ${esc(s.open.entry_date)}`}</span>`
    : '<span class="status wait">No trade</span>';
  renderers.playbook = async () => {
    const r = await api("/api/playbook");
    const d = r.data;
    if (!d) { $("#pb-body").innerHTML = `<div class="empty">The research desk is still testing (about a minute after start). ${r.error ? esc(r.error) : ""}</div>`; return; }
    const F = d.portfolio.futures, B = d.portfolio.brent;
    const yrs = (p) => p ? `<div class="years">${Object.entries(p.years).map(([y, v]) => `<span class="${v >= 0 ? "up" : "down"}">${y} ${v >= 0 ? "+" : ""}${Math.round(v * 100)}%</span>`).join("")}</div>` : "";
    const track = (s) => {
      const f = s.full, x = s.brent_since_2013;
      return `<div class="facts">
        <span>${f.n} trades since 1988 · won <b>${pct(f.win_rate)}</b></span>
        <span>Average win <b class="up">${spct(f.avg_win)}</b> · average loss <b class="down">${spct(f.avg_loss)}</b></span>
        <span>For every $1 lost, won <b>$${num(f.profit_factor, 2)}</b></span>
        <span class="muted">About ${Math.round(f.per_year)} trades a year · after costs</span>
        ${x ? `<span class="muted">Brent since 2013: ${x.n} trades, average ${spct(x.avg)}</span>` : ""}
      </div>`;
    };
    const openBox = (s) => {
      const o = s.open;
      if (!o) return `<div class="today">${esc(s.waiting || "")}</div>`;
      if (o.state) return `<div class="today"><b>${sideWord(o.dir)} Brent now (about $${num(o.now)}).</b> ${esc(o.note)}</div>`;
      return `<div class="today"><b>${sideWord(o.dir)} Brent, opened ${esc(o.entry_date)} at about $${num(o.entry)}.</b> Now ${o.pnl_pct >= 0 ? "+" : ""}${num(o.pnl_pct, 1)}%.
        ${o.stop ? `Stop-loss ${o.stop_pct}% from entry (about $${num(o.stop_dist)} a barrel).` : "No stop: exit on time."} Close by about ${esc(o.exit_by)} (${o.days_left} trading days left).</div>`;
    };
    $("#pb-body").innerHTML = `
      <section class="hero">
        <div class="eyebrow">Playbook</div>
        <h1>3 setups made it</h1>
        <p class="lead">The team tested ${d.tested} ideas from 8 desks on oil prices since 1988, after trading costs. These 3 kept working, and together they beat chance in the early years and stayed profitable in the recent years.</p>
        <p>Traded together on a rolled futures index, they made about ${Math.round(F.design.per_year * 100)}% a year in 1988–2012 and about ${Math.round(F.confirm.per_year * 100)}% a year since 2013. On Brent up to today: about ${Math.round(B.confirm.per_year * 100)}% a year since 2013. The worst drop from a peak was ${Math.round(F.all.max_drawdown * 100)}%, and ${F.up_years} of ${F.n_years} years were positive. It is a steady edge, not a money machine: size small.</p>
      </section>
      ${metersHtml(d.meters, d.high_prob)}
      <div class="card" style="margin-top:14px"><h3>High-probability setups</h3>
        <p class="muted">The rarest and strongest moments: combinations that won about 60% or more of their trades in 1988–2012 AND since 2013, on the futures index and on Brent. They fire one to three times a year.</p>
        ${(d.high_prob || []).map((x) => { const F = x.record.futures || {}, B = x.record.brent || {}; const g = (s) => s ? `${s.n} trades, won ${pct(s.win_rate)}, average ${spct(s.avg)}` : "too few trades";
          return `<div class="setup"><h4>${esc(x.name)} ${x.active ? `<span class="status ${x.dir > 0 ? "long" : "short"}">${x.dir > 0 ? "BUY" : "SELL"} now</span>` : '<span class="status wait">Not active</span>'}</h4>
          <p><b>Rule:</b> ${esc(x.rule)}</p>
          <div class="facts"><span>Futures 1988–2012: ${g(F.design)}</span><span>Futures since 2013: ${g(F.confirm)}</span><span>Brent 1988–2012: ${g(B.design)}</span><span>Brent since 2013: ${g(B.confirm)}</span></div></div>`; }).join("")}
        <p class="faint">Picked from 8 combinations written before testing, plus the nervous-market season filter (round 11). Few trades each, so treat the win rates as rough.</p></div>
      <div class="card" style="margin-top:14px"><h3>Right now</h3>${d.setups.map((s) => `<div class="setup">
          <h4>${esc(s.name)} ${setupStatus(s)} <span class="faint" style="font-size:12px">${esc(s.dept)} desk</span></h4>
          ${openBox(s)}
          <p><b>Rule:</b> ${esc(s.rule)}</p>
          <p class="muted">${esc(s.why)}</p>
          ${track(s)}
          <details><summary>Last trades</summary><table class="tbl cases"><thead><tr><th>Opened</th><th>Side</th><th>Closed</th><th class="num">Result</th><th>Exit</th></tr></thead><tbody>${
            s.recent_trades.map((t) => `<tr><td class="mono">${esc(t.date)}</td><td>${sideWord(t.dir)}</td><td class="mono">${esc(t.exit_date)}</td><td class="num ${t.ret >= 0 ? "up" : "down"}">${spct(t.ret)}</td><td>${t.exit === "stop" ? "stop-loss" : "on time"}</td></tr>`).join("")}</tbody></table>
            <p class="faint mono">From your books: ${esc(s.books.join(", "))}</p></details>
        </div>`).join("")}</div>
      <div class="grid g2" style="margin-top:14px">
        <div class="card"><h3>How much to risk</h3>
          ${d.sizing ? `<p>Your account: <b>€${num(d.sizing.account_eur, 0)}</b>. Risk <b>€${num(d.sizing.risk_eur, 0)}</b> (1%) per trade. Today the risk distance is 2 × Brent's average daily move = <b>$${num(d.sizing.risk_distance)}</b>, so trade about <b>${num(d.sizing.barrels, 1)} barrels</b> of Brent CFD per setup: you win or lose about €${num(d.sizing.eur_per_dollar_move, 1)} for every $1 Brent moves.</p>` : ""}
          <p class="muted">Use the same size for every setup, and have at most 3 trades open at once (€90 at risk in total). If your broker's smallest CFD size is bigger than this, skip the trade rather than risk more.</p>
          <p><b>Size by how wild oil is.</b> Today use about <b>${num(d.size_now, 1)}×</b> your normal size ${d.size_now > 1.05 ? "(oil is calmer than usual)" : d.size_now < 0.95 ? "(oil is swinging more than usual)" : "(normal conditions)"}. Trading this way lifted the results in both test periods and cut the worst drop from ${Math.round(d.portfolio.futures_plain.all.max_drawdown * 100)}% to ${Math.round(F.all.max_drawdown * 100)}%.</p>
          <p class="muted">Expect losing runs: most breakout trades lose a little, and the profit comes from a few big trends. Many weeks nothing happens. That is normal.</p></div>
        <div class="card"><h3>Year by year (Brent, all 3 setups, up to today)</h3>${yrs(B)}<h3 style="margin-top:16px">Year by year (futures index, all 3 setups)</h3>${yrs(F)}<p class="faint">The futures index uses EIA data to April 2024 and your TradingView exports after that.</p></div>
      </div>
      <div class="card" style="margin-top:14px"><h3>Current-market setups</h3>
        <p class="muted">Edges that work in today's market (2023 to now) but lack the 30-year proof of the main setups. Picked on 2023 to mid-2025, then checked on mid-2025 to today. Size them smaller.</p>
        ${(d.current || []).map((x) => `<div class="setup"><h4>${esc(x.name)} ${x.open ? `<span class="status ${x.open.dir > 0 ? "long" : "short"}">${x.open.dir > 0 ? "BUY" : "SELL"} since ${esc(x.open.entry_date)}</span>` : '<span class="status wait">No trade</span>'}</h4>
          ${x.open ? `<div class="today">${x.open.dir > 0 ? "Bought" : "Sold"} at about $${num(x.open.entry)}, now ${x.open.pnl_pct >= 0 ? "+" : ""}${num(x.open.pnl_pct, 1)}%. ${x.open.stop ? `Stop $${num(x.open.stop)}. ` : ""}Close by about ${esc(x.open.exit_by)}.</div>` : ""}
          <p><b>Rule:</b> ${esc(x.rule)}</p>
          <table class="tbl"><thead><tr><th>Market</th><th>Picked on (2023 to mid 2025)</th><th>Checked on (mid 2025 to now)</th><th>Since 2013</th></tr></thead><tbody>${x.record.map((r) => `<tr><td>${esc(r.market)}</td><td>${esc(r.pick)}</td><td>${esc(r.check)}</td><td>${esc(r.since_2013)}</td></tr>`).join("")}</tbody></table></div>`).join("")}
        <p class="faint">Everything that was tested and did not work is kept in the Test lab tab, so it is never tested twice.</p></div>
      ${dayTradeHtml(d.intraday)}
      <div class="card" style="margin-top:14px"><h3>What the team still needs</h3>${d.knowledge_gaps.map((g) => `<p><b>${esc(g.what)}</b><br><span class="muted">${esc(g.why)}</span></p>`).join("")}</div>
      <p class="fine">Not financial advice. Tests: rules fixed before testing; design years 1988–2012, confirmation 2013 onwards; ${(d.cost * 100).toFixed(2)}% costs per trade; false-discovery check across all ideas. The futures index holds WTI futures and rolls monthly (EIA data to April 2024, then your TradingView exports, to ${esc(d.futures_until)}); Brent spot runs to ${esc(d.as_of)}. Live prices are scaled to spot, so check your broker's price for the exact level. Checked ${ago(d.checked)}.</p>`;
  };

  /* ---------------- scorecard: how often is the team right ---------------- */
  const SC_VERDICT = { beats: "Beats guessing", slight: "Small edge, not proven", none: "No better than guessing", worse: "Worse than guessing" };
  let scMarket = "brent";
  const chanceWord = (p, base) => {
    const d = p - base, pts = (x) => `${Math.round(x * 100)} point${Math.round(x * 100) === 1 ? "" : "s"}`;
    return Math.abs(d) < 0.01 ? "same as normal" : d > 0 ? `<span class="up">${pts(d)} above normal</span>` : `<span class="down">${pts(-d)} below normal</span>`;
  };
  renderers.scorecard = async () => {
    const r = await api("/api/forecasts");
    const d = r.data;
    if (!d) { $("#sc-body").innerHTML = `<div class="empty">The team is scoring 35 years of calls (about a minute after start). ${r.error ? esc(r.error) : ""}</div>`; return; }
    const H = d.horizons, hist = d.history, live = d.live || {}, cur = (live.current || {})[scMarket] || {};
    const card = (m, hz) => ((hist[m] || {}).horizons || {})[hz];
    // headline: count the desks that beat guessing anywhere
    let beats = 0, total = 0, earns = 0;
    for (const m of Object.keys(hist)) for (const hz of Object.keys(hist[m].horizons)) for (const x of hist[m].horizons[hz].desks) {
      total++; if (x.verdict === "beats") beats++; if (x.lean_t >= 2 && x.lean_avg > 0) earns++;
    }
    const names = (hz) => (hz === "intraday" ? d.intraday_desks : d.desks);
    const todayRows = H.map((h) => {
      const c = (cur.horizons || {})[h.id];
      if (!c) return `<tr><td>${esc(h.name)}<div class="sub">${esc(h.group)}</div></td><td colspan="3" class="muted">${h.id === "intraday" ? "Only while the market is open." : "Waiting for prices."}</td></tr>`;
      const lean = Object.entries(c.p).filter(([k]) => k !== "team").sort((a, b) => Math.abs(b[1] - c.base) - Math.abs(a[1] - c.base))[0];
      return `<tr><td>${esc(h.name)}<div class="sub">${esc(h.group)}</div></td>
        <td class="num"><span class="sc-chance">${pct(c.p.team)}</span><div class="sub">${chanceWord(c.p.team, c.base)}</div></td>
        <td class="num">${pct(c.base)}</td>
        <td>${lean ? `${esc(names(h.id)[lean[0]][0])}: ${pct(lean[1])}` : ""}</td></tr>`;
    }).join("");
    const trackCard = (h) => {
      const c = card(scMarket, h.id) || (h.id === "intraday" ? card("wti", "intraday") : null);
      if (!c) return "";
      const fromWti = h.id === "intraday" && scMarket !== "wti";
      const first = c.desks[0] || {};
      return `<div class="card" style="margin-top:14px"><h3>${esc(h.name)} <span class="faint" style="font-size:13px;font-weight:400">${esc(h.group)} · ${int(c.calls)} calls ${first.from ? `from ${esc(first.from.slice(0, 4))} to ${esc(first.to.slice(0, 4))}` : ""}${fromWti ? " · WTI hourly history" : ""}</span></h3>
        <p class="muted">Oil was higher ${pct(c.up_share)} of the time. That is the "normal odds" every desk has to beat.</p>
        <table class="tbl"><thead><tr><th>Desk</th><th class="num">Right about direction</th><th>Better than normal odds?</th><th class="num">Following its lean</th></tr></thead><tbody>${
          c.desks.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="sub">${esc(x.what)}</div></td>
            <td class="num">${x.right == null ? "–" : pct(x.right)}<div class="sub">normal odds: ${pct(x.base_right)}</div></td>
            <td><span class="verdict ${x.verdict}">${SC_VERDICT[x.verdict]}</span><div class="sub">score ${x.skill >= 0 ? "+" : ""}${(x.skill * 100).toFixed(1)}% vs normal${x.early != null ? ` · before ${esc(x.split.slice(0, 4))}: ${x.early >= 0 ? "+" : ""}${(x.early * 100).toFixed(1)}%, after: ${x.late >= 0 ? "+" : ""}${(x.late * 100).toFixed(1)}%` : ""}</div></td>
            <td class="num ${x.lean_avg >= 0 ? "up" : "down"}">${x.lean_avg == null ? "–" : (x.lean_avg >= 0 ? "+" : "") + (x.lean_avg * 100).toFixed(2) + "% a call"}<div class="sub">${x.lean_t >= 2 ? "real, not luck" : "could be luck"}</div></td></tr>`).join("")}</tbody></table>
        <details><summary>When the whole team said X%, how often did oil rise?</summary>
          <table class="tbl cases"><thead><tr><th>Team said</th><th class="num">Oil rose</th><th class="num">Calls</th></tr></thead><tbody>${
            c.calibration.map((b) => `<tr><td>${esc(b.said)}</td><td class="num">${pct(b.rose)}</td><td class="num">${int(b.n)}</td></tr>`).join("")}</tbody></table>
          <p class="faint">A well-calibrated team's 60% calls come true about 60% of the time.</p></details></div>`;
    };
    const L = live.log || {};
    const liveCards = H.map((h) => {
      const rows = (L.cards || {})[`${scMarket}:${h.id}`];
      if (!rows) return "";
      return `<h4 style="margin:14px 0 6px">${esc(h.name)}</h4><table class="tbl"><thead><tr><th>Desk</th><th class="num">Scored calls</th><th class="num">Right</th><th class="num">Beat normal odds</th></tr></thead><tbody>${
        rows.map((x) => `<tr><td>${esc(x.name)}</td><td class="num">${int(x.n)}</td><td class="num">${x.right == null ? "–" : pct(x.right)}</td><td class="num">${int(x.beat_base)} of ${int(x.n)}</td></tr>`).join("")}</tbody></table>`;
    }).join("");
    $("#sc-body").innerHTML = `
      <section class="hero">
        <div class="eyebrow">Scorecard</div>
        <h1>How often is the team right?</h1>
        <p class="lead">${beats ? `${beats} of ${total} desk calls beat oil's normal odds.` : `None of the desks calls oil's direction better than oil's normal odds yet.`}
          ${earns ? `But following the team's lean did make money in ${earns} places: its edge is in the size of the moves it catches, not in being right more often.` : ""}</p>
        <p>Every week (every 4 hours for intraday) each desk writes down the chance that oil will be higher at the end of the period. When the period ends, the portal checks it and scores it the way Superforecasting teaches (the Brier score). The history below replays 35 years of weekly calls using only what was known at the time, and new calls are logged and scored live from now on.</p>
      </section>
      <div class="sc-head"><div class="seg" id="sc-mkt"><button data-v="brent" class="${scMarket === "brent" ? "on" : ""}">Brent</button><button data-v="wti" class="${scMarket === "wti" ? "on" : ""}">US oil (WTI)</button></div>
        <span class="faint">${cur.as_of ? `Prices up to ${esc(cur.as_of)}` : ""}</span></div>
      <div class="card"><h3>The team's calls today</h3>
        <table class="tbl"><thead><tr><th>Period</th><th class="num">Chance oil is higher</th><th class="num">Normal odds</th><th>Desk leaning hardest</th></tr></thead><tbody>${todayRows}</tbody></table>
        <p class="faint">Only trust a lean from a desk that scores "Beats guessing" below.</p></div>
      ${H.map(trackCard).join("")}
      <div class="card" style="margin-top:14px"><h3>Live record (calls logged on this Mac)</h3>
        <p class="muted">${L.logged ? `${int(L.logged)} calls logged since ${esc(L.since)}, ${int(L.scored)} scored so far.` : "The first calls are logged within 5 minutes."} Weekly calls are made the first time the portal runs each week, intraday calls every 4 hours (on the hour) while the market is open. Results appear here as each period ends; this record only grows while the portal runs.</p>
        ${liveCards}</div>
      <p class="fine">Not financial advice. "Right about direction" counts the calls where the desk leaned up or down. "Better than normal odds" compares Brier scores with oil's normal odds; it needs a positive score with a t-value of 2 or more, and positive scores both before and after ${esc((d.split || "").slice(0, 4))}. "Following its lean" is the average move per call when buying while the desk is above normal odds and selling when it is below, before costs. Brent: EIA spot with the ICE Brent curve from your TradingView exports. WTI: rolled futures. Intraday: your TradingView WTI hourly prices. Checked ${ago(d.checked)}.</p>`;
    $$("#sc-mkt button").forEach((b) => b.addEventListener("click", () => { scMarket = b.dataset.v; renderers.scorecard(); }));
  };

  /* ---------------- intraday desk ---------------- */
  const localTime = (x) => x ? new Date(x.unix * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
  const dayTradeHtml = (it) => {
    if (!it) return "";
    const S = it.setup, R = S.record, A = R.all, t = it.today || {};
    const stateTag = { orders: '<span class="status long">Orders today</span>', in_trade: `<span class="status ${t.trade && t.trade.dir > 0 ? "long" : "short"}">${t.trade && t.trade.dir > 0 ? "BUY" : "SELL"} open</span>`, waiting: '<span class="status long">Setup day</span>' }[t.state] || '<span class="status wait">No trade</span>';
    return `<div class="card" style="margin-top:14px"><h3>Day trade (intraday desk)</h3>
      <div class="setup"><h4>${esc(S.name)} ${stateTag}</h4>
        <div class="today">${esc(t.text || "")}${t.high != null ? `<br>First New York hour: high <b>$${num(t.high)}</b>, low <b>$${num(t.low)}</b> · risk $${num(t.risk)} a barrel · size about <b>${num(t.size.barrels, 1)} barrels</b> for €${t.size.risk_eur} risk (€${num(t.size.eur_per_dollar_move, 1)} per $1 move).` : ""}
          <br><span class="muted">Orders go in at ${localTime(t.opens)} your time (10:00 New York); close by ${localTime(t.closes)} your time (15:00 New York).</span></div>
        <p><b>Rule:</b> ${esc(S.rule)}</p>
        <p class="muted">${esc(S.why)} Market: ${esc(S.market)}</p>
        <div class="facts">
          <span>${A.trades} trades ${esc(A.period)} · won <b>${A.win_rate}%</b> · average <b class="up">+${num(A.avg_r, 2)}R</b> after costs</span>
          <span>Average win <b class="up">+${num(A.avg_win_r, 2)}R</b> · average loss <b class="down">${num(A.avg_loss_r, 2)}R</b> · worst run of losses ${A.worst_streak} · deepest dip ${num(A.max_drawdown_r, 1)}R</span>
          <span>Every year positive: ${Object.entries(R.years).map(([y, v]) => `${y} +${v}R`).join(" · ")}</span>
          <span class="muted">Extra check ${esc(R.extra_check.period)}: ${R.extra_check.trades} trades, +${R.extra_check.avg_r}R each · Buys +${R.sides.buy.avg_r}R, sells +${R.sides.sell.avg_r}R</span>
          <span class="muted">${esc(R.luck_checks.join(" "))} ${esc(R.costs)}</span>
        </div>
        <p>${esc(S.plain)}</p>
        <p class="faint">From: ${esc(S.book)}. 1R = what you risk on the trade (€30). Levels are WTI futures prices from Yahoo (about 15 minutes late); place the orders on IG's own US Crude chart, using its high and low of the same hour.</p>
      </div></div>`;
  };
  /* ---------------- test lab ---------------- */
  const pct = (v, d = 0) => (v == null ? "" : (v * 100).toFixed(d) + "%");
  const spct = (v) => (v == null ? "" : (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + "%");
  const VERDICT = { works: "Works", promising: "Small edge", faded: "Mixed", no: "No better than chance", reverse: "Opposite is true", nodata: "Not enough data" };
  const weeks = (w) => (w === 1 ? "1 week" : w === 12 ? "3 months" : w === 8 ? "2 months" : `${w} weeks`);
  renderers.lab = async () => {
    const r = await api("/api/lab");
    const d = r.data;
    if (!d) { $("#lab-body").innerHTML = '<div class="empty">The test lab is still running. Try again in a minute.</div>'; return; }
    const passed = d.rules.filter((x) => ["works", "promising"].includes(x.verdict));
    const wf = d.walk_forward;
    const rule = (x) => {
      const s = x.score;
      const dirWord = (dir) => (dir > 0 ? "up" : "down");
      const today = x.today_event ? `Active now: ${esc(x.today_event.name)} (${esc(x.today_event.date)}). The rule says oil goes ${dirWord(x.today_event.dir)}.`
        : x.today ? `Right now this rule says oil goes <b>${dirWord(x.today)}</b>${x.today_odds ? `, right ${pct(x.today_odds)} of the time in the past` : ""}.`
        : x.kind === "event" ? "No new event of this kind in the last weeks." : "Not active right now.";
      const facts = s ? `<div class="facts">
          <span>Right <b>${s.hits} of ${s.n}</b> times (<b>${pct(s.hit)}</b>) · chance ${pct(s.chance)}</span>
          <span>Average result per trade <b class="${s.avg >= 0 ? "up" : "down"}">${spct(s.avg)}</b> over ${weeks(x.weeks)}</span>
          <span class="muted">Before ${esc(x.id.startsWith("cot") ? "2016" : "2010")}: ${s.older ? pct(s.older.hit) + " right" : "no cases"} · Since: ${s.recent ? pct(s.recent.hit) + " right" : "no cases"}</span>
        </div>` : "";
      const cases = x.cases ? `<table class="tbl cases"><thead><tr><th>Date</th><th>Event</th><th class="num">Brent ${weeks(x.weeks)} later</th><th>Rule right?</th></tr></thead><tbody>${
        x.cases.map((c) => `<tr><td class="mono">${esc(c.date)}</td><td>${esc(c.name)}</td><td class="num ${c.move >= 0 ? "up" : "down"}">${c.move == null ? "not yet" : spct(c.move)}</td><td>${c.move == null ? "" : c.move * c.dir > 0 ? "Yes" : "No"}</td></tr>`).join("")}</tbody></table>` : "";
      return `<div class="rule">
        <h4>${esc(x.name)} <span class="verdict ${x.verdict}">${VERDICT[x.verdict]}</span>${x.round === 2 ? '<span class="faint" style="font-size:12px">Round 2</span>' : ""}</h4>
        <p>${esc(x.idea)}</p>${facts}
        <div class="today">${today}</div>
        <details><summary>How it was tested</summary><p>${esc(x.how)}</p><p>${esc(x.verdict_text)}</p>
          <p class="faint mono">From your books: ${esc(x.books.join(", "))}</p>${cases}</details>
      </div>`;
    };
    $("#lab-body").innerHTML = `
      <section class="hero">
        <div class="eyebrow">Test lab</div>
        <h1>${passed.length} of ${d.rules.length} book rules beat chance</h1>
        <p class="lead">Each rule was tested on Brent prices since 1987: every time it fired, did oil really go the way it said?</p>
        <p>"Chance" is how often oil moved that way on any random day. A rule only counts as working if it beat chance in older years and in recent years. The rules are re-tested every day with the newest data.</p>
      </section>
      <div class="card">
        <h3>The combined odds on the Now page</h3>
        <p>Tested month by month since ${esc(String(wf.from).slice(0, 4))}, using only what was known at the time, the combined odds made ${wf.calls} clear calls and were right ${wf.right} times (${pct(wf.hit)}), against ${pct(wf.chance)} by chance.
        ${wf.hit - wf.chance >= 0.05 ? "That is a real edge." : "That is not a real edge yet, so the odds are shown with a warning."}</p>
      </div>
      <div class="card" style="margin-top:14px"><h3>Every rule, best first</h3>${d.rules.map(rule).join("")}</div>
      <p class="fine">Not financial advice. Past results do not promise future ones. Prices: EIA Brent spot (as of ${esc(d.as_of.brent)}). Futures curve history from EIA ends ${esc(d.as_of.curve_history_ends || "")}; today's curve comes from the live feed. Events list: data/lab/events.json (you can add your own). Updated ${ago(r.updated)}.</p>`;
  };


  /* ---------------- test lab: research desk archive ---------------- */
  const labBase = renderers.lab;
  renderers.lab = async () => {
    await labBase();
    const r = await api("/api/playbook");
    const d = r.data;
    if (!d) return;
    $("#lab-body").insertAdjacentHTML("beforeend", `<div style="margin-top:20px">
      <div class="eyebrow">Research desk archive: everything tested, kept or rejected</div>
      <div class="card" style="margin-top:14px"><h3>What each desk found</h3>
        <table class="tbl"><thead><tr><th>Desk</th><th class="num">Ideas tested</th><th>Made the playbook</th></tr></thead><tbody>${
          d.departments.map((x) => `<tr><td>${esc(x.dept)}</td><td class="num">${x.tested}</td><td>${x.kept.length ? esc(x.kept.join(", ")) : '<span class="muted">none passed</span>'}</td></tr>`).join("")}</tbody></table>
        <details><summary>All ${d.tested} ideas and why most were rejected</summary>${d.hypotheses.map((h) => `<div class="rule"><h4>${esc(h.name)} <span class="verdict ${h.verdict === "solid" ? "works" : h.verdict === "watch" ? "promising" : "no"}">${h.verdict === "solid" ? "Solid" : h.verdict === "watch" ? "Close" : "Rejected"}</span> <span class="faint" style="font-size:12px">${esc(h.dept)}</span></h4>
          <p>${esc(h.rule)}</p>${h.full ? `<div class="facts"><span>${h.full.n} trades · won ${pct(h.full.win_rate)} · average ${spct(h.full.avg)} after costs</span>${h.reasons.length ? `<span class="muted">${esc(h.reasons.join("; "))}</span>` : ""}</div>` : '<p class="muted">Too few cases.</p>'}</div>`).join("")}</details>
      </div>
      ${d.intraday ? `<div class="card" style="margin-top:14px"><h3>Day-trade ideas tested (intraday desk)</h3><p class="muted">Tested on your hourly WTI data, 2023 to now, after $0.04 a barrel costs. Only the narrow-day breakout passed; the rest are kept here so they are not tested twice.</p>${d.intraday.rejected.map((x) => `<div class="rule"><h4>${esc(x.name)} <span class="verdict no">Rejected</span> <span class="faint" style="font-size:12px">${esc(x.book)}</span></h4><p class="muted">${esc(x.result)}</p></div>`).join("")}</div>` : ""}
      <div class="card" style="margin-top:14px"><h3>Pro systems from your 5 new books</h3>
        <p class="muted">Each book's complete system was tested on oil the same strict way. None beat the playbook.</p>
        ${(d.book_systems || []).map((x) => `<div class="rule"><h4>${esc(x.name)} <span class="verdict ${x.verdict === "Passed" ? "works" : x.verdict === "Close" ? "promising" : "no"}">${esc(x.verdict)}</span> <span class="faint" style="font-size:12px">${esc(x.book)}</span></h4><p class="muted">${esc(x.result)}</p></div>`).join("")}</div>
    </div>`);
  };

  /* ---------------- Scoreboard (forecast log) and the 24/7 desk ---------------- */
  const SB_NAMES = { desk: "All desks combined" };
  const skill = (x) => (x == null ? '<span class="faint">n/a</span>' : `<b class="${x.skill > 0 ? "up" : "down"}">${x.skill > 0 ? "+" : ""}${(x.skill * 100).toFixed(1)}%</b>`);
  const deskStatus = (k) => {
    if (!k || !k.heartbeat) return '<p class="muted">The 24/7 desk on GitHub is not running yet. Until it is, the Scoreboard is worked out on your Mac.</p>';
    const b = k.heartbeat;
    return `<p>${k.cloud ? "The 24/7 desk is <b>running</b>" : "The 24/7 desk has <b>not checked in for over an hour</b>"}: last check ${ago(b.time)}, ${b.open_trades} tested trade${b.open_trades === 1 ? "" : "s"} open. ${esc(b.news || "")}</p>`;
  };
  const edgeCards = (sb) => (sb && sb.edges && sb.edges.length ? sb.edges.map((e) => `<div class="rule"><h4>${esc(e.reads)} <span class="verdict works">Edge, ${esc(e.horizon)} ahead</span></h4>
      <p>Today: <b>${pct(e.now)}</b> chance Brent is higher in ${esc(e.horizon)} (normal ${pct(e.base)}). Beat the base rate in 1988-2012, since 2013 and in the last 3 years; luck check p = ${e.p}.</p></div>`).join("") : "");
  renderers.lab = ((base) => async () => {
    await base();
    let k;
    try { k = await api("/api/desk"); } catch (e) { return; }
    const sb = k.scoreboard;
    if (!sb || !sb.daily) return;
    const rows = (hz) => hz.forecasters.map((f) => `<tr><td>${esc(SB_NAMES[f.name] || f.reads)}</td><td class="faint">${esc(f.desk)}</td>
      <td class="num">${skill(f.design)}</td><td class="num">${skill(f.confirm)}</td><td class="num">${skill(f.recent)}</td><td class="num">${f.p}</td>
      <td>${f.edge ? '<span class="verdict works">Edge</span>' : '<span class="verdict no">No edge</span>'}</td></tr>`).join("");
    const table = (part) => Object.entries(part.horizons).map(([h, hz]) => `<details><summary>${esc(h)} ahead (oil rose ${pct(hz.base_now)} of the time)</summary>
      <table class="tbl"><thead><tr><th>Forecaster</th><th>Desk</th><th class="num">Old years</th><th class="num">Since ${esc(String(part.split).slice(0, 4))}</th><th class="num">Last stretch</th><th class="num">Luck p</th><th></th></tr></thead><tbody>${rows(hz)}</tbody></table></details>`).join("");
    const live = (sb.live || []).filter((x) => x.calls >= 5);
    $("#lab-body").insertAdjacentHTML("afterbegin", `<div class="card" style="margin-bottom:20px">
      <div class="eyebrow">Scoreboard</div>
      <h3>Every forecaster, scored like a superforecaster</h3>
      ${deskStatus(k)}
      <p>Each desk gives odds that Brent is higher after 1 hour, 4 hours, 1 day, 1 week, 1 month and 3 months, using only what was known at the time. Skill is how much better its odds were than simply saying "oil rises as often as it usually does" (0% = no better). An edge needs skill in every period and a luck check p below 0.05. Only edges reach the Playbook and your phone.</p>
      ${edgeCards(sb)}
      <h4 style="margin-top:14px">Daily horizons (Brent since 1987)</h4>${table(sb.daily)}
      ${sb.intraday ? `<h4 style="margin-top:14px">Intraday (hourly WTI futures since 2023)</h4>${table(sb.intraday)}` : ""}
      ${sb.daily.pairs_tested ? `<p class="muted">Daily search: ${sb.daily.pairs_tested} pairs of signals tested together; ${(sb.daily.pairs_with_edge || []).length} with an edge.</p>` : ""}
      ${live.length ? `<details><summary>Live record: calls written down before the outcome (${live.reduce((a, x) => a + x.calls, 0)} scored)</summary><table class="tbl"><thead><tr><th>Forecaster</th><th>Horizon</th><th class="num">Calls</th><th class="num">Right</th><th class="num">Skill</th></tr></thead><tbody>${
        live.map((x) => `<tr><td>${esc(x.forecaster)}</td><td>${esc(x.horizon)}</td><td class="num">${x.calls}</td><td class="num">${pct(x.right)}</td><td class="num">${skill(x)}</td></tr>`).join("")}</tbody></table></details>` : ""}
      ${k.log && k.log.length ? `<details><summary>Desk log</summary><pre class="mono" style="white-space:pre-wrap;font-size:12px">${esc(k.log.join("\n"))}</pre></details>` : ""}
    </div>`);
  })(renderers.lab);

  renderers.playbook = ((base) => async () => {
    await base();
    let k;
    try { k = await api("/api/desk"); } catch (e) { return; }
    const cards = edgeCards(k.scoreboard);
    $("#pb-body").insertAdjacentHTML("afterbegin", `<div class="card" style="margin-bottom:14px">${deskStatus(k)}${cards ? `<h3>Proven forecast edges</h3>${cards}` : ""}</div>`);
  })(renderers.playbook);

  /* ---------------- journal ---------------- */
  const post = async (path, body, method = "POST") => {
    const r = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || "Something went wrong.");
    return j;
  };
  let jSide = "long", livePx = {};
  $$("#j-side button").forEach((b) => b.addEventListener("click", () => { jSide = b.dataset.v; $$("#j-side button").forEach((x) => x.classList.toggle("on", x === b)); }));
  const fillEntry = () => { const p = livePx[$("#j-instrument").value]; if (p && !$("#j-entry").value) $("#j-entry").value = p.toFixed(2); };
  $("#j-instrument").addEventListener("change", () => { $("#j-entry").value = ""; fillEntry(); });
  $("#j-save").addEventListener("click", async () => {
    $("#j-msg").textContent = "";
    try {
      await post("/api/journal", { side: jSide, instrument: $("#j-instrument").value, style: $("#j-style").value, entry: $("#j-entry").value,
        stop: $("#j-stop").value || null, target: $("#j-target").value || null, reason: $("#j-reason").value });
      ["#j-entry", "#j-stop", "#j-target", "#j-reason"].forEach((s) => ($(s).value = ""));
      $("#j-msg").textContent = "Saved, with a snapshot of all signals.";
      renderers.journal();
    } catch (e) { $("#j-msg").textContent = e.message; }
  });
  const res = (v) => (v == null ? "" : `<b class="${v >= 0 ? "up" : "down"}">${v >= 0 ? "+" : ""}${v.toFixed(2)}%</b>`);
  const grp = (g) => (g ? `${g.wins} of ${g.n} won${g.enough ? ` (${Math.round(g.win_rate * 100)}%), average ${res(g.avg)}` : ""}` : "no trades");
  renderers.journal = async () => {
    try { const p = (await api("/api/prices")).data || {}; livePx = { brent: p.brent && p.brent.price, wti: p.wti && p.wti.price }; } catch (e) { /* offline */ }
    fillEntry();
    const j = await api("/api/journal");
    const open = j.trades.filter((t) => !t.exit), closed = j.trades.filter((t) => t.exit);
    const name = (t) => `${t.side === "long" ? "Buy" : "Sell"} ${t.instrument === "wti" ? "US oil (WTI)" : "Brent"} at $${num(t.entry)}`;
    const snap = (t) => t.snapshot.p_up != null ? `Tested odds then: ${Math.round(Math.max(t.snapshot.p_up, 1 - t.snapshot.p_up) * 100)}% ${t.snapshot.p_up >= 0.5 ? "up" : "down"}` : "";
    $("#j-open").innerHTML = open.length ? open.map((t) => {
      const now = livePx[t.instrument], live = now ? (t.side === "long" ? 1 : -1) * (now / t.entry - 1) * 100 : null;
      return `<div class="jtrade"><b>${esc(name(t))}</b> <span class="muted">${esc({ day: "Day trade", swing: "Swing trade", invest: "Investment" }[t.style])} · opened ${ago(t.opened)}</span>
        ${live != null ? `<div>Now ${res(live)} at $${num(now)}</div>` : ""}
        <div class="muted">${t.stop ? `Stop $${num(t.stop)} · ` : ""}${t.target ? `Target $${num(t.target)} · ` : ""}${esc(snap(t))}</div>
        ${t.reason ? `<div class="muted">${esc(t.reason)}</div>` : ""}
        <div class="jclose"><input type="number" step="0.01" placeholder="exit price" id="x-${t.id}" value="${now ? now.toFixed(2) : ""}"><input type="text" placeholder="notes (optional)" id="n-${t.id}" style="width:220px"><button class="btn" data-close="${t.id}">Close trade</button><button class="linkbtn" data-del="${t.id}">Delete</button></div></div>`;
    }).join("") : '<p class="muted">No open trades.</p>';
    const A = j.stats.all;
    $("#j-summary").innerHTML = A.n ? `<p class="lead" style="font-size:20px;margin:0 0 8px">${A.wins} of ${A.n} trades won${A.win_rate != null ? ` (${Math.round(A.win_rate * 100)}%)` : ""}</p>
        <p>Average result per trade ${res(A.avg)}</p>
        ${Object.values(j.stats.by_style).map((g) => `<p class="muted">${esc(g.label)}: ${grp(g)}</p>`).join("")}`
      : '<p class="muted">Close your first trade to see results here.</p>';
    $("#j-signals").innerHTML = j.stats.signals.length ? `<p class="muted">For each signal: how your trades did when it pointed the same way as your trade, and when it pointed against it. Numbers appear after ${5} trades.</p>` +
      j.stats.signals.map((s) => `<div class="jsig"><b>${esc(s.name)}</b><p>Agreed with you: ${grp(s.agree)}</p><p>Against you: ${grp(s.against)}</p></div>`).join("")
      : '<p class="muted">After a few closed trades, this shows which signals help you: for example "when hedge fund flow agreed with you, you won 7 of 9 trades".</p>';
    $("#j-closed").innerHTML = closed.length ? `<table class="tbl"><thead><tr><th>Trade</th><th>Type</th><th>Out at</th><th class="num">Result</th><th>Why</th><th></th></tr></thead><tbody>${
      closed.map((t) => `<tr><td>${esc(name(t))}</td><td class="muted">${esc({ day: "Day", swing: "Swing", invest: "Invest" }[t.style])}</td><td>$${num(t.exit)} <span class="faint">${ago(t.closed)}</span></td><td class="num">${res(t.result_pct)}</td><td class="muted">${esc(t.reason)}${t.notes ? " · " + esc(t.notes) : ""}</td><td><button class="linkbtn" data-del="${t.id}">Delete</button></td></tr>`).join("")}</tbody></table>`
      : '<p class="muted" style="padding:0 16px 14px">No closed trades yet.</p>';
  };
  $("#v-journal").addEventListener("click", async (e) => {
    const c = e.target.dataset.close, d = e.target.dataset.del;
    try {
      if (c) { await post(`/api/journal/${c}/close`, { exit: $("#x-" + c).value, notes: $("#n-" + c).value }); renderers.journal(); }
      if (d && confirmDel(e.target)) { await post(`/api/journal/${d}`, null, "DELETE"); renderers.journal(); }
    } catch (err) { alertBox(err.message); }
  });
  // two-click delete instead of a browser pop-up
  function confirmDel(btn) {
    if (btn.dataset.sure) return true;
    btn.dataset.sure = "1"; btn.textContent = "Sure? Click again"; setTimeout(() => { delete btn.dataset.sure; btn.textContent = "Delete"; }, 3000);
    return false;
  }
  function alertBox(msg) { $("#j-msg").textContent = msg; }

  /* ---------------- mega brain ---------------- */
  let brainTimer = null;
  $("#brain-q").addEventListener("input", () => { clearTimeout(brainTimer); brainTimer = setTimeout(renderers.brain, 250); });
  renderers.brain = async () => {
    const q = $("#brain-q").value.trim();
    const r = await api("/api/brain?limit=25&q=" + encodeURIComponent(q));
    $("#brain-intro").textContent = `Search ${r.stats.items.toLocaleString()} oil and geopolitics items extracted from ${r.stats.books} books (rules, metrics, historical examples, claims). The Test lab tab shows how the testable ones did on past prices.`;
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
    eia: "US inventories (EIA)", calendar: "Calendar", ofac: "OFAC sanctions actions", straits: "Strait transits (IMF PortWatch)", ships: "Live tankers (aisstream + Digitraffic)", opec_production: "OPEC+ production (EIA)", lab: "Strategy test lab (history)", playbook: "Playbook (tested setups)", forecasts: "Forecast scorecard" };
  renderers.sources = async () => {
    const s = await api("/api/status");
    $("#src-table").innerHTML = `<thead><tr><th></th><th>Feed</th><th>Source</th><th>Freshness</th><th>Last update</th><th>Notes</th></tr></thead><tbody>${
      Object.entries(s.sources).map(([k, v]) => `<tr><td><span class="dot ${v.error && !v.updated ? "red" : v.error ? "orange" : v.updated ? "green" : "grey"}"></span></td>
        <td>${esc(NAMES[k] || k)}</td><td class="muted">${esc(v.source)}</td><td class="muted">${esc(v.latency)}</td><td class="mono">${ago(v.updated)}</td>
        <td class="muted">${esc(v.error || v.note || "")}</td></tr>`).join("")}</tbody>`;
    const k = s.keys;
    const mark = (on) => on ? '<span class="up">✓ saved</span>' : '<span class="faint">not added</span>';
    $("#k-eia").innerHTML = mark(k.eia); $("#k-ais").innerHTML = mark(k.aisstream); $("#k-ig").innerHTML = mark(k.ig);
    $("#k-phone").innerHTML = k.phone ? '<span class="up">✓ on</span>' : (k.phone_token ? '<span class="faint">send a test message to finish</span>' : "");
    $("#keys").innerHTML = `
      <div class="ev"><span class="dot ${k.eia ? "green" : "grey"}"></span><span><b>EIA key</b> ${k.eia ? "added" : "not added"}: unlocks OPEC+ production by country. Free in one minute at <a href="https://www.eia.gov/opendata/register.php" target="_blank" rel="noopener">eia.gov/opendata</a>.</span></div>
      <div class="ev"><span class="dot ${k.aisstream ? "green" : "grey"}"></span><span><b>aisstream.io key</b> ${k.aisstream ? "added" : "not added"}: live tankers near the straits until 31 December 2026, when aisstream.io shuts down. Baltic tankers (Finland's free Digitraffic) and daily strait counts (IMF PortWatch) need no key and keep working.</span></div>
      <div class="ev"><span class="dot ${k.ig ? "green" : "grey"}"></span><span><b>IG demo API</b> ${k.ig ? "added" : "not added"}: real-time Brent and WTI instead of 15-minute delayed prices.</span></div>
      <div class="ev"><span class="dot ${k.phone ? "green" : "grey"}"></span><span><b>Phone alerts (Telegram)</b> ${k.phone ? "on" : "off"}: new playbook trades and big red oil news on your phone, also when you are away from the Mac. The Mac must be on.</span></div>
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

  $("#phone-test").addEventListener("click", async () => {
    const msg = $("#phone-msg");
    $("#phone-test").disabled = true; msg.textContent = "Sending…";
    try {
      const r = await fetch("/api/phone-test", { method: "POST" });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || r.status);
      msg.innerHTML = '<span class="up">Sent. Check your phone.</span>';
      renderers.sources();
    } catch (e) { msg.innerHTML = `<span class="down">${esc(e.message)}</span>`; }
    $("#phone-test").disabled = false;
  });

  /* ---------------- beginner guides ---------------- */
  function drawGuides() {
    let closed = {};
    try { closed = JSON.parse(localStorage.getItem("guides-closed") || "{}"); } catch (e) { /* private mode */ }
    $$(".guide").forEach((g) => {
      const G = (window.GUIDES || {})[g.dataset.guide];
      if (!G) return;
      g.innerHTML = `<details ${closed[g.dataset.guide] === false ? "open" : ""}><summary>${esc(G.title)}</summary><div class="body">
        <dl>${G.points.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
        ${G.tip ? `<div class="tip">${esc(G.tip)}</div>` : ""}</div></details>`;
      g.querySelector("details").addEventListener("toggle", (ev) => {
        closed[g.dataset.guide] = !ev.target.open;
        try { localStorage.setItem("guides-closed", JSON.stringify(closed)); } catch (e) { /* ignore */ }
      });
    });
  }
  drawGuides();

  /* ---------------- boot ---------------- */
  initMap();
  loadPrices(); loadAlerts();
  setInterval(loadPrices, 60000);
  setInterval(loadAlerts, 120000);
  setInterval(() => current !== "map" && renderers[current] && renderers[current]().catch(() => {}), 120000);
  window.addEventListener("hashchange", () => { const v = location.hash.slice(1); if (v && v !== current && (renderers[v] || v === "map")) show(v); });
  const start = location.hash.slice(1);
  show(start && (renderers[start] || start === "map") ? start : "now");
})();
