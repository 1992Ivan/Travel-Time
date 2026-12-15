const COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#008080", "#9a6324", "#800000", "#808000", "#000075"];
const ANIM_MS = 1000;
let CFG = {}, map = null, chart = null, hchart = null;
const runs = {}; // run_id -> state
let colorIdx = 0;
const $ = (id) => document.getElementById(id);

function mapsReady() { return map !== null && window.google && google.maps; }

async function init() {
  CFG = await (await fetch("/api/config")).json();
  const routes = await (await fetch("/api/routes")).json();
  $("route").innerHTML = routes.map(r => `<option value="${r.id}">${r.name} (${r.id})</option>`).join("");
  chart = new Chart($("chart"), { type: "line", data: { datasets: [] },
    options: { animation: false, parsing: false, maintainAspectRatio: false,
      scales: { x: { type: "linear", title: { display: true, text: "elapsed (min)" } },
                y: { title: { display: true, text: "dynamic total ETA (min)" } } } } });
  if (CFG.maps_api_key) {
    const s = document.createElement("script");
    s.src = `https://maps.googleapis.com/maps/api/js?key=${CFG.maps_api_key}&v=weekly&libraries=marker,geometry&loading=async&callback=initMap`;
    s.async = true; document.head.appendChild(s);
  } else {
    $("banner").hidden = false;
    $("banner").textContent = "No GOOGLE_MAPS_API_KEY in .env: map disabled (cards and chart still work).";
  }
  const active = await (await fetch("/api/runs/active")).json();
  active.forEach(snapshot);
  connect();
  setInterval(animate, ANIM_MS);
}

window.initMap = async function () {
  const { Map } = await google.maps.importLibrary("maps");
  await google.maps.importLibrary("marker");
  map = new Map($("map"), { center: { lat: 1.35, lng: 103.85 }, zoom: 11, mapId: "DEMO_MAP_ID" });
  Object.values(runs).forEach(attachMap);
};

function ensureRun(meta) {
  let r = runs[meta.run_id];
  if (r) { r.meta = meta; return r; }
  r = runs[meta.run_id] = { meta, color: COLORS[colorIdx++ % COLORS.length], ticks: [], pathAhead: [], recvAt: Date.now(),
    route: [], traveled: [], visible: true, ds: null };
  r.ds = { label: label(meta), data: [], borderColor: r.color, backgroundColor: r.color, pointRadius: 2, tension: 0 };
  chart.data.datasets.push(r.ds);
  r.card = document.createElement("div"); r.card.className = "card"; r.card.style.borderColor = r.color;
  $("cards").prepend(r.card);
  attachMap(r);
  renderCard(r);
  return r;
}
const label = (m) => `${m.label || ""} ${m.route_id} ${(m.started_at || "").slice(11, 16)}`.trim();

function attachMap(r) {
  if (!mapsReady() || r.planned) return;
  r.planned = new google.maps.Polyline({ map, strokeOpacity: 0, strokeColor: r.color,
    icons: [{ icon: { path: "M 0,-1 0,1", strokeOpacity: 1, scale: 3 }, offset: "0", repeat: "14px" }], path: r.route });
  r.done = new google.maps.Polyline({ map, strokeColor: r.color, strokeWeight: 4, path: r.traveled });
  const pin = document.createElement("div"); pin.className = "pin"; pin.style.background = r.color;
  r.marker = new google.maps.marker.AdvancedMarkerElement({ map, content: pin, title: label(r.meta),
    position: r.traveled.length ? r.traveled[r.traveled.length - 1] : null });
  if (r.route.length) fitOnce(r);
}
let fitted = false;
function fitOnce(r) {
  if (fitted || !mapsReady() || !r.route.length) return;
  const b = new google.maps.LatLngBounds(); r.route.forEach(p => b.extend(p)); map.fitBounds(b); fitted = true;
}

function snapshot(s) {
  const r = ensureRun(s.meta);
  r.route = (s.route_points || []).map(p => ({ lat: p[0], lng: p[1] }));
  r.traveled = (s.traveled || []).map(p => ({ lat: p[0], lng: p[1] }));
  r.ticks = s.ticks || [];
  r.ds.data = r.ticks.map(t => ({ x: t.elapsed_time_s / 60, y: t.dynamic_total_eta_s / 60 }));
  r.pathAhead = s.path_ahead || [];
  r.recvAt = Date.now();
  if (r.planned) { r.planned.setPath(r.route); r.done.setPath(r.traveled); fitOnce(r); }
  renderCard(r); chart.update();
}

function connect() {
  const es = new EventSource("/api/stream");
  es.onopen = () => $("status").textContent = "live";
  es.onerror = () => $("status").textContent = "reconnecting...";
  es.addEventListener("run_started", e => { ensureRun(JSON.parse(e.data).meta); });
  es.addEventListener("tick", e => onTick(JSON.parse(e.data)));
  es.addEventListener("run_finished", e => { const d = JSON.parse(e.data); const r = runs[d.run_id]; if (r) { r.meta = d.meta; r.pathAhead = []; renderCard(r); } });
  es.addEventListener("alert", e => { $("banner").hidden = false; $("banner").textContent = "Alert: " + JSON.stringify(JSON.parse(e.data)); });
}

function onTick(d) {
  const r = runs[d.run_id] || ensureRun({ run_id: d.run_id, route_id: d.tick.route_id, label: d.tick.label, started_at: d.tick.timestamp, status: "running", departure_period: d.tick.departure_period });
  const t = d.tick;
  r.ticks.push(t);
  r.meta.status = "running";
  r.meta.reroute_count = t.reroute_count; r.meta.initial_eta_s = t.initial_eta_s;
  r.ds.data.push({ x: t.elapsed_time_s / 60, y: t.dynamic_total_eta_s / 60 });
  if (d.route_points) {
    r.route = d.route_points.map(p => ({ lat: p[0], lng: p[1] }));
    if (r.planned) { r.planned.setPath(r.route); fitOnce(r); }
  }
  r.traveled.push({ lat: t.lat, lng: t.lng });
  r.pathAhead = d.path_ahead; r.recvAt = Date.now();
  if (r.done) { r.done.setPath(r.traveled); r.marker.position = { lat: t.lat, lng: t.lng }; }
  renderCard(r); chart.update();
}

function animate() {
  const speed = CFG.speed || 1;
  for (const r of Object.values(runs)) {
    if (!r.marker || !r.visible || !r.pathAhead.length || r.meta.status !== "running") continue;
    const dt = ((Date.now() - r.recvAt) / 1000) * speed;
    const pa = r.pathAhead;
    let p = { lat: pa[pa.length - 1][0], lng: pa[pa.length - 1][1] };
    for (let i = 1; i < pa.length; i++) {
      if (dt <= pa[i][2]) {
        const f = (dt - pa[i - 1][2]) / Math.max(1e-6, pa[i][2] - pa[i - 1][2]);
        p = { lat: pa[i - 1][0] + (pa[i][0] - pa[i - 1][0]) * f, lng: pa[i - 1][1] + (pa[i][1] - pa[i - 1][1]) * f };
        break;
      }
    }
    r.marker.position = p;
  }
}

const mm = (s) => (s == null ? "-" : (s / 60).toFixed(1) + " min");
function renderCard(r) {
  const m = r.meta, t = r.ticks[r.ticks.length - 1];
  const init = m.initial_eta_s || (t && t.initial_eta_s), dyn = t ? +t.dynamic_total_eta_s : null;
  const delta = init && dyn != null ? ((dyn - init) / 60).toFixed(1) : "-";
  r.card.innerHTML = `<h3><span>${label(m)}</span><span class="st ${m.status}">${m.status}</span></h3>
    <div class="kv"><span>period</span><span>${m.departure_period || ""}</span>
    <span>elapsed</span><span>${t ? mm(+t.elapsed_time_s) : "-"}</span>
    <span>ETA remaining</span><span>${t ? mm(+t.eta_remaining_s) : "-"}</span>
    <span>dynamic total</span><span>${mm(dyn)}</span>
    <span>vs initial</span><span>${delta} min</span>
    <span>reroutes</span><span>${m.reroute_count || 0}</span></div>
    <label><input type="checkbox" ${r.visible ? "checked" : ""}> show</label>
    ${m.status === "running" || m.status === "pending" ? '<button class="cancel">Cancel</button>' : ""}`;
  r.card.querySelector("input").onchange = (e) => {
    r.visible = e.target.checked; r.ds.hidden = !r.visible;
    [r.planned, r.done].forEach(x => x && x.setMap(r.visible ? map : null));
    if (r.marker) r.marker.map = r.visible ? map : null; chart.update();
  };
  const c = r.card.querySelector(".cancel");
  if (c) c.onclick = () => fetch(`/api/runs/${m.run_id}`, { method: "DELETE" });
}

$("launch").onsubmit = async (e) => {
  e.preventDefault();
  const n = +$("count").value, gap = +$("stagger").value * 60;
  const vehicles = Array.from({ length: n }, (_, i) => ({ route: $("route").value, label: $("label").value, start_delay_s: i * gap }));
  const res = await fetch("/api/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ vehicles, period: "Manual" }) });
  if (!res.ok) alert((await res.json()).detail);
};

$("tab-live").onclick = () => { $("live").hidden = false; $("hist").hidden = true; $("tab-live").className = "on"; $("tab-hist").className = ""; };
$("tab-hist").onclick = () => { $("live").hidden = true; $("hist").hidden = false; $("tab-hist").className = "on"; $("tab-live").className = ""; };
$("hload").onclick = async () => {
  const d = $("hdate").value;
  const list = await (await fetch("/api/runs" + (d ? `?date=${d}` : ""))).json();
  $("hlist").innerHTML = list.map(m => `<label><input type="checkbox" value="${m.run_id}"> ${label(m)} [${m.status}] ${m.departure_period || ""}</label>`).join("");
  $("hlist").querySelectorAll("input").forEach(i => i.onchange = drawHist);
};
async function drawHist() {
  const ids = [...$("hlist").querySelectorAll("input:checked")].map(i => i.value);
  const datasets = [];
  for (const [k, id] of ids.entries()) {
    const r = await (await fetch(`/api/runs/${id}`)).json();
    datasets.push({ label: label(r.meta), borderColor: COLORS[k % COLORS.length], pointRadius: 1,
      data: r.ticks.map(t => ({ x: t.elapsed_time_s / 60, y: t.dynamic_total_eta_s / 60 })) });
  }
  if (hchart) hchart.destroy();
  hchart = new Chart($("hchart"), { type: "line", data: { datasets },
    options: { animation: false, parsing: false, maintainAspectRatio: false, scales: { x: { type: "linear" } } } });
}

init();
