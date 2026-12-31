// Seismic globe: a Streamlit components-v2 component.
//
// Python sends `data` = {version, static, screening}. `static` (the gold data)
// only changes when the gold build changes; `screening` is the answer to the
// last screening request. The component sends one trigger back:
//   screen = {request_id, lat, lon, radius_km, min_mag, label}
// Python runs the dbt risk_screening SQL for it and returns the result in
// data.screening. Everything else (search, layers, filters, details) runs here.
//
// The component element persists across reruns, so one app instance lives per
// element and each rerun only calls update(data).

const GLOBE_SRC = "https://cdn.jsdelivr.net/npm/globe.gl@2.46.2/dist/globe.gl.min.js";

const BASEMAPS = {
  dark: {
    // Carto's keyless tiles now return an "API key required" watermark, so the
    // dark basemap is Esri's free Dark Gray Canvas.
    url: (x, y, l) => `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/${l}/${y}/${x}`,
    attrib: "Basemap © Esri, HERE, Garmin, © OpenStreetMap contributors",
    next: "satellite",
  },
  satellite: {
    url: (x, y, l) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${l}/${y}/${x}`,
    attrib: "Imagery © Esri, Maxar, Earthstar Geographics",
    next: "dark",
  },
};

// One blue ramp (validated as an ordinal ramp on the dark surface); orange is
// reserved for M7+, the 10 largest and the selection.
const TIER = { low: "#1757ac", medium: "#257de0", high: "#6aabf1", "very high": "#b6d5f8" };
const MAG_CLASSES = [
  { min: 7, label: "7+ major", color: "#e76624" },
  { min: 6, label: "6-6.9 strong", color: "#b6d5f8" },
  { min: 5, label: "5-5.9 moderate", color: "#6aabf1" },
  { min: 0, label: "4.5-4.9 light", color: "#257de0" },
];
const BLUE = "#338ced";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const HOME = { lat: 12, lng: 160, altitude: 2.3 };
const NS = "http://www.w3.org/2000/svg";

// ---------- small helpers ----------
const fmt = (n) => (n === null || n === undefined || Number.isNaN(n) ? "-" : Number(n).toLocaleString("en-US"));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const hexA = (hex, a) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};
const fmtLat = (v) => `${Math.abs(v).toFixed(2)}°${v >= 0 ? "N" : "S"}`;
const fmtLon = (v) => `${Math.abs(v).toFixed(2)}°${v >= 0 ? "E" : "W"}`;
const magColor = (m) => MAG_CLASSES.find((c) => m >= c.min).color;
const depthClass = (d) => (d === null || d === undefined ? "unknown" : d < 70 ? "shallow" : d <= 300 ? "intermediate" : "deep");
const rad = (d) => (d * Math.PI) / 180;
function haversineKm(lat1, lon1, lat2, lon2) {
  const a = Math.sin(rad(lat2 - lat1) / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.min(1, Math.sqrt(a)));
}
function circle(lat, lon, km, n = 120) {
  const d = km / 6371, la = rad(lat), lo = rad(lon), pts = [];
  for (let i = 0; i <= n; i++) {
    const b = (2 * Math.PI * i) / n;
    const la2 = Math.asin(Math.sin(la) * Math.cos(d) + Math.cos(la) * Math.sin(d) * Math.cos(b));
    const lo2 = lo + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(la), Math.cos(d) - Math.sin(la) * Math.sin(la2));
    pts.push([(la2 * 180) / Math.PI, (((lo2 * 180) / Math.PI + 540) % 360) - 180]);
  }
  return pts;
}
function svgEl(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
function loadScript(src) {
  window.__sgScripts = window.__sgScripts || {};
  if (!window.__sgScripts[src]) {
    window.__sgScripts[src] = new Promise((resolve, reject) => {
      if (window.Globe) return resolve();
      const s = document.createElement("script");
      s.src = src;
      s.async = true;
      s.onload = () => resolve();
      s.onerror = () => reject(new Error("could not load " + src));
      document.head.appendChild(s);
    });
  }
  return window.__sgScripts[src];
}
function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

// ---------- the app ----------
function createApp(host) {
  const root = host.querySelector("#sg");
  const $ = (id) => root.querySelector("#" + id);
  const S = {
    version: null, data: null, trigger: null, world: null,
    mode: "hotspots", minMag: 4.5, month: null, basemap: "dark",
    selection: null, radius: 300, screenMin: 4.5, pendingId: null, screening: null,
    detail: null, rotating: true, scale: 1, cells: [], events: [], largest: [], index: [],
  };
  const tip = $("sg-tip");
  const listeners = [];
  const on = (target, ev, fn, opts) => { target.addEventListener(ev, fn, opts); listeners.push(() => target.removeEventListener(ev, fn, opts)); };

  function showTip(html, ev) {
    tip.innerHTML = html;
    tip.style.display = "block";
    const r = root.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = clamp(ev.clientX - r.left + 14, 8, r.width - w - 8) + "px";
    tip.style.top = clamp(ev.clientY - r.top - h - 10, 8, r.height - h - 8) + "px";
  }
  const hideTip = () => { tip.style.display = "none"; };

  // ===== static data =====
  function setStatic(data) {
    S.data = data;
    S.cells = data.cells.map((c) => ({ ...c, kind: "cell", lat: c.center_lat, lon: c.center_lon }));
    S.events = data.events.map((e) => ({ ...e, kind: "event" }));
    S.largest = [...S.events].sort((a, b) => b.mag - a.mag || a.t.localeCompare(b.t)).slice(0, 10);
    S.maxCell = Math.max(...S.cells.map((c) => c.count_m45));
    buildIndex();
    renderHeader();
    renderRegions();
    renderTrend();
    renderMags();
    renderTimeline();
    renderLegend();
    if (S.world) refreshLayers();
  }

  function renderHeader() {
    const ov = S.data.overview;
    $("sg-subtitle").textContent = `USGS · ${ov.first_day} – ${ov.last_day} UTC`;
    $("sg-coverage").textContent = `${ov.covered_days} / ${ov.n_days}`;
    $("k-total").textContent = fmt(ov.event_count);
    $("k-m45").textContent = fmt(ov.m45_count);
    $("k-sig").textContent = fmt(ov.significant_count);
    $("k-tsu").textContent = fmt(ov.tsunami_flag_count);
    $("k-rate").textContent = (ov.m45_count / ov.covered_days).toFixed(1);
    // the top magnitude can be a tie (2026: two M7.8); list every one of them
    const tied = ov.max_magnitude_events || [];
    $("k-max-label").textContent = tied.length > 1 ? `Largest earthquake · a ${tied.length}-way tie` : "Largest earthquake";
    $("k-max").textContent = "M" + ov.max_magnitude.toFixed(1) + (tied.length > 1 ? ` ×${tied.length}` : "");
    $("k-max-list").innerHTML = tied.map((q) =>
      `<button type="button" class="sg-largest-p" data-largest="${esc(q.id)}" title="Show this earthquake">${esc(q.place)} · ${esc(q.date)}</button>`).join("");
    $("k-quality").innerHTML =
      `<span><b>${Math.round((ov.covered_days / ov.n_days) * 100)}%</b> days with data</span>` +
      `<span><b>${Math.round(ov.reviewed_share * 100)}%</b> reviewed by a seismologist</span>`;
  }

  function renderRegions() {
    const top = S.data.regions.slice(0, 12);
    const max = Math.max(...top.map((r) => r.m45_count));
    $("sg-regions").innerHTML = top.map((r, i) => `
      <button type="button" class="sg-rank-row" data-region="${esc(r.region)}"
              title="Screen around ${esc(r.region)}: ${fmt(r.m45_count)} M4.5+ of ${fmt(r.event_count)} events">
        <span class="n">${String(i + 1).padStart(2, "0")}</span>
        <span class="name">${esc(r.region)}</span>
        <span class="val">${fmt(r.m45_count)}</span>
        <span class="bar"><i style="width:${((r.m45_count / max) * 100).toFixed(1)}%"></i></span>
      </button>`).join("");
  }

  // ===== charts =====
  function renderTrend() {
    const svg = $("sg-trend");
    svg.innerHTML = "";
    const W = svg.clientWidth || 300, H = 150, m = { l: 28, r: 4, t: 6, b: 18 };
    const d = S.data.daily, n = d.length;
    const maxV = Math.ceil(Math.max(...d.map((x) => x.m45)) / 20) * 20;
    const x = (i) => m.l + (i / (n - 1)) * (W - m.l - m.r);
    const y = (v) => H - m.b - (v / maxV) * (H - m.t - m.b);
    const defs = svgEl("defs", {}, svg);
    const g = svgEl("linearGradient", { id: "sg-fill", x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    svgEl("stop", { offset: "0%", "stop-color": BLUE, "stop-opacity": 0.42 }, g);
    svgEl("stop", { offset: "100%", "stop-color": BLUE, "stop-opacity": 0 }, g);
    for (let v = 0; v <= maxV; v += maxV / 4) {
      svgEl("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "rgba(255,255,255,.07)" }, svg);
      svgEl("text", { x: m.l - 6, y: y(v) + 3, "text-anchor": "end" }, svg).textContent = v;
    }
    d.forEach((p, i) => {
      const mo = Number(p.date.slice(5, 7));
      if (p.date.endsWith("-01") && mo % 3 === 1) svgEl("text", { x: x(i), y: H - 4 }, svg).textContent = MONTHS[mo - 1];
    });
    const pts = d.map((p, i) => `${x(i).toFixed(1)},${y(p.m45).toFixed(1)}`).join(" ");
    svgEl("polygon", { points: `${x(0)},${y(0)} ${pts} ${x(n - 1)},${y(0)}`, fill: "url(#sg-fill)" }, svg);
    svgEl("polyline", { points: pts, fill: "none", stroke: BLUE, "stroke-width": 1.5, "stroke-linejoin": "round" }, svg);
    const rule = svgEl("line", { y1: m.t, y2: H - m.b, stroke: "rgba(255,255,255,.35)", visibility: "hidden" }, svg);
    const dot = svgEl("circle", { r: 4, fill: BLUE, stroke: "#0b1322", "stroke-width": 2, visibility: "hidden" }, svg);
    const hit = svgEl("rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (ev) => {
      const r = svg.getBoundingClientRect();
      const i = clamp(Math.round(((ev.clientX - r.left - m.l) / (W - m.l - m.r)) * (n - 1)), 0, n - 1);
      const p = d[i];
      for (const [el, k] of [[rule, "x1"], [rule, "x2"], [dot, "cx"]]) el.setAttribute(k, x(i));
      dot.setAttribute("cy", y(p.m45));
      rule.setAttribute("visibility", "visible");
      dot.setAttribute("visibility", "visible");
      const day = new Date(p.date + "T00:00:00Z").toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", timeZone: "UTC" });
      showTip(`<b>${day}</b><br>M4.5+: <b>${fmt(p.m45)}</b><br><span class="muted">all magnitudes: ${fmt(p.all)}</span>`, ev);
    });
    hit.addEventListener("mouseleave", () => { rule.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); });
  }

  function renderMags() {
    const svg = $("sg-mags");
    svg.innerHTML = "";
    const W = svg.clientWidth || 300, H = 170, m = { l: 32, r: 4, t: 16, b: 18 };
    const d = S.data.magnitudes, maxLog = 6;
    const y = (v) => H - m.b - (Math.log10(Math.max(v, 1)) / maxLog) * (H - m.t - m.b);
    [1, 100, 10000, 1000000].forEach((v) => {
      svgEl("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "rgba(255,255,255,.07)" }, svg);
      svgEl("text", { x: m.l - 6, y: y(v) + 3, "text-anchor": "end" }, svg).textContent = v >= 1000 ? v / 1000 + "k" : v;
    });
    const band = (W - m.l - m.r) / d.length, bw = band * 0.56;
    const ranges = { minor: "below 4", light: "4-4.9", moderate: "5-5.9", strong: "6-6.9", major: "7 and above" };
    d.forEach((c, i) => {
      const x0 = m.l + i * band + (band - bw) / 2, top = y(c.events), base = y(1);
      svgEl("path", { d: `M${x0},${base} V${top + 4} Q${x0},${top} ${x0 + 4},${top} H${x0 + bw - 4} Q${x0 + bw},${top} ${x0 + bw},${top + 4} V${base} Z`, fill: BLUE }, svg);
      svgEl("text", { x: x0 + bw / 2, y: top - 4, "text-anchor": "middle", style: "fill:#efefef" }, svg).textContent = fmt(c.events);
      svgEl("text", { x: x0 + bw / 2, y: H - 4, "text-anchor": "middle" }, svg).textContent = c.magnitude_class;
      const hit = svgEl("rect", { x: m.l + i * band, y: 0, width: band, height: H, fill: "transparent" }, svg);
      hit.addEventListener("mousemove", (ev) => showTip(`<b>${c.magnitude_class}</b> (M ${ranges[c.magnitude_class]})<br>${fmt(c.events)} earthquakes`, ev));
      hit.addEventListener("mouseleave", hideTip);
    });
  }

  // ===== timeline + filters =====
  function filteredEvents() {
    return S.events.filter((e) => e.mag >= S.minMag && (S.month === null || e.m === S.month));
  }
  function monthCounts() {
    const counts = Array(12).fill(0);
    const min = S.mode === "events" ? S.minMag : 4.5;
    for (const e of S.events) if (e.mag >= min) counts[e.m - 1]++;
    return counts;
  }
  function renderTimeline() {
    root.querySelectorAll(".sg-seg [data-mode]").forEach((b) => b.classList.toggle("on", b.dataset.mode === S.mode));
    root.querySelectorAll("#sg-magfilter [data-min]").forEach((b) => {
      b.classList.toggle("on", Number(b.dataset.min) === S.minMag);
      b.disabled = S.mode !== "events";
    });
    const info = $("sg-tl-info");
    if (S.mode === "hotspots") {
      info.innerHTML = `<b>${fmt(S.cells.length)}</b> active 1°×1° cells · all of 2026 · <span class="muted">click a month to see its earthquakes</span>`;
    } else {
      const n = filteredEvents().length;
      info.innerHTML = `<b>${fmt(n)}</b> earthquakes · M${S.minMag}+ · ${S.month ? MONTHS[S.month - 1] + " 2026" : "all of 2026"}` +
        (S.month ? `<button type="button" data-act="clear-month">clear month</button>` : "");
    }
    const svg = $("sg-months");
    svg.innerHTML = "";
    const W = svg.clientWidth || 600, H = 70, m = { t: 12, b: 14 };
    const counts = monthCounts(), max = Math.max(...counts, 1);
    const band = W / 12, bw = Math.min(band * 0.62, 54);
    counts.forEach((c, i) => {
      const h = Math.max(2, (c / max) * (H - m.t - m.b)), x0 = i * band + (band - bw) / 2, top = H - m.b - h;
      const active = S.month === null || S.month === i + 1;
      const g = svgEl("g", { class: "sg-month", "data-month": i + 1, role: "button", "aria-label": `${MONTHS[i]}: ${c} earthquakes` }, svg);
      svgEl("rect", { x: i * band, y: 0, width: band, height: H, fill: "transparent" }, g);
      svgEl("rect", { x: x0, y: top, width: bw, height: h, rx: 3, fill: S.month === i + 1 ? "#6aabf1" : BLUE, opacity: active ? 0.95 : 0.3 }, g);
      svgEl("text", { x: x0 + bw / 2, y: top - 3, "text-anchor": "middle", style: `fill:${active ? "#efefef" : "#6d7380"}` }, g).textContent = fmt(c);
      svgEl("text", { x: x0 + bw / 2, y: H - 2, "text-anchor": "middle" }, g).textContent = MONTHS[i];
      g.addEventListener("mousemove", (ev) => showTip(`<b>${MONTHS[i]} 2026</b><br>${fmt(c)} earthquakes M${S.mode === "events" ? S.minMag : 4.5}+<br><span class="muted">${S.month === i + 1 ? "click to show all months" : "click to show only this month"}</span>`, ev));
      g.addEventListener("mouseleave", hideTip);
      g.addEventListener("click", () => {
        S.month = S.month === i + 1 ? null : i + 1;
        if (S.month !== null) S.mode = "events";
        hideTip();
        renderTimeline(); renderLegend(); refreshLayers();
      });
    });
  }

  function renderLegend() {
    const parts = [];
    if (S.mode === "hotspots") {
      parts.push(`<span>Column height = M4.5+ events per 1°×1° cell</span>`);
      for (const [t, c] of Object.entries(TIER)) parts.push(`<span><i class="sg-sw" style="background:${c}"></i>${t}</span>`);
    } else {
      parts.push(`<span>Dot size and color = magnitude</span>`);
      for (const c of [...MAG_CLASSES].reverse()) parts.push(`<span><i class="sg-sw round" style="background:${c.color}"></i>${c.label}</span>`);
    }
    parts.push(`<span><i class="sg-sw round" style="background:transparent;border:2px solid #e76624"></i>10 largest of 2026</span>`);
    if (S.selection) parts.push(`<span><i class="sg-sw" style="background:transparent;border:1.5px dashed #e76624"></i>screening radius</span>`);
    $("sg-legend").innerHTML = parts.join("");
  }

  // ===== globe layers =====
  const pointData = () => (S.mode === "hotspots" ? S.cells : filteredEvents());
  const radiusOf = (d) => (d.kind === "cell" ? 0.42 : 0.24 + (d.mag - 4.5) * 0.16) * S.scale;
  // column height also shrinks with zoom, so close up the columns stay short
  // markers instead of long sticks that hide the map
  const altitudeOf = (d) => (d.kind === "cell" ? 0.002 + (d.count_m45 / S.maxCell) * 0.22 * Math.min(1, S.scale) : 0.002 * Math.min(1, S.scale));
  const colorOf = (d) => (d.kind === "cell" ? hexA(TIER[d.activity_tier] || BLUE, 0.78) : hexA(magColor(d.mag), d.mag >= 7 ? 0.95 : 0.72));
  const labelOf = (d) => d.kind === "cell"
    ? `<div class="sg-globe-tip"><b>${esc(d.activity_tier)}</b> activity · cell ${fmtLat(d.cell_lat)}, ${fmtLon(d.cell_lon)}<br>
       M4.5+ events: <b>${fmt(d.count_m45)}</b> · all: ${fmt(d.event_count)}<br>largest M${d.max_magnitude}
       <div class="muted">click for details</div></div>`
    : `<div class="sg-globe-tip"><b>M${d.mag.toFixed(1)}</b> · ${esc(d.place)}<br>
       <span class="muted">${esc(d.t)} UTC · depth ${fmt(d.depth)} km</span><div class="muted">click for details</div></div>`;

  function refreshLayers() {
    const w = S.world;
    if (!w || !S.data) return;
    w.pointsData(pointData());
    w.ringsData(S.largest);
    const pins = S.largest.slice(0, 5).map((e) => ({ ...e, pin: "quake" }));
    if (S.selection) pins.push({ pin: "sel", lat: S.selection.lat, lon: S.selection.lon, label: S.selection.short || S.selection.label });
    // the event whose details are open gets its own marker
    if (S.detail && S.detail.kind === "event" && !pins.some((p) => p.pin === "quake" && p.id === S.detail.e.id)) {
      pins.push({ ...S.detail.e, pin: "evt" });
    }
    w.htmlElementsData(pins);
    w.pathsData(S.selection ? [{ pts: circle(S.selection.lat, S.selection.lon, S.radius) }] : []);
  }
  function refreshRadius() {
    if (S.world) S.world.pointRadius((d) => radiusOf(d)).pointAltitude((d) => altitudeOf(d));
  }

  function initGlobe() {
    const el = $("sg-globe");
    const w = Globe()(el)
      .backgroundColor("rgba(0,0,0,0)")
      .showAtmosphere(true).atmosphereColor(BLUE).atmosphereAltitude(0.17)
      .globeTileEngineUrl(BASEMAPS[S.basemap].url)
      .pointLat("lat").pointLng("lon")
      .pointAltitude(altitudeOf).pointRadius(radiusOf).pointColor(colorOf)
      .pointResolution(10).pointsMerge(false).pointsTransitionDuration(250)
      .pointLabel(labelOf)
      .onPointHover((d) => { el.style.cursor = d ? "pointer" : ""; })
      .onPointClick((d) => (d.kind === "cell" ? openCell(d) : openEvent(d, false)))
      .onGlobeClick(({ lat, lng }) => selectLocation({ lat, lon: lng, label: `${fmtLat(lat)}, ${fmtLon(lng)}`, short: "Selected point", kind: "point" }))
      .ringLat("lat").ringLng("lon")
      .ringColor(() => (t) => `rgba(231,102,36,${1 - t})`)
      .ringMaxRadius((e) => 1.5 + (e.mag - 7) * 3)
      .ringPropagationSpeed(1.4).ringRepeatPeriod(1500)
      .htmlLat("lat").htmlLng("lon").htmlAltitude(0.01)
      .htmlElement((d) => {
        const p = document.createElement("div");
        p.className = "sg-pin" + (d.pin === "sel" ? " sel" : d.pin === "evt" ? " evt" : "");
        p.textContent = d.pin === "sel" ? "● " + d.label : "M" + d.mag.toFixed(1);
        if (d.pin === "quake" || d.pin === "evt") {
          p.title = `${d.place} · ${d.t} UTC`;
          p.addEventListener("click", (ev) => { ev.stopPropagation(); openEvent(d, true); });
        }
        return p;
      })
      .htmlElementVisibilityModifier((elm, visible) => { elm.style.opacity = visible ? 1 : 0; elm.style.pointerEvents = visible ? "auto" : "none"; })
      .pathPoints("pts").pathPointLat((p) => p[0]).pathPointLng((p) => p[1]).pathPointAlt(0.004)
      .pathColor(() => "rgba(231,102,36,0.95)").pathStroke(1.4)
      .pathDashLength(0.035).pathDashGap(0.012).pathDashAnimateTime(9000).pathTransitionDuration(0)
      .onZoom((pov) => onZoom(pov));
    S.world = w;
    w.pointOfView(HOME, 0);
    const controls = w.controls();
    controls.autoRotate = S.rotating;
    controls.autoRotateSpeed = 0.3;
    controls.zoomSpeed = 0.8;
    on(el, "pointerdown", () => setRotating(false));
    fit();
    refreshLayers();
    $("sg-attrib").textContent = BASEMAPS[S.basemap].attrib;
    // fade the overlay out, then remove it: inside some frames (Streamlit
    // Cloud's) the CSS transition never runs and the overlay would stay on top
    setTimeout(() => { $("sg-loading").style.opacity = 0; }, 600);
    setTimeout(() => { $("sg-loading").style.display = "none"; }, 1100);
  }

  // dots stay the same size on screen: their radius (in degrees) follows the camera
  const applyScale = debounce(refreshRadius, 120);
  function onZoom(pov) {
    const s = clamp(Math.pow(pov.altitude / 2.2, 0.75), 0.06, 1.2);
    if (Math.abs(s - S.scale) / S.scale > 0.12) { S.scale = s; applyScale(); }
  }

  function setRotating(v) {
    S.rotating = v;
    if (S.world) S.world.controls().autoRotate = v;
    const b = $("sg-rotate");
    b.classList.toggle("on", !v);
    b.title = v ? "Pause rotation" : "Resume rotation";
    b.innerHTML = v
      ? `<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>`
      : `<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><polygon points="7,4 20,12 7,20"/></svg>`;
  }
  function flyTo(lat, lon, altitude, ms = 1100) {
    if (!S.world) return;
    setRotating(false);
    S.world.pointOfView({ lat, lng: lon, altitude }, ms);
  }
  const altitudeFor = (km) => clamp(0.3 + km / 1500, 0.35, 2.2);

  // ===== selection + screening =====
  function selectLocation({ lat, lon, label, short, kind, radius }) {
    if (radius) S.radius = radius;
    S.selection = { lat, lon, label, short: short || label, kind };
    flyTo(lat, lon, altitudeFor(S.radius));
    buildScreenCard();
    renderLegend();
    refreshLayers();
    requestScreening();
  }
  function clearSelection() {
    S.selection = null;
    S.pendingId = null;
    $("sg-screen").classList.add("sg-hidden");
    syncCardClass();
    renderLegend();
    refreshLayers();
  }
  const requestScreening = debounce(() => {
    if (!S.selection || !S.trigger) return;
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    S.pendingId = id;
    renderScreenResults();
    S.trigger("screen", {
      request_id: id, lat: S.selection.lat, lon: S.selection.lon,
      radius_km: S.radius, min_mag: S.screenMin, label: S.selection.label,
    });
  }, 320);

  // Show a card that was just opened. Desktop: scroll the right column to its
  // top. Phones stack the cards under the globe, so scroll the page until the
  // card's top is in view, keeping the lower part of the globe on screen.
  const isPhone = () => window.matchMedia("(max-width: 760px)").matches;
  function revealCard(card) {
    $("sg-right").scrollTop = 0;
    if (!isPhone() || !card) return;
    requestAnimationFrame(() => {
      const top = card.getBoundingClientRect().top;
      if (top > window.innerHeight * 0.7 || top < 0) {
        // Streamlit scrolls an inner container, not always the window.
        let sc = root.parentElement;
        while (sc && !(/(auto|scroll)/.test(getComputedStyle(sc).overflowY) && sc.scrollHeight > sc.clientHeight)) sc = sc.parentElement;
        // Scroll to an absolute target, not by an offset: the card is rebuilt
        // when results arrive, sometimes mid-scroll, and offsets would add up.
        const cur = sc ? sc.scrollTop : window.scrollY;
        (sc || window).scrollTo({ top: cur + top - window.innerHeight * 0.4, behavior: "smooth" });
      }
    });
  }

  function buildScreenCard() {
    const c = $("sg-screen"), sel = S.selection;
    c.classList.remove("sg-hidden");
    syncCardClass();
    revealCard(c);
    c.innerHTML = `
      <div class="sg-card-head">
        <div class="t">
          <div class="kicker">Screening · earthquakes within a radius in 2026</div>
          <div class="name">${esc(sel.label)}</div>
          <div class="sub">${fmtLat(sel.lat)}, ${fmtLon(sel.lon)}</div>
        </div>
        <button type="button" class="sg-x" data-act="close-screen" aria-label="Close screening">✕</button>
      </div>
      <div class="sg-field">
        <label for="sg-radius">Radius <b id="sg-radius-v">${fmt(S.radius)} km</b></label>
        <input id="sg-radius" type="range" min="50" max="1500" step="50" value="${S.radius}">
      </div>
      <div class="sg-field">
        <label>Minimum magnitude</label>
        <div class="sg-seg" id="sg-screen-min">
          ${[2.5, 4.5, 5, 6].map((v) => `<button type="button" data-smin="${v}" class="${v === S.screenMin ? "on" : ""}">M${v}+</button>`).join("")}
        </div>
      </div>
      <div id="sg-screen-results"></div>`;
    const range = $("sg-radius");
    range.addEventListener("input", () => {
      S.radius = Number(range.value);
      $("sg-radius-v").textContent = `${fmt(S.radius)} km`;
      if (S.world) S.world.pathsData([{ pts: circle(sel.lat, sel.lon, S.radius) }]);
      requestScreening();
    });
    range.addEventListener("change", () => flyTo(sel.lat, sel.lon, altitudeFor(S.radius), 700));
    renderScreenResults();
  }

  function renderScreenResults() {
    const box = $("sg-screen-results");
    if (!box || !S.selection) return;
    const r = S.screening;
    const waiting = S.pendingId !== null || !r;
    if (waiting) {
      box.innerHTML = `<div class="sg-grid2">${["Earthquakes", "Per year", "Largest", "Significant", "Days since last", "Days with data"]
        .map((l) => `<div class="sg-stat skeleton"><div class="v">000</div><div class="l">${l}</div></div>`).join("")}</div>
        <div class="sg-note">Running the dbt risk_screening analysis…</div>`;
      return;
    }
    if (r.error) {
      box.innerHTML = `<div class="sg-error-msg">Screening failed: ${esc(r.error)}</div>`;
      return;
    }
    const v = r.result;
    const classes = ["minor", "light", "moderate", "strong", "major"];
    const maxC = Math.max(1, ...classes.map((k) => v[k + "_count"] || 0));
    const nearby = S.events
      .filter((e) => e.mag >= Math.max(4.5, r.min_mag) && haversineKm(r.lat, r.lon, e.lat, e.lon) <= r.radius_km)
      .sort((a, b) => b.mag - a.mag || b.t.localeCompare(a.t)).slice(0, 5);
    box.innerHTML = `
      <div class="sg-grid2">
        <div class="sg-stat"><div class="v">${fmt(v.event_count)}</div><div class="l">Earthquakes M${r.min_mag}+</div></div>
        <div class="sg-stat"><div class="v">${v.annual_rate === null ? "n/a" : fmt(Math.round(v.annual_rate * 10) / 10)}</div><div class="l">Per year</div></div>
        <div class="sg-stat"><div class="v">${v.max_magnitude === null ? "none" : "M" + v.max_magnitude.toFixed(1)}</div><div class="l">Largest</div></div>
        <div class="sg-stat"><div class="v">${fmt(v.significant_count)}</div><div class="l">Significant</div></div>
        <div class="sg-stat"><div class="v">${v.days_since_last_event === null ? "none" : fmt(v.days_since_last_event)}</div><div class="l">Days since last</div></div>
        <div class="sg-stat"><div class="v">${fmt(v.covered_days)}</div><div class="l">Days with data</div></div>
      </div>
      <div class="sg-dist">
        ${classes.map((k) => `<div class="sg-dist-row"><span>${k}</span><span class="bar"><i style="width:${((v[k + "_count"] || 0) / maxC) * 100}%"></i></span><span class="c">${fmt(v[k + "_count"])}</span></div>`).join("")}
      </div>
      ${nearby.length ? `<div class="sg-note">Largest nearby (M4.5+)</div><div class="sg-list">${nearby.map((e) => `
        <button type="button" class="sg-list-row" data-event="${esc(e.id)}">
          <span class="sg-mag-badge ${e.mag >= 7 ? "big" : ""}">${e.mag.toFixed(1)}</span>
          <span><span class="p">${esc(e.place)}</span><br><span class="d">${esc(e.t)} UTC · ${fmt(Math.round(haversineKm(r.lat, r.lon, e.lat, e.lon)))} km away</span></span>
        </button>`).join("")}</div>` : ""}
      <div class="sg-note">Rate based on ${fmt(v.covered_days)} of ${fmt(v.period_days)} days with data · same SQL as the dbt analysis risk_screening.</div>`;
  }

  // ===== details =====
  function openEvent(e, fly) {
    S.detail = { kind: "event", e };
    if (fly && S.world) flyTo(e.lat, e.lon, Math.min(S.world.pointOfView().altitude, 1.1));
    const c = $("sg-detail");
    c.classList.remove("sg-hidden");
    syncCardClass();
    revealCard(c);
    refreshLayers();
    c.innerHTML = `
      <div class="sg-card-head">
        <span class="sg-mag-badge ${e.mag >= 7 ? "big" : ""}" style="font-size:17px;padding:6px 8px">M${e.mag.toFixed(1)}</span>
        <div class="t">
          <div class="kicker">Earthquake · ${esc(e.mt || "")}</div>
          <div class="name">${esc(e.place)}</div>
          <div class="sub">${esc(e.t)} UTC</div>
        </div>
        <button type="button" class="sg-x" data-act="close-detail" aria-label="Close details">✕</button>
      </div>
      <dl class="sg-dl">
        <dt>Depth</dt><dd>${fmt(e.depth)} km · ${depthClass(e.depth)}</dd>
        <dt>Location</dt><dd>${fmtLat(e.lat)}, ${fmtLon(e.lon)}</dd>
        <dt>Significance</dt><dd>${fmt(e.sig)}${e.sig >= 600 ? " · significant" : ""}</dd>
        <dt>Tsunami flag</dt><dd>${e.tsu ? "yes (information issued)" : "no"}</dd>
        <dt>Status</dt><dd>${esc(e.status)}</dd>
      </dl>
      <div class="sg-actions">
        <button type="button" class="sg-btn" data-act="screen-event">Screen 300 km around</button>
        <a class="sg-btn ghost" href="https://earthquake.usgs.gov/earthquakes/eventpage/${encodeURIComponent(e.id)}" target="_blank" rel="noopener noreferrer">USGS page ↗</a>
      </div>`;
  }

  function openCell(cell) {
    S.detail = { kind: "cell", c: cell };
    const inCell = S.events
      .filter((e) => Math.floor(e.lat) === cell.cell_lat && Math.floor(e.lon) === cell.cell_lon)
      .sort((a, b) => b.mag - a.mag).slice(0, 6);
    const c = $("sg-detail");
    c.classList.remove("sg-hidden");
    syncCardClass();
    revealCard(c);
    c.innerHTML = `
      <div class="sg-card-head">
        <div class="t">
          <div class="kicker">Grid cell · ${esc(cell.activity_tier)} activity</div>
          <div class="name">${fmtLat(cell.cell_lat)} – ${fmtLat(cell.cell_lat + 1)}, ${fmtLon(cell.cell_lon)} – ${fmtLon(cell.cell_lon + 1)}</div>
          <div class="sub">tier = relative activity in this data, not hazard</div>
        </div>
        <button type="button" class="sg-x" data-act="close-detail" aria-label="Close details">✕</button>
      </div>
      <div class="sg-grid2">
        <div class="sg-stat"><div class="v">${fmt(cell.count_m45)}</div><div class="l">M4.5+</div></div>
        <div class="sg-stat"><div class="v">${fmt(cell.event_count)}</div><div class="l">All events</div></div>
        <div class="sg-stat"><div class="v">M${cell.max_magnitude}</div><div class="l">Largest</div></div>
      </div>
      ${inCell.length ? `<div class="sg-note">Largest in this cell (M4.5+)</div><div class="sg-list">${inCell.map((e) => `
        <button type="button" class="sg-list-row" data-event="${esc(e.id)}">
          <span class="sg-mag-badge ${e.mag >= 7 ? "big" : ""}">${e.mag.toFixed(1)}</span>
          <span><span class="p">${esc(e.place)}</span><br><span class="d">${esc(e.t)} UTC · depth ${fmt(e.depth)} km</span></span>
        </button>`).join("")}</div>` : ""}
      <div class="sg-actions"><button type="button" class="sg-btn" data-act="screen-cell">Screen 150 km around</button></div>`;
  }

  function closeDetail() {
    S.detail = null;
    $("sg-detail").classList.add("sg-hidden");
    syncCardClass();
    refreshLayers();
  }
  function syncCardClass() {
    root.classList.toggle("has-card", !$("sg-screen").classList.contains("sg-hidden") || !$("sg-detail").classList.contains("sg-hidden"));
  }

  // ===== search =====
  function buildIndex() {
    const idx = [];
    for (const c of S.data.cities || []) idx.push({ type: "city", label: c.name, meta: c.country, lat: c.lat, lon: c.lon, hay: `${c.name} ${c.country}`.toLowerCase() });
    for (const r of S.data.regions) idx.push({ type: "region", label: r.region, meta: `${fmt(r.m45_count)} M4.5+ · ${fmt(r.event_count)} events`, lat: r.lat, lon: r.lon, hay: r.region.toLowerCase(), weight: r.event_count });
    for (const e of S.events) if (e.mag >= 6) idx.push({ type: "quake", label: e.place, meta: `M${e.mag.toFixed(1)} · ${e.t} UTC`, e, hay: e.place.toLowerCase(), weight: e.mag });
    S.index = idx;
  }
  const searchInput = $("sg-search-input"), results = $("sg-results");
  let options = [], active = -1;

  function highlight(label, q) {
    const i = label.toLowerCase().indexOf(q);
    if (!q || i < 0) return esc(label);
    return esc(label.slice(0, i)) + "<mark>" + esc(label.slice(i, i + q.length)) + "</mark>" + esc(label.slice(i + q.length));
  }
  function search(raw) {
    const q = raw.trim().toLowerCase();
    const out = [];
    const coord = q.match(/^(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)$/);
    if (coord) {
      const lat = Number(coord[1]), lon = Number(coord[2]);
      if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) out.push({ group: "Coordinates", type: "coord", label: `${fmtLat(lat)}, ${fmtLon(lon)}`, meta: "screen this point", lat, lon });
    }
    const magQ = q.match(/^m\s?(\d(?:\.\d)?)\+?$/);
    if (magQ) {
      const min = Number(magQ[1]);
      S.events.filter((e) => e.mag >= min).sort((a, b) => b.mag - a.mag).slice(0, 8)
        .forEach((e) => out.push({ group: `Earthquakes M${min}+`, type: "quake", label: e.place, meta: `M${e.mag.toFixed(1)} · ${e.t} UTC`, e }));
      return out;
    }
    if (!q) {
      S.data.regions.slice(0, 6).forEach((r) => out.push({ group: "Most active regions", type: "region", label: r.region, meta: `${fmt(r.m45_count)} M4.5+`, lat: r.lat, lon: r.lon }));
      out.push({ group: "Tips", type: "tip", label: "Type a city (Tokyo), a region (Chile), M7, or 35.6, 139.7", meta: "or click anywhere on the globe" });
      return out;
    }
    const scored = [];
    for (const it of S.index) {
      const i = it.hay.indexOf(q);
      if (i < 0) continue;
      const word = i === 0 || /[\s,(-]/.test(it.hay[i - 1]);
      scored.push({ it, s: (i === 0 ? 0 : word ? 1 : 2) - (it.weight ? Math.min(it.weight, 1e5) / 1e6 : 0) });
    }
    scored.sort((a, b) => a.s - b.s);
    const groups = { city: "Cities", region: "Regions", quake: "Earthquakes M6+" };
    for (const t of ["city", "region", "quake"]) {
      scored.filter((x) => x.it.type === t).slice(0, t === "quake" ? 4 : 5).forEach((x) => out.push({ ...x.it, group: groups[t] }));
    }
    return out;
  }
  function renderResults() {
    const q = searchInput.value.trim().toLowerCase();
    options = search(searchInput.value);
    active = options.findIndex((o) => o.type !== "tip");
    if (!options.length) {
      results.innerHTML = `<div class="sg-empty">No match for “${esc(searchInput.value)}”. Try a city, a region, M6, or “lat, lon”.</div>`;
    } else {
      let html = "", last = null;
      options.forEach((o, i) => {
        if (o.group !== last) { html += `<div class="sg-group">${esc(o.group)}</div>`; last = o.group; }
        const ic = o.type === "quake" ? `<span class="ic quake">M${o.e.mag.toFixed(0)}</span>` : o.type === "region" ? `<span class="ic">R</span>` : o.type === "coord" ? `<span class="ic">⌖</span>` : o.type === "tip" ? `<span class="ic">?</span>` : `<span class="ic">●</span>`;
        html += `<div class="sg-opt${i === active ? " active" : ""}" role="option" data-i="${i}">${ic}<div class="main"><div class="name">${highlight(o.label, q)}</div><div class="meta">${esc(o.meta)}</div></div></div>`;
      });
      results.innerHTML = html;
    }
    results.classList.add("open");
    searchInput.setAttribute("aria-expanded", "true");
  }
  function closeResults() { results.classList.remove("open"); searchInput.setAttribute("aria-expanded", "false"); }
  function choose(o) {
    if (!o || o.type === "tip") return;
    closeResults();
    searchInput.value = o.type === "quake" ? `M${o.e.mag.toFixed(1)} · ${o.label}` : o.label;
    searchInput.blur();
    if (o.type === "quake") openEvent(o.e, true);
    else if (o.type === "region") selectLocation({ lat: o.lat, lon: o.lon, label: `${o.label} (center of its earthquakes)`, short: o.label, kind: "region", radius: 600 });
    else if (o.type === "city") selectLocation({ lat: o.lat, lon: o.lon, label: `${o.label}, ${o.meta}`, short: o.label, kind: "city", radius: 300 });
    else selectLocation({ lat: o.lat, lon: o.lon, label: o.label, short: "Selected point", kind: "point" });
  }
  function setActive(i) {
    const opts = results.querySelectorAll(".sg-opt");
    if (!opts.length) return;
    active = (i + opts.length) % opts.length;
    opts.forEach((el, k) => el.classList.toggle("active", k === active));
    opts[active].scrollIntoView({ block: "nearest" });
  }

  on(searchInput, "input", renderResults);
  on(searchInput, "focus", renderResults);
  if (isPhone()) searchInput.placeholder = "Search a city, region or earthquake";
  on(searchInput, "keydown", (ev) => {
    if (ev.key === "ArrowDown") { ev.preventDefault(); setActive(active + 1); }
    else if (ev.key === "ArrowUp") { ev.preventDefault(); setActive(active - 1); }
    else if (ev.key === "Enter") { ev.preventDefault(); choose(options[active]); }
    else if (ev.key === "Escape") { closeResults(); searchInput.blur(); }
  });
  on(results, "mousedown", (ev) => {
    const o = ev.target.closest(".sg-opt");
    if (o) { ev.preventDefault(); choose(options[Number(o.dataset.i)]); }
  });
  on(searchInput, "blur", () => setTimeout(closeResults, 120));
  on(document, "keydown", (ev) => {
    const typing = /input|textarea|select/i.test(document.activeElement?.tagName || "");
    if (ev.key === "/" && !typing && root.isConnected) { ev.preventDefault(); searchInput.focus(); }
    if (ev.key === "Escape" && !typing) { if (S.detail) closeDetail(); else if (S.selection) clearSelection(); }
  });

  // ===== clicks (one delegated handler) =====
  on(root, "click", (ev) => {
    const t = ev.target.closest("[data-act],[data-mode],[data-min],[data-smin],[data-region],[data-event]");
    if (!t || !root.contains(t)) return;
    if (t.dataset.mode && t.dataset.mode !== S.mode) {
      S.mode = t.dataset.mode;
      if (S.mode === "hotspots") S.month = null;
      renderTimeline(); renderLegend(); refreshLayers();
    } else if (t.dataset.min && !t.disabled) {
      S.minMag = Number(t.dataset.min);
      renderTimeline(); refreshLayers();
    } else if (t.dataset.smin) {
      S.screenMin = Number(t.dataset.smin);
      root.querySelectorAll("#sg-screen-min button").forEach((b) => b.classList.toggle("on", b === t));
      requestScreening();
    } else if (t.dataset.region) {
      const r = S.data.regions.find((x) => x.region === t.dataset.region);
      if (r) selectLocation({ lat: r.lat, lon: r.lon, label: `${r.region} (center of its earthquakes)`, short: r.region, kind: "region", radius: 600 });
    } else if (t.dataset.event) {
      const e = S.events.find((x) => x.id === t.dataset.event);
      if (e) openEvent(e, true);
    } else {
      switch (t.dataset.act) {
        case "zoom-in": case "zoom-out": {
          const pov = S.world.pointOfView();
          S.world.pointOfView({ ...pov, altitude: clamp(pov.altitude * (t.dataset.act === "zoom-in" ? 0.6 : 1.6), 0.12, 4) }, 450);
          break;
        }
        case "reset": S.world.pointOfView(HOME, 1000); break;
        case "rotate": setRotating(!S.rotating); break;
        case "basemap": {
          S.basemap = BASEMAPS[S.basemap].next;
          S.world.globeTileEngineUrl(BASEMAPS[S.basemap].url);
          $("sg-attrib").textContent = BASEMAPS[S.basemap].attrib;
          t.title = `Switch to ${BASEMAPS[S.basemap].next === "dark" ? "dark map" : "satellite"}`;
          t.classList.toggle("on", S.basemap === "satellite");
          break;
        }
        case "panels": {
          const focus = root.classList.toggle("focus");
          t.classList.toggle("on", focus);
          t.title = focus ? "Show panels" : "Hide panels";
          setTimeout(fit, 380);
          break;
        }
        case "close-screen": clearSelection(); break;
        case "close-detail": closeDetail(); break;
        case "clear-month": S.month = null; renderTimeline(); refreshLayers(); break;
        case "screen-event": {
          const e = S.detail?.e;
          if (e) selectLocation({ lat: e.lat, lon: e.lon, label: `Around M${e.mag.toFixed(1)} · ${e.place}`, short: `M${e.mag.toFixed(1)}`, kind: "event", radius: 300 });
          break;
        }
        case "screen-cell": {
          const c = S.detail?.c;
          if (c) selectLocation({ lat: c.lat, lon: c.lon, label: `Cell ${fmtLat(c.cell_lat)}, ${fmtLon(c.cell_lon)}`, short: "Cell", kind: "cell", radius: 150 });
          break;
        }
        case "largest": break;
      }
    }
  });
  on($("k-max-list"), "click", (ev) => {
    const b = ev.target.closest("[data-largest]");
    const e = b && S.events.find((x) => x.id === b.dataset.largest);
    if (e) openEvent(e, true);
  });

  // ===== size =====
  // The globe fills its own element: the whole component on desktop, a box
  // under the top bar on phones (see the max-width: 760px rules in globe.css).
  function fit() {
    const el = $("sg-globe");
    if (S.world) S.world.width(el.clientWidth).height(el.clientHeight);
  }
  const ro = new ResizeObserver(debounce(() => {
    fit();
    if (S.data) { renderTrend(); renderMags(); renderTimeline(); }
  }, 120));
  ro.observe(root);
  ro.observe($("sg-globe"));

  // ===== boot =====
  loadScript(GLOBE_SRC).then(initGlobe).catch((err) => {
    $("sg-loading").style.display = "none";
    const e = $("sg-error");
    e.classList.remove("sg-hidden");
    e.innerHTML = `<b>The 3D globe could not load.</b><br><span class="muted">It needs internet access to the jsdelivr CDN and the map tiles. ${esc(err.message)}</span>`;
  });

  return {
    update(data, trigger) {
      S.trigger = trigger;
      if (data.version !== S.version) {
        S.version = data.version;
        setStatic({ ...data.static, cities: data.cities });
      }
      const sc = data.screening;
      if (sc && sc.request_id !== S.screening?.request_id) {
        S.screening = sc;
        if (S.pendingId === sc.request_id) S.pendingId = null;
        // restore the selection after a page reload (Python remembers the last screening)
        if (!S.selection && sc.lat !== undefined) {
          S.radius = sc.radius_km;
          S.screenMin = sc.min_mag;
          S.selection = { lat: sc.lat, lon: sc.lon, label: sc.label, short: sc.label, kind: "restored" };
          S.pendingId = null;
          buildScreenCard();
          renderLegend();
          refreshLayers();
        }
        renderScreenResults();
      }
    },
    destroy() {
      ro.disconnect();
      listeners.forEach((off) => off());
      if (S.world && S.world._destructor) S.world._destructor();
    },
  };
}

const apps = new WeakMap();

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  let app = apps.get(parentElement);
  if (!app) {
    app = createApp(parentElement);
    apps.set(parentElement, app);
  }
  app.update(data || {}, setTriggerValue);
  return () => {
    // called when Streamlit unmounts the component
    if (!parentElement.isConnected) {
      app.destroy();
      apps.delete(parentElement);
    }
  };
}
