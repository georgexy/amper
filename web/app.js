/* Aplicația de telefon pentru amper — fără dependențe externe. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const nf = (d) => new Intl.NumberFormat(LOC, { minimumFractionDigits: d, maximumFractionDigits: d });
const N0 = nf(0), N1 = nf(1), N2 = nf(2), N3 = nf(3);
const num = (v, d = 1) => (v == null || isNaN(v) ? "–" : [N0, N1, N2, N3][d].format(v));
function watts(w, html = true) {
  if (w == null) return "–";
  const a = Math.abs(w);
  const [v, u] = a >= 1000 ? [num(w / 1000, a >= 10000 ? 1 : 2), "kW"] : [num(w, 0), "W"];
  return html ? `${v}<small>${u}</small>` : `${v} ${u}`;
}
function duration(h) {
  if (h == null || !isFinite(h)) return "";
  if (h > 72) return `${num(h / 24, 0)} zile`;
  const hh = Math.floor(h), mm = Math.round((h - hh) * 60);
  return hh ? `${hh} h ${mm ? mm + " min" : ""}`.trim() : `${mm} min`;
}
const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" });
const dayTime = (ts) => new Date(ts * 1000).toLocaleString(LOC, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return `acum ${Math.round(s)} s`;
  if (s < 3600) return `acum ${Math.round(s / 60)} min`;
  return `la ${dayTime(ts)}`;
}

const SERIES = ["#63B7E6", "#4FD1B5", "#B39DF5", "#F48FB1", "#F0A35E", "#9CCC65"];
const FAULT_RULES = { not_charging: "nu se încarcă", charge_mos_off: "încărcare oprită", discharge_mos_off: "descărcare oprită",
  comm_lost: "fără date", cell_low: "celulă descărcată", temp_high: "prea cald", temp_low_charge: "prea rece",
  low_soc: "aproape goală", cell_high: "celulă prea sus", cell_delta: "dezechilibrată", soc_divergence: "rămâne în urmă",
  bms_alarm: "avertisment BMS", bms_protection: "protecție BMS", mos_forced_off: "oprit din Amper" };

/* „Daly 2: BMS-ul a OPRIT încărcarea (MOSFET încărcare OFF)” → textul principal + detaliile (ce e în paranteze) */
function splitDetail(m) {
  const short = [], det = [];
  let cur = [], depth = 0;
  for (const ch of String(m || "")) {
    if (ch === "(" && ++depth === 1) { cur = []; continue; }
    if (ch === ")" && depth) { if (--depth === 0) { det.push(cur.join("").trim()); continue; } }
    (depth ? cur : short).push(ch);
  }
  if (depth) return [m, ""];
  const text = short.join("").replace(/\s{2,}/g, " ").replace(/ :/g, ":").trim();
  return [text || m, det.filter(Boolean).join("; ")];
}
// la Alerte apare doar textul scurt; atingerea unei alerte arată/ascunde detaliile (ținute minte peste redesenări)
const openAlerts = new Set();
function alertText(m, key) {
  const [short, det] = splitDetail(m);
  const open = openAlerts.has(key);
  return `<span data-ak="${esc(key)}"><b>${esc(short)}</b>${det ? `<small class="det" ${open ? "" : "hidden"}>${esc(det)}</small>` : ""}</span>`;
}
document.addEventListener("click", (e) => {
  const go = e.target.closest(".al-go");
  if (go) return openNotifUrl(go.dataset.url);
  const row = e.target.closest("#al-active .row, #al-hist .row");
  const det = row && $(".det", row);
  if (!det) return;
  const k = $("[data-ak]", row).dataset.ak;
  openAlerts.has(k) ? openAlerts.delete(k) : openAlerts.add(k);
  det.hidden = !openAlerts.has(k);
  row.classList.toggle("open", !det.hidden);
});

const state = { histReq: 0, info: null, snap: null, view: "now", hours: 24, lastMsg: 0, ws: null, sheetDev: null, energy: [],
  look: "cadrane", day: null, dayDrawn: null };

/* ------------------------------------------------------------------ pornire */
async function api(path, opts) {
  const r = await fetch(path, { credentials: "same-origin", ...opts });
  if (r.status === 401) { showLogin(); throw new Error("auth"); }
  if (r.status === 403) {
    const j = await r.clone().json().catch(() => ({}));
    if (j.reset_local) { showResetLocal(j.error); throw new Error("reset"); }
  }
  return r.json();
}

async function boot() {
  if (!boot.i18n) { boot.i18n = true; I18N.start(); }
  const q = new URLSearchParams(location.search).get("tema");   // ecranul HDMI: ?tema=flux
  if (q && LOOKS[q]) savePref("look", q);
  setLook(q && LOOKS[q] ? q : loadPref("look", "cadrane"));
  renderLooks();
  try {
    state.info = await api("/api/info");
  } catch (e) {
    if (e.message !== "auth" && e.message !== "reset") { showDown(); setTimeout(boot, 3000); }
    return;
  }
  bootDown = 0;
  if ((state.info.lang || "ro") !== LANG) {            // limba Pi-ului s-a schimbat (de pe alt telefon)
    try { localStorage.setItem("lang", state.info.lang || "ro"); if (localStorage.getItem("lang") === (state.info.lang || "ro")) return location.reload(); } catch {}
  }
  $("#set-lang-sub").textContent = LANG === "en" ? "English" : "Română";
  I18N.setNames(state.info.devices.map((d) => d.name));
  $("#login").hidden = true;
  if (state.info.setup_needed) return openSetup(false);
  if (state.info.password_reset) return openSetup(false, "password", true);
  $("#app").hidden = false;
  $("#simnote").hidden = !state.info.simulated;
  // sus: AmperPro / AmperLite; numele instalației pe rândul de sub antet, cu 📍 (varianta C, cerut 2026-11-01)
  if (state.info.site_name) {
    document.title = `Amper · ${state.info.site_name}`;
    $("#site-line-name").textContent = state.info.site_name;
    $("#site-line").hidden = false;
  }
  renderEdition();
  connect();
  loadEnergy();
  setInterval(loadEnergy, 60000);
  loadDay();
  setInterval(loadDay, 300000);
  const v = new URLSearchParams(location.search).get("v");
  if (v === "alerts") { show("alerts"); history.replaceState(null, "", location.pathname); }
  if (v === "update") { show("settings"); showPanel("update"); history.replaceState(null, "", location.pathname); }
  if (v === "cells") { show("cells"); history.replaceState(null, "", location.pathname); }
  if (v === "night") { show("report"); history.replaceState(null, "", location.pathname); }
  if (v === "forecast") { show("forecast"); history.replaceState(null, "", location.pathname); }
  if (v === "capacity") { show("capacity"); history.replaceState(null, "", location.pathname); }
  if (v === "device") { openDevice(new URLSearchParams(location.search).get("id")); history.replaceState(null, "", location.pathname); }
  $("#set-about-sub").textContent = `Amper ${isPro() ? "Pro" : "Lite"} ${state.info.version || ""} · actualizări, Pi-ul`;
  setInterval(tickConn, 1000);
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  setTimeout(() => histBackground(true), 1500);    // istoricul, adus în fundal: Istoric se deschide gata încărcat
}

function showLogin() {
  $("#app").hidden = true;
  $("#login").hidden = false;
  $("#pw").hidden = $("#pwgo").hidden = $('label[for="pw"]').hidden = false;    // după mesajul „nu răspunde”
  $("#pwerr").textContent = "";
  $("#pw").focus();
}
$("#pwgo").onclick = async () => {
  const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: $("#pw").value }) });
  if (r.ok) return boot();
  const j = await r.json().catch(() => ({}));
  $("#pwerr").textContent = r.status === 429 ? j.error : "Parola nu e corectă.";
};
$("#pw").addEventListener("keydown", (e) => e.key === "Enter" && $("#pwgo").click());

/* Scrierile importante (BMS, invertor, WiFi, actualizare) cer parola aplicației din nou. O ținem minte doar în
   memoria paginii, 5 minute, ca să nu fie cerută la fiecare setare dintr-o serie. */
const pwCache = { v: "", until: 0 };
// iPhone: un dialog închis cu tastatura încă deschisă lăsa bara de jos (position: fixed) la înălțimea tastaturii,
// în mijlocul ecranului (raportat 2026-12-08). Întâi se închide tastatura, apoi dialogul.
function closeDlg(d) {
  const a = document.activeElement;
  if (a && d.contains(a)) a.blur();
  d.close();
}
// … și, dacă tastatura dispare oricum, pagina se repoziționează (iOS nu o face mereu singur)
if (window.visualViewport) {
  let vvh = visualViewport.height;
  visualViewport.addEventListener("resize", () => {
    const h = visualViewport.height;
    if (h > vvh + 80) requestAnimationFrame(() => { window.scrollBy(0, 1); window.scrollBy(0, -1); });
    vvh = h;
  });
}
function askPassword(msg) {
  const d = $("#pwask");
  $("#pwask-msg").textContent = msg || "Scrie parola aplicației ca să confirmi.";
  const inp = $("#pwask-in");
  inp.value = "";
  d.showModal();
  inp.focus({ preventScroll: true });              // pe loc: pe iPhone, tastatura se deschide doar în aceeași atingere
  return new Promise((res) => {
    const done = (v) => { closeDlg(d); $("#pwask-ok").onclick = $("#pwask-no").onclick = null; res(v); };
    const send = () => {
      if (!inp.value) { $("#pwask-msg").textContent = "Scrie parola aplicației."; inp.focus(); return; }
      done(inp.value);
    };
    $("#pwask-ok").onclick = send;
    $("#pwask-no").onclick = () => done(null);
    // nu `e.key === "Enter" && send()`: un `false` întors de onkeydown anulează tasta, deci nu se mai putea scrie
    inp.onkeydown = (e) => { if (e.key === "Enter") send(); };
    d.oncancel = () => done(null);
  });
}
async function securePost(url, body = {}) {
  let msg = "";
  for (let i = 0; i < 3; i++) {
    const pw = Date.now() < pwCache.until ? pwCache.v : await askPassword(msg);
    if (pw == null) throw new Error("Anulat.");
    const r = await fetch(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...body, app_password: pw }) });
    const j = await r.json().catch(() => ({}));
    if (r.status === 403 && j.bad_password) { pwCache.until = 0; msg = "Parola nu e corectă. Încearcă din nou."; continue; }
    if (r.status === 429) { pwCache.until = 0; throw new Error(j.error); }
    if (r.ok) { pwCache.v = pw; pwCache.until = Date.now() + 5 * 60000; }
    return { r, j };
  }
  throw new Error("Parola nu e corectă.");
}

/* ------------------------------------------------------------------ date live */
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  let ws;
  try { ws = new WebSocket(`${proto}://${location.host}/api/ws`); } catch { return poll(); }
  state.ws = ws;
  ws.onmessage = (ev) => { state.lastMsg = Date.now(); onSnap(JSON.parse(ev.data)); };
  ws.onclose = () => { state.ws = null; setTimeout(connect, 3000); };
  ws.onerror = () => ws.close();
}
async function poll() {
  try { onSnap(await api("/api/live")); state.lastMsg = Date.now(); } catch {}
  if (!state.ws) setTimeout(poll, 5000);
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && (!state.ws || state.ws.readyState > 1)) connect();
});

function tickConn() {
  const el = $("#conn");
  const age = (Date.now() - state.lastMsg) / 1000;
  const ok = state.lastMsg && age < 20;
  el.className = "conn " + (ok ? "ok" : state.lastMsg ? "bad" : "");
  el.querySelector("span").textContent = !state.lastMsg ? "Se conectează…" : ok ? "Live" : `Fără legătură de ${Math.round(age)} s`;
}

/* Actualizare automată: când pe Pi apare o versiune nouă a aplicației, pagina se reîncarcă singură
   (pe toate telefoanele și pe ecranul HDMI). Nu în timpul unei editări; cel mult o dată pe minut. */
function checkVersion(v) {
  if (!v) return;
  if (!state.appVersion) { state.appVersion = v; return; }
  if (v === state.appVersion || state.reloading || state.updating) return;
  if ($("#edit").open || $("#sheet").open || state.view === "bms" || document.activeElement?.matches?.("input, select")) return;
  let last = 0;
  try { last = +sessionStorage.getItem("reloadedAt") || 0; } catch {}
  if (Date.now() - last < 60000) return;
  state.reloading = true;
  try { sessionStorage.setItem("reloadedAt", Date.now()); } catch {}
  const go = () => fetch("/api/health", { cache: "no-store" }).then((r) => (r.ok ? location.reload() : (state.reloading = false)),
    () => (state.reloading = false));
  navigator.serviceWorker?.getRegistration?.().then((r) => r?.update()).then(go, go) || go();
}

function onSnap(s) {
  checkVersion(s.app_version);
  state.snap = s;
  renderNow();
  renderBadge();
  if (state.view === "alerts") { renderActiveAlerts(); markAlertsSeen(); }
  if (state.sheetDev) renderSheet();
}

/* ------------------------------------------------------------------ ecranul ACUM */
// doar dispozitivele care au răspuns măcar o dată (cele nelegate nu se afișează)
const connected = (d) => d.connected !== false;
// pe ecran apar doar modulele care comunică acum; cele deconectate dau doar notificare (și apar în Alerte)
function packs() {
  return Object.values(state.snap?.devices || {}).filter((d) => d.kind === "pack" && connected(d) && !d.stale);
}
function inverters() {
  return Object.values(state.snap?.devices || {}).filter((d) => d.kind === "inverter" && connected(d));
}
// cu mai multe invertoare: „Invertor 1”, „Invertor 2”… după ordinea din config (ca pe server), oricare ar fi marca
function invLabel(d) {
  const all = Object.values(state.snap?.devices || {}).filter((x) => x.kind === "inverter");
  return all.length > 1 ? `Invertor ${all.findIndex((x) => x.id === d.id) + 1}` : d.name;
}
/* Mai multe invertoare în paralel (ex. două Growatt SPF pe aceeași casă și aceeași baterie): un „invertor” comun
   cu puterile adunate (panouri, consum, rețea, baterie), tensiunile medii și temperatura cea mai mare; `parts` = fiecare. */
function combineInverters(list) {
  if (list.length < 2) return list[0];
  const live = list.filter((d) => !d.stale && d.reading), rs = live.map((d) => d.reading);
  const vals = (k) => rs.map((r) => r[k]).filter((v) => v != null);
  const sum = (k) => (vals(k).length ? vals(k).reduce((a, b) => a + b, 0) : null);
  const avg = (k) => (vals(k).length ? sum(k) / vals(k).length : null);
  const max = (k) => (vals(k).length ? Math.max(...vals(k)) : null);
  const first = (k) => (vals(k).length ? vals(k)[0] : null);
  const statuses = [...new Set(rs.map((r) => r.status))];
  const named = (k) => live.flatMap((d) => (d.reading[k] || []).map((w) => `${invLabel(d)}: ${w}`));
  const faulty = live.filter((d) => d.reading.fault_code);
  const reading = rs.length ? {
    ...rs[0],
    pv_power: sum("pv_power"), load_power: sum("load_power"), ac_in_power: sum("ac_in_power"), battery_power: sum("battery_power"),
    load_percent: avg("load_percent"), battery_voltage: avg("battery_voltage"), output_voltage: first("output_voltage"),
    ac_in_voltage: first("ac_in_voltage"), ac_in_freq: first("ac_in_freq"), inverter_temp: max("inverter_temp"), dcdc_temp: max("dcdc_temp"),
    status: statuses.length === 1 ? statuses[0] : live.map((d) => `${invLabel(d)}: ${d.reading.status || "–"}`).join(" · "),
    fault_code: faulty.length ? faulty[0].reading.fault_code : 0,
    fault_text: faulty.map((d) => `${invLabel(d)}: ${d.reading.fault_text || "defect " + d.reading.fault_code}`).join("; ") || null,
    warnings: named("warnings"), notices: named("notices"),
    // fiecare intrare PV = un string, numerotate la rând: String 1, String 2…
    strings: live.flatMap((d) => [[d.reading.pv_voltage, d.reading.pv_current],
      ...(d.reading.pv2_voltage >= 10 ? [[d.reading.pv2_voltage, d.reading.pv2_current]] : [])])
      .map(([v, a], i) => [`String ${i + 1}`, v, a]),
  } : null;
  return { id: "_all", name: `${list.length} invertoare`, kind: "inverter", stale: !live.length, reading, parts: list,
    connected: true, error: list.filter((d) => d.stale).map((d) => `${invLabel(d)} nu comunică`).join("; ") || null };
}
function inverter() {
  return combineInverters(inverters());
}
function alertsFor(id) {
  return (state.snap?.alerts || []).filter((a) => a.device === id);
}

function packStatus(d) {
  const r = d.reading;
  const al = alertsFor(d.id);
  const crit = al.find((a) => a.level === "critical");
  const warn = al.find((a) => a.level === "warning");
  let cls = "idle", tag = "";
  if (r) {
    if (r.current > 0.3) cls = "charging";
    else if (r.current < -0.3) cls = "discharging";
  }
  if (d.stale) return { cls: "stale fault", tag: "fără date" };
  if (crit) return { cls: cls + " fault", tag: FAULT_RULES[crit.rule] || "alarmă" };
  if (r && r.charge_mos === false) return { cls: cls + " fault", tag: "încărcare oprită" };
  if (r && r.discharge_mos === false) return { cls: cls + " fault", tag: "descărcare oprită" };
  if (warn) return { cls: cls + " warn", tag: FAULT_RULES[warn.rule] || "atenție" };
  if (r?.balancing) tag = "echilibrează";
  return { cls, tag };
}

/* Datele comune temelor: banca, invertorul, starea pachetelor. */
const todayStr = () => new Date().toLocaleDateString("sv-SE");
function homeData() {
  const s = state.snap, b = s.bank || {};
  const inv = inverter();
  const ir = inv && !inv.stale ? inv.reading : null;
  const bp = ir && ir.battery_power != null ? ir.battery_power : b.power;   // + = intră în baterie
  const list = packs().map((d) => ({ d, ...packStatus(d) }));
  const bad = list.filter((x) => x.cls.includes("fault")), warn = list.filter((x) => x.cls.includes("warn"));
  const mode = b.current > 0.5 ? "charging" : b.current < -0.5 ? "discharging" : "idle";
  let health;
  if (!list.length) health = { cls: "stale", text: "Niciun pachet conectat" };
  else if (bad.length) health = { cls: "fault", text: bad.length === 1 ? `${bad[0].d.name}: ${bad[0].tag}` : `${bad.length} pachete cu probleme` };
  else if (warn.length) health = { cls: "warn", text: `${warn[0].d.name}: ${warn[0].tag}` };
  else health = { cls: "ok", text: list.length === 1 ? "1 pachet OK" : `${list.length} pachete OK` };
  const modeText = mode === "charging" ? `Se încarcă cu ${watts(bp, false)}` :
    mode === "discharging" ? `Se descarcă cu ${watts(Math.abs(bp), false)}` : b.packs ? "În repaus" : "Fără date";
  const eta = !b.hours ? "" : mode === "charging" ? `plină în circa ${duration(b.hours)}` :
    mode === "discharging" ? `ajunge pentru circa ${duration(b.hours)}` : "";
  const autonomy = mode === "discharging" ? b.hours : b.kwh && ir?.load_power > 50 ? (b.kwh * 1000) / ir.load_power : null;
  const today = state.energy.find((r) => r.day === todayStr()) || {};
  const week = state.energy.slice(-7).reduce((a, r) => a + (r.pv_kwh || 0), 0);
  return { b, inv, ir, bp, list, mode, modeText, eta, health, autonomy, today, week,
    capKwh: b.capacity_kwh ?? null };            // pe server, cu tensiunea nominală a fiecărui pachet
}

const ICON = {
  sun: '<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/>',
  home: '<path d="M3 11.5 12 4l9 7.5M5.5 9.5V20h13V9.5M10 20v-5.5h4V20"/>',
  inv: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 14h6M9 17h6M13 6l-2 3h2l-2 3"/>',
  grid: '<path d="M8 3 6 21M16 3l2 18M7.5 8h9M7 13h10M12 3v18"/>',
  batt: '<rect x="3" y="7" width="16" height="10" rx="2"/><path d="M21 10.5v3M9 12h4M11 10v4"/>',
};
const icon = (k) => `<svg viewBox="0 0 24 24">${ICON[k]}</svg>`;
const kv = (v, u, d = 0) => (v == null ? "–" : `${num(v, d)}<span class="u">${u}</span>`);
function put(root, k, html) { root.querySelectorAll(`[data-k="${k}"]`).forEach((e) => { if (e._h !== html) e.innerHTML = e._h = html; }); }
/* bara de jos: inelul din mijloc = SOC-ul băncii; fulger la încărcare, căsuță la descărcare, „!” roșu la avarie */
const NAV_IC = {
  charging: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  discharging: '<path d="M4 11.5 12 4.5l8 7V20H4z"/>',
  fault: '<path d="M12 4v10M12 19v.5"/>',
};
function navState(h) {
  const btn = $(".nav-now"), soc = h.b.soc;
  const st = h.health.cls === "fault" ? "fault" : soc == null ? "idle" : h.mode;
  if (btn.dataset.st !== st) { btn.dataset.st = st; $("#nav-ic").innerHTML = NAV_IC[st] || ""; }
  $("#nav-soc").textContent = soc == null ? "–" : num(soc, 0);
  const C = 2 * Math.PI * 34, f = Math.max(0, Math.min(100, soc ?? 0)) / 100;
  $("#nav-arc").setAttribute("stroke-dasharray", `${f * C} ${C}`);
}
function modeClass(el, h, extra = "") { el.className = `${extra} mode-${h.mode} ${h.health.cls === "fault" ? "fault" : ""}`.trim(); }

/* ---------- butonul „i” de la panouri (toate temele): tensiunea și curentul PV de acum ---------- */
const PV_I = `<button class="pv-i" data-pvinfo aria-label="Tensiunea și curentul panourilor">i</button>`;
function pvInfoHtml() {
  const ir = homeData().ir;
  if (!ir) return "Invertorul nu trimite date acum.";
  const row = (name, v, a) => `<div><span>${name}</span><b>${v == null ? "–" : num(v, 1) + " V"}</b><b>${a == null ? "–" : num(a, 1) + " A"}</b></div>`;
  if (ir.strings) return `<div class="pvp-h"><span></span><span>Tensiune</span><span>Curent</span></div>
    ${ir.strings.map(([n, v, a]) => row(esc(n), v, a)).join("")}`;          // mai multe invertoare: fiecare string
  const two = ir.pv2_voltage >= 10;
  return `<div class="pvp-h"><span></span><span>Tensiune</span><span>Curent</span></div>
    ${row(two ? "PV1" : "Panouri", ir.pv_voltage, ir.pv_current)}${two ? row("PV2", ir.pv2_voltage, ir.pv2_current) : ""}`;
}
function pvInfoShow(btn) {
  const pop = $("#pvpop");
  if (!pop.hidden && pop._btn === btn) { pop.hidden = true; return; }
  pop._btn = btn;
  pop.innerHTML = pvInfoHtml();
  pop.hidden = false;
  const r = btn.getBoundingClientRect(), w = pop.offsetWidth;
  pop.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`;
  // dedesubt, dacă are loc deasupra barei de jos; altfel deasupra butonului
  const below = r.bottom + 8 + pop.offsetHeight < innerHeight - 110;
  pop.style.top = `${(below ? r.bottom + 8 : r.top - 8 - pop.offsetHeight) + scrollY}px`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-pvinfo]");
  if (b) { e.preventDefault(); e.stopPropagation(); return pvInfoShow(b); }
  if (!e.target.closest("#pvpop")) $("#pvpop").hidden = true;
}, true);

/* ---------- tema Cadrane ---------- */
const ARC = Math.PI * 56, RING = 2 * Math.PI * 62;
const GAUGES = [["pv", "Panouri", "--sun"], ["load", "Consum", "--load"], ["bat", "Baterie", "--charge"], ["temp", "Invertor", "--cell"]];
const cadrane = {
  html: () => `
    <div class="k-gauges">${GAUGES.map(([k, l, c]) => `
      <div class="card k-g" style="--gc:var(${c})"${k === "temp" ? ' data-open="inverter" role="button" tabindex="0"' : ""}><svg viewBox="0 0 140 78"><path class="trk" d="M14 72 A56 56 0 0 1 126 72"/>
        <path class="arc" data-g="${k}" d="M14 72 A56 56 0 0 1 126 72" stroke-dasharray="0 ${ARC}"/></svg>
        <div class="val num" data-k="g-${k}">–</div><div class="lbl"><span data-k="l-${k}">${l}</span>${k === "pv" ? PV_I : ""}</div>${k === "pv" || k === "load"
          ? `<div class="sub" data-k="s-${k}"></div>` : ""}</div>`).join("")}</div>
    <button class="card k-hero" data-open="packs" aria-label="Bateria — vezi pachetele">
      <div class="k-batt"><div class="cap"></div><div class="body"><div class="fill"></div><i></i><i></i><i></i></div>
        <div class="c"><b><span data-k="soc">–</span><sup>%</sup></b></div></div>
      <div class="k-ht"><div class="k">Energie rămasă</div><div class="v" data-k="kwh">–</div>
        <span class="pill" data-k="mode"></span><div class="eta" data-k="eta"></div><div class="health" data-k="health"></div></div>
    </button>
    <section class="card k-day"><h3><span>Azi</span><span data-k="day"></span></h3><svg data-k="chart" viewBox="0 0 330 92" preserveAspectRatio="none"></svg></section>
    <div class="inv-line" data-k="inv" data-open="inverter" role="button" tabindex="0"></div>`,
  update(root, h) {
    const { b, ir, bp } = h;
    modeClass(root.querySelector(".k-hero"), h, "card k-hero");
    root.querySelector(".k-batt .fill").style.height = `${Math.max(0, Math.min(100, b.soc ?? 0))}%`;
    put(root, "soc", b.soc == null ? "–" : num(b.soc, 0));
    put(root, "kwh", b.kwh == null ? "–" : `${num(b.kwh, 1)} <span class="u">din ${num(h.capKwh, 1)} kWh</span>`);
    put(root, "mode", (h.mode === "charging" ? "▲ " : h.mode === "discharging" ? "▼ " : "") + h.modeText);
    put(root, "eta", h.eta);
    put(root, "health", h.health.text);
    root.querySelector('[data-k="health"]').className = "health " + h.health.cls;
    const g = { pv: [ir?.pv_power, 4000, "W"], load: [ir?.load_power, 5000, "W"], bat: [bp == null ? null : Math.abs(bp), 5000, "W"],
      temp: [ir?.inverter_temp, 80, "°C"] };
    for (const [k, [v, max, u]] of Object.entries(g)) {
      const f = v == null ? 0 : Math.min(1, v / Math.max(max, v));
      root.querySelector(`[data-g="${k}"]`).setAttribute("stroke-dasharray", `${v ? Math.max(3, f * ARC) : 0} ${ARC}`);
      put(root, "g-" + k, u === "W" ? watts(v) : kv(v, u));
    }
    root.querySelector('[data-g="bat"]').style.stroke = h.mode === "discharging" ? "var(--cell)" : "var(--charge)";
    put(root, "l-bat", bp > 20 ? "Baterie, intră" : bp < -20 ? "Baterie, iese" : "Baterie");
    put(root, "s-pv", h.today.pv_kwh == null ? "" : `produs azi <b>${num(h.today.pv_kwh, 1)} kWh</b>`);
    put(root, "s-load", h.today.load_kwh == null ? "" : `consumat azi <b>${num(h.today.load_kwh, 1)} kWh</b>`);
    const part = (l, v) => `<span class="nw">${l} <b>${num(v, 1)} kWh</b></span>`;      // rândul se rupe doar între ele
    put(root, "day", h.today.pv_kwh == null ? "" : [part("produs", h.today.pv_kwh), part("consumat", h.today.load_kwh),
      part("din rețea", h.today.ac_in_kwh || 0)].join(" · "));
    put(root, "inv", invLine(h));
    drawDay(root.querySelector('[data-k="chart"]'));
  },
};

// frecvența rețelei / generatorului (cerută 2026-11-30, pe toate temele); goală când nu e tensiune la intrare
const gridHz = (ir) => (ir?.ac_in_voltage > 50 && ir?.ac_in_freq > 1 ? `${num(ir.ac_in_freq, 1)} Hz` : "");
function invLine({ inv, ir }) {
  if (!inv) return "";
  if (!ir) return `${esc(inv.name)}: fără date ${inv.error ? "(" + esc(inv.error) + ")" : ""}`;
  // puterea luată acum din rețea (W sub 1000, kW peste; cerută 2026-12-05), apoi tensiunea și frecvența
  const grid = [ir.ac_in_power != null ? watts(ir.ac_in_power, false).replace(" ", "\u00a0") : "",
    gridHz(ir) ? `${num(ir.ac_in_voltage, 0)} V · ${gridHz(ir)}` : ""].filter(Boolean).join(" · ");
  return `${esc(inv.name)}: ${esc(ir.status || "–")}, ${num(ir.battery_voltage, 1)} V, ${num(ir.inverter_temp, 0)} °C` +
    (grid ? `, rețea ${grid}` : "") +
    (ir.fault_code ? `, DEFECT ${ir.fault_code}: ${esc(ir.fault_text || "")}` : "") +
    (ir.warnings?.length ? `, avertisment: ${esc(ir.warnings.join("; "))}` : "");
}

/* graficul zilei (producție și consum), din istoricul invertorului */
// rândurile mai multor invertoare, adunate pe același moment (puterile); fiecare invertor are aceleași intervale
function sumRows(lists, keys = ["pv_power", "load_power", "ac_in_power"]) {
  if (lists.length < 2) return lists[0] || [];
  const by = new Map();
  for (const rows of lists) for (const r of rows) {
    const k = Math.round(r.t), o = by.get(k) || { t: r.t };
    for (const key of keys) if (r[key] != null) o[key] = (o[key] || 0) + r[key];
    by.set(k, o);
  }
  return [...by.values()].sort((a, b) => a.t - b.t);
}
async function loadDay() {
  const invs = (state.info?.devices || []).filter((d) => d.kind === "inverter");
  if (!invs.length) return;
  const mid = new Date(); mid.setHours(0, 0, 0, 0);
  const hours = (Date.now() - mid) / 3600000;
  try {
    const all = await Promise.all(invs.map((inv) => api(`/api/history?device=${encodeURIComponent(inv.id)}&hours=${Math.max(0.1, hours)}&points=144`)));
    state.day = { t0: mid / 1000, rows: sumRows(all.map((r) => r.rows || [])) };
    state.dayDrawn = null;
    if (state.snap) renderNow();
  } catch {}
}
function drawDay(svg) {
  if (!svg || !state.day || state.dayDrawn === svg) return;
  state.dayDrawn = svg;
  const { t0, rows } = state.day, W = 330, H = 92;
  const max = Math.max(1000, ...rows.map((r) => Math.max(r.pv_power || 0, r.load_power || 0))) * 1.08;
  const X = (t) => ((t - t0) / 86400) * W, Y = (v) => H - 2 - (v / max) * (H - 6);
  const line = (k) => rows.filter((r) => r[k] != null).map((r, i) => `${i ? "L" : "M"}${X(r.t).toFixed(1)} ${Y(r[k]).toFixed(1)}`).join(" ");
  const pv = line("pv_power"), ld = line("load_power");
  const last = rows.length ? X(rows[rows.length - 1].t) : 0, first = rows.length ? X(rows[0].t) : 0;
  svg.innerHTML = `<defs><linearGradient id="dpv" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#F3B840" stop-opacity=".5"/>
    <stop offset="1" stop-color="#F3B840" stop-opacity="0"/></linearGradient></defs>
    ${[6, 12, 18].map((h) => `<line x1="${(h / 24) * W}" y1="0" x2="${(h / 24) * W}" y2="${H}" stroke="var(--line)" stroke-dasharray="2 4"/>`).join("")}
    ${pv ? `<path d="${pv} L${last} ${H} L${first} ${H}Z" fill="url(#dpv)"/><path d="${pv}" fill="none" stroke="#F3B840" stroke-width="2" vector-effect="non-scaling-stroke"/>` : ""}
    ${ld ? `<path d="${ld}" fill="none" stroke="#C9A6F0" stroke-width="2" vector-effect="non-scaling-stroke"/>` : ""}
    ${rows.length ? "" : `<text x="8" y="50" fill="var(--muted)" font-size="13">Încă nu sunt date pentru azi.</text>`}`;
}

/* ---------- tema Flux de energie ---------- */
// coordonate în viewBox 360 × 330; bateria e sub diagramă
const FLUX = {
  pv: "M72 156 C72 194 128 205 152 213", load: "M208 213 C232 205 288 194 288 156",
  bat: "M180 247 L180 330", grid: "M58 290 C100 290 148 262 160 240",
};
const flux = {
  html: () => `<div class="f-wrap">
    <div class="f-diag">
      <svg class="lines" viewBox="0 0 360 330">${Object.entries(FLUX).map(([k, d]) =>
        `<path class="ln" data-ln="${k}" d="${d}"/><path class="dots" data-dots="${k}" d="${d}"/>`).join("")}</svg>
      <div class="f-node" style="left:20%;top:19%;--c:var(--sun)"><div class="disc">${icon("sun")}</div><div class="w" data-k="pv">–</div><div class="l">Panouri ${PV_I}</div><div class="t" data-k="tpv"></div></div>
      <div class="f-node" style="left:80%;top:19%;--c:var(--load)"><div class="disc">${icon("home")}</div><div class="w" data-k="load">–</div><div class="l">Consum casă</div><div class="t" data-k="tld"></div></div>
      <div class="f-node sm" data-open="inverter" role="button" tabindex="0" aria-label="Invertor" style="left:50%;top:69%;--c:var(--cell)"><div class="disc" style="width:64px;height:64px">${icon("inv")}</div></div>
      <div class="f-node sm" data-k-cls="grid" style="left:11%;top:88%;--c:var(--muted)"><div class="disc">${icon("grid")}</div><div class="l" data-k="grid">Rețea</div><div class="t" data-k="tgr"></div></div>
      <div class="f-inv" data-k="inv" data-open="inverter" role="button" tabindex="0" style="left:62%;top:71%"></div>
    </div>
    <button class="f-batt" data-open="packs" aria-label="Bateria — vezi pachetele">
      <div class="f-bl"><span data-k="flow"></span><b data-k="bw"></b><span data-k="etal"></span><b data-k="eta"></b></div>
      <div class="f-bico"><div class="f-link"></div><div class="f-cap"></div><div class="f-cell"><div class="f-fill"></div><b><span data-k="soc">–</span>%</b></div></div>
      <div class="f-br"><span>Total:</span><b data-k="cap"></b><span>Actual:</span><b data-k="kwh"></b></div>
    </button></div>`,
  update(root, h) {
    const { b, ir, bp } = h;
    const ac = ir?.ac_in_power || 0;
    const flows = {
      pv: [ir?.pv_power, "var(--sun)", false], load: [ir?.load_power, "var(--load)", false],
      bat: [bp == null ? null : Math.abs(bp), h.mode === "discharging" ? "var(--cell)" : "var(--charge)", bp < 0],
      grid: [ac, "var(--muted)", false],
    };
    for (const [k, [w, c, rev]] of Object.entries(flows)) {
      const ln = root.querySelector(`[data-ln="${k}"]`), dots = root.querySelector(`[data-dots="${k}"]`);
      ln.style.stroke = c; dots.style.stroke = `color-mix(in srgb, ${c} 45%, #fff)`;
      ln.classList.toggle("off", !(w > 20));
      dots.classList.toggle("on", w > 20);
      dots.classList.toggle("rev", !!rev);
      dots.style.setProperty("--dur", `${Math.max(0.7, 3 - (w || 0) / 1500).toFixed(1)}s`);
    }
    // legătura invertor → baterie continuă sub diagramă, până la baterie
    const link = root.querySelector(".f-link"), [bw, bc, brev] = flows.bat;
    link.style.setProperty("--lc", bc); link.classList.toggle("on", bw > 20); link.classList.toggle("rev", !!brev);
    root.querySelector(".f-diag").className = `f-diag mode-${h.mode}`;
    put(root, "pv", watts(ir?.pv_power));
    put(root, "load", watts(ir?.load_power));
    const gridOn = ir?.ac_in_voltage > 50;
    root.querySelector('[data-k-cls="grid"]').classList.toggle("dim", !gridOn);
    // puterea luată acum din rețea, pe rândul „Rețea” (un rând în plus nu încape pe ecranele mici)
    const gw = ir ? ` <b>${watts(ac, false)}</b>` : "";
    put(root, "grid", ir?.ac_in_voltage == null ? `Rețea${gw}` : `Rețea${gw}<br>${num(ir.ac_in_voltage, 0)} V${gridHz(ir) ? ` · ${gridHz(ir)}` : ""}`);
    put(root, "inv", ir ? `Invertor · ${num(ir.inverter_temp, 0)} °C<b>${esc(ir.status || "–")}</b>`
      : h.inv ? `${esc(h.inv.name)}: fără date` : "");
    modeClass(root.querySelector(".f-batt"), h, "f-batt");
    root.querySelector(".f-fill").style.height = `calc(${Math.max(0, Math.min(100, b.soc ?? 0))}% - 12px)`;
    put(root, "soc", b.soc == null ? "–" : num(b.soc, 0));
    // stânga bateriei, ca dreapta: eticheta ștearsă, valoarea albă dedesubt
    const moving = h.mode !== "idle" && bp != null, chg = h.mode === "charging";
    put(root, "flow", moving ? (chg ? "Se încarcă:" : "Se descarcă:") : "Stare:");
    put(root, "bw", moving ? watts(Math.abs(bp)) : esc(h.modeText));
    // puterea din stânga: verde la încărcare, roșu la descărcare (pe linie nu se mai scrie)
    root.querySelector('[data-k="bw"]').className = moving ? (chg ? "chg" : "dis") : "";
    const full = moving && b.hours ? duration(b.hours).replace(/(\d) (h|min|zile|zi)\b/g, "$1\u00a0$2") : "";
    put(root, "etal", full ? (chg ? "Încărcare completă:" : "Descărcare completă:") : "");
    put(root, "eta", full);
    put(root, "cap", kv(h.capKwh, "kWh", 1));
    put(root, "kwh", kv(b.kwh, "kWh", 1));
    // erorile nu apar sub baterie: se văd în ecranul Bateriile
    const today = (label, v) => v == null ? "" : `${label} <b>${num(v, 1)} kWh</b>`;
    put(root, "tpv", today("produs azi", h.today.pv_kwh));
    put(root, "tld", today("consumat azi", h.today.load_kwh));
    put(root, "tgr", today("din rețea azi", h.today.pv_kwh == null ? null : h.today.ac_in_kwh || 0));
  },
};

/* ---------- tema Carduri ---------- */
const carduri = {
  html: () => `
    <section class="c-head"><div class="st" data-k="st" data-open="inverter" role="button" tabindex="0"></div>
      <div class="c-sum"><div>Produs azi<b data-k="tpv">–</b></div><div>Din rețea azi<b data-k="tgr">–</b></div><div>Consumat azi<b data-k="tld">–</b></div><div>7 zile<b data-k="tw">–</b></div></div></section>
    <button class="card c-batt" data-open="packs" aria-label="Bateria — vezi pachetele">
      <div class="c-row"><div class="soc"><span data-k="soc">–</span><sup>%</sup></div>
        <div class="r">Energie rămasă<b data-k="kwh">–</b><span data-k="volt"></span></div></div>
      <div class="c-bar"><div class="body">${"<i></i>".repeat(10)}</div><div class="nub"></div></div>
      <div class="c-mode" data-k="mode"></div>
      <div class="c-chips" data-k="chips"></div>
      <div class="c-foot"><span class="health" data-k="health"></span><b>Toate bateriile ›</b></div>
    </button>
    <section class="card c-list">${[["pv", "Panouri solare", "--sun", "sun"], ["load", "Consum casă", "--load", "home"],
      ["bat", "Baterie", "--charge", "batt"], ["grid", "Rețea", "--muted", "grid"]].map(([k, l, c, i]) => `
      <div class="c-it" style="--ic:var(${c})" data-it="${k}"><div class="c-ico">${icon(i)}</div>
        <div class="m"><div class="k"><span data-k="l-${k}">${l}</span>${k === "pv" ? PV_I : ""}</div><div class="tr"><i data-bar="${k}"></i></div>${k !== "bat" ? `<div class="s" data-k="s-${k}"></div>` : ""}</div><div class="v" data-k="v-${k}">–</div></div>`).join("")}</section>`,
  update(root, h) {
    const { b, ir, bp } = h;
    put(root, "st", `${h.ir ? esc(ir.status || "") : "Invertor: fără date"}${ir ? ` · ${num(ir.inverter_temp, 0)} °C` : ""} ›`);
    put(root, "tpv", kv(h.today.pv_kwh, "kWh", 1));
    put(root, "tld", kv(h.today.load_kwh, "kWh", 1));
    put(root, "tgr", h.today.pv_kwh == null ? "–" : kv(h.today.ac_in_kwh || 0, "kWh", 1));
    put(root, "tw", kv(h.week, "kWh", 1));
    modeClass(root.querySelector(".c-batt"), h, "card c-batt");
    put(root, "soc", b.soc == null ? "–" : num(b.soc, 0));
    put(root, "kwh", b.kwh == null ? "–" : `${num(b.kwh, 1)} / ${num(h.capKwh, 1)} kWh`);
    put(root, "volt", b.voltage ? `${num(b.voltage, 1)} V` : "");
    const segs = (b.soc ?? 0) / 10;
    root.querySelectorAll(".c-bar .body i").forEach((el, i) => {
      el.className = i < Math.floor(segs) ? "f" : "";
      el.style.background = i === Math.floor(segs) && segs % 1 > 0.05
        ? `linear-gradient(90deg, var(--mc) ${(segs % 1) * 100}%, var(--panel-2) 0)` : "";
    });
    put(root, "mode", (h.mode === "charging" ? "▲ " : h.mode === "discharging" ? "▼ " : "") + h.modeText + (h.eta ? " · " + h.eta : ""));
    put(root, "chips", h.list.map((x) => `<span class="${x.cls.includes("fault") ? "fault" : x.cls.includes("warn") ? "warn" : ""}">${esc(x.d.name)}
      <b>${x.d.stale || x.d.reading?.soc == null ? "–" : num(x.d.reading.soc, 0) + "%"}</b></span>`).join(""));
    put(root, "health", h.health.text);
    root.querySelector('[data-k="health"]').className = "health " + h.health.cls;
    const vals = { pv: [ir?.pv_power, 4000], load: [ir?.load_power, 5000], bat: [bp == null ? null : Math.abs(bp), 5000] };
    for (const [k, [v, max]] of Object.entries(vals)) {
      put(root, "v-" + k, watts(v));
      root.querySelector(`[data-bar="${k}"]`).style.width = `${v == null ? 0 : Math.min(100, (v / Math.max(max, v)) * 100)}%`;
    }
    root.querySelector('[data-it="bat"]').style.setProperty("--ic", h.mode === "discharging" ? "var(--cell)" : "var(--charge)");
    put(root, "l-bat", bp > 20 ? "Baterie, intră" : bp < -20 ? "Baterie, iese" : "Baterie");
    put(root, "v-grid", kv(ir?.ac_in_voltage, "V") + (gridHz(ir) ? `<small class="hz">${gridHz(ir)}</small>` : ""));
    put(root, "s-pv", h.today.pv_kwh == null ? "" : `produs azi <b>${num(h.today.pv_kwh, 1)} kWh</b>`);
    put(root, "s-load", h.today.load_kwh == null ? "" : `consumat azi <b>${num(h.today.load_kwh, 1)} kWh</b>`);
    put(root, "s-grid", ir ? `din rețea acum <b>${watts(ir.ac_in_power ?? 0, false).replace(" ", "\u00a0")}</b>` : "");
    root.querySelector('[data-bar="grid"]').style.width = ir?.ac_in_voltage > 50 ? "100%" : "0";
  },
};

/* Tema „Casă” (cerută 2026-11-07): scena 3D din casa3d.js (three.js, încărcat doar pentru tema asta), pe tot ecranul.
   Etichetele și fișa cu detalii sunt HTML aici; atingerea unui element (pe scenă sau pe etichetă) deschide fișa lui. */
const CASA_COL = { pv: "#FFB627", bat: "#3DDC84", load: "#A98BFF", grid: "#45B4FF", inv: "#C9D3DA" };
const CASA_GO = { bat: "packs", pv: "inverter", inv: "inverter" };   // unde duce „i” de pe etichetă
const CASA_IC = { pv: "sun", bat: "batt", load: "home", grid: "grid", inv: "inv" };
const casa = { api: null, loading: false, failed: false, sel: null, h: null, hinted: false };
const casaCell = (v, k, c = "") => `<div><b${c ? ` style="color:${c}"` : ""}>${v}</b><span>${k}</span></div>`;
function casaInfo(kind, h) {
  const { b, ir, bp, today } = h;
  if (kind === "pv") return { t: "Panouri", s: ir?.pv_power > 20 ? "produc acum" : "nu produc acum", big: watts(ir?.pv_power),
    body: `<div class="cs-grid">${casaCell(today.pv_kwh == null ? "–" : `${num(today.pv_kwh, 1)} kWh`, "produs azi", CASA_COL.pv)}
      ${casaCell(`${num(h.week, 1)} kWh`, "în ultimele 7 zile")}</div><div class="cs-pv">${pvInfoHtml()}</div>`, go: ["hist", "Istoricul producției"] };
  if (kind === "bat") {
    const cells = h.list.map((x) => x.d.reading).filter((r) => r && r.cell_min != null);
    const lo = cells.length ? Math.min(...cells.map((r) => r.cell_min)) : null, hi = cells.length ? Math.max(...cells.map((r) => r.cell_max)) : null;
    return { t: "Baterie", s: h.modeText, big: `${b.soc == null ? "–" : num(b.soc, 0)}<small>%</small>`, bar: b.soc,
      body: `${h.eta ? `<div class="cs-sub">${esc(h.eta)}</div>` : ""}<div class="cs-grid">
        ${casaCell(bp == null ? "–" : `${bp > 0 ? "+" : ""}${watts(bp, false)}`, bp > 20 ? "încărcare" : bp < -20 ? "descărcare" : "putere", CASA_COL.bat)}
        ${casaCell(b.kwh == null ? "–" : `${num(b.kwh, 1)} / ${num(h.capKwh, 1)} kWh`, "energie rămasă")}
        ${casaCell(b.voltage == null ? "–" : `${num(b.voltage, 1)} V`, "tensiune")}
        ${casaCell(lo == null ? "–" : `${num(lo, 3)}–${num(hi, 3)} V`, "celule min–max")}</div>`, go: ["packs", "Bateriile, pe module"] };
  }
  if (kind === "load") return { t: "Consum casă", s: "acum", big: watts(ir?.load_power),
    body: `<div class="cs-grid">${casaCell(today.load_kwh == null ? "–" : `${num(today.load_kwh, 1)} kWh`, "consumat azi", CASA_COL.load)}
      ${casaCell(today.ac_in_kwh == null ? "–" : `${num(today.ac_in_kwh, 1)} kWh`, "din rețea azi")}
      ${casaCell(ir?.load_percent == null ? "–" : `${num(ir.load_percent, 0)} %`, "din puterea invertorului")}
      ${casaCell(h.autonomy ? duration(h.autonomy) : "–", "ajunge bateria")}</div>`, go: ["hist", "Istoricul consumului"] };
  if (kind === "inv") return { t: "Invertor", s: esc(h.inv?.name || ""), big: esc(ir?.fault_code ? `Defect ${ir.fault_code}` : ir?.status || "–"),
    body: `${ir?.fault_text ? `<div class="cs-sub bad">${esc(ir.fault_text)}</div>` : ""}<div class="cs-grid">
      ${casaCell(ir?.output_voltage == null ? "–" : `${num(ir.output_voltage, 0)} V · ${num(ir.output_freq, 1)} Hz`, "ieșire")}
      ${casaCell(ir?.inverter_temp == null ? "–" : `${num(ir.inverter_temp, 0)} °C`, "temperatură")}
      ${casaCell(ir?.battery_voltage == null ? "–" : `${num(ir.battery_voltage, 1)} V`, "baterie, la invertor")}
      ${casaCell(ir?.warnings?.length ? esc(ir.warnings[0]) : "niciunul", "avertismente")}</div>`, go: ["inverter", "Invertorul"] };
  return { t: "Rețea", s: ir?.ac_in_power > 20 ? "se folosește acum" : "nefolosită acum", big: watts(ir?.ac_in_power ?? 0),
    body: `<div class="cs-grid">${casaCell(today.ac_in_kwh == null ? "–" : `${num(today.ac_in_kwh, 1)} kWh`, "din rețea azi", CASA_COL.grid)}
      ${casaCell(ir?.ac_in_voltage > 50 ? `${num(ir.ac_in_voltage, 0)} V` : "fără tensiune", "tensiune rețea")}
      ${casaCell(gridHz(ir) || "–", "frecvență rețea")}</div>`, go: null };
}
function casaSheet() {
  const el = $("#cs-sheet");
  if (!el) return;
  if (!casa.sel || !casa.h) { el.classList.toggle("open", false); return; }
  const d = casaInfo(casa.sel, casa.h), c = CASA_COL[casa.sel];
  el.innerHTML = `<div class="cs-hd"><span class="cs-ic" style="background:${c}">${icon(CASA_IC[casa.sel])}</span>
      <div><b>${d.t}</b><small>${d.s}</small></div><button class="cs-x" aria-label="Închide">×</button></div>
    <div class="cs-big num" style="color:${c}">${d.big}</div>
    ${d.bar != null ? `<div class="cs-bar"><i style="width:${Math.max(0, Math.min(100, d.bar))}%"></i></div>` : ""}${d.body}
    ${d.go ? `<button class="cs-more" data-go="${d.go[0]}">${d.go[1]} ›</button>` : ""}`;
  el.querySelector(".cs-x").onclick = () => casaPick(null);
  const more = el.querySelector(".cs-more");
  if (more) more.onclick = () => { casaPick(null); show(more.dataset.go); };
  el.classList.toggle("open", true);
}
function casaPick(kind) {
  if (kind && !casa.hinted) {
    casa.hinted = true;
    try { localStorage.setItem("casaHint2", "1"); } catch {}
    const hint = $("#cs-hint");
    if (hint) hint.hidden = true;
  }
  casa.sel = kind && casa.sel !== kind ? kind : null;
  $$(".cs-tag").forEach((t) => t.classList.toggle("on", t.dataset.kind === casa.sel));
  casaSheet();
}
function casaFrame(pos) {
  for (const [k, [x, y]] of Object.entries(pos)) {
    const t = document.querySelector(`.cs-tag[data-kind="${k}"]`);
    if (t) t.style.transform = `translate(${x.toFixed(0)}px, ${y.toFixed(0)}px) translate(-50%, -100%)`;
  }
}
/* Pe iPhone, scena poate să nu pornească uneori (fișierul nedescărcat la revenirea în aplicație, prea multe
   contexte WebGL, contextul pierdut în fundal): reîncercăm singuri de câteva ori, mesajul apare doar la final,
   cu „Reîncearcă”; la revenirea în aplicație se reîncearcă din nou. */
const CASA_RETRY = [1000, 3000, 8000];
async function casaMount(root) {
  if (casa.api || casa.loading || casa.failed || casa.timer) return;
  casa.loading = true;
  try {
    const m = await import("./casa3d.js");
    const host = root.querySelector(".cs-host");
    if (!host || !host.isConnected) return;
    if (!host.dataset.noZoom) {                       // iPhone: gesturile din scenă nu măresc pagina (doar camera 3D)
      host.dataset.noZoom = "1";
      for (const ev of ["gesturestart", "gesturechange", "dblclick"]) host.addEventListener(ev, (e) => e.preventDefault(), { passive: false });
      let lastEnd = 0;
      host.addEventListener("touchend", (e) => {      // a doua atingere rapidă = dublă atingere → fără zoom de pagină
        if (e.timeStamp - lastEnd < 350 && e.changedTouches.length === 1 && e.touches.length === 0) e.preventDefault();
        lastEnd = e.timeStamp;
      }, { passive: false });
    }
    if (!m.supported()) throw new Error("webgl");
    casa.api = m.mount(host, { onPick: (k) => casaPick(k), onFrame: casaFrame, onLost: () => casaLost(root),
      onMove: (on) => {
        const r = root.querySelector(".cs-reset");
        if (r) r.hidden = !on;
        const hint = $("#cs-hint");                 // a învățat să rotească: indicația nu mai e necesară
        if (on && hint && !hint.hidden) { hint.hidden = true; try { localStorage.setItem("casaHint2", "1"); } catch {} }
      } });
    casa.tries = 0;
    const fb = root.querySelector(".cs-fail");
    if (fb) fb.hidden = true;
    if (casa.h) casa.update(root, casa.h);
  } catch (e) {
    console.warn("Casă 3D:", e);
    const wait = CASA_RETRY[casa.tries || 0];
    casa.tries = (casa.tries || 0) + 1;
    if (wait != null) casa.timer = setTimeout(() => { casa.timer = 0; if (root.isConnected) casaMount(root); }, wait);
    else {
      casa.failed = true;
      const fb = root.querySelector(".cs-fail");
      if (fb) fb.hidden = false;
    }
  } finally { casa.loading = false; }
}
function casaLost(root) {                     // contextul WebGL pierdut: refacem scena
  casa.api?.dispose();
  casa.api = null;
  setTimeout(() => { if (root.isConnected && !document.hidden) casaMount(root); }, 500);
}
function casaRetry() {
  const root = $("#home");
  if (drawnLook !== "casa" || !root || casa.api || casa.loading) return;
  casa.failed = false;
  casa.tries = 0;
  casaMount(root);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) casaRetry(); });
casa.html = () => {
  let hint = "";
  try { hint = localStorage.getItem("casaHint2") ? "" : `<div class="cs-hint" id="cs-hint">Atinge panourile, bateria sau casa pentru detalii. Rotește casa cu un deget, apropie cu două.</div>`; } catch {}
  return `<div class="cs-wrap">
    <div class="cs-host"></div>
    ${["grid", "pv", "inv", "load", "bat"].map((k) => `<button class="cs-tag" data-kind="${k}"><span class="cs-ic" style="background:${CASA_COL[k]}">${icon(CASA_IC[k])}</span>
      <span><b class="num" data-k="ct-${k}">–</b><small data-k="cl-${k}"></small></span>${CASA_GO[k] ? `<span class="cs-i" role="button" aria-label="Deschide ecranul" data-go="${CASA_GO[k]}">i</span>` : ""}</button>`).join("")}
    <button class="cs-reset" hidden aria-label="Vederea inițială">⟲</button>
    ${hint}<div class="cs-sheet" id="cs-sheet"></div>
    <div class="cs-fail" hidden><b>Tema 3D nu merge pe acest ecran</b><span>Browserul nu are grafică 3D (WebGL). Alege altă temă din Setări → Teme.</span><button class="btn sm cs-retry">Reîncearcă</button></div>
  </div>`;
};
casa.update = (root, h) => {
  casa.h = h;
  const rb = root.querySelector(".cs-retry");
  if (rb) rb.onclick = casaRetry;
  const rv = root.querySelector(".cs-reset");
  if (rv) rv.onclick = () => casa.api?.resetView();
  $$(".cs-tag", root).forEach((t) => (t.onclick = (e) => {
    e.stopPropagation();
    const i = e.target.closest(".cs-i");             // „i” de lângă valoare = ecranul cu setări (cerut 2026-11-08)
    if (i) { casaPick(null); show(i.dataset.go); } else casaPick(t.dataset.kind);
  }));
  const ir = h.ir, bp = h.bp, pv = ir?.pv_power ?? 0, ld = ir?.load_power ?? 0, ac = ir?.ac_in_power ?? 0;
  put(root, "ct-pv", watts(ir?.pv_power, false)); put(root, "cl-pv", "Panouri");
  put(root, "ct-load", watts(ir?.load_power, false)); put(root, "cl-load", "Consum casă");
  put(root, "ct-grid", watts(ir ? ac : null, false)); put(root, "cl-grid", gridHz(ir) ? `Rețea · ${gridHz(ir)}` : "Rețea");
  put(root, "ct-inv", !ir ? "–" : ir.fault_code ? `Defect ${ir.fault_code}` : "Funcționează"); put(root, "cl-inv", "Invertor");
  put(root, "ct-bat", `${h.b.soc == null ? "–" : num(h.b.soc, 0) + " %"}${bp == null ? "" : ` · ${bp > 0 ? "+" : ""}${watts(bp, false)}`}`);
  put(root, "cl-bat", h.mode === "charging" ? "Baterie, se încarcă" : h.mode === "discharging" ? "Baterie, se descarcă" : "Baterie");
  const hr = new Date().getHours();
  // norii de acum, din prognoza meteo salvată pe Pi (cerut 2026-11-19); cerut din nou la 10 minute
  if (!casa.skyAt || Date.now() - casa.skyAt > 600000) {
    casa.skyAt = Date.now();
    api("/api/sky").then((r) => {
      casa.cloud = r.cloud ?? null;
      casa.wx = { kind: r.kind || "clear", intensity: r.intensity || 0, snow_cm: r.snow_cm || 0 };   // ploaie, ninsoare, ceață, furtună
      casa.api?.set({ cloud: casa.cloud, weather: casa.wx });
    }).catch(() => {});
  }
  casa.api?.set({ night: pv < 30 && (hr >= 18 || hr < 7), soc: h.b.soc, cloud: casa.cloud ?? null, weather: casa.wx,
    flows: { pv: pv > 20 ? 1 : 0, bat: bp > 20 ? 1 : bp < -20 ? -1 : 0, load: ld > 20 ? 1 : 0, grid: ac > 20 ? 1 : 0 } });
  if (casa.sel) casaSheet();
  casaMount(root);
};
casa.leave = () => {
  casa.api?.dispose(); casa.api = null; casa.sel = null; casa.skyAt = 0;
  clearTimeout(casa.timer); casa.timer = 0; casa.tries = 0; casa.failed = false;   // la revenirea în temă, de la capăt
};

const LOOKS = {
  cadrane: { name: "Cadrane", desc: "Inel cu încărcarea, cadrane și graficul zilei", sw: "conic-gradient(#52C98F 0 75%, #2A4255 0)", c: "#63B7E6", ...cadrane },
  flux: { name: "Flux de energie", desc: "Soare → invertor → casă și baterie, cu energia în mișcare", sw: "radial-gradient(circle at 50% 40%, #F3B840 0 22%, #18303F 24%)", c: "#F3B840", ...flux },
  carduri: { name: "Carduri", desc: "Antet portocaliu, baterie pe segmente, listă cu bare", sw: "linear-gradient(135deg, #E08A2E, #8E3320)", c: "#FF8A3D", ...carduri },
  casa: { name: "Casă 3D", desc: "Casa ta în 3D, cu energia în mișcare; atinge un element pentru detalii", sw: "linear-gradient(160deg, #7fb4d6 0 45%, #86b86a 46% 100%)", c: "#3DDC84", ...casa },
};
let drawnLook = null;

function renderNow() {
  const s = state.snap;
  if (!s) return;
  const home = $("#home");
  const L = LOOKS[state.look] || LOOKS.cadrane;
  if (drawnLook !== state.look) {
    LOOKS[drawnLook]?.leave?.();
    home.innerHTML = L.html();
    drawnLook = state.look;
    state.dayDrawn = null;
    $$("[data-open=packs]", home).forEach((el) => (el.onclick = () => show("packs")));
    $$("[data-open=inverter]", home).forEach((el) => (el.onclick = () => show("inverter")));
  }
  const hd = homeData();
  L.update(home, hd);
  navState(hd);
  if (!$("#pvpop").hidden) $("#pvpop").innerHTML = pvInfoHtml();            // valorile se schimbă la fiecare citire
  if (state.view === "packs") renderPacks();
  if (state.view === "inverter") renderInverterLive();
  if (state.view === "settings") renderDaly();

  // alertele nu mai apar ca bannere pe ecranul principal: doar la Alerte (cifra roșie de pe buton)
}

/* ------------------------------------------------------------------ ecranul BATERIILE */
// Bluetooth: numele modulului (ca în aplicația Daly de pe telefon) și adresa — ca să știi care baterie e care
// celulele din ultima citire completă (Daly: au lipsit cadre la citirea de acum)
const cellsOld = (r) => (r.raw?.cells_age != null ? ` · <span class="old" title="Au lipsit celule (${esc(r.raw.cells_missing)}); arăt ultima citire completă">de acum ${r.raw.cells_age} s</span>` : "");
function bleId(r) {
  const n = r.raw?.ble_name, mac = r.raw?.ble_mac;
  if (!n && !mac) return "";
  const both = n && mac && !n.toUpperCase().includes(mac.replace(/:/g, ""));
  return `<div class="pk-id"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7l10 10-5 4V3l5 4L7 17"/></svg>${esc(n || mac)}${both ? ` · ${esc(mac)}` : ""}</div>`;
}
/* SOC afișat: calculat de Amper (soc_est.py) sau citit din BMS — o setare pe Pi (cerută 2026-11-22) */
const socSrc = () => state.snap?.soc_source || "amper";
function socOther(d) {
  const i = d.soc_info;
  if (!i || !i.differs || i.soc == null || i.soc_bms == null) return "";
  const amper = socSrc() === "amper";
  return `<small class="soc-alt ${i.mismatch ? "bad" : ""}" title="${esc(i.mismatch || "")}">${amper ? "BMS" : "Amper"} ${num(amper ? i.soc_bms : i.soc, 0)}%</small>`;
}
// „~” = neancorat (până la prima încărcare completă); atingerea spune și de unde a pornit (cerut 2026-12-06)
const SOC_START = { bms: "pornit de la SOC-ul din BMS", module: "pornit de la celelalte module din bancă",
  tensiune: "pornit după tensiune" };
function socApproxText(i) {
  const from = SOC_START[i.start_from];
  return t("aproximativ, până la prima încărcare completă") + (from ? "; " + t(from) : "");
}
const socApprox = (d) => (socSrc() === "amper" && d.soc_info && !d.soc_info.anchored ? `<span class="soc-tilde" title="${esc(socApproxText(d.soc_info))}" data-tip="${esc(socApproxText(d.soc_info))}">~</span>` : "");
document.addEventListener("click", (e) => {
  const tip = e.target.closest(".soc-tilde[data-tip]");
  if (!tip) return;
  e.stopPropagation();
  toast(tip.dataset.tip);
}, true);
function renderSocSrc() {
  $$("#soc-src button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.s === socSrc()));
}
$$("#soc-src button").forEach((b) => (b.onclick = async () => {
  if (b.dataset.s === socSrc()) return;
  try {
    const r = await fetch("/api/soc/source", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: b.dataset.s }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
    if (state.snap) state.snap.soc_source = j.source;
    renderSocSrc();
  } catch (e) { alert(e.message); }
}));

function renderPacks() {
  const h = homeData(), b = h.b;
  renderSocSrc();
  $("#pk-soc").textContent = b.soc == null ? "–" : `${num(b.soc, 0)}%`;
  const temps = h.list.flatMap((x) => (x.d.stale ? [] : x.d.reading?.temps || []));
  $("#pk-sum").innerHTML = [["Rămas", kv(b.kwh, "kWh", 1)], ["Curent", b.current == null ? "–" : `${b.current > 0 ? "+" : ""}${num(b.current, 1)} A`],
    ["Tensiune", kv(b.voltage, "V", 1)], ["Temp. max", temps.length ? kv(Math.max(...temps), "°C") : "–"]]
    .map(([k, v]) => `<div>${k}<b>${v}</b></div>`).join("");
  const box = $("#pk-list");
  const ids = h.list.map((x) => x.d.id).join("|");
  if (box.dataset.ids !== ids) {
    box.dataset.ids = ids;
    box.innerHTML = h.list.map((x) => `<button class="card pk" data-id="${esc(x.d.id)}"></button>`).join("");
    $$(".pk", box).forEach((el) => (el.onclick = (ev) => {
      const g = ev.target.closest("[data-bms]");
      g ? openBms(g.dataset.bms) : openSheet(el.dataset.id);
    }));
  }
  for (const { d, cls, tag } of h.list) {
    const r = d.reading || {}, el = box.querySelector(`[data-id="${CSS.escape(d.id)}"]`);
    const mode = cls.split(" ")[0];
    el.className = `card pk mode-${["charging", "discharging"].includes(mode) ? mode : "idle"} ${cls.includes("fault") ? "fault" : cls.includes("warn") ? "warn" : ""} ${d.stale ? "stale" : ""}`;
    const label = tag || { charging: "se încarcă", discharging: "se descarcă" }[mode] || "în repaus";
    const cells = r.cells || [];
    const lo = cells.length ? Math.min(...cells) : null, hi = cells.length ? Math.max(...cells) : null;
    const floor = Math.min(lo ?? 3, 3.0) - 0.05, span = Math.max((hi ?? 3.45) + 0.02, 3.45) - floor;
    const mos = (v, n) => `<span class="${v === false ? "off" : ""}">${n}${v === false ? " OPRIT" : ""}</span>`;
    const facts = [r.current == null ? null : `${r.current > 0 ? "+" : ""}${num(r.current, 1)} A`, r.voltage == null ? null : `${num(r.voltage, 2)} V`,
      r.temps?.length ? `${num(Math.max(...r.temps), 0)} °C` : null, r.cycles != null ? `${r.cycles} cicluri` : null].filter(Boolean).join(" · ");
    el.innerHTML = `<div class="h"><div class="pk-mini"><i style="height:${Math.max(0, Math.min(100, r.soc ?? 0))}%"></i></div>
      <div class="t"><div class="n">${esc(d.name)} <span class="tag">${esc(label)}</span>${["daly", "seplos"].includes(d.type) && !d.stale
        && isPro() ? `<span class="pk-gear" data-bms="${esc(d.id)}" role="button" tabindex="0" aria-label="Setările BMS ${esc(d.name)}">⚙</span>` : ""}</div>
      <div class="s">${d.restarting ? "Repornește…" : d.stale ? `Nu comunică${d.error ? ": " + esc(d.error) : ""}` : facts}</div>${bleId(r)}</div>
      <div class="soc">${socApprox(d)}${r.soc == null ? "–" : num(r.soc, 0)}<sup>%</sup>${socOther(d)}</div></div>
      ${cells.length ? `<div class="pk-cells">${cells.map((v) => `<i class="${hi - lo > 0.005 ? (v === hi ? "hi" : v === lo ? "lo" : "") : ""}"
        style="height:${Math.max(8, ((v - floor) / span) * 100)}%"></i>`).join("")}</div>` : ""}
      <div class="ft"><span>${cells.length ? `${cells.length} celule · min <b>${num(lo, 3)}</b> · max <b>${num(hi, 3)}</b>${cellsOld(r)}` : ""}</span>
      <span class="mos">${mos(r.charge_mos, "încărcare")}${mos(r.discharge_mos, "descărcare")}</span></div>`;
  }
}
$("#pk-back").onclick = () => show("now");

/* ------------------------------------------------------------------ SĂNĂTATEA CELULELOR (varianta C) */
const cellsState = { data: null, at: 0 };
async function fetchCells(force = false) {
  if (!force && cellsState.data && Date.now() - cellsState.at < 10 * 60000) return cellsState.data;
  cellsState.data = await api("/api/cells/health");
  cellsState.at = Date.now();
  return cellsState.data;
}
const CH_LV = [["ok", "În regulă"], ["wa", "Ușor diferită"], ["al", "De urmărit"]];
async function loadCellsRow() {
  try {
    const r = await fetchCells();
    const worst = r.cells[0];
    $("#ch-row").hidden = false;
    $("#ch-sub").textContent = !r.enough ? "Se adună date (încărcări complete și descărcări adânci)"
      : worst ? `${worst.name} · celula ${worst.cell}${r.cells.length > 1 ? ` și încă ${r.cells.length - 1}` : ""}`
      : `${r.tracked || r.ok_count} de celule urmărite`;
    const [cls, txt] = !r.enough ? ["", "Date puține"] : CH_LV[worst ? worst.level : 0];
    $("#ch-chip").className = "chip " + cls;
    $("#ch-chip").textContent = worst?.level === 1 ? "Ușor diferit" : txt;
  } catch {}
}
$("#ch-row").onclick = () => show("cells");
$("#ch-back").onclick = () => show("batmore");
/* raportul nopții: text + tabel, calculat pe server din citirile nopții (night_report.py); ‹ › = alte nopți */
const nr = { ago: 0 };
const md = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
async function loadNight() {
  const box = $("#nr-body");
  $("#nr-title").textContent = "Raportul nopții";
  $("#nr-nav").hidden = false;
  let r;
  try { r = await api(`/api/night-report?ago=${nr.ago}`); } catch (e) { if (e.message !== "auth") box.innerHTML = `<div class="banner">${esc(e.message)}</div>`; return; }
  const day = new Date(r.end * 1000).toLocaleDateString(LOC, { weekday: "long", day: "numeric", month: "long" });
  $("#nr-when").textContent = r.ongoing ? "în curs" : nr.ago ? day : "azi-noapte";
  $("#nr-next").disabled = nr.ago === 0;
  $("#nr-prev").disabled = nr.ago >= 13;
  $("#nr-notify").checked = r.notify;
  if (!r.rows.length) { box.innerHTML = `<p class="note">${md(r.headline)}</p>`; return; }
  const a = (v, d = 1) => (v == null ? "–" : `${num(v, d)} A`);
  const was = (now, before, far) => (before != null && far ? ` <small>(înainte ${before})</small>` : "");
  box.innerHTML = `<div class="nr-head-txt ${r.ok ? "ok" : "bad"}">${md(r.headline)}</div>` +
    (r.commands.length ? `<p class="nr-p"><b>Comenzi și setări de seară:</b></p><ul class="nr-ul">${r.commands.map((c) => `<li>${md(c)}</li>`).join("")}</ul>` : "") +
    `<p class="nr-p"><b>Ce arată datele din noapte</b> (${esc(r.period)}):</p>
    <div class="nr-tw"><table class="nr-t"><thead><tr><th></th><th>SOC %</th><th>Scădere</th><th>Curent mediu</th><th>Citiri cu 0 A</th><th>Curent minim</th></tr></thead>
    <tbody>${r.rows.map((x) => `<tr><th>${esc(x.name)}</th>
      <td>${x.soc[0] == null ? "–" : `${num(x.soc[0], 1)} → ${num(x.soc[1], 1)}`}</td>
      <td>${x.drop == null ? "–" : `${x.drop > 0 ? "+" : "−"}${num(Math.abs(x.drop), 1)} %`}</td>
      <td>${a(x.avg_a)}</td>
      <td>${x.zero} %${was(x.zero, x.zero_prev == null ? null : `${x.zero_prev} %`, x.zero_prev != null && Math.abs(x.zero - x.zero_prev) >= 15)}</td>
      <td>${a(x.min_a)}${was(x.min_a, x.min_prev == null ? null : a(x.min_prev), x.min_a != null && x.min_prev != null && Math.abs(x.min_a - x.min_prev) >= 0.5)}</td></tr>`).join("")}</tbody></table></div>` +
    (r.points.length ? `<ol class="nr-ol">${r.points.map((p) => `<li>${md(p)}</li>`).join("")}</ol>` : "") +
    `<p class="nr-p">${md(r.bank)}</p>` + (r.watch ? `<p class="nr-p nr-watch">${md(r.watch)}</p>` : "");
}
/* Raport baterii: la deschidere ultima noapte; taburile aleg altă perioadă (battery_report.py pe server) */
$("#rep-row").onclick = () => show("report");
// Pi mutat la altă instalație: rapoartele / sănătatea celulelor pornesc de acum (cerut 2026-11-04)
async function resetData(url, question, done) {
  if (!confirm(t(question))) return;
  try {
    const { r, j } = await securePost(url, {});
    if (!r.ok || !j.ok) throw new Error(j.error || `eroare ${r.status}`);
    done();
  } catch (e) { if (e.message !== "auth") alert(e.message); }
}
$("#rep-reset").onclick = () => resetData("/api/reports/reset",
  "Rapoartele vor porni de acum, fără datele de dinainte. Continui?", () => { nr.ago = 0; setRange("night"); });
$("#ch-reset").onclick = () => resetData("/api/cells/health/reset",
  "Se șterg toate măsurătorile pentru sănătatea celulelor, iar analiza o ia de la capăt. Continui?", () => {
    cellsState.data = null; loadCells(); loadCellsRow();
  });
$("#rep-back").onclick = () => show("batmore");
function openReport() {
  nr.ago = 0;
  setRange("night");
}
function setRange(r) {
  $$("#rep-range button").forEach((b) => b.classList.toggle("on", b.dataset.r === r));
  $("#rep-pick").hidden = r !== "pick";
  if (r === "night") return loadNight();
  if (r === "pick") {
    const iso = (t) => new Date(t - new Date(t).getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    if (!$("#rep-from").value) { $("#rep-from").value = iso(Date.now() - 7 * 86400000); $("#rep-to").value = iso(Date.now()); }
    $("#nr-nav").hidden = true;
    $("#nr-title").textContent = "Perioada aleasă";
    $("#nr-body").innerHTML = `<p class="note">Alege zilele și apasă „Fă raportul”.</p>`;
    return;
  }
  loadRange(Date.now() / 1000 - +r * 86400, Date.now() / 1000);
}
$$("#rep-range button").forEach((b) => (b.onclick = () => setRange(b.dataset.r)));
$("#rep-go").onclick = () => {
  const a = $("#rep-from").value, z = $("#rep-to").value;
  if (!a || !z) return;
  const from = new Date(a + "T00:00:00").getTime() / 1000, to = new Date(z + "T23:59:59").getTime() / 1000;
  if (to <= from) { $("#nr-body").innerHTML = `<div class="banner">„Până la” trebuie să fie după „De la”.</div>`; return; }
  loadRange(from, to);
};
async function loadRange(from, to) {
  const box = $("#nr-body");
  $("#nr-nav").hidden = true;
  $("#nr-title").textContent = "Raport";
  box.innerHTML = `<p class="note">Analizez perioada…</p>`;
  let r;
  try { r = await api(`/api/battery-report?start=${Math.round(from)}&end=${Math.round(to)}`); }
  catch (e) { if (e.message !== "auth") box.innerHTML = `<div class="banner">${esc(e.message)}</div>`; return; }
  if (r.error) { box.innerHTML = `<div class="banner">${esc(r.error)}</div>`; return; }
  $("#nr-title").textContent = `Raport ${r.title}`;
  if (!r.rows.length) { box.innerHTML = `<p class="note">${md(r.headline)}</p>`; return; }
  const ah = (v) => (v == null ? "–" : `${num(v, v >= 100 ? 0 : 1)} Ah`);
  box.innerHTML = `<div class="nr-head-txt ${r.ok ? "ok" : "bad"}">${md(r.headline)}</div>` +
    (r.commands.length ? `<p class="nr-p"><b>Comenzi și setări:</b></p><ul class="nr-ul">${r.commands.map((c) => `<li>${md(c)}</li>`).join("")}</ul>` : "") +
    (r.period ? `<p class="nr-p">${md(r.period)}</p>` : "") +
    `<div class="nr-tw"><table class="nr-t"><thead><tr><th></th><th>SOC min–max</th><th>Descărcat</th><th>Încărcat</th><th>Cicluri</th><th>Δ celule max</th><th>Temp. max</th></tr></thead>
    <tbody>${r.rows.map((x) => `<tr><th>${esc(x.name)}</th>
      <td>${x.soc_min == null ? "–" : `${num(x.soc_min, 0)}–${num(x.soc_max, 0)} %`}</td>
      <td>${ah(x.dis_ah)}</td><td>${ah(x.chg_ah)}</td><td>${x.cycles == null ? "–" : num(x.cycles, 1)}</td>
      <td>${x.dmax == null ? "–" : `${x.dmax} mV`}</td><td>${x.temp == null ? "–" : `${x.temp} °C`}</td></tr>`).join("")}</tbody></table></div>` +
    (r.points.length ? `<ol class="nr-ol">${r.points.map((p) => `<li>${md(p)}</li>`).join("")}</ol>` : "") +
    (r.nights ? `<p class="nr-p nr-watch">Nopți analizate: ${r.nights}.</p>` : "") +
    (r.watch ? `<p class="nr-p nr-watch">${md(r.watch)}</p>` : "") + (r.note ? `<p class="note">${esc(r.note)}</p>` : "");
}
$("#nr-prev").onclick = () => { nr.ago += 1; loadNight(); };
$("#nr-next").onclick = () => { nr.ago = Math.max(0, nr.ago - 1); loadNight(); };
$("#nr-notify").onchange = async (e) => {
  try { await api("/api/night-report/notify", { method: "POST", body: JSON.stringify({ on: e.target.checked }) }); }
  catch { e.target.checked = !e.target.checked; }
};

/* Prognoză și generator (forecast.py): vremea de la Open-Meteo, panourile învățate din ultimele 14 zile, bateria
   simulată oră cu oră pe 48 de ore; sfatul pentru generator (cerut 2026-11-19) */
const fc = { data: null };
const dayWord = (key, now) => {
  const d = Math.round((new Date(key + "T12:00").getTime() - new Date(new Date(now).toDateString()).getTime() - 43200000) / 86400000);
  return d === 0 ? t("Azi") : d === 1 ? t("Mâine") : d === 2 ? t("Poimâine")
    : new Date(key + "T12:00").toLocaleDateString(LOC, { weekday: "long" });
};
const hm = (ts) => new Date(ts * 1000).toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" });
async function loadForecastRow() {
  try {
    const r = await api("/api/forecast");
    fc.data = r;
    const chip = $("#fc-chip");
    chip.hidden = true;
    if (r.disabled) { $("#fc-sub").textContent = t("Oprită"); return; }
    if (r.missing === "location") { $("#fc-sub").textContent = t("Alege localitatea ca să pornească"); return; }
    if (!r.ready) { $("#fc-sub").textContent = r.error || t("Se adună date"); return; }
    const tm = r.days[1];
    $("#fc-sub").textContent = !tm ? "" : r.no_pv ? tf("Mâine: consum ~{0} kWh (panourile încă neînvățate)", num(tm.load_kwh, 1))
      : tf("Mâine: soare ~{0} kWh, consum ~{1} kWh", num(tm.pv_kwh, 1), num(tm.load_kwh, 1));
    chip.hidden = false;
    chip.hidden = !r.no_pv && r.advice.level === "info";
    chip.className = "chip " + (r.no_pv ? "" : r.advice.level === "need" ? "al" : "ok");
    chip.textContent = r.no_pv ? t("Învăț") : r.advice.level === "need" ? t("Generator") : t("Ajunge");
  } catch {}
}
$("#fc-row").onclick = () => show("forecast");
$("#fc-back").onclick = () => show("batmore");
$("#bm-row").onclick = () => show("batmore");
$("#bm-back").onclick = () => show("packs");
function fcChart(r) {
  const pts = r.points, W = 360, H = 150, top = 8, bot = 22, h = H - top - bot;
  const t0 = pts[0].ts, t1 = pts[pts.length - 1].ts, x = (ts) => ((ts - t0) / (t1 - t0)) * W;
  const y = (soc) => top + (1 - soc / 100) * h;
  const pvMax = Math.max(1, ...pts.map((p) => p.pv || 0), ...pts.map((p) => p.load || 0));
  const bw = W / (pts.length - 1);
  const bars = pts.slice(1).map((p) => {
    const bh = ((p.pv || 0) / pvMax) * h * 0.55;
    return bh > 0.5 ? `<rect x="${(x(p.ts) - bw).toFixed(1)}" y="${(top + h - bh).toFixed(1)}" width="${(bw - 0.6).toFixed(1)}" height="${bh.toFixed(1)}" class="fc-pv"/>` : "";
  }).join("");
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(p.ts).toFixed(1)},${y(p.soc).toFixed(1)}`).join("");
  const area = `${line}L${W},${top + h}L0,${top + h}Z`;
  let marks = "";
  const d0 = new Date(t0 * 1000);
  for (let m = new Date(d0.getFullYear(), d0.getMonth(), d0.getDate() + 1); m.getTime() / 1000 < t1; m.setDate(m.getDate() + 1)) {
    const mx = x(m.getTime() / 1000);
    const key = `${m.getFullYear()}-${String(m.getMonth() + 1).padStart(2, "0")}-${String(m.getDate()).padStart(2, "0")}`;
    marks += `<line x1="${mx}" x2="${mx}" y1="${top}" y2="${top + h}" class="fc-mid"/><text x="${mx + 4}" y="${H - 6}" class="fc-tx">${esc(dayWord(key, Date.now()))}</text>`;
  }
  const lim = r.settings.min_soc, gen = !!r.settings.notify;
  return `<svg class="fc-chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(t("Bateria în următoarele 48 de ore"))}">
    ${bars}<path d="${area}" class="fc-area"/><path d="${line}" class="fc-line"/>
    ${gen ? `<line x1="0" x2="${W}" y1="${y(lim)}" y2="${y(lim)}" class="fc-lim"/>
    <text x="${W - 2}" y="${y(lim) - 4}" class="fc-tx" text-anchor="end">${lim} %</text>` : ""}
    <text x="2" y="${H - 6}" class="fc-tx">${esc(t("acum"))}</text>${marks}
    <text x="2" y="${top + 10}" class="fc-tx">100 %</text></svg>
    <div class="fc-legend"><span class="l1"></span>${esc(t("Bateria (SOC)"))}<span class="l2"></span>${esc(t("Soare (producție estimată)"))}${gen ? `<span class="l3"></span>${esc(t("Prag"))}` : ""}</div>`;
}
function renderFcSettings(s) {
  $("#fc-place").textContent = s.place || (s.lat != null ? `${num(s.lat, 2)}, ${num(s.lon, 2)}` : t("nealeasă"));
  $("#fc-place-btn").textContent = s.lat != null ? t("Schimbă") : t("Alege");
  $("#fc-search").hidden = s.lat != null && !fc.searching;
  const sel = $("#fc-min");
  if (!sel.options.length) sel.innerHTML = [10, 15, 20, 25, 30, 35, 40, 50].map((v) => `<option value="${v}">${v} %</option>`).join("");
  sel.value = String(s.min_soc);
  $("#fc-on").checked = !!s.enabled;
  $("#fc-content").hidden = !s.enabled;
  $("#fc-gen").checked = !!s.notify;
  $("#fc-gen-set").hidden = !s.notify;
  // orele de liniște: „fără” = aceeași oră la ambele capete
  const qf = $("#fc-q-from"), qt = $("#fc-q-to"), hh = (h) => `${String(h).padStart(2, "0")}:00`;
  if (!qf.options.length) {
    qf.innerHTML = `<option value="off">${esc(t("fără"))}</option>` + [...Array(24).keys()].map((h) => `<option value="${h}">${hh(h)}</option>`).join("");
    qt.innerHTML = [...Array(24).keys()].map((h) => `<option value="${h}">${hh(h)}</option>`).join("");
  }
  const off = s.quiet_from === s.quiet_to;
  qf.value = off ? "off" : String(s.quiet_from);
  qt.value = String(s.quiet_to);
  qt.hidden = $("#fc-q-dash").hidden = off;
}
async function loadForecast() {
  const box = $("#fc-body");
  if (!fc.data) box.innerHTML = `<p class="note">${esc(t("Calculez…"))}</p>`;
  let r;
  try { r = await api("/api/forecast"); } catch (e) { if (e.message !== "auth") box.innerHTML = `<div class="banner">${esc(e.message)}</div>`; return; }
  fc.data = r;
  renderFcSettings(r.settings);
  if (r.disabled) { box.innerHTML = ""; return; }
  if (r.missing === "location") {
    fc.searching = true;
    $("#fc-search").hidden = false;
    box.innerHTML = `<div class="nr-head-txt"><b>${esc(t("Alege localitatea"))}</b><br>${esc(t("Prognoza are nevoie de locul instalației, pentru vreme. Caută localitatea mai jos."))}</div>`;
    return;
  }
  if (r.error) { box.innerHTML = `<div class="banner">${esc(r.error)}</div>`; return; }
  if (!r.ready) {
    box.innerHTML = `<div class="nr-head-txt">${esc(r.missing === "battery" ? t("Nu sunt date despre baterie acum.")
      : t("Încă nu sunt destule date despre consum. Revino după o zi."))}</div>`;
    return;
  }
  const a = r.advice, cal = r.calibration;
  const last = r.points[r.points.length - 1].ts;
  const rows = r.days.map((d, i) => {
    const partial = i === r.days.length - 1 && new Date(last * 1000).getHours() !== 0;
    return `<tr><th>${esc(dayWord(d.day, Date.now()))}${i === 0 ? ` <small>${esc(t("din acest moment"))}</small>` : partial ? ` <small>${esc(tf("până la {0}", hm(last)))}</small>` : ""}</th>
      <td>${r.no_pv ? "–" : `${num(d.pv_kwh, 1)} kWh`}</td><td>${num(d.load_kwh, 1)} kWh</td>
      <td class="${r.settings.notify && d.min_soc < r.settings.min_soc ? "bad" : ""}">${num(d.min_soc, 0)} % <small>${hm(d.min_at)}</small></td><td>${num(d.end_soc, 0)} %</td></tr>`;
  }).join("");
  box.innerHTML = `<div class="nr-head-txt ${a.level === "need" ? "bad" : a.level === "info" ? "" : "ok"}">${esc(a.text)}</div>` +
    (r.no_pv ? `<div class="banner">${esc(t("Pi-ul nu știe încă cât produc panourile tale (are nevoie de câteva ore cu soare). Până atunci, prognoza socotește fără producția lor."))}</div>`
      : r.learning ? `<p class="note">${esc(tf("Producția panourilor e deocamdată aproximativă: Pi-ul are {0} din 12 ore cu soare și bateria neplină de care are nevoie ca s-o învețe bine.", cal.hours))}</p>` : "") +
    (r.weather_stale ? `<p class="note">${esc(t("Prognoza meteo nu s-a putut actualiza; folosesc ultima descărcată."))}</p>` : "") +
    fcChart(r) +
    `<div class="nr-tw"><table class="nr-t"><thead><tr><th></th><th>${esc(t("Soare"))}</th><th>${esc(t("Consum"))}</th><th>${esc(t("Bateria minim"))}</th><th>${esc(t("La final"))}</th></tr></thead><tbody>${rows}</tbody></table></div>` +
    `<p class="note">${esc(tf("Estimare: vremea de la Open-Meteo; producția panourilor învățată din ultimele 14 zile ({0} ore cu soare); consumul = media fiecărei ore din ultimele {1} zile. Generatorul și rețeaua nu intră în socoteală.", cal.hours, r.profile_days))}</p>`;
}
async function fcSave(body) {
  try {
    const r = await fetch("/api/forecast/settings", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
    fc.searching = false;
    renderFcSettings(j.settings);
    loadForecast();
  } catch (e) { alert(e.message); }
}
$("#fc-place-btn").onclick = () => { fc.searching = true; $("#fc-search").hidden = false; $("#fc-q").focus(); };
let fcTimer = null;
$("#fc-q").oninput = () => {
  clearTimeout(fcTimer);
  fcTimer = setTimeout(async () => {
    const q = $("#fc-q").value.trim(), res = $("#fc-res");
    if (q.length < 2) { res.innerHTML = ""; return; }
    try {
      const j = await api(`/api/forecast/places?q=${encodeURIComponent(q)}`);
      if (j.error) { res.innerHTML = `<p class="note">${esc(j.error)}</p>`; return; }
      fc.places = j.places;
      res.innerHTML = j.places.length ? j.places.map((p, i) => `<button class="row fc-pick" data-i="${i}"><b>${esc(p.name)}</b><small>${esc(p.region)}</small></button>`).join("")
        : `<p class="note">${esc(t("Nicio localitate găsită."))}</p>`;
      $$(".fc-pick").forEach((b) => (b.onclick = () => {
        const p = fc.places[+b.dataset.i];
        $("#fc-q").value = ""; res.innerHTML = "";
        fcSave({ lat: p.lat, lon: p.lon, place: p.name });
      }));
    } catch {}
  }, 350);
};
$("#fc-min").onchange = (e) => fcSave({ min_soc: +e.target.value });
$("#fc-q-from").onchange = $("#fc-q-to").onchange = () => {
  const f = $("#fc-q-from").value;
  if (f === "off") return fcSave({ quiet_from: 0, quiet_to: 0 });
  const was = fc.data?.settings || {};
  let to = +$("#fc-q-to").value;
  if (was.quiet_from === was.quiet_to || to === +f) to = (+f + 9) % 24;   // din „fără”: 9 ore de liniște
  fcSave({ quiet_from: +f, quiet_to: to });
};
$("#fc-gen").onchange = (e) => fcSave({ notify: e.target.checked });
$("#fc-on").onchange = (e) => {
  $("#fc-content").hidden = !e.target.checked;
  fcSave({ enabled: e.target.checked });
};

/* Capacitatea reală (capacity.py): Ah măsurați de la plin până aproape de gol, pe fiecare modul */
const CAP_METHOD = { rest: "în repaus", knee: "la capătul descărcării" };
async function loadCapacityRow() {
  try {
    const r = await api("/api/capacity");
    const done = r.modules.filter((m) => m.cap != null);
    $("#cap-sub").textContent = !done.length ? t("Se adună date (descărcări adânci, de la plin)")
      : done.map((m) => `${m.name}: ${num(m.cap, 0)} Ah`).join(" · ");
  } catch {}
}
$("#cap-row").onclick = () => show("capacity");
$("#cap-back").onclick = () => show("batmore");
// comparația cu celelalte module (în paralel: Ah-ii dați într-o noapte sunt proporționali cu capacitatea)
function capRel(m) {
  const l = m.learned || {};
  const parts = [];
  if (l.rel != null) parts.push(tf("Comparat cu celelalte module (raportat la capacitatea din BMS): dă {0} % față de media lor, din {1} nopți.", Math.round(l.rel * 100), l.nights));
  else parts.push(tf("Comparația cu celelalte module: are nevoie de cel puțin 3 nopți cu date bune (acum {0}).", l.nights || 0));
  if (l.cap && l.kind === "relative") parts.push(tf("Capacitate estimată din comparație: {0} Ah.", num(l.cap, 0)));
  return `<p class="cap-p cap-rel">${parts.map(esc).join(" ")}</p>`;
}
// testul de capacitate ghidat: pornit de utilizator cu bateria plină, oprit de Amper la pragul ales
function capTest(r) {
  const s = r.test, hm = (ts) => new Date(ts * 1000).toLocaleString(LOC, { weekday: "short", hour: "2-digit", minute: "2-digit" });
  const v2 = (v) => num(v, 2);
  let body;
  if (s && s.state === "running") {
    body = `<p><b>${esc(tf("În curs, de la {0}. Se oprește când o celulă ajunge la {1} V.", hm(s.started), v2(s.threshold)))}</b></p>
      <p>${esc(t("Lasă bateria să se descarce la consumul obișnuit, fără generator. Primești o notificare la final; atunci pornește încărcarea."))}</p>
      <button class="btn danger" id="ct-stop">Oprește testul</button>`;
  } else {
    const ready = r.modules.every((m) => m.full_ago != null && m.full_ago <= r.test_full_within);
    const last = !s ? "" : s.state === "done"
      ? `<p><b>${esc(tf("Ultimul test ({0}):", hm(s.ended)))}</b> ${Object.entries(s.result || {}).map(([id, x]) =>
        esc(tf("{0}: {1} Ah ({2} %)", r.modules.find((m) => m.id === id)?.name || id, num(x.cap, 0), x.pct))).join(" · ")}</p>`
      : `<p>${esc(tf("Ultimul test s-a oprit: {0}.", t(s.reason || "")))}</p>`;
    body = `${last}<p>${esc(t("O noapte, o dată: pornești testul cu bateria plină și lași casa să consume ca de obicei. Când cea mai descărcată celulă ajunge la prag, Amper oprește testul, notează capacitatea fiecărui modul și îți spune să pornești încărcarea. Amper nu oprește nimic în invertor sau în BMS-uri."))}</p>
      <label class="row-check"><span><b>${esc(t("Pragul de jos"))}</b><small>${esc(t("Tensiunea celulei la care se oprește testul"))}</small></span>
        <select id="ct-thr">${r.test_thresholds.map((v) => `<option value="${v}" ${v === 3 ? "selected" : ""}>${v2(v)} V</option>`).join("")}</select></label>
      <button class="btn" id="ct-start" ${ready ? "" : "disabled"}>Pornește testul</button>
      ${ready ? "" : `<p class="note">${esc(t("Se poate porni doar cu bateria plină: toate modulele încărcate complet în ultimele 3 ore."))}</p>`}`;
  }
  return `<div class="rk-grp cap-test"><div class="rk-h">${esc(t("Test de capacitate"))}</div>${body}</div>`;
}
async function capTestPost(body) {
  try {
    const r = await fetch("/api/capacity/test", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
  } catch (e) { alert(e.message); }
  loadCapacity();
}
$("#cap-body").addEventListener("click", (e) => {
  if (e.target.id === "ct-start") {
    if (!confirm(t("Pornești testul de capacitate? Bateria se va descărca până la pragul ales; ține generatorul pregătit."))) return;
    capTestPost({ action: "start", threshold: +$("#ct-thr").value });
  }
  if (e.target.id === "ct-stop") capTestPost({ action: "stop" });
});
let capLast = null;     // ultimul raport primit: ecranul apare imediat, apoi se împrospătează
async function loadCapacity() {
  const box = $("#cap-body");
  if (capLast) renderCapacity(capLast);
  else box.innerHTML = `<p class="note">${esc(t("Se încarcă…"))}</p>`;
  let r;
  try { r = await api("/api/capacity"); } catch (e) { if (e.message !== "auth" && !capLast) box.innerHTML = `<div class="banner">${esc(e.message)}</div>`; return; }
  capLast = r;
  renderCapacity(r);
}
function renderCapacity(r) {
  const box = $("#cap-body");
  const date = (ts) => new Date(ts * 1000).toLocaleDateString(LOC, { day: "numeric", month: "short" });
  const v3 = (v) => num(v, 2);
  box.innerHTML = (r.modules.length ? "" : `<p class="note">${esc(t("Niciun modul legat."))}</p>`) + r.modules.map((m) => {
    if (m.cap == null) {
      const p = m.progress || {};
      const where = !p.last_full ? t("Nicio încărcare completă în ultimele 14 zile.")
        : tf("Ultima încărcare completă: {0}; cel mai jos de atunci: {1} V pe celulă ({2}).", date(p.last_full),
          p.low ? v3(p.low.cell) : "–", p.low ? date(p.low.ts) : "–");
      return `<div class="rk-grp"><div class="rk-h">${esc(m.name)}</div><div class="cap-wait"><b>${esc(t("Încă nicio măsurătoare"))}</b>
        <p>${esc(tf("Se măsoară singur când modulul coboară de la plin până sub {0} V pe celulă (cam 12 % rămas), fără pauze în date.", v3(r.rules.rest_max)))}</p>
        <p>${esc(where)}</p>${m.rated ? `<p>${esc(tf("În BMS: {0} Ah.", num(m.rated, 0)))}</p>` : ""}${capRel(m)}</div></div>`;
    }
    const cls = m.pct == null ? "" : m.pct >= 90 ? "ok" : m.pct >= 75 ? "wa" : "al";
    const mx = Math.max(...m.months.map((x) => x.cap), m.rated || 0);
    return `<div class="rk-grp"><div class="rk-h">${esc(m.name)}</div>
      <div class="cap-big"><b class="num">${num(m.cap, 0)} Ah</b>${m.rated ? `<span class="chip ${cls}">${esc(tf("{0} % din {1} Ah (BMS)", m.pct, num(m.rated, 0)))}</span>` : ""}</div>
      <p class="cap-p">${esc(tf("Ultima măsurătoare: {0}, de la plin până la {1} % rămas ({2}): {3} Ah scoși.", date(m.last.ts), num(m.last.soc_low, 0), t(CAP_METHOD[m.last.method] || m.last.method), num(m.last.ah, 0)))}
        ${m.count > 1 ? esc(tf("Valoarea de sus = mediana ultimelor {0} din {1} măsurători.", Math.min(3, m.count), m.count)) : ""}</p>
      ${m.months.length > 1 ? `<div class="cap-months">${m.months.map((x) => `<div><span>${esc(new Date(x.month + "-15").toLocaleDateString(LOC, { month: "short", year: "2-digit" }))}</span>
        <i style="width:${Math.max(4, (x.cap / mx) * 100).toFixed(0)}%"></i><b>${num(x.cap, 0)}</b></div>`).join("")}</div>` : ""}${capRel(m)}</div>`;
  }).join("") + capTest(r) + `<p class="note">${esc(tf("Cum se măsoară: de la plin (cel puțin 10 minute cu curent de încărcare sub {0} A și tensiunea aproape de cea de încărcare) se adună curentul scos, până când modulul ajunge aproape de gol, recunoscut după tensiune (sub {1} V pe celulă în repaus sau sub {2} V sub sarcină). Descărcările mai mici de {3} % nu contează: între 20 și 90 % tensiunea LiFePO4 e aproape aceeași, deci de acolo nu se poate spune cât a mai rămas.",
    num(r.rules.full_tail_a ?? 1, 0), v3(r.rules.rest_max), v3(r.rules.knee), r.rules.min_depth))}</p>` +
    (r.at ? `<p class="note">${esc(tf("Calculat de Pi la {0}; se reface singur în fiecare oră.", new Date(r.at * 1000).toLocaleString(LOC, { weekday: "short", hour: "2-digit", minute: "2-digit" })))}</p>` : "");
}

// cât de sigur e rezultatul (cell_health.confidence): după numărul de momente și cât de mult diferă între ele
const CONF = { high: "sigur", medium: "probabil", low: "incert" };
async function loadCells() {
  const box = $("#ch-body");
  if (!cellsState.data) box.innerHTML = `<div class="note">Analizez…</div>`;
  let r;
  try { r = await fetchCells(true); } catch (e) { if (e.message !== "auth") box.innerHTML = `<div class="banner">${esc(e.message)}</div>`; return; }
  const ev = r.events, data = `Date: ${ev.chg} încărcări complete, ${ev.dis} descărcări adânci și ${ev.ir} măsurători de rezistență în ultimele
    ${Math.round(r.window_days / 7)} săptămâni. Scorul combină abaterea la încărcare, la descărcare și rezistența internă.`;
  if (!r.enough) {
    box.innerHTML = `<div class="mod ch-empty"><b>Se adună date</b><p>Diferențele dintre celule se văd doar la capete: la final de
      încărcare (peste 3,40 V) și la descărcare adâncă (sub 3,10 V). E nevoie de cel puțin 3 astfel de momente; primele
      concluzii apar de obicei după 2–3 săptămâni.</p></div><p class="note">${data}</p>`;
    return;
  }
  const mv = (v) => `${v > 0 ? "+" : ""}${num(v, 0)} mV`;
  const worst = r.cells[0];
  box.innerHTML = (worst && worst.level ? `<div class="ch-alert ${worst.level === 2 ? "al" : ""}"><b>${esc(worst.text.split(":")[0])}</b>${esc(worst.text.split(":").slice(1).join(":").trim())}</div>` : "") +
    // un cartonaș pe modul (cerut 2026-10-31): titlul = modulul, dedesubt celulele lui, cele mai slabe primele
    [...new Set(r.cells.map((c) => c.name))].map((name) => `<div class="rk-grp"><div class="rk-h">${esc(name)}</div>` +
    r.cells.filter((c) => c.name === name).map((c) => {
      const color = c.level === 2 ? "var(--alarm)" : "var(--warn)";
      const m = [c.dis != null ? `la descărcare <b>${mv(c.dis)}</b>${c.dis_low && c.dis_low[0] ? ` (${c.dis_low[0]} din ${c.dis_low[1]})` : ""}` : null,
        c.chg != null ? `la încărcare <b>${mv(c.chg)}</b>${c.chg_top && c.chg_top[0] ? ` (${c.chg_top[0]} din ${c.chg_top[1]})` : ""}` : null,
        c.ir_rel != null ? `rezistență <b>${c.ir_rel > 0 ? "+" : ""}${c.ir_rel}%</b>` : null].filter(Boolean);
      // un rând (cerut 2026-10-31): celula · valorile · starea, iar scorul în dreapta
      return `<div class="rk"><div class="ln"><span class="n">Celula ${c.cell}</span>${m.map((x) => `<span class="v">${x}</span>`).join("")}
        <span class="chip ${CH_LV[c.level][0]}">${CH_LV[c.level][1]}</span></div>
        <div class="score" style="color:${color}">${c.score}<small>scor / 100</small><small class="cf ${c.confidence || ""}">${CONF[c.confidence] || ""}</small></div></div>`;
    }).join("") + "</div>").join("") +
    `<h2>${r.cells.length ? `Celelalte ${r.ok_count} de celule` : `Toate cele ${r.ok_count} de celule`}</h2>
    <div class="mod ch-ok"><span>${r.ok_range ? `Toate în regulă · scor ${r.ok_range[0] === r.ok_range[1] ? r.ok_range[0] : r.ok_range.join("–")}` : "Toate în regulă"}</span><span class="chip ok">În regulă</span></div>
    <p class="note">${data}</p>`;
}

/* ------------------------------------------------------------------ ecranul INVERTOR */
const inv = { data: null, edit: null, sel: null };       // sel = invertorul ales în taburi (null = toate, „_common” = setări comune)
$("#iv-back").onclick = () => show("now");

function renderInverterLive() {
  const list = inverters();
  if (inv.sel && inv.sel !== "_common" && !list.some((x) => x.id === inv.sel)) inv.sel = null;
  if (inv.sel === "_common" && list.length < 2) inv.sel = null;
  const d = inv.sel && inv.sel !== "_common" ? list.find((x) => x.id === inv.sel) : inverter();
  if (!d) return;
  const r = d.stale ? null : d.reading;
  $("#iv-title").textContent = list.length > 1 ? "Invertoarele" : d.name;
  $("#iv-tabs").hidden = list.length < 2;
  $("#iv-tabs").innerHTML = list.length < 2 ? "" : [["", "Toate"], ...list.map((x) => [x.id, invLabel(x)]), ...(isPro() ? [["_common", "Setări comune"]] : [])].map(([id, n]) =>
    `<button data-iv="${esc(id)}" class="${(inv.sel || "") === id ? "on" : ""}">${esc(n)}</button>`).join("");
  $$("[data-iv]", $("#iv-tabs")).forEach((b) => (b.onclick = () => {
    inv.sel = b.dataset.iv || null; inv.data = null; renderInverterLive(); loadInverterPro();
  }));
  $("#iv-state").innerHTML = r ? `Stare: <b>${esc(r.status || "–")}</b>` +
    (r.fault_code ? `<br><b style="color:var(--alarm)">Defect ${r.fault_code}: ${esc(r.fault_text || "")}</b>` : "") +
    (r.warnings?.length ? `<br><b style="color:var(--warn)">Avertisment: ${esc(r.warnings.join("; "))}</b>` : "") +
    (r.notices?.length ? `<br>${esc(r.notices.join("; "))}` : "") :
    `Fără date${d.error ? ": " + esc(d.error) : ""}`;
  if (d.parts) $("#iv-state").innerHTML += d.parts.map((x) => `<br>${esc(invLabel(x))}: ${x.stale ? "nu comunică"
    : `${esc(x.reading.status || "–")} · panouri ${watts(x.reading.pv_power, false)} · consum ${watts(x.reading.load_power, false)}`}`).join("");
  $("#iv-sum").innerHTML = [["Panouri", watts(r?.pv_power)], ["Consum", watts(r?.load_power)],
    ["Baterie", kv(r?.battery_voltage, "V", 1)], ["Temp.", kv(r?.inverter_temp, "°C")]]
    .map(([k, v]) => `<div>${k}<b>${v}</b></div>`).join("");
}

// setările: din tabul unui invertor (doar ale lui) sau din „Setări comune” (scrise în toate); „Toate” doar arată
function loadInverterPro() {
  if (!isPro()) return;
  if (!inv.sel && inverters().length > 1) {
    $("#iv-more").hidden = true;
    $("#iv-list").innerHTML = `<div class="note">Setările unui invertor se schimbă din tabul lui; cele care trebuie să fie
      la fel în toate (ex. tensiunile bateriei), din <b>Setări comune</b>.</div>`;
    $("#iv-log").innerHTML = "";
    return;
  }
  loadInverter();
}
async function loadInverter() {
  if (!inv.data) $("#iv-list").innerHTML = `<div class="note">Citesc setările din invertor…</div>`;
  try {
    const r = await api("/api/inverter/settings" + (inv.sel ? `?device=${encodeURIComponent(inv.sel)}` : ""));
    $("#iv-more").hidden = !!r.no_settings;                // invertor fără setări (Deye, Easun…): nici ceas, nici jurnal
    if (r.error) throw new Error(r.error);
    inv.data = r;
    renderInverter();
  } catch (e) {
    if (e.message !== "auth") $("#iv-list").innerHTML = `<div class="banner">${esc(e.message)}</div>`;
  }
}

function renderInverter() {
  const r = inv.data;
  const groups = [...new Set(r.settings.map((x) => x.group))];
  $("#iv-list").innerHTML = (r.can_write ? "" : `<div class="banner warning"><b>Modificarea e dezactivată</b>
      <small>Setați o parolă pentru aplicație (web.password în config) ca să poată fi schimbate setările.</small></div>`) +
    (r.common ? `<div class="note">Aici o modificare se scrie în <b>toate invertoarele</b>, pe rând, și se verifică în
      fiecare.${r.settings.some((x) => !x.same) ? ` Setările marcate <b class="warn">diferite</b> nu au aceeași valoare.` : ""}</div>` : "") +
    groups.map((g) => `<h2>${esc(g)}</h2><div class="list iv-set">${r.settings.filter((x) => x.group === g).map((x) => `
      <button class="row iv-row" data-key="${esc(x.key)}" ${r.can_write ? "" : "disabled"}>
        <span class="k">${esc(x.label)}${x.risky ? ' <i class="risk" title="Setare cu risc">!</i>' : ""}${x.same === false
          ? `<small class="iv-diff">${x.values.map((v) => `${esc(v.name)}: ${esc(v.text)}`).join(" · ")}</small>` : ""}</span>
        <span class="v${x.same === false ? " warn" : ""}">${esc(x.text)}</span>${r.can_write ? '<span class="ed">Modifică ›</span>' : ""}</button>`).join("")}</div>`).join("");
  $$(".iv-row", $("#iv-list")).forEach((el) => (el.onclick = () => openEdit(el.dataset.key)));
  $("#iv-clock").innerHTML = (r.common ? r.clock.split(" · ").map((c) => `${esc(c.split(": ")[0])}: <b>${esc(c.split(": ").slice(1).join(": "))}</b>`).join("<br>")
    : `Invertor: <b>${esc(r.clock || "–")}</b>`) + `<br>Pi: <b>${esc(r.pi_clock)}</b>`;
  $("#iv-sync").textContent = r.common ? "Potrivește ceasul tuturor cu ora Pi-ului" : "Potrivește cu ora Pi-ului";
  $("#iv-sync").disabled = !r.can_write;
  $("#iv-log").innerHTML = r.log.length ? r.log.map((x) => `
    <div class="row ${x.ok ? "" : "critical"}"><span>${esc(x.setting)}: ${x.ok ? `${esc(x.old)} → <b>${esc(x.new)}</b>` : `${t("EȘUAT")} — ${esc(x.error)}`}</span>
    <span class="t">${dayTime(x.ts)}</span></div>`).join("") : `<div class="empty">Nicio modificare până acum.</div>`;
}

const editor = { item: null, target: "", write: null };
const decimals = (step) => (step < 0.01 ? 3 : step < 1 ? 1 : 0);
function openEdit(key) {
  const x = inv.data.settings.find((s) => s.key === key);
  const common = !!inv.data.common;
  // valori diferite: „Acum” le arată pe toate, câmpul pornește de la cea din primul invertor
  const first = common && !x.same ? x.values[0].raw : null;
  openEditor(common && !x.same ? { ...x, text: x.values.map((v) => `${v.name}: ${v.text}`).join(" · "), preselect: first,
    initial: first == null || x.kind === "enum" ? null : +(first * x.step).toFixed(3) } : x,
    common ? "toate invertoarele" : "invertor", async (v) => {
      try {
        await writeInverter("/api/inverter/settings", { key: x.key, value: v, device: inv.data?.device }, $("#ed-go"));
      } finally {
        await loadInverter();                  // și după un eșec: arată ce e acum în fiecare invertor
      }
    });
}
function openEditor(x, target, write) {
  Object.assign(editor, { item: x, target, write });
  inv.edit = x;
  $("#ed-title").textContent = (x.group ? `${x.group}: ${x.label}` : x.label) + (x.role_text ? ` — ${x.role_text}` : "");
  $("#ed-now").innerHTML = `Acum: <b>${esc(x.text)}</b>`;
  $("#ed-field").innerHTML = x.kind === "enum"
    ? `<select id="ed-val" class="ed-in">${x.options.map(([v, t]) => `<option value="${v}" ${v === (x.preselect ?? x.raw) ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>`
    : `<div class="ed-num"><input id="ed-val" class="ed-in" type="number" inputmode="decimal" autocomplete="off" min="${x.min}" max="${x.max}" step="${x.step}" value="${x.initial ?? x.value ?? ""}">
       <span>${esc(x.unit)}</span></div><p class="note">Între ${num(x.min, decimals(x.step))} și ${num(x.max, decimals(x.step))} ${esc(x.unit)}.${x.role ? ` Acest prag e <b>${esc(x.role_text || x.role)}</b>.` : ""}${x.alert ? `<br><b class="bad">${esc(x.alert)}</b>` : ""}</p>`;
  $("#ed-warn").hidden = !(x.risky || x.note);
  $("#ed-warn").innerHTML = (x.risky ? "<b>Atenție: setare cu risc.</b> " : "") + esc(x.note || (x.risky ? "O valoare greșită poate opri alimentarea sau afecta bateria." : ""));
  $("#ed-go").textContent = `Scrie în ${target}`;
  $("#ed-ackbox").hidden = !x.risky;
  $("#ed-ack").checked = false;
  $("#ed-err").textContent = "";
  $("#ed-val").oninput = $("#ed-val").onchange = updateDiff;
  $("#ed-ack").onchange = updateDiff;
  updateDiff();
  $("#edit").showModal();
}

function editValue() {
  const x = inv.edit, el = $("#ed-val");
  if (x.kind === "enum") return { value: +el.value, text: x.options.find(([v]) => v === +el.value)?.[1] };
  const v = parseFloat(String(el.value).replace(",", "."));
  if (isNaN(v) || v < x.min - 1e-9 || v > x.max + 1e-9) return { error: `Valoarea trebuie să fie între ${num(x.min, decimals(x.step))} și ${num(x.max, decimals(x.step))} ${x.unit}.` };
  return { value: v, text: `${num(v, decimals(x.step))} ${x.unit}` };
}

function updateDiff() {
  const x = inv.edit, e = editValue();
  // x.value = valoarea de acum (x.initial e doar ce apare la început în câmp, ex. SOC-ul sugerat)
  const same = !e.error && (x.kind === "enum" ? e.value === x.raw : x.value != null && Math.abs(e.value - x.value) < 1e-9);
  $("#ed-diff").innerHTML = e.error ? `<span class="err">${esc(e.error)}</span>` : same ? "Aceeași valoare ca acum." :
    `${esc(x.text)} → <b>${esc(e.text)}</b>`;
  $("#ed-go").disabled = !!e.error || same || (x.risky && !$("#ed-ack").checked);
}

async function writeInverter(path, body, btn) {
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = "Se scrie și se verifică…";
  try {
    const { r, j } = await securePost(path, body || {});
    if (!r.ok || !j.ok) throw new Error(j.error || `eroare ${r.status}`);
    inv.data.settings = j.settings;
    if (j.clock) inv.data.clock = j.clock;
    return j;
  } finally {
    btn.textContent = label;
    btn.disabled = false;
  }
}

$("#ed-close").onclick = () => closeDlg($("#edit"));
$("#ed-go").onclick = async () => {
  const x = editor.item, e = editValue();
  if (e.error) return;
  if (!confirm(tf("Scriu în {0}?", t(editor.target)) + `\n\n${x.group ? t(x.group) + ", " : ""}${t(x.label)}: ${t(x.text)} → ${t(e.text)}`)) return;
  try {
    await editor.write(e.value);
    closeDlg($("#edit"));
  } catch (err) {
    $("#ed-err").textContent = err.message;
  }
};
$("#iv-sync").onclick = async () => {
  if (!confirm(t(inv.data?.common ? "Pun ceasul tuturor invertoarelor după ora Pi-ului?" : "Pun ceasul invertorului după ora Pi-ului?"))) return;
  try {
    await writeInverter("/api/inverter/clock", { device: inv.data?.device }, $("#iv-sync"));
  } catch (err) {
    alert(t(err.message));
  }
  await loadInverter();
};

/* ------------------------------------------------------------------ SETĂRI BMS (Daly) */
const bms = { id: null, data: null };
$("#bms-back").onclick = () => show("packs");
function openBms(id) {
  bms.id = id;
  bms.data = null;
  bms.cmds = null;
  show("bms");
}
/* ---- comenzile BMS (Bateriile → ⚙ → Comenzi): MOSFET-uri, SOC, repornire ---- */
async function loadCmds() {
  const box = $("#bms-cmds");
  if (!bms.cmds) box.innerHTML = `<div class="note">Citesc starea din BMS…</div>`;
  try {
    const r = await api(`/api/daly/${encodeURIComponent(bms.id)}/actions`);
    if (r.error) throw new Error(r.error);
    bms.cmds = r;
    renderCmds();
  } catch (e) {
    if (e.message !== "auth") box.innerHTML = `<div class="banner">${esc(e.message)}</div>`;
  }
}
function renderCmds(msg = "") {
  const r = bms.cmds, A = Object.fromEntries(r.actions.map((a) => [a.key, a]));
  const mosRow = (mos, title) => {
    const on = r.mos[mos], next = A[`${mos}_${on === false ? "on" : "off"}`];
    // motivul de refuz e doar un avertisment: comutatorul rămâne activ, iar oprirea cere o confirmare în plus
    const why = !r.can_write ? "Setați o parolă pentru aplicație." : !next.supported ? "Comanda nu e suportată de acest BMS." : "";
    const warn = next.refused || "";
    const since = r.forced?.[mos] ? ` · oprită din Amper ${ago(r.forced[mos])}` : "";
    return `<label class="row-check cmd"><span><b>${title}</b><small>MOSFET ${on == null ? "–" : on ? "pornit" : "OPRIT"}${since}</small>
      ${why || warn ? `<small class="why">${esc(why || "Atenție: " + warn)}</small>` : ""}</span>
      <input type="checkbox" data-mos="${mos}" ${on === false ? "" : "checked"} ${why || on == null ? "disabled" : ""}></label>`;
  };
  const s = r.suggest, soc = A.set_soc, rs = A.restart;
  const sug = s ? `după tensiunea celulelor ~${num(s.soc, 0)} %${s.rest ? "" : " (curentul nu e mic: estimare aproximativă)"}` : "";
  $("#bms-cmds").innerHTML = (msg ? `<div class="banner ${msg.ok ? "ok" : "warning"}"><b>${esc(msg.t)}</b></div>` : "") +
    `<div class="cmd-list">${mosRow("chg", "Încărcare")}${mosRow("dsg", "Descărcare")}</div>
    <div class="list iv-set">${soc.supported ? `<button class="row iv-row" id="cmd-soc" ${r.can_write ? "" : "disabled"}>
      <span class="k">Setează SOC…<small class="t">Acum ${r.soc == null ? "–" : num(r.soc, 1) + " %"}${sug ? " · " + sug : ""}</small></span>
      <span class="ed">Setează ›</span></button>` : ""}</div>
    ${rs.supported ? `<button class="btn danger" id="cmd-restart" ${rs.refused || !r.can_write || r.restarting ? "disabled" : ""}>
      ${r.restarting ? "Repornește…" : "Repornește BMS"}</button>${rs.refused ? `<p class="note why">${esc(rs.refused)}</p>` : ""}` : ""}
    ${r.unsupported.length ? `<p class="note">Nesuportate la acest BMS (firmware ${esc(r.firmware)}):
      ${r.unsupported.map((k) => esc(A[k]?.label || k)).join(", ")}. <a href="#" id="cmd-retry">Încearcă din nou</a></p>` : ""}`;
  $$("[data-mos]", $("#bms-cmds")).forEach((el) => (el.onchange = () => {
    const key = `${el.dataset.mos}_${el.checked ? "on" : "off"}`;
    runCmd(key).finally(() => (el.checked = bms.cmds.mos[el.dataset.mos] !== false));
  }));
  const so = $("#cmd-soc");
  if (so) so.onclick = () => openEditor({ key: "set_soc", label: "Setează SOC", group: "", text: r.soc == null ? "–" : num(r.soc, 1) + " %",
    value: r.soc, initial: s ? s.soc : r.soc, min: 0, max: 100, step: 0.1, unit: "%", risky: true,
    note: soc.warn + (sug ? ` Sugestie: ${sug}.` : "") }, "BMS", (v) => runCmd("set_soc", v, true));
  const rb = $("#cmd-restart");
  if (rb) rb.onclick = () => runCmd("restart");
  const rt = $("#cmd-retry");
  if (rt) rt.onclick = async (e) => {
    e.preventDefault();
    await fetch(`/api/daly/${encodeURIComponent(bms.id)}/actions/retry`, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: "{}" });
    loadCmds();
  };
}
async function runCmd(key, value, fromEditor = false) {
  const a = bms.cmds.actions.find((x) => x.key === key);
  if (!fromEditor && !confirm(`${t(a.label)}?\n\n${t(a.warn)}`)) return;
  // oprire peste avertisment (ex. intervenție la conexiuni): a doua confirmare, cu motivul
  const force = !!(a.refused && a.can_force);
  if (force && !confirm(`${t("ATENȚIE:")} ${t(a.refused)}\n\n` + t(a.mos === "chg" ? "Oprești totuși încărcarea acestui modul?" : "Oprești totuși descărcarea acestui modul?"))) return;
  if (key === "restart") {
    bms.cmds.restarting = true;
    renderCmds({ ok: true, t: "BMS-ul repornește… poate dura până la un minut." });
  }
  let res;
  try {
    const { r, j } = await securePost(`/api/daly/${encodeURIComponent(bms.id)}/action`, { action: key, value, force });
    res = r.ok && j.ok ? { ok: true, t: `${a.label}: gata${j.old ? ` (${j.old} → ${j.new})` : ""}${j.seconds ? `, în ${j.seconds} s` : ""}.` }
      : { ok: false, t: j.error || `eroare ${r.status}` };
  } catch (e) {
    res = { ok: false, t: e.message };
  }
  await loadCmds();
  renderCmds(res);
  if (fromEditor && !res.ok) throw new Error(res.t);
}
// tipul BMS-ului deschis: Daly (setări + comenzi) sau Seplos V2 (parametrii 0x47; doar cei confirmați se pot modifica)
const bmsKind = () => (state.snap?.devices?.[bms.id]?.type === "seplos" ? "seplos" : "daly");
async function loadBms() {
  const d = state.snap?.devices?.[bms.id], kind = bmsKind();
  $("#bms-title").textContent = `Setări BMS — ${d?.name || bms.id}`;
  $("#bms-note-daly").hidden = kind !== "daly";
  $("#bms-note-seplos").hidden = kind !== "seplos";
  $("#bms-cmds-box").hidden = kind !== "daly";
  if (kind === "daly") loadCmds();
  if (!bms.data) $("#bms-list").innerHTML = `<div class="note">Citesc setările din BMS…</div>`;
  try {
    const r = await api(`/api/${kind}/${encodeURIComponent(bms.id)}/settings`);
    if (r.error) throw new Error(r.error);
    bms.data = r;
    renderBms();
  } catch (e) {
    if (e.message !== "auth") $("#bms-list").innerHTML = `<div class="banner">${esc(e.message)}</div>`;
  }
}
function renderBms() {
  const r = bms.data, groups = [...new Set(r.settings.map((x) => x.group))];
  const alerts = r.settings.filter((x) => x.alert);
  const editable = (x) => r.can_write && !x.locked;          // Seplos: câmpurile neconfirmate nu se pot scrie
  $("#bms-list").innerHTML = (r.can_write ? "" : r.write_off ? `<div class="banner warning"><b>Doar citire</b>
      <small>Scrierea parametrilor Seplos nu e încă verificată pe hardware, așa că e oprită.</small></div>`
      : `<div class="banner warning"><b>Modificarea e dezactivată</b>
      <small>Setați o parolă pentru aplicație ca să poată fi schimbate setările.</small></div>`) +
    (r.model ? `<p class="note">Model: <b>${esc(r.model)}</b></p>` : "") +
    (alerts.length ? `<div class="banner warning"><b>Praguri de verificat</b>${alerts.map((x) =>
      `<small><b>${esc(x.group)}, ${esc(x.label.toLowerCase())}:</b> ${esc(x.alert)}</small>`).join("")}</div>` : "") +
    groups.map((g) => `<h2>${esc(g)}</h2><div class="list iv-set">${r.settings.filter((x) => x.group === g).map((x) => `
      <button class="row iv-row" data-key="${esc(x.key)}" ${editable(x) ? "" : "disabled"}>
        <span class="k">${esc(x.label)}${x.risky ? ' <i class="risk" title="Setare cu risc">!</i>' : ""}${x.role
          ? ` <span class="role ${x.role === "protecție" ? "p" : ""}" title="${esc(x.role_text || x.role)}">${esc(x.role_text || x.role)}</span>` : ""}${x.locked
          ? ' <span class="role">neconfirmat</span>' : ""}${x.alert
          ? '<small class="bad">protecția e mai puțin severă decât avertismentul</small>' : ""}</span>
        <span class="v">${esc(x.text)}</span>${editable(x) ? '<span class="ed">Modifică ›</span>' : ""}</button>`).join("")}</div>`).join("");
  $$(".iv-row", $("#bms-list")).forEach((el) => (el.onclick = () => {
    const x = bms.data.settings.find((s) => s.key === el.dataset.key);
    openEditor(x, "BMS", async (v) => {
      const { r: res, j } = await securePost(`/api/${bmsKind()}/${encodeURIComponent(bms.id)}/settings`, { key: x.key, value: v });
      if (!res.ok || !j.ok) throw new Error(j.error || `eroare ${res.status}`);
      bms.data.settings = j.settings;
      renderBms();
    });
  }));
  $("#bms-log").innerHTML = r.log?.length ? r.log.map((x) => `
    <div class="row ${x.ok ? "" : "critical"}"><span>${esc(x.setting)}: ${x.ok ? `${esc(x.old)} → <b>${esc(x.new)}</b>` : `${t("EȘUAT")} — ${esc(x.error)}`}</span>
    <span class="t">${dayTime(x.ts)}</span></div>`).join("") : `<div class="empty">Nicio modificare până acum.</div>`;
}

/* ------------------------------------------------------------------ SETĂRI */
function renderLooks() {
  $("#looks").innerHTML = Object.entries(LOOKS).map(([k, L]) => `
    <button class="card look" data-look="${k}" aria-pressed="${k === state.look}" style="--lc:${L.c};--lg:${L.sw}">
      <span class="sw"></span><span><b>${L.name}</b><span>${L.desc}</span></span><span class="ck"></span></button>`).join("");
  $$("#looks .look").forEach((el) => (el.onclick = () => {
    setLook(el.dataset.look); savePref("look", state.look); renderLooks();
    $("#set-teme-sub").textContent = `Acum: ${LOOKS[state.look].name}`;
  }));
}
/* Setări → Dispozitive conectate: Invertoare și BMS-uri (grupate după tip, în ordinea adresei), cu legătura și starea */
const DEV_TYPE = { daly: "Daly", jk: "JK", sim_daly: "Daly (simulat)", seplos: "Seplos V2 (RS485)", pace: "PACE / Daren (RS485)", sim_seplos: "Seplos (simulat)",
  growatt_spf: "Growatt SPF", deye: "Deye", voltronic: "Easun / Voltronic", srne: "Easun SMG / SRNE", sim_growatt: "Growatt (simulat)" };
function devLink(info, d) {
  const live = d.reading?.raw?.link;                          // Daly: legătura găsită („Bluetooth AA:…”, „cablu …”)
  if (info.port_label) return info.port_label;                // mufa USB: „portul USB 1.4 · CH340” (cerut 2026-12-05)
  if (live) return live.replace(/\/dev\/serial\/by-id\//, "");
  if (info.ble) return `Bluetooth ${info.ble}`;
  const port = String(info.port || "");
  if (port.startsWith("/dev/")) return `${info.type.includes("seplos") || info.type === "pace" ? "RS485" : "cablu"} ${port.replace(/^.*\//, "")}`;
  return info.type.startsWith("sim_") ? "simulare" : "";
}
function devRow(x, devs, actions = false) {
  const d = devs[x.id] || {};
  const st = d.connected && !d.stale ? "comunică" : d.connected ? "nu răspunde acum" : "nu a comunicat încă";
  const cls = d.connected && !d.stale ? "ok" : d.connected ? "warning" : "";
  const addr = x.address == null ? "" : x.type === "daly" ? `adresa 0x${Number(x.address).toString(16).toUpperCase()}`
    : `adresa ${x.address}`;
  const parts = [addr, devLink(x, d), x.baudrate ? `${x.baudrate} baud` : "", x.capacity_ah ? `${num(x.capacity_ah, 0)} Ah` : ""];
  // „Caută din nou” (doar pe cablu): același tip, pe porturile USB libere, la cerere; în „Dispozitive inactive”
  // și „Deconectează” (Amper nu-l mai citește; nu caută nimic în locul lui)
  const cable = String(x.port || "").startsWith("/dev/") && !x.type.startsWith("sim_");
  const act = (cable ? `<button class="btn sm" data-research="${esc(x.id)}">Caută din nou</button>` : "")
    + (actions && x.kind === "pack" ? `<button class="btn sm danger" data-disc="${esc(x.id)}">Deconectează</button>` : "");
  const re = reState[x.id];
  return `<div class="row bms-row ${cls === "warning" ? "warning" : ""} ${devFocus === x.id ? "focus" : ""}" data-dev="${esc(x.id)}"><span><b>${esc(x.name)}</b>
    <small>${esc(parts.filter(Boolean).join(" · "))}</small>${re?.msg ? `<small class="re-msg">${esc(re.msg)}</small>` : ""}</span>
    <span class="bms-st ${cls}">${st}</span>${act ? `<span class="row-act">${act}</span>` : ""}</div>`;
}
function devSection(title, infos, devs, actions = false) {
  if (!infos.length) return "";
  const groups = {};
  for (const x of infos) (groups[x.type] ||= []).push(x);
  const many = Object.keys(groups).length > 1;
  return `<h2>${title}</h2>` + Object.entries(groups).map(([type, list]) => {
    list.sort((a, b) => (a.address ?? 0) - (b.address ?? 0) || a.name.localeCompare(b.name));
    return `${many || title === "BMS-uri" ? `<h3 class="bms-h">${esc(DEV_TYPE[type] || type)}</h3>` : ""}
      <div class="list">${list.map((x) => devRow(x, devs, actions)).join("")}</div>`;
  }).join("");
}
function renderDaly() {
  const all = state.info?.devices || [], devs = state.snap?.devices || {};
  const inv = all.filter((x) => x.kind === "inverter"), bms = all.filter((x) => x.kind === "pack");
  const n = inv.length + bms.length;
  // pe ecran doar cele care comunică acum; celelalte (configurate, dar tăcute) într-un meniu separat
  const on = (x) => devs[x.id]?.connected && !devs[x.id]?.stale;
  const ok = [...inv, ...bms].filter(on), off = [...inv, ...bms].filter((x) => !on(x));
  $("#set-daly-sub").textContent = n ? `${ok.length} comunică${off.length ? ` · ${off.length} inactive` : ""}`
    : "Niciun dispozitiv configurat";
  const oInv = inv.filter(on), oBms = bms.filter(on);
  $("#daly-list").innerHTML = ok.length ? devSection(oInv.length > 1 ? "Invertoare" : "Invertor", oInv, devs) + devSection("BMS-uri", oBms, devs)
    : `<div class="empty">${n ? "Niciun dispozitiv nu comunică acum." : "Niciun dispozitiv configurat. Adaugă-le cu butonul de mai jos."}</div>`;
  $("#dev-off-btn").hidden = !off.length;
  $("#dev-off-n").textContent = off.length === 1 ? "1 dispozitiv configurat care nu comunică" : `${off.length} dispozitive configurate care nu comunică`;
  const fInv = inv.filter((x) => !on(x)), fBms = bms.filter((x) => !on(x));
  $("#dev-off-list").innerHTML = devSection(fInv.length > 1 ? "Invertoare" : "Invertor", fInv, devs) + devSection("BMS-uri", fBms, devs, true);
  $$("#dev-off-list [data-disc]").forEach((b) => (b.onclick = () => devDisconnect(b.dataset.disc)));
  $$("#daly-list [data-research], #dev-off-list [data-research]").forEach((b) => {
    b.disabled = !!reState[b.dataset.research]?.running;
    b.onclick = () => devResearch(b.dataset.research);
  });
}
/* „Caută din nou” (cerut 2026-12-05): un dispozitiv pe cablu mutat în altă mufă USB. Pi-ul încearcă doar tipul lui,
   pe porturile USB libere; dacă îl găsește, întreabă înainte să-l mute (cu cele de pe același adaptor). */
const reState = {};
let devFocus = null;
async function devResearch(id) {
  const name = (state.info?.devices || []).find((x) => x.id === id)?.name || id;
  const set = (msg, running = false) => { reState[id] = { msg, running }; renderDaly(); };
  set(t("Caut…"), true);
  let j;
  try {
    j = await api(`/api/devices/${encodeURIComponent(id)}/research`, jsonPost({}));
    while (j.state === "running") {
      set(j.message || t("Caut…"), true);
      await new Promise((r) => setTimeout(r, 1000));
      j = await api(`/api/devices/${encodeURIComponent(id)}/research`);
    }
  } catch (e) { return set(e.message || t("Pi-ul nu răspunde.")); }
  if (j.state === "failed" || j.error) return set(j.message || j.error || t("Căutarea a eșuat."));
  if (!j.found) return set(j.tried?.length ? tf("Nu l-am găsit pe porturile USB libere ({0}).", j.tried.join(", "))
    : t("Nu e niciun port USB liber de încercat."));
  const many = (j.names || []).length > 1;
  const ask = many ? tf("{0} găsite pe {1}. Le mut acolo?", j.names.join(", "), j.label) : tf("Găsit pe {0}. Îl mut acolo?", j.label);
  set(many ? tf("{0} găsite pe {1}.", j.names.join(", "), j.label) : tf("Găsit pe {0}.", j.label));
  if (!confirm(ask)) return;
  try {
    const { r, j: m } = await securePost(`/api/devices/${encodeURIComponent(id)}/move`, { port: j.port });
    if (!r.ok) throw new Error(m.error || "Nu a mers.");
    reState[id] = null;
    toast(many ? tf("{0}: mutate pe {1}.", j.names.join(", "), m.label) : tf("{0}: mutat pe {1}.", name, m.label));
  } catch (e) { if (e.message !== "Anulat.") set(e.message || t("Pi-ul nu răspunde.")); return; }
  try { state.info = await api("/api/info"); } catch {}
  renderDaly();
}
// legătura din alertă / notificare („Vezi dispozitivul”): Setări → Dispozitive, cu rândul lui
function openDevice(id) {
  devFocus = id || null;
  show("settings");
  const d = state.snap?.devices?.[id];
  showPanel(d && d.connected && !d.stale ? "daly" : "devoff");
  requestAnimationFrame(() => $(`[data-dev="${id}"]`)?.scrollIntoView({ block: "center" }));
  setTimeout(() => { devFocus = null; renderDaly(); }, 4000);
}
// Amper caută doar la cerere: „Caută acum” duce la „Adaugă dispozitiv” (cerut 2026-12-05)
$("#daly-search").onclick = () => showPanel("devadd");

/* ---------- Adaugă dispozitiv: ce e nou pe cablu (căutat singur) + căutare prin Bluetooth, apoi tipul BMS ---------- */
const da = { mode: null, man: {}, res: null, types: [], timer: 0, ports: [] };
const INV_TYPES = new Set(["growatt_spf", "deye", "voltronic", "srne", "sim_growatt"]);
const DA_NAME = { daly: "Daly", jk: "JK", seplos: "Seplos", pace: "PACE", growatt_spf: "Invertor Growatt SPF",
  deye: "Invertor Deye", voltronic: "Invertor Easun / Voltronic", srne: "Invertor Easun SMG / SRNE" };
// „Adaugă dispozitiv”: ca în ghid — automat sau manual (tipul, modelul, conexiunea), câte un dispozitiv odată
async function devAddOpen() {
  da.mode = null; da.man = {}; da.res = null; da.ports = [];
  $("#da-form").hidden = true;
  try { su.cat = su.cat || (await api("/api/setup/catalog")); } catch { su.cat = { catalog: [], links: {} }; }
  devRender();
  daLoadPorts();
}
// porturile USB de acum (doar lista; niciun port nu se deschide), cu „nu atinge” — salvat în lista de excluse
async function daLoadPorts() {
  try { da.ports = (await api("/api/devices/ports")).ports || []; } catch { da.ports = []; }
  if (!$("#set-devadd").hidden) devRender();
}
function daPortsHtml() {
  const free = da.ports.filter((p) => !p.used_by);
  if (!free.length) return "";
  return `<div class="card su-info"><b>Porturile USB libere</b>
    <p>Căutarea deschide pe rând porturile USB libere. Un aparat care nu e invertor sau BMS (de ex. un Arduino) se resetează când i se deschide portul: bifează „nu atinge” la portul lui.</p>
    ${free.map((p) => `<label class="row-check"><input type="checkbox" data-untouch="${esc(p.port)}" ${p.untouch ? "checked" : ""}>
      <span><b>Nu atinge</b><small>${esc(p.short)}</small></span></label>`).join("")}</div>`;
}
function devItem(f, i, src) {
  const name = src === "ble" ? f.name : f.label;
  const sub = src === "ble" ? `Bluetooth · semnal ${f.rssi ?? "–"} dBm${f.guess ? ` · pare ${esc(DA_NAME[f.guess] || f.guess)}` : ""}`
    : `${esc(f.link || "cablu")}${f.short ? " · " + esc(f.short) : ""}`;
  return `<button class="row row-link" data-pick="${src}:${i}"><span><b>${esc(name)}</b>
    ${f.check && Object.keys(f.check).length ? `<small class="t">${esc(suCheck(f.check))} — corect?</small>` : ""}</span>
    <span class="t">${sub} · atinge ca să-l adaugi ›</span></button>`;
}
function devRender() {
  const b = $("#da-body"), r = da.res, running = r?.state === "running", cat = su.cat.catalog;
  let h = "";
  if (!da.mode) {
    h = `<p class="note">Cum vrei să găsim dispozitivul nou?</p><div class="su-mode">
      <button data-dm="auto"><b>Configurare automată</b><small>Amper caută pe porturile USB libere și prin Bluetooth și îți arată ce a găsit.</small></button>
      <button data-dm="manual"><b>Configurare manuală</b><small>Alegi tu ce adaugi (invertor sau BMS), modelul și conexiunea; Amper caută doar asta.</small></button></div>`;
  } else {
    h = `<p class="note"><a href="#" class="su-up" data-dup="back">‹ Înapoi</a></p>`;
    if (da.mode === "auto") {
      h += `<p class="su-stage">Configurare automată</p>
        <div class="card su-info"><b>Înainte de căutare</b><p>Leagă cablul USB al dispozitivului nou și pornește modulul lui Bluetooth.
          Un modul conectat acum la aplicația de pe telefon nu apare; închide-o înainte.</p></div>
        ${daPortsHtml()}
        <button class="btn" id="da-scan" ${running ? "disabled" : ""}>${running ? "Caut…" : r ? "Caută din nou" : "Caută dispozitivele"}</button>`;
    } else if (!da.man.kind) {
      h += `<p class="su-stage">Configurare manuală</p><p class="note">Ce adaugi?</p><div class="su-mode">
        <button data-dk="inverter"><b>Invertor</b><small>Growatt, Deye, Easun…</small></button>
        <button data-dk="bms"><b>Baterie / BMS</b><small>Daly, JK, Seplos, PACE…</small></button></div>`;
    } else {
      const e = cat.find((x) => x.id === da.man.model && x.kind === da.man.kind);
      h += `<p class="su-stage">Configurare manuală · ${da.man.kind === "inverter" ? "Invertor" : "Baterie / BMS"}</p>`;
      if (!e) h += `<div class="list">${cat.filter((x) => x.kind === da.man.kind).map((x) => `<button class="row su-model" data-model="${x.id}" ${x.supported ? "" : "disabled"}>
          <span><b>${esc(x.brand)}</b> · ${esc(x.model)}</span><span class="t">${x.supported ? "›" : "în curând"}</span></button>`).join("")}</div>`;
      else {
        const link = da.man.link || e.links[0];
        h += `<div class="card su-pick"><b>${esc(e.brand)} · ${esc(e.model)}</b><span class="su-l">Tipul conexiunii</span>
          <div class="su-links">${e.links.map((l) => `<button class="${l === link ? "on" : ""}" data-link="${l}">${esc(su.cat.links[l] || l)}</button>`).join("")}</div>
          ${e.hint ? `<p class="note">${esc(e.hint)}</p>` : ""}
          ${link === "cable" ? daPortsHtml() : ""}
          ${e.address && link === "cable" ? suField("da-addr", "Adresa (din comutatoarele DIP), dacă o știi",
            `type="number" inputmode="numeric" min="0" max="15" placeholder="toate (0–15)" value="${da.man.address ?? ""}"`) : ""}
          <button class="btn" id="da-scan" ${running ? "disabled" : ""}>${running ? "Caut…" : `Caută ${esc(e.brand)}`}</button></div>`;
      }
    }
    h += `<p class="note" id="da-msg2">${esc(running ? r.message : r?.state === "failed" ? r.message : r?.ble_note || r?.error || "")}</p>`;
    if (r?.state === "done") {
      const cable = r.found || [], ble = r.ble || [];
      const inv = cable.map((f, i) => [f, i]).filter(([f]) => suKind(f) === "inverter");
      const bms = cable.map((f, i) => [f, i]).filter(([f]) => suKind(f) !== "inverter");
      const any = cable.length || ble.length;
      if (inv.length) h += `<h3 class="su-h">Invertor</h3><div class="list">${inv.map(([f, i]) => devItem(f, i, "cable")).join("")}</div>`;
      if (bms.length || ble.length) h += `<h3 class="su-h">BMS / acumulatori</h3><div class="list">${bms.map(([f, i]) => devItem(f, i, "cable")).join("")}${ble.map((f, i) => devItem(f, i, "ble")).join("")}</div>`;
      if (!any) h += `<div class="empty">N-am găsit nimic nou. Verifică cablul și că dispozitivul e pornit${da.mode === "auto"
        ? `, sau încearcă <a href="#" class="su-up" data-dup="manual">configurarea manuală</a>` : `, sau încearcă <a href="#" class="su-up" data-dup="auto">configurarea automată</a>`}.</div>`;
    }
  }
  b.innerHTML = h;
  $$("[data-dm]", b).forEach((x) => (x.onclick = () => { da.mode = x.dataset.dm; da.man = {}; da.res = null; devRender(); }));
  $$("[data-dk]", b).forEach((x) => (x.onclick = () => { da.man = { kind: x.dataset.dk }; da.res = null; devRender(); }));
  $$(".su-model", b).forEach((x) => (x.onclick = () => { da.man.model = x.dataset.model; da.man.link = null; da.res = null; devRender(); }));
  $$("[data-link]", b).forEach((x) => (x.onclick = () => { da.man.link = x.dataset.link; da.res = null; devRender(); }));
  $$("[data-dup]", b).forEach((x) => (x.onclick = (ev) => {
    ev.preventDefault();
    const up = x.dataset.dup;
    $("#da-form").hidden = true; da.res = running ? da.res : null;
    if (up !== "back") { da.mode = up; da.man = {}; }
    else if (da.mode === "manual" && da.man.model) { da.man.model = null; da.man.link = null; }
    else if (da.mode === "manual" && da.man.kind) da.man = {};
    else da.mode = null;
    devRender();
  }));
  $$("[data-pick]", b).forEach((x) => (x.onclick = () => {
    const [src, i] = x.dataset.pick.split(":");
    if (src === "ble") devForm({ ...r.ble[+i], link: "Bluetooth" });
    else { const f = { ...r.found[+i] }; devForm(f.ble ? { ...f, link: "Bluetooth", known: true } : f); }
  }));
  $$("[data-untouch]", b).forEach((x) => (x.onchange = async () => {
    try {
      const j = await api("/api/devices/untouch", jsonPost({ port: x.dataset.untouch, on: x.checked }));
      if (j.ports) da.ports = j.ports;
    } catch (e) { x.checked = !x.checked; toast(e.message || "Pi-ul nu răspunde."); }
    loadExcluded();
  }));
  if ($("#da-scan")) $("#da-scan").onclick = devScan;
}
async function devScan() {
  let body = { mode: "auto" };
  if (da.mode === "manual") {
    const e = su.cat.catalog.find((x) => x.id === da.man.model);
    da.man.address = $("#da-addr") ? $("#da-addr").value : null;
    body = { model: e.id, link: da.man.link || e.links[0], address: da.man.address };
  }
  $("#da-form").hidden = true;
  try {
    const j = await api("/api/devices/scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (j.error) { da.res = { state: "failed", message: j.error }; return devRender(); }
    devPoll(j);
  } catch {}
}
function devPoll(j) {
  clearTimeout(da.timer);
  da.res = j;
  if (j.ble && j.types) da.types = j.types;
  devRender();
  if (j.state === "running") da.timer = setTimeout(async () => { try { devPoll(await api("/api/devices/scan")); } catch {} }, 1500);
}

// formularul: la Bluetooth, întâi tipul BMS-ului; apoi numele și capacitatea
function devForm(c) {
  const f = $("#da-form"), ble = c.link === "Bluetooth";
  if (ble && !c.type) c.type = c.guess || "daly";
  const types = ble && !c.known ? da.types : [];
  const pack = () => !INV_TYPES.has(c.type);
  const draw = () => {
    const t = types.find((x) => x.type === c.type);
    const ok = !ble || !types.length || t?.supported;
    f.innerHTML = `<h3>${esc(ble ? c.name : c.label)}</h3>
      ${types.length ? `<p class="note">Ce BMS este?</p><div class="da-types">${types.map((x) => `<label class="row-check ${x.supported ? "" : "dis"}">
        <input type="radio" name="da-type" value="${esc(x.type)}" ${x.type === c.type ? "checked" : ""}>
        <span><b>${esc(x.label)}</b>${x.supported ? "" : "<small>Nu e suportat încă — spune-i autorului ce model ai.</small>"}</span></label>`).join("")}</div>` : ""}
      ${ok ? `<label class="su-l" for="da-name">Nume</label><input class="ed-in" id="da-name" maxlength="40" placeholder="de ex. ${esc(DA_NAME[c.type] || "")} 4">
        ${pack() ? `<label class="su-l" for="da-cap">Capacitate (Ah)</label><input class="ed-in" id="da-cap" type="number" inputmode="decimal" min="1" max="2000" placeholder="de ex. 105">` : ""}
        <button class="btn ed-go" id="da-go">Adaugă dispozitivul</button>` : ""}
      <button class="btn sm" id="da-cancel">Renunță</button>
      <p class="note" id="da-msg"></p>`;
    $$('input[name="da-type"]', f).forEach((r) => (r.onchange = () => { c.type = r.value; draw(); }));
    $("#da-cancel").onclick = () => { f.hidden = true; };
    if ($("#da-go")) $("#da-go").onclick = () => devAdd(c);
  };
  draw();
  f.hidden = false;
  f.scrollIntoView({ behavior: "smooth", block: "nearest" });
}
async function devAdd(c) {
  const cap = $("#da-cap") ? parseFloat(($("#da-cap").value || "").replace(",", ".")) : null;
  if ($("#da-cap") && !(cap >= 1 && cap <= 2000)) { $("#da-msg").textContent = "Scrie capacitatea, între 1 și 2000 Ah."; return; }
  const dev = { type: c.type, name: $("#da-name").value.trim(), capacity_ah: cap, port: c.port, address: c.address,
    baudrate: c.baudrate, protocol: c.protocol, ble: c.ble, ble_name: c.link === "Bluetooth" ? c.name : undefined };
  $("#da-go").disabled = true;
  try {
    const r = await fetch("/api/devices/add", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ device: dev }) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
    $("#da-msg").textContent = tf(j.restart ? "{0} a fost adăugat. Amper repornește câteva secunde…" : "{0} a fost adăugat.", j.device.name);
    if (j.restart) setTimeout(() => location.reload(), 8000);
  } catch (e) { $("#da-msg").textContent = e.message; $("#da-go").disabled = false; }
}

/* ---------- Deconectează (orice BMS), excluse de la căutare ---------- */
function toast(msg) {
  let t = $("#toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; t.className = "toast"; document.body.appendChild(t); }
  t.textContent = msg; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), 5000);
}
async function devDisconnect(id) {
  const d = (state.info?.devices || []).find((x) => x.id === id), name = d?.name || id;
  if (!confirm(tf("Sigur deconectezi {0}? Amper nu-l mai citește și nu mai dă alerte pentru el.", name))) return false;
  try {
    const { r, j } = await securePost(`/api/devices/${encodeURIComponent(id)}/disconnect`);
    if (!r.ok) throw new Error(j.error || "Nu a mers.");
    toast(tf("{0} a fost deconectat.", name));
  } catch (e) { if (e.message !== "Anulat.") toast(e.message || "Pi-ul nu răspunde."); return false; }
  try { state.info = await api("/api/info"); } catch {}
  if ($("#sheet").open) $("#sheet").close();
  renderDaly(); loadExcluded();
  if (state.view === "packs") renderPacks();
  return true;
}
$("#sh-disc").onclick = () => state.sheetDev && devDisconnect(state.sheetDev);

async function loadExcluded() {
  let r;
  try { r = await api("/api/devices/excluded"); } catch { return; }
  const items = r.items || [];
  $("#excl-btn").hidden = !items.length;
  $("#excl-n").textContent = items.length === 1 ? t("1 port sau modul exclus de la căutare") : tf("{0} porturi sau module excluse de la căutare", items.length);
  $("#excl-list").innerHTML = items.length ? items.map((x, i) => `<div class="row bms-row"><span><b>${esc(x.label || x.keys?.join(", "))}</b>
      <small>${esc(x.reason || "")}${x.at ? " · " + dateTime(x.at) : ""}</small></span>
      <span class="row-act"><button class="btn sm" data-allow="${i}">Permite din nou</button></span></div>`).join("")
    : `<div class="empty">Niciun modul exclus.</div>`;
  $("#excl-all").hidden = items.length < 2;
  $$("[data-allow]").forEach((b) => (b.onclick = () => allowAgain(+b.dataset.allow)));
}
async function allowAgain(index) {
  try { await api("/api/devices/excluded/allow", jsonPost(index == null ? {} : { index })); } catch {}
  loadExcluded();
  if (!$("#set-devadd").hidden) daLoadPorts();
}
$("#excl-all").onclick = () => allowAgain(null);

/* meniul setărilor: butoane → secțiuni (Teme, Notificări, Module Daly) */
/* ediția: Lite (supraveghere) sau Pro (și setările BMS și ale invertorului); serverul hotărăște (/api/info) */
const isPro = () => state.info?.edition !== "lite";
function renderEdition() {
  const pro = isPro();
  $("#ed-name").textContent = pro ? "Amper Pro" : "Amper Lite";
  $("#hd-ed").textContent = pro ? "Pro" : "Lite";
  $("#hd-ed").className = "ed " + (pro ? "pro" : "lite");
  $("#ed-pid").textContent = state.info?.pi_id || "–";
  $("#ed-ver").textContent = state.info?.version || "–";
  $("#ed-act").hidden = pro;
}
$("#pro-go").onclick = async () => {
  const code = $("#ed-code").value.replace(/\s+/g, "");
  if (!code) { $("#ed-msg").textContent = "Lipește codul primit."; return; }
  $("#pro-go").disabled = true;
  try {
    const { r, j } = await securePost("/api/pro/activate", { code });
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
    state.info.edition = "pro";
    $("#ed-msg").textContent = "";
    $("#set-about-sub").textContent = `Amper Pro ${state.info.version || ""} · actualizări, Pi-ul`;
    renderEdition();
    toast("Amper Pro e activat.");
  } catch (e) { $("#ed-msg").textContent = e.message; }
  $("#pro-go").disabled = false;
};

function showPanel(name) {
  $("#set-menu").hidden = !!name;
  for (const k of ["teme", "lang", "notif", "daly", "devoff", "devadd", "excl", "info", "update", "uphist", "security", "remote", "auto", "about", "conn", "share", "wifi", "export", "backup"])
    $("#set-" + k).hidden = k !== name;
  if (name === "about") renderEdition();
  if (name === "lang") renderLang();
  if (name === "export") exRender();
  if (name === "backup") loadBackup();
  if (name === "share") loadShare();
  if (name === "wifi") loadWifiNow();
  if (name === "auto") loadUserAlerts();
  if (name === "remote") renderRemote($("#remote-body"));
  if (name === "security") loadSecurity();
  clearInterval(state.infoTimer);
  clearTimeout(upd.timer);
  if (name === "update" || name === "uphist") loadUpdate();
  if (name === "info") { loadInfo(); state.infoTimer = setInterval(() => !$("#set-info").hidden && loadInfo(), 5000); }
  if (name === "notif") renderNotif();
  if (name === "daly" || name === "devoff") renderDaly();
  if (name === "devadd") devAddOpen();
  if (name === "daly" || name === "excl") loadExcluded();
  window.scrollTo(0, 0);
}
$$(".set-btn[data-panel]").forEach((b) => (b.onclick = () => showPanel(b.dataset.panel)));

/* Setări → Despre → Export pentru diagnostic: un .zip cu datele și jurnalele pe perioada aleasă (/api/export) */
const ex = { h: "24" };
const exLocal = (ts) => { const d = new Date(ts * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
function exRange() {
  const now = Math.floor(Date.now() / 1000);
  if (ex.h !== "pick") return [now - Number(ex.h) * 3600, now];
  const a = Date.parse($("#ex-from").value), b = Date.parse($("#ex-to").value);
  return [Math.floor(a / 1000), Math.floor(b / 1000)];
}
function exRender() {
  $$("#ex-range button").forEach((b) => b.classList.toggle("on", b.dataset.h === ex.h));
  $("#ex-pick").hidden = ex.h !== "pick";
  if (ex.h === "pick" && !$("#ex-from").value) {
    const now = Math.floor(Date.now() / 1000);
    $("#ex-from").value = exLocal(now - 86400); $("#ex-to").value = exLocal(now);
  }
  const [a, b] = exRange();
  const ok = a > 0 && b > a;
  $("#ex-sum").textContent = ok ? `${dayTime(a)} – ${dayTime(b)}` : t("Alege începutul și sfârșitul perioadei.");
  $("#ex-go").disabled = !ok;
}
$$("#ex-range button").forEach((b) => (b.onclick = () => { ex.h = b.dataset.h; exRender(); }));
$("#ex-from").onchange = $("#ex-to").onchange = exRender;
$("#ex-go").onclick = async () => {
  const [a, b] = exRange(), go = $("#ex-go"), msg = $("#ex-msg");
  if ((b - a) > 14 * 86400 + 3600) { msg.textContent = t("Cel mult 14 zile odată."); return; }
  go.disabled = true;
  msg.textContent = "";
  // bara: întâi Pi-ul pregătește arhiva (bară care curge, cu secundele), apoi descărcarea: cât din cât
  const box = $("#ex-prog"), fill = $("#ex-bar-fill"), pm = $("#ex-prog-msg"), pp = $("#ex-prog-pct");
  const mb = (n) => num(n / 1048576, 1);
  const t0 = Date.now();
  box.hidden = false; box.classList.add("wait"); fill.style.width = "0";
  pp.textContent = ""; pm.textContent = t("Pi-ul pregătește fișierul…");
  const tick = setInterval(() => { pm.textContent = tf("Pi-ul pregătește fișierul… {0} s", Math.round((Date.now() - t0) / 1000)); }, 1000);
  try {
    const r = await fetch(`/api/export?start=${a}&end=${b}`, { credentials: "same-origin" });
    clearInterval(tick);
    if (r.status === 401) { box.hidden = true; showLogin(); return; }
    if (!r.ok) { let j = {}; try { j = await r.json(); } catch {} throw new Error(j.error || `eroare ${r.status}`); }
    const name = (r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || "amper-diagnostic.zip";
    const total = Number(r.headers.get("Content-Length")) || 0;
    const parts = [];
    let got = 0;
    const show = () => {
      if (total) {
        box.classList.remove("wait");
        fill.style.width = `${Math.min(100, (got / total) * 100).toFixed(1)}%`;
        pp.textContent = `${Math.floor((got / total) * 100)} %`;
        pm.textContent = tf("Descărcat {0} MB din {1} MB", mb(got), mb(total));
      } else pm.textContent = tf("Descărcat {0} MB", mb(got));     // fără mărime cunoscută: doar cât a venit
    };
    show();
    if (r.body && r.body.getReader) {
      const rd = r.body.getReader();
      for (;;) {
        const { done, value } = await rd.read();
        if (done) break;
        parts.push(value); got += value.length; show();
      }
    } else { const buf = await r.arrayBuffer(); parts.push(new Uint8Array(buf)); got = buf.byteLength; show(); }
    if (total) { got = total; show(); }
    const blob = new Blob(parts, { type: "application/zip" });
    const url = URL.createObjectURL(blob), link = document.createElement("a");
    link.href = url; link.download = name; document.body.appendChild(link); link.click();
    setTimeout(() => { URL.revokeObjectURL(url); link.parentNode?.removeChild(link); }, 60000);
    msg.textContent = tf("Gata: {0} ({1} MB).", name, mb(blob.size));
  } catch (e) {
    box.hidden = true;
    msg.textContent = tf("Exportul nu a mers: {0}", e.message);
  } finally { clearInterval(tick); box.classList.remove("wait"); go.disabled = false; }
};

/* Setări → Conectare → Copia de siguranță: legarea la un serviciu de cloud / NAS din aplicație (amper-update, backup_link.py) */
const bk = { data: null, busy: false, msg: "", pick: null };
const BK_FIELDS = {
  url: ["Adresa WebDAV", "https://cloud.exemplu.ro/remote.php/dav/files/utilizator", "url"],
  host: ["Adresa NAS-ului", "192.168.1.10", "text"],
  share: ["Folderul partajat", "backup", "text"],
  user: ["Utilizator", "", "text"],
  pass: ["Parola", "", "password"],
  domain: ["Domeniu (de obicei gol)", "WORKGROUP", "text"],
};
async function loadBackup() {
  try { bk.data = await api("/api/backup"); } catch (e) { if (e.message !== "auth") bk.data = { error: e.message }; }
  renderBackup();
}
function bkLast(l) {
  if (!l) return t("Nicio copie făcută până acum de pe acest Pi.");
  if (l.state === "ok") return tf("Ultima copie: {0}, reușită.", l.end || l.at);
  if (l.state === "running") return tf("O copie e în curs (începută la {0}).", l.at);
  return tf("Ultima copie: {0}, EȘUATĂ: {1}", l.end || l.at, l.why || "");
}
function renderBackup() {
  const d = bk.data || {}, box = $("#bk-body"), job = d.job || {};
  if (d.error) { box.innerHTML = `<p class="note">${esc(d.error)}</p>`; return; }
  const provs = d.providers || [], pick = provs.find((p) => p.id === bk.pick);
  let h;
  if (d.linked) {
    h = `<div class="card bk-card ok"><b>${esc(tf("Legată la {0}", t(d.provider_name || "cloud")))}</b>
        <span>${esc(t("Datele în fiecare noapte la 00:00 (ultimele 14), clona întregului card o dată pe săptămână (luni)."))}</span>
        <span>${esc(tf("Folderul: {0}", (d.remote || "").replace(/^[^:]+:/, "")))}</span>
        <span class="${d.last?.state === "failed" ? "bad" : ""}">${esc(bkLast(d.last))}</span>
        ${d.timer ? "" : `<span class="bad">${esc(t("Copia de noapte e oprită."))}</span>`}</div>
      <button class="btn" id="bk-now">Fă o copie acum</button>
      <button class="btn danger" id="bk-unlink">Oprește copia de siguranță</button>`;
  } else if (job.state === "waiting") {
    h = `<div class="card bk-card"><b>${esc(tf("Pasul 1: permite accesul la {0}", job.name || ""))}</b>
        <span>Deschide pagina de logare, alege contul și apasă „Continuă” / „Permite”. Amper folosește contul doar pentru copiile lui.</span>
        <a class="btn" href="${esc(job.url)}" target="_blank" rel="noopener">Deschide pagina de logare</a></div>
      <div class="card bk-card"><b>Pasul 2: adresa paginii care nu se deschide</b>
        <span>După „Permite”, telefonul încearcă o pagină care începe cu <code>http://127.0.0.1:53682</code> sau
          <code>http://localhost:53682</code> și dă eroare. E normal. Copiază adresa ei din bara de sus și lipește-o aici.</span>
        <textarea id="bk-url" rows="3" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="http://127.0.0.1:53682/?state=…&code=…"></textarea>
        <button class="btn" id="bk-code">Gata</button></div>
      <button class="btn" id="bk-cancel">Renunță</button>`;
  } else if (pick && pick.kind === "form") {
    h = `<div class="card bk-card"><b>${esc(t(pick.name))}</b>
        <span>${esc(pick.id === "smb" ? t("Un NAS sau un calculator din casă cu un folder partajat în rețea. Copiile merg în subfolderul amper-back-up.")
          : t("Nextcloud sau alt server WebDAV. În Nextcloud: Fișiere → Setări (jos, stânga) → adresa WebDAV. Copiile merg în folderul amper-back-up."))}</span>
        ${pick.fields.map((f) => `<label class="bk-f">${esc(t(BK_FIELDS[f][0]))}<input id="bk-f-${f}" type="${BK_FIELDS[f][2]}"
          autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="${esc(BK_FIELDS[f][1])}"></label>`).join("")}
        <button class="btn" id="bk-form">Conectează</button></div>
      <button class="btn" id="bk-back">‹ Alt serviciu</button>`;
  } else {
    h = `<div class="card bk-card"><b>Copia nu e legată</b>
        <span>Leagă Pi-ul de un serviciu de cloud sau de un NAS din casă: în fiecare noapte trimite acolo datele (istoricul,
          setările), iar o dată pe săptămână o clonă a întregului card (~1,5–2 GB). Dacă se strică cardul, scrii clona pe unul
          nou și Pi-ul pornește ca înainte.</span>
        ${d.last ? `<span>${esc(bkLast(d.last))}</span>` : ""}</div>
      <h3 class="bk-h">Alege unde</h3>
      <div class="list bk-list">${provs.map((p) => `<button class="row bk-prov" data-p="${p.id}"><b>${esc(t(p.name))}</b>
        <small>${esc(p.kind === "oauth" ? tf("Cu contul tău · {0} gratuit", p.space) : t("Cu adresă, utilizator și parolă"))}</small></button>`).join("")}</div>`;
  }
  box.innerHTML = h + `<p class="note" id="bk-msg">${esc(bk.msg)}</p>`;
  $("#set-backup-sub").textContent = d.linked ? tf("Legată la {0}", t(d.provider_name || "cloud")) : t("Nelegată");
  const act = async (fn) => {
    if (bk.busy) return;
    bk.busy = true; bk.msg = t("Un moment…"); $("#bk-msg").textContent = bk.msg;
    try { await fn(); } catch (e) { bk.msg = e.message; } finally { bk.busy = false; }
    await loadBackup();
  };
  const post = async (path, body = {}, secure = false) => {
    const { r, j } = secure ? await securePost(path, body) : await (async () => {
      const r = await fetch(path, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      return { r, j: await r.json().catch(() => ({})) };
    })();
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
    return j;
  };
  $$(".bk-prov").forEach((el) => (el.onclick = () => {
    const p = provs.find((x) => x.id === el.dataset.p);
    bk.msg = "";
    if (p.kind === "form") { bk.pick = p.id; renderBackup(); return; }
    act(async () => {
      const j = await post("/api/backup/link", { provider: p.id }, true);
      bk.msg = "";
      if (j.url) window.open(j.url, "_blank", "noopener");
    });
  }));
  $("#bk-back") && ($("#bk-back").onclick = () => { bk.pick = null; bk.msg = ""; renderBackup(); });
  $("#bk-form") && ($("#bk-form").onclick = () => act(async () => {
    const fields = Object.fromEntries(pick.fields.map((f) => [f, $(`#bk-f-${f}`).value]));
    await post("/api/backup/form", { provider: pick.id, fields }, true);
    bk.pick = null;
    bk.msg = t("Gata: copia de siguranță e legată. Prima copie se face la noapte, sau apasă „Fă o copie acum”.");
  }));
  $("#bk-code") && ($("#bk-code").onclick = () => act(async () => {
    await post("/api/backup/code", { url: $("#bk-url").value });
    bk.msg = t("Gata: copia de siguranță e legată. Prima copie se face la noapte, sau apasă „Fă o copie acum”.");
  }));
  $("#bk-cancel") && ($("#bk-cancel").onclick = () => { bk.data = { ...d, job: {} }; bk.msg = ""; renderBackup(); });
  $("#bk-now") && ($("#bk-now").onclick = () => act(async () => {
    await post("/api/backup/now");
    bk.msg = t("Copia a pornit. Durează câteva minute (clona, dacă e luni sau nu există încă, mai mult). Rezultatul vine ca notificare dacă eșuează.");
  }));
  $("#bk-unlink") && ($("#bk-unlink").onclick = () => {
    if (!confirm(t("Oprești copia de siguranță? Copiile deja făcute rămân unde sunt."))) return;
    act(async () => { await post("/api/backup/unlink", {}, true); bk.msg = t("Copia de siguranță e oprită."); });
  });
}

/* limba: una pe Pi (/api/language); telefonul o ține și local ca pagina să pornească direct în limba bună */
function renderLang() {
  $$(".lang-opt").forEach((b) => b.setAttribute("aria-pressed", b.dataset.lang === LANG));
}
$$(".lang-opt").forEach((b) => (b.onclick = async () => {
  if (b.dataset.lang === LANG) return;
  try {
    const r = await api("/api/language", { method: "POST", body: JSON.stringify({ lang: b.dataset.lang }) });
    if (r.error) throw new Error(r.error);
    try { localStorage.setItem("lang", b.dataset.lang); } catch {}
    location.reload();
  } catch (e) { if (e.message !== "auth") $("#lang-msg").textContent = e.message; }
}));
$("#set-wizard").onclick = () => openSetup(true);
$("#dev-add").onclick = () => showPanel("devadd");
async function loadWifiNow() {
  try {
    const r = await api("/api/wifi/status");
    const a = String(r.active || "").replace(/^wifi-/, "");
    $("#wifi-now").innerHTML = r.error ? esc(r.error) : a ? `Acum Pi-ul e conectat la <b>${esc(a)}</b>.` : "Pi-ul nu e conectat la nicio rețea WiFi (poate e pe cablu).";
  } catch {}
}

async function loadSecurity() {
  let r;
  try { r = await api("/api/security"); } catch { return; }
  $("#sec-devs").innerHTML = r.devices.length ? r.devices.map((d) => `<div class="row"><span><b>${esc(d.ua)}</b>${d.this ? " · acesta" : ""}</span>
      <span class="t">prima dată ${dateTime(d.first)} · ultima ${dateTime(d.last)} · ${esc(d.ip)}</span></div>`).join("")
    : `<div class="empty">Niciun dispozitiv încă (ecranul HDMI nu cere parola).</div>`;
  $("#sec-log").innerHTML = r.log.length ? r.log.map((x) => `<div class="row ${x.ok ? "" : "warning"}">
      <span>${x.ok ? "✓ reușit" : "✗ greșit"} · ${esc(x.note || "logare")}</span>
      <span class="t">${dateTime(x.ts)} · ${esc(x.ip)} · ${esc(x.ua)}</span></div>`).join("")
    : `<div class="empty">Nicio încercare.</div>`;
}
$$(".set-back").forEach((b) => (b.onclick = () => showPanel(b.dataset.back || null)));

/* ---------- Setări → Info: Pi-ul, rețeaua, porturile; schimbarea rețelei WiFi ---------- */
const bars4 = (sig) => "▂▄▆█".slice(0, Math.max(1, Math.min(4, Math.floor((sig || 0) / 25) + 1)));
function upFor(s) {
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d} zile ${h} h` : h ? `${h} h ${m} min` : `${m} min`;
}
async function loadInfo() {
  let x;
  try { x = await api("/api/system"); } catch { return; }
  if (x.error) { $("#info-body").innerHTML = `<p class="note">${esc(x.error)}</p>`; return; }
  const n = x.network || {}, w = n.wifi, ts = n.tailscale || {};
  const tempCls = x.cpu_temp >= 75 ? "off" : x.cpu_temp >= 65 ? "warnc" : "";
  const pw = x.power?.flags?.length ? `<span class="v off">${esc(x.power.flags.join("; "))}</span>`
    : x.power?.value ? `<span class="v on">OK</span>` : "–";
  const eth = (n.devices || []).find((d) => d.type === "ethernet");
  $("#info-body").innerHTML = `
    <div class="stats info-stats">
      <div><span class="k">Procesor</span><span class="v">${num(x.cpu_percent, 0)} %</span></div>
      <div><span class="k">Temperatură</span><span class="v ${tempCls}">${num(x.cpu_temp, 1)} °C</span></div>
      <div><span class="k">Memorie</span><span class="v">${num(x.memory?.used_mb, 0)} / ${num(x.memory?.total_mb, 0)} MB</span></div>
      <div><span class="k">Card</span><span class="v">${num(x.disk?.used_gb, 1)} / ${num(x.disk?.total_gb, 0)} GB</span></div>
      <div><span class="k">Pornit de</span><span class="v">${upFor(x.uptime_s)}</span></div>
      <div><span class="k">Alimentare</span>${pw}</div>
    </div>
    <p class="note">${esc(x.model)} · ${esc(x.hostname)} · încărcare ${esc((x.load || []).join(" / "))}</p>
    <h2>Rețea</h2>
    <div class="list">
      <button class="row row-link" id="info-wifi"><span>WiFi: <b class="lnk">${w ? esc(w.ssid) : "neconectat"}</b>${x.wifi_job?.hotspot ? " · hotspot Amper-Setup pornit" : ""}</span>
        <span class="t">${w ? `semnal ${bars4(w.signal)} ${w.signal}% · ${esc(w.freq)} · canal ${esc(w.channel)} · ` : ""}schimbă rețeaua ›</span></button>
      <div class="row"><span>Adrese locale</span><span class="t">${Object.entries(n.ip || {}).filter(([k]) => k !== "lo")
        .map(([k, v]) => `${esc(k.startsWith("tailscale") ? "server" : k)}: ${esc(v)}`).join(" · ") || "–"}</span></div>
      <div class="row"><span>Cablu de rețea</span><span class="t">${eth ? (eth.state === "connected" ? "legat" : "nelegat") : "–"}</span></div>
      <div class="row"><span>Server: <b>${ts.state === "Running" ? "conectat" : ts.state ? "neconectat" : "–"}</b></span>
        <span class="t">${esc(ts.ip || "")} · ${esc(ts.name || "")}</span></div>
    </div>
    ${(ts.peers || []).length ? `<h2>Aparatele tale legate la server</h2>
    <div class="list">${ts.peers.map((p) => `<div class="row"><span>${esc(p.name)}</span>
        <span class="t">${p.online ? "online" : "offline"}${p.os ? " · " + esc(p.os) : ""}</span></div>`).join("")}</div>` : ""}
    <h2>Porturi USB</h2>
    <div class="list">${(x.ports || []).map((p) => `<div class="row"><span>${esc(p.port)}</span>
      <span class="t">${esc(p.dev)} · ${p.used_by.length ? "folosit de " + esc(p.used_by.join(", ")) : "liber"}</span></div>`).join("")
      || `<div class="empty">Niciun adaptor USB-serial legat.</div>`}</div>
    <h2>Bluetooth</h2>
    <div class="list">${(x.bluetooth || []).map((b) => `<div class="row"><span>${esc(b.device)}</span>
      <span class="t">${esc(b.target)} · ${b.ok ? "conectat, citește" : b.connected ? "conectat, nu răspunde" : "neconectat"}</span></div>`).join("")
      || `<div class="empty">Niciun modul Bluetooth conectat.</div>`}</div>
    <p class="note">Actualizat ${esc(x.time)}</p>`;
  $("#info-wifi").onclick = () => showPanel("wifi");
  $("#set-info-sub").textContent = `${num(x.cpu_temp, 0)} °C · ${w ? "WiFi " + w.ssid + " " + w.signal + "%" : "fără WiFi"}`;
}

const wifi = { chosen: null, nets: [] };
$("#wifi-scan").onclick = async () => {
  const b = $("#wifi-scan");
  b.disabled = true; b.textContent = "Caut…";
  try {
    const r = await api("/api/wifi/scan");
    if (r.error) throw new Error(r.error);
    wifi.nets = r.networks || [];
    const active = (r.active || "").replace(/^wifi-/, "");
    $("#wifi-list").innerHTML = wifi.nets.map((n, i) => `<button class="row wifi-net ${n.ssid === active ? "on" : ""}" data-i="${i}">
      <span>${esc(n.ssid)}${n.secure ? " 🔒" : ""}${n.ssid === active ? " · <b>acum</b>" : ""}</span>
      <span class="t">${bars4(n.signal)} ${n.signal}%</span></button>`).join("") || `<div class="empty">Nicio rețea găsită.</div>`;
    $$(".wifi-net").forEach((el) => (el.onclick = () => {
      wifi.chosen = wifi.nets[+el.dataset.i];
      $$(".wifi-net").forEach((x) => x.classList.toggle("sel", x === el));
      $("#wifi-form").hidden = false;
      $("#wifi-chosen").innerHTML = `Rețeaua aleasă: <b>${esc(wifi.chosen.ssid)}</b> (semnal ${wifi.chosen.signal}%)`;
      $("#wifi-pw").hidden = !wifi.chosen.secure;
      $("#wifi-pw").value = "";
    }));
  } catch (e) {
    $("#wifi-msg").textContent = e.message === "auth" ? "" : e.message;
  } finally {
    b.disabled = false; b.textContent = "Caută din nou";
  }
};
$("#wifi-go").onclick = async () => {
  const n = wifi.chosen;
  if (!n) return;
  if (!confirm(tf("Trec Pi-ul pe rețeaua „{0}”?", n.ssid) + "\n\n" + t("Dacă nu merge, revine singur la rețeaua de acum."))) return;
  const b = $("#wifi-go");
  b.disabled = true;
  try {
    const { r, j } = await securePost("/api/wifi/connect", { ssid: n.ssid, password: $("#wifi-pw").value });
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
    $("#wifi-msg").textContent = `Mă conectez la „${n.ssid}”… legătura cu Pi-ul se poate întrerupe câteva secunde.`;
    const t0 = Date.now();
    const poll = async () => {               // urmărim rezultatul; în timpul schimbării Pi-ul poate să nu răspundă
      try {
        const st = await api("/api/wifi/status");
        if (st.state && st.state !== "connecting") {
          $("#wifi-msg").textContent = st.message;
          b.disabled = false; $("#wifi-form").hidden = st.state === "ok"; loadInfo();
          return;
        }
      } catch {}
      if (Date.now() - t0 < 180000) setTimeout(poll, 3000);
      else { $("#wifi-msg").textContent = "Nu primesc răspuns de la Pi. Verifică din nou peste câteva minute."; b.disabled = false; }
    };
    setTimeout(poll, 4000);
  } catch (e) {
    $("#wifi-msg").textContent = e.message;
    b.disabled = false;
  }
};

/* ---------- Setări → Actualizări (serviciul amper-update: GitHub, semnătură, copie a datelor, revenire) ---------- */
const UP_STEPS = { verify: "Verificarea semnăturii", space: "Spațiu liber", download: "Descărcare", check: "Verificarea arhivei",
  backup: "Copia de siguranță a datelor", install: "Instalare", restart: "Repornire", health: "Verificare: pornește?" };
const UP_RESULT = { ok: "reușit", failed: "eșuat", rolled_back: "revenit automat la versiunea veche" };
const upd = { data: null, timer: 0, busy: false };
const dateTime = (ts) => new Date(ts * 1000).toLocaleString(LOC, { day: "numeric", month: "short", year: "numeric",
  hour: "2-digit", minute: "2-digit" });

async function loadUpdate() {
  clearTimeout(upd.timer);
  let r;
  try { r = await api("/api/update/status"); } catch (e) {
    if (e.message !== "auth") upd.timer = setTimeout(loadUpdate, 5000);     // serviciul se repornește
    return;
  }
  upd.data = r;
  if (r.job?.state === "running" && r.job.kind !== "download" && !state.updating) return startUpdateOverlay(r.job.kind);
  renderUpdate();
  if (r.job?.state === "running" && !$("#set-update").hidden) upd.timer = setTimeout(loadUpdate, 1000);
}
function renderUpdate() {
  const r = upd.data || {}, inst = r.installed || {};
  if (r.error && !r.version) {
    $("#up-now").innerHTML = `<div class="row"><span><b>Amper ${esc(r.running || state.info?.version || "")}</b></span>
      <span class="t">${esc(r.error)}. Actualizările din aplicație merg doar pe Pi-ul instalat cu install.sh.</span></div>`;
    $("#up-check").hidden = true;
    $("#up-beta-row").hidden = true;
    return;
  }
  $("#up-check").hidden = false;
  $("#up-beta-row").hidden = false;
  $("#up-beta").checked = r.channel === "beta";
  const last = r.last_check ? `${dateTime(r.last_check)} (${r.last_check_auto ? "automat" : "manual"})` : "niciodată";
  $("#up-now").innerHTML = `
    <div class="row"><span>Versiunea instalată: <b>${esc(r.version || "?")}</b>${/-beta/i.test(r.version || "") ? ' <span class="role">beta</span>' : ""}</span>
      <span class="t">${inst.at ? tf("instalată la {0}", dateTime(inst.at)) : ""}</span></div>
    <div class="row"><span>${esc(tf("Ultima căutare: {0}", last))}</span>
      <span class="t">${r.check_error ? esc(r.check_error) : r.latest && !r.available ? "Ai ultima versiune." : ""}</span></div>`;
  $("#set-update-sub").textContent = r.available ? `Versiune nouă: ${r.latest.version}` : `Versiunea ${r.version || ""}`;
  const job = r.job || {}, running = job.state === "running";
  const dl = job.kind === "download", dlRun = running && dl, instRun = running && !dl;
  $("#up-new").hidden = !r.available || instRun || !r.can_install;
  // 1) „Descarcă și verifică” → 2) bara cu procente → 3) „Instalează acum”
  $("#up-dl").hidden = !!r.staged || dlRun;
  $("#up-prog").hidden = !dlRun;
  $("#up-ready").hidden = !r.staged || dlRun;
  if (dlRun) {
    // întreaga etapă pe o singură bară: semnătura și spațiul 0–5%, descărcarea 5–90%, verificarea 90–100%
    const p = job.progress ?? 0, base = { verify: 0, space: 4, download: 5, check: 90 }[job.step] ?? 0;
    const span = { download: 85, check: 10 }[job.step] ?? 0;
    const pct = Math.min(100, Math.round(base + span * p / 100));
    $("#up-bar-fill").style.width = `${pct}%`;
    $("#up-prog-pct").textContent = `${pct}%`;
    $("#up-prog-msg").textContent = (job.message || "").replace(/…\s*\d+%$/, "…");
  }
  if (r.staged) $("#up-ready-txt").textContent = `✓ Amper ${r.staged.version} e descărcat și verificat (semnătură validă).`;
  if (!running && dl && job.state === "failed") $("#up-msg").textContent = job.message;
  if (r.available) {
    $("#up-new-title").textContent = `Versiune nouă: ${r.latest.version}`;
    $("#up-notes").innerHTML = esc(r.latest.notes || "").replace(/^- /gm, "• ").replace(/\n/g, "<br>");
  }
  if (r.available && !r.can_install) $("#up-msg").textContent = "Versiunea instalată nu are cheia de verificare: actualizează manual o dată, cu install.sh.";
  const shown = instRun ? job : dl ? null : (r.last_job && r.last_job.finished && Date.now() / 1000 - r.last_job.finished < 600 ? r.last_job : null);
  $("#up-job").hidden = !shown;
  if (shown) {
    const steps = r.steps || Object.keys(UP_STEPS), cur = steps.indexOf(shown.step);
    const done = shown.state === "ok";
    $("#up-steps").innerHTML = steps.filter((k) => shown.kind !== "rollback" || !["download", "verify", "space"].includes(k)).map((k) => {
      const i = steps.indexOf(k);
      const mark = done || i < cur ? "✓" : i === cur ? (running ? "…" : shown.state === "ok" ? "✓" : "✗") : "";
      return `<div class="row ${i === cur && !running && !done ? "warning" : ""}"><span>${mark ? `<b>${mark}</b> ` : ""}${UP_STEPS[k]}</span></div>`;
    }).join("");
    $("#up-job-msg").textContent = shown.message || "";
  }
  $("#up-prev").hidden = !r.previous || running;
  if (r.previous) $("#up-prev-txt").textContent = tf("Revine la Amper {0}. Istoricul și setările rămân; se face totuși o copie înainte.", r.previous.version || t("anterior"));
  const h = r.history || [];
  $("#up-hist-sub").textContent = r.previous?.version ? `Actualizările făcute · poți reveni la ${r.previous.version}` : "Actualizările făcute";
  $("#up-hist").innerHTML = h.length ? h.map((x) => `<div class="row ${x.result === "ok" ? "" : "warning"}">
      <span><b>${x.kind === "rollback" ? "Revenire" : "Actualizare"} ${esc(x.from || "?")} → ${esc(x.version || "?")}</b> · ${UP_RESULT[x.result] || esc(x.result)}</span>
      <span class="t">${dateTime(x.at)}${x.result === "ok" ? "" : " · " + esc(x.message)}</span></div>`).join("")
    : `<div class="empty">Nicio actualizare făcută încă din aplicație.</div>`;
}
$("#up-check").onclick = async () => {
  const b = $("#up-check");
  b.disabled = true; b.textContent = "Caut actualizări…"; $("#up-msg").textContent = "";
  try {
    const r = await api("/api/update/check", { method: "POST" });
    upd.data = r; renderUpdate();
    $("#up-msg").textContent = r.error || (r.available ? "" : "Ai ultima versiune.");
  } catch (e) { if (e.message !== "auth") $("#up-msg").textContent = "Pi-ul nu răspunde."; }
  b.disabled = false; b.textContent = "Caută actualizări";
};
async function updateAction(action, btn) {
  const q = action === "install" ? tf("Instalez acum Amper {0}? Amper se oprește un minut.", upd.data?.latest?.version)
    : tf("Revin la Amper {0}? Amper se oprește un minut.", upd.data?.previous?.version);
  if (!confirm(q)) return;
  btn.disabled = true; $("#up-msg").textContent = "";
  try {
    const { r, j } = await securePost(`/api/update/${action}`);
    if (!r.ok) $("#up-msg").textContent = j.error || "Nu a mers.";
    else startUpdateOverlay(action);
  } catch (e) { $("#up-msg").textContent = e.message === "Anulat." ? "" : e.message || "Pi-ul nu răspunde."; }
  btn.disabled = false;
}
$("#up-go").onclick = () => updateAction("install", $("#up-go"));
$("#up-dl").onclick = async () => {
  const b = $("#up-dl");
  b.disabled = true; $("#up-msg").textContent = "Pornesc descărcarea…";
  try {
    const r = await api("/api/update/download", { method: "POST" });
    $("#up-msg").textContent = r.error || "";
    setTimeout(loadUpdate, 300);
  } catch (e) { if (e.message !== "auth") $("#up-msg").textContent = "Pi-ul nu răspunde."; }
  b.disabled = false;
};
$("#up-back").onclick = () => updateAction("rollback", $("#up-back"));
$("#up-beta").onchange = async (e) => {
  const on = e.target.checked;
  try {
    const r = await api("/api/update/channel", jsonPost({ channel: on ? "beta" : "stable" }));
    if (r.error) throw new Error(r.error);
    upd.data = { ...upd.data, ...r }; renderUpdate();
    $("#up-msg").textContent = on ? "Primești și versiunile de test. Apasă „Caută actualizări acum”." : "Doar versiunile finale.";
  } catch (err) { e.target.checked = !on; if (err.message !== "auth") $("#up-msg").textContent = err.message; }
};

function renderNotif() {
  $("#notif-state").textContent = state.info?.notifications
    ? "Alertele se trimit și prin aplicația ntfy (rezervă), dacă e configurată."
    : "Notificările nu sunt configurate încă. Completează secțiunea notify din config.yaml.";
  renderPush();
}

function renderSettingsMenu() {
  $("#set-teme-sub").textContent = `Acum: ${LOOKS[state.look]?.name || ""}`;
  renderDaly();
  if (window.isSecureContext && "PushManager" in window && "serviceWorker" in navigator) {
    navigator.serviceWorker.ready.then((r) => r.pushManager.getSubscription()).then((sub) => {
      $("#set-notif-sub").textContent = sub && Notification.permission === "granted"
        ? "Pornite pe acest telefon" : "Oprite pe acest telefon";
    }).catch(() => {});
  } else {
    $("#set-notif-sub").textContent = "Alertele pe telefon";
  }
}

function setLook(k) {
  state.look = LOOKS[k] ? k : "cadrane";
  document.body.dataset.look = state.look;
  if (state.snap) renderNow();
}
$("#gear").onclick = () => show(state.view === "settings" ? "now" : "settings");

const RULE_ORDER = ["comm_lost", "charge_mos_off", "discharge_mos_off", "not_charging", "cell_low", "temp_high",
  "temp_low_charge", "bms_protection", "low_soc", "inverter_fault", "inverter_warning", "bms_alarm", "cell_high",
  "cell_delta", "soc_divergence"];
function alertOrder(a, b) {
  const l = (x) => (x.level === "critical" ? 0 : 1);
  return l(a) - l(b) || RULE_ORDER.indexOf(a.rule) - RULE_ORDER.indexOf(b.rule);
}

async function loadEnergy() {
  try {
    const e = await api("/api/energy?days=30");
    state.energy = e.rows || [];
    if (state.snap) renderNow();
    if (state.view === "hist") loadEnergyRange();
  } catch {}
}

const alertId = (a) => `${a.key || a.rule + "|" + a.device}|${a.since}`;
function seenAlerts() { try { return new Set(JSON.parse(localStorage.getItem("seenAlerts") || "[]")); } catch { return new Set(); } }
function markAlertsSeen() {
  const ids = (state.snap?.alerts || []).map(alertId);
  try { localStorage.setItem("seenAlerts", JSON.stringify(ids)); } catch {}
  renderBadge();
}
function renderBadge() {
  const seen = seenAlerts();
  const n = (state.snap?.alerts || []).filter((a) => !seen.has(alertId(a))).length;
  const b = $("#badge");
  if (n) b.dataset.n = n; else delete b.dataset.n;
}

/* ------------------------------------------------------------------ fișa modulului */
function openSheet(id) {
  state.sheetDev = id;
  renderSheet();
  $("#sheet").showModal();
}
$("#sh-close").onclick = () => $("#sheet").close();
$("#sheet").addEventListener("close", () => (state.sheetDev = null));
$("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") $("#sheet").close(); });

function renderSheet() {
  const d = state.snap?.devices?.[state.sheetDev];
  if (!d) return;
  const r = d.reading || {};
  const { cls, tag } = packStatus(d);
  $("#sh-title").textContent = d.name;
  const stEl = $("#sh-state");
  stEl.className = "state " + cls.split(" ")[0];
  stEl.textContent = d.stale ? `Nu comunică${d.error ? ": " + d.error : ""}` :
    ({ charging: "Se încarcă", discharging: "Se descarcă", idle: "În repaus" }[cls.split(" ")[0]] || "") + (tag ? `, ${tag}` : "");
  const mos = (v) => (v == null ? ["–", ""] : v ? ["pornit", "on"] : ["OPRIT", "off"]);
  const [cm, cmc] = mos(r.charge_mos), [dm, dmc] = mos(r.discharge_mos);
  const cells = r.cells || [];
  const stats = [
    ["Încărcare", `${num(r.soc, 1)} %`], ["Tensiune", `${num(r.voltage, 2)} V`], ["Curent", `${num(r.current, 1)} A`],
    ["Putere", watts(r.power, false)], ["Rămas", `${num(r.remaining_ah, 1)} Ah`], ["Capacitate", `${num(d.capacity_ah ?? r.capacity_ah, 0)} Ah`],
    ["MOSFET încărcare", cm, cmc], ["MOSFET descărcare", dm, dmc], ["Cicluri", r.cycles ?? "–"],
    ["Temperaturi", (r.temps || []).map((t) => num(t, 0)).join(" / ") + " °C"],
    ["Diferență celule", r.cell_delta == null ? "–" : `${num(r.cell_delta * 1000, 0)} mV`],
    ["Sănătate", r.soh == null ? "–" : `${num(r.soh, 0)} %`],
  ];
  $("#sh-stats").innerHTML = stats.map(([k, v, c]) => `<div><span class="k">${k}</span><span class="v ${c || ""}">${v}</span></div>`).join("");
  if (cells.length) {
    const lo = Math.min(...cells), hi = Math.max(...cells);
    const floor = Math.min(lo, 3.0) - 0.05, top = Math.max(hi, 3.45) + 0.02;
    $("#sh-cellnote").textContent = `min ${num(lo, 3)} V, max ${num(hi, 3)} V` + (r.raw?.cells_age != null
      ? ` · ultima citire completă, de acum ${r.raw.cells_age} s (au lipsit celule: ${r.raw.cells_missing})` : "");
    $("#sh-cells").innerHTML = cells.map((v, i) => {
      const h = ((v - floor) / (top - floor)) * 100;
      const c = cells.length > 1 && hi - lo > 0.005 ? (v === hi ? "hi" : v === lo ? "lo" : "") : "";
      return `<div class="cellbar ${c}"><div class="tube"><i style="height:${h}%"></i></div><b>${num(v, 3).slice(0, 5)}</b>${i + 1}</div>`;
    }).join("");
  } else {
    $("#sh-cellnote").textContent = r.raw?.cells_missing
      ? tf("Citire incompletă a celulelor ({0}); se reîncearcă la următoarea citire.", r.raw.cells_missing)
      : "BMS-ul nu a trimis tensiunile pe celule.";
    $("#sh-cells").innerHTML = "";
  }
  // protecția raportată a tăiat chiar ceva, sau e doar semnalul BMS-ului (MOSFET-urile încă pornite)?
  const cut = [r.charge_mos === false && "încărcarea", r.discharge_mos === false && "descărcarea"].filter(Boolean);
  const mosNote = !r.protections?.length ? "" : cut.length ? `<li class="prot">BMS-ul a oprit ${cut.join(" și ")} (MOSFET OPRIT).</li>`
    : r.charge_mos && r.discharge_mos ? "<li>MOSFET-urile sunt pornite: protecția e doar semnalată de BMS, nu a tăiat nimic.</li>" : "";
  $("#sh-alarms").innerHTML = (r.protections || []).map((a) => `<li class="prot">Protecție: ${esc(a)}</li>`).join("") + mosNote +
    (r.alarms || []).map((a) => `<li>${esc(a)}</li>`).join("");
  $("#sh-upd").textContent = d.last_ok ? `Actualizat ${ago(d.last_ok)}` : "";
}

/* ------------------------------------------------------------------ navigare */
$$("nav.tabs button").forEach((b) => (b.onclick = () => show(b.dataset.view)));
function show(v) {
  state.view = v;
  document.body.dataset.view = v;              // tema Casă 3D: fără spațiu jos doar pe „Acum”
  const tab = ["packs", "batmore", "inverter", "bms", "cells", "report", "forecast", "capacity"].includes(v) ? "now" : v;      // se deschid din „Acum”
  $$("nav.tabs button").forEach((b) => b.dataset.view === tab ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  for (const k of ["now", "hist", "alerts", "packs", "batmore", "inverter", "bms", "cells", "report", "forecast", "capacity", "settings"]) $("#view-" + k).hidden = v !== k;
  $("#pvpop").hidden = true;
  if (v === "bms") loadBms();
  if (v === "packs") renderPacks();
  if (v === "batmore") { loadCellsRow(); loadForecastRow(); loadCapacityRow(); }
  if (v === "cells") loadCells();
  if (v === "report") openReport();
  if (v === "forecast") loadForecast();
  if (v === "capacity") loadCapacity();
  if (v === "inverter") {
    renderInverterLive();
    $("#iv-pro").hidden = !isPro();                 // Lite: doar starea invertorului, fără setări
    $("#iv-lite").hidden = isPro();
    if (isPro()) loadInverterPro();
  }
  if (v === "settings") { showPanel(null); renderSettingsMenu(); }
  window.scrollTo(0, 0);
  if (v === "hist") loadHistory();
  if (v === "alerts") { loadAlerts(); markAlertsSeen(); if (notif.tab === "notif") loadNotifs(true); }
}

/* ------------------------------------------------------------------ ISTORIC */
$$("#range button").forEach((b) => (b.onclick = () => {
  $$("#range button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  state.hours = +b.dataset.h;
  loadHistory();
}));

function histWhat(hours) {
  const devs = state.info.devices.filter((d) => connected(state.snap?.devices?.[d.id] || {}));
  const pk = devs.filter((d) => d.kind === "pack");
  const inv = devs.filter((d) => d.kind === "inverter");
  const pts = Math.min(400, Math.round(innerWidth * 1.2));
  const ids = [...pk, ...inv].map((d) => encodeURIComponent(d.id)).join(",");
  return { pk, inv, key: `${hours}|${ids}`, url: `/api/history/all?devices=${ids}&hours=${hours}&points=${pts}` };
}
const HIST_FRESH = { 6: 30e3, 24: 60e3, 168: 300e3, 720: 900e3 };   // cât e „proaspăt” (ca pe Pi, hist_ttl)
const histBusy = new Map();
// aduce un interval de pe Pi (gata calculat acolo) și îl ține în memorie și pe telefon; desenează dacă e cel afișat
async function fetchHistory(hours) {
  if (!state.info || !state.snap) return;
  const w = histWhat(hours);
  if (histBusy.get(w.key)) return histBusy.get(w.key);
  const p = (async () => {
    try {
      const data = await api(w.url);
      histCache.put(w.key, data);
      if (state.view === "hist" && state.hours === hours) drawHistory(data, w.pk, w.inv);
      return data;
    } finally { histBusy.delete(w.key); }
  })();
  histBusy.set(w.key, p);
  return p;
}
function histFresh(hours) {
  const c = histCache.get(histWhat(hours).key);
  return c && Date.now() - c.at < (HIST_FRESH[hours] || 60e3);
}
// în fundal: de la pornire toate intervalele, apoi cel ales la fiecare minut (cât aplicația e deschisă)
async function histBackground(all) {
  if (document.hidden || !state.info || !state.snap) return;
  const order = [state.hours, ...[24, 6, 168, 720].filter((h) => h !== state.hours)];
  for (const h of all ? order : [state.hours]) {
    if (histFresh(h)) continue;
    try { await fetchHistory(h); } catch {}
  }
}
setInterval(() => histBackground(false), 60000);
document.addEventListener("visibilitychange", () => histBackground(true));

async function loadHistory() {
  const { pk, inv, key } = histWhat(state.hours);
  const req = ++state.histReq;
  // ce e pe telefon se desenează imediat; dacă e mai vechi decât intervalul de reîmprospătare, se aduce altul
  const cached = histCache.get(key);
  if (cached) drawHistory(cached.data, pk, inv);
  else $$("#charts .when").forEach((el) => (el.textContent = "Se încarcă…"));
  if (cached && histFresh(state.hours)) return;
  try {
    await fetchHistory(state.hours);
  } catch (e) {
    if (e.message !== "auth" && req === state.histReq && !cached)
      $$("#charts .when").forEach((el) => (el.textContent = "Pi-ul nu a răspuns. Încearcă din nou."));
  }
}

/* graficele încărcate ultima dată, pe interval: în memorie și pe telefon (se deschid instant data viitoare) */
const histCache = {
  mem: new Map(),
  get(k) {
    if (this.mem.has(k)) return this.mem.get(k);
    try { const v = JSON.parse(localStorage.getItem("hist:" + k) || "null"); if (v) this.mem.set(k, v); return v; } catch { return null; }
  },
  put(k, data) {
    const v = { at: Date.now(), data };
    this.mem.set(k, v);
    try {
      for (const x of Object.keys(localStorage)) if (x.startsWith("hist:") && x !== "hist:" + k && x.split("|")[1] !== k.split("|")[1]) localStorage.removeItem(x);
      localStorage.setItem("hist:" + k, JSON.stringify(v));
    } catch {}
  },
};

const histRows = new WeakMap();      // istoricul compact (coloane + liste) desfăcut în obiecte, o singură dată
function drawHistory(data, pk, inv) {
  const S = data.series || {};
  const rowsOf = (d) => {
    const s = S[d.id];
    if (!s) return [];
    if (!s.cols) return s.rows || [];
    if (!histRows.has(s)) histRows.set(s, (s.data || []).map((a) => { const o = { t: a[0] }; s.cols.forEach((c, i) => (o[c] = a[i + 1])); return o; }));
    return histRows.get(s);
  };
  const ph = pk.map((d) => ({ rows: rowsOf(d) })), ih = inv.length ? { rows: sumRows(inv.map(rowsOf)) } : null;
  const ser = (rows, key) => rows.map((r) => [r.t, r[key] ?? (key === "soc_amper" ? r.soc : null)]).filter((p) => p[1] != null);
  // SOC-ul ales în Bateriile: cel calculat de Amper (unde există în istoric) sau cel din BMS
  const socKey = (rows) => (socSrc() === "amper" && rows.some((r) => r.soc_amper != null) ? "soc_amper" : "soc");
  lineChart($("#ch-soc"), pk.map((d, i) => ({ name: d.name, color: SERIES[i % SERIES.length], data: ser(ph[i].rows, socKey(ph[i].rows)) })),
    { min: 0, max: 100, fmt: (v) => num(v, 0) + "%" });
  lineChart($("#ch-cur"), pk.map((d, i) => ({ name: d.name, color: SERIES[i % SERIES.length], data: ser(ph[i].rows, "current") })),
    { zero: true, fmt: (v) => num(v, 1) + " A" });
  const css = getComputedStyle(document.documentElement);
  if (ih) {
    // culori bine diferite: galben producție, roșu consum, verde rețea
    lineChart($("#ch-pow"), [
      { name: "Panouri", color: css.getPropertyValue("--sun").trim(), data: ser(ih.rows, "pv_power") },
      { name: "Consum", color: "#F0524B", data: ser(ih.rows, "load_power") },
      { name: "Rețea", color: "#3FCB7E", data: ser(ih.rows, "ac_in_power") },
      // producția preconizată: vremea × panourile învățate (forecast.py), punctată, și puțin în viitor
      ...(data.pv_forecast?.points?.length ? [{ name: data.pv_forecast.approx ? t("Preconizat (aprox.)") : t("Preconizat"),
        color: css.getPropertyValue("--sun").trim(), data: data.pv_forecast.points, dash: [6, 4], fill: false }] : []),
    ], { zero: true, fmt: (v) => watts(v, false) });
  }
  drawEnergy();
}

/* ---------- ordinea graficelor, aleasă de utilizator (păstrată pe telefon) ---------- */
function applyChartOrder() {
  const box = $("#charts");
  const saved = loadPref("chartOrder", "").split(",").filter((id) => id && $("#" + id));
  for (const id of saved) box.appendChild($("#" + id));           // cele salvate primele, în ordinea lor
  for (const el of [...box.children]) if (!saved.includes(el.id)) box.appendChild(el);   // cele noi, la coadă
}
function saveChartOrder() {
  savePref("chartOrder", [...$("#charts").children].map((el) => el.id).join(","));
}
function moveChart(id, dir) {
  const el = $("#" + id), box = $("#charts");
  const sib = dir < 0 ? el.previousElementSibling : el.nextElementSibling;
  if (!sib) return;
  dir < 0 ? box.insertBefore(el, sib) : box.insertBefore(sib, el);
  saveChartOrder();
  el.scrollIntoView({ block: "nearest", behavior: "smooth" });
}
$("#hist-edit").onclick = () => {
  const box = $("#charts"), on = !box.classList.contains("editing");
  box.classList.toggle("editing", on);
  $("#hist-edit").textContent = on ? "Gata" : "Editează ordinea";
  $("#hist-edit-note").hidden = !on;
  for (const el of box.children) {
    el.querySelector(".mv")?.remove();
    if (on) {
      const mv = document.createElement("div");
      mv.className = "mv";
      mv.innerHTML = `<button aria-label="Mută mai sus">▲</button><button aria-label="Mută mai jos">▼</button>`;
      const [up, down] = mv.querySelectorAll("button");
      up.onclick = () => moveChart(el.id, -1);
      down.onclick = () => moveChart(el.id, 1);
      el.prepend(mv);
    }
  }
};
applyChartOrder();

/* ---------- energia pe zi, cu interval propriu (7 zile, 30 zile, 1 an sau de la–până la) ---------- */
const isoDay = (d) => d.toLocaleDateString("sv-SE");
const enRange = { days: 7, rows: [], from: null, to: null };

function enDates() {
  if (enRange.days !== "custom") {
    const to = new Date(), from = new Date();
    from.setDate(from.getDate() - enRange.days + 1);
    return [isoDay(from), isoDay(to)];
  }
  return [$("#en-from").value, $("#en-to").value].sort();
}

async function loadEnergyRange() {
  const [from, to] = enDates();
  if (!from || !to) return;
  try {
    const r = await api(`/api/energy?from=${from}&to=${to}`);
    Object.assign(enRange, { rows: r.rows || [], from, to, fc: r.forecast || null });
    drawEnergy();
  } catch {}
}

function drawEnergy() {
  const css = getComputedStyle(document.documentElement);
  const { from, to } = enRange;
  if (!from) return loadEnergyRange();
  const byDay = new Map(enRange.rows.map((r) => [r.day, r]));
  // toate zilele din interval (cele fără date = 0); peste 62 de zile: totaluri pe lună
  const days = [];
  for (let d = new Date(from + "T12:00"); isoDay(d) <= to; d.setDate(d.getDate() + 1)) days.push(isoDay(d));
  const fcDays = enRange.fc?.days || {};
  const tomorrow = isoDay(new Date(Date.now() + 86400000));
  if (days.length <= 62 && to === isoDay(new Date()) && fcDays[tomorrow] != null) days.push(tomorrow);    // mâine, doar preconizat
  const monthly = days.length > 62;
  const keys = [...new Set(days.map((d) => (monthly ? d.slice(0, 7) : d)))];
  const sum = (k, field) => days.filter((d) => (monthly ? d.slice(0, 7) : d) === k).reduce((a, d) => a + (byDay.get(d)?.[field] || 0), 0);
  const pv = keys.map((k) => sum(k, "pv_kwh")), load = keys.map((k) => sum(k, "load_kwh"));
  const grid = keys.map((k) => sum(k, "ac_in_kwh"));                    // intrarea AC a invertorului (rețea/generator)
  const tot = (a) => num(a.reduce((x, y) => x + y, 0), 1);
  $("#ch-energy h3").textContent = monthly ? "Energie pe lună (kWh)" : "Energie pe zi (kWh)";
  $("#en-total").innerHTML = `Total ${dayTime2(from)} – ${dayTime2(to)}: produs <b>${tot(pv)} kWh</b>` +
    ` · consumat <b>${tot(load)} kWh</b> · din rețea <b>${tot(grid)} kWh</b>`;
  const fcSer = !monthly && Object.keys(fcDays).length
    ? [{ name: enRange.fc.approx ? t("Preconizat (aprox.)") : t("Preconizat"), color: css.getPropertyValue("--sun").trim(),
         data: keys.map((k) => fcDays[k] ?? null), outline: true, of: 0 }] : [];
  barChart($("#ch-energy"), keys, [
    { name: "Produs", color: css.getPropertyValue("--sun").trim(), data: pv },
    { name: "Consumat", color: css.getPropertyValue("--load").trim(), data: load },
    { name: "Din rețea", color: "#3FCB7E", data: grid },
    ...fcSer,
  ]);
}
const dayTime2 = (d) => new Date(d + "T12:00").toLocaleDateString(LOC, { day: "numeric", month: "short", year: "numeric" });

$$("#en-range button").forEach((b) => (b.onclick = () => {
  $$("#en-range button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  enRange.days = b.dataset.d === "custom" ? "custom" : +b.dataset.d;
  $("#en-custom").hidden = enRange.days !== "custom";
  if (enRange.days === "custom" && !$("#en-from").value) {
    const t = new Date(), f = new Date();
    f.setDate(f.getDate() - 29);
    $("#en-from").value = isoDay(f);
    $("#en-to").value = isoDay(t);
  }
  loadEnergyRange();
}));
$("#en-from").onchange = $("#en-to").onchange = loadEnergyRange;

/* ---------- grafice pe canvas (fără biblioteci) ---------- */
function setupCanvas(box) {
  const cv = box.querySelector("canvas");
  const dpr = devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  cv.width = w * dpr; cv.height = h * dpr;
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const css = getComputedStyle(document.documentElement);
  return { cv, ctx, w, h, grid: css.getPropertyValue("--line").trim(), txt: css.getPropertyValue("--muted").trim(),
    font: `13px Barlow, system-ui, sans-serif` };
}

function niceStep(range, n) {
  const raw = range / n, p = Math.pow(10, Math.floor(Math.log10(raw)));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw) || raw;
}

function lineChart(box, series, opt = {}) {
  box._draw = (cursorX) => {
    const { cv, ctx, w, h, grid, txt, font } = setupCanvas(box);
    const all = series.flatMap((s) => s.data);
    const legend = box.querySelector(".legend");
    if (!all.length) {
      ctx.fillStyle = txt; ctx.font = font; ctx.fillText("Încă nu sunt date pentru acest interval.", 8, h / 2);
      legend.innerHTML = ""; return;
    }
    const t0 = Math.min(...all.map((p) => p[0])), t1 = Math.max(...all.map((p) => p[0]));
    let lo = opt.min ?? Math.min(...all.map((p) => p[1])), hi = opt.max ?? Math.max(...all.map((p) => p[1]));
    if (opt.zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi - lo < 1e-6) { hi += 1; lo -= 1; }
    const step = niceStep(hi - lo, 4);
    if (opt.min == null) lo = Math.floor(lo / step) * step;
    if (opt.max == null) hi = Math.ceil(hi / step) * step;
    const L = 46, R = 6, T = 8, B = 22;
    const X = (t) => L + ((t - t0) / Math.max(1, t1 - t0)) * (w - L - R);
    const Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (h - T - B);
    ctx.font = font; ctx.lineWidth = 1;
    for (let v = lo; v <= hi + step / 2; v += step) {
      ctx.strokeStyle = grid; ctx.globalAlpha = Math.abs(v) < step / 1000 && opt.zero ? 1 : 0.55;
      ctx.beginPath(); ctx.moveTo(L, Y(v)); ctx.lineTo(w - R, Y(v)); ctx.stroke();
      ctx.globalAlpha = 1; ctx.fillStyle = txt; ctx.textAlign = "right";
      ctx.fillText(shortVal(v, opt), L - 6, Y(v) + 4);
    }
    const span = t1 - t0;
    const lbl = span > 2 * 86400 ? (t) => new Date(t * 1000).toLocaleDateString(LOC, { day: "numeric", month: "short" }) : hhmm;
    ctx.textAlign = "center";
    for (let i = 0; i <= 4; i++) { const t = t0 + (span * i) / 4; ctx.fillText(lbl(t), Math.min(w - 24, Math.max(L + 16, X(t))), h - 5); }
    ctx.lineWidth = 2; ctx.lineJoin = "round";
    // zona de sub linie, plină până jos (sau până la zero, la grafice cu valori negative)
    const base = Y(opt.zero ? 0 : lo);
    // linia se rupe doar la o pauză reală: mult mai mare decât distanța obișnuită dintre puncte (pe 30 de zile
    // punctele sunt la ~1 h 45 min; cu doar 2 zile de date, pragul span/60 le rupea pe toate)
    // pragul se calculează pe fiecare serie: preconizarea are un punct pe oră, citirile câte unul la câteva minute
    const gapOf = (s) => {
      const diffs = s.data.slice(1).map((p, i) => p[0] - s.data[i][0]).sort((a, b) => a - b);
      const typical = diffs.length ? diffs[Math.floor(diffs.length / 2)] : 0;
      return Math.max(900, span / 60, typical * 3);
    };
    const segments = (s) => {
      const gapLimit = gapOf(s);
      const out = [];
      let prev = null;
      for (const p of s.data) {
        if (prev == null || p[0] - prev > gapLimit) out.push([]);
        out[out.length - 1].push(p);
        prev = p[0];
      }
      return out;
    };
    const nowS = Date.now() / 1000;
    if (t1 > nowS + 60 && nowS > t0) {               // preconizarea trece de acum: linia „acum”
      ctx.save(); ctx.strokeStyle = txt; ctx.globalAlpha = 0.6; ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(X(nowS), T); ctx.lineTo(X(nowS), h - B); ctx.stroke(); ctx.restore();
      ctx.fillStyle = txt; ctx.textAlign = "left"; ctx.fillText(t("acum"), X(nowS) + 4, T + 11);
    }
    for (const s of series) {
      if (s.fill === false) continue;
      ctx.fillStyle = s.color; ctx.globalAlpha = series.length > 3 ? 0.07 : series.length > 1 ? 0.14 : 0.22;
      for (const seg of segments(s)) {
        ctx.beginPath(); ctx.moveTo(X(seg[0][0]), base);
        for (const [t, v] of seg) ctx.lineTo(X(t), Y(v));
        ctx.lineTo(X(seg[seg.length - 1][0]), base); ctx.closePath(); ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
    for (const s of series) {
      ctx.strokeStyle = s.color;
      ctx.setLineDash(s.dash || []);
      ctx.globalAlpha = s.dash ? 0.85 : 1;
      for (const seg of segments(s)) {
        ctx.beginPath();
        seg.forEach(([t, v], i) => (i ? ctx.lineTo(X(t), Y(v)) : ctx.moveTo(X(t), Y(v))));
        ctx.stroke();
      }
    }
    ctx.setLineDash([]); ctx.globalAlpha = 1;
    // cursor
    let tc = null;
    if (cursorX != null) {
      tc = t0 + ((cursorX - L) / (w - L - R)) * span;
      tc = Math.max(t0, Math.min(t1, tc));
      ctx.strokeStyle = txt; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(X(tc), T); ctx.lineTo(X(tc), h - B); ctx.stroke();
    }
    const valAt = (s) => {
      if (!s.data.length) return null;
      if (tc == null && !s.dash) return s.data[s.data.length - 1][1];
      const at = tc ?? nowS;                       // preconizarea: valoarea de acum, nu cea de la capăt
      let best = s.data[0];
      for (const p of s.data) if (Math.abs(p[0] - at) < Math.abs(best[0] - at)) best = p;
      return best[1];
    };
    legend.innerHTML = series.map((s) => `<span class="${s.dash ? "fc-lg" : ""}" style="--c:${s.color}">${esc(s.name)}<b>${opt.fmt(valAt(s))}</b></span>`).join("");
    box.querySelector(".when").textContent = tc == null ? "ultima valoare" : dayTime(tc);
  };
  attachCursor(box);
  box._draw(null);
}

function shortVal(v, opt) {
  if (opt.fmt && opt.max === 100) return num(v, 0);
  const a = Math.abs(v);
  return a >= 1000 ? num(v / 1000, a % 1000 ? 1 : 0) + "k" : num(v, a < 10 && v % 1 ? 1 : 0);
}

function barChart(box, labels, series) {
  box._draw = (cursorX) => {
    const { ctx, w, h, grid, txt, font } = setupCanvas(box);
    const legend = box.querySelector(".legend");
    if (!labels.length) { ctx.fillStyle = txt; ctx.font = font; ctx.fillText("Încă nu sunt date.", 8, h / 2); legend.innerHTML = ""; return; }
    const hiRaw = Math.max(1, ...series.flatMap((s) => s.data.map((v) => v || 0)));
    const step = niceStep(hiRaw, 4), hi = Math.ceil(hiRaw / step) * step;
    const L = 34, R = 4, T = 8, B = 22;
    const bars = series.filter((s) => !s.outline).length;
    const gw = (w - L - R) / labels.length, bw = Math.max(2, (gw * 0.72) / bars);
    const Y = (v) => T + (1 - v / hi) * (h - T - B);
    ctx.font = font;
    for (let v = 0; v <= hi + step / 2; v += step) {
      ctx.strokeStyle = grid; ctx.globalAlpha = 0.55; ctx.beginPath(); ctx.moveTo(L, Y(v)); ctx.lineTo(w - R, Y(v)); ctx.stroke();
      ctx.globalAlpha = 1; ctx.fillStyle = txt; ctx.textAlign = "right"; ctx.fillText(num(v, 0), L - 6, Y(v) + 4);
    }
    let sel = labels.length - 1;
    if (cursorX != null) sel = Math.max(0, Math.min(labels.length - 1, Math.floor((cursorX - L) / gw)));
    labels.forEach((d, i) => {
      series.forEach((s, k) => {
        const x = L + i * gw + gw * 0.14 + (s.outline ? s.of : k) * bw;
        if (s.outline) {                                   // preconizarea: contur punctat, fără umplere
          if (s.data[i] == null) return;
          ctx.save(); ctx.strokeStyle = s.color; ctx.globalAlpha = i === sel ? 1 : 0.75; ctx.setLineDash([3, 2]); ctx.lineWidth = 1.2;
          ctx.strokeRect(x + 0.5, Y(s.data[i]) + 0.5, Math.max(1, bw - 2), Y(0) - Y(s.data[i]) - 1); ctx.restore();
          return;
        }
        ctx.fillStyle = s.color; ctx.globalAlpha = i === sel ? 1 : 0.6;
        ctx.fillRect(x, Y(s.data[i] || 0), bw - 1, Y(0) - Y(s.data[i] || 0));
      });
      ctx.globalAlpha = 1;
    });
    ctx.fillStyle = txt; ctx.textAlign = "center";
    const every = Math.ceil(labels.length / 6);
    // etichete: zile (AAAA-LL-ZZ) sau luni (AAAA-LL), când intervalul e lung
    const monthly = labels[0].length === 7;
    const short = (d) => monthly ? new Date(d + "-01").toLocaleDateString(LOC, { month: "short" }) : d.slice(8) + "." + d.slice(5, 7);
    labels.forEach((d, i) => { if ((labels.length - 1 - i) % every === 0) ctx.fillText(short(d), L + i * gw + gw / 2, h - 5); });
    legend.innerHTML = series.map((s) => `<span class="${s.outline ? "fc-lg" : ""}" style="--c:${s.color}">${esc(s.name)}<b>${s.data[sel] == null ? "–" : `${num(s.data[sel], 1)} kWh`}</b></span>`).join("");
    box.querySelector(".when").textContent = monthly
      ? new Date(labels[sel] + "-01").toLocaleDateString(LOC, { month: "long", year: "numeric" })
      : new Date(labels[sel]).toLocaleDateString(LOC, { weekday: "long", day: "numeric", month: "long" });
  };
  attachCursor(box);
  box._draw(null);
}

function attachCursor(box) {
  if (box._attached) return;
  box._attached = true;
  const cv = box.querySelector("canvas");
  const at = (e) => e.clientX - cv.getBoundingClientRect().left;
  cv.addEventListener("pointermove", (e) => box._draw(at(e)));
  cv.addEventListener("pointerdown", (e) => box._draw(at(e)));
  cv.addEventListener("pointerleave", () => box._draw(null));
}
let rz;
addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => $$(".chart").forEach((b) => b._draw && !b.closest("[hidden]") && b._draw(null)), 150); });

/* ------------------------------------------------------------------ ALERTE */
function renderActiveAlerts() {
  const a = state.snap?.alerts || [];
  $("#al-active").innerHTML = a.length ? a.map((x) => `
    <div class="row ${x.level} ${openAlerts.has("a" + x.message) ? "open" : ""}">${alertText(x.message, "a" + x.message)}<span class="t">de ${x.since ? ago(x.since).replace("acum ", "") : ""}</span>${x.url ? `<button class="btn sm al-go" data-url="${esc(x.url)}">Vezi dispozitivul ›</button>` : ""}</div>`).join("")
    : `<div class="empty">Nicio alertă. Toate modulele funcționează normal.</div>`;
}
async function loadAlerts() {
  renderActiveAlerts();
  const r = await api("/api/alerts?limit=60");
  const closed = r.history.filter((x) => x.ts_end);
  $("#al-hist").innerHTML = closed.length ? closed.map((x) => `
    <div class="row ${x.level} closed ${openAlerts.has("h" + x.id) ? "open" : ""}">${alertText(x.message, "h" + x.id)}
    <span class="t">${dayTime(x.ts_start)} – ${hhmm(x.ts_end)}</span></div>`).join("")
    : `<div class="empty">Nu au fost alerte până acum.</div>`;
}

/* ---------- Alerte → „Toate notificările”: tot ce a plecat pe telefon (tabela notifications) ---------- */
const notif = { tab: "alerts", items: [], more: false, loading: false };
const NOTIF_PRIO = { high: ["critical", "importantă"], default: ["", "normală"], low: ["low", "informativă"] };
$$("#al-tabs button").forEach((b) => (b.onclick = () => {
  notif.tab = b.dataset.t;
  renderAlTabs();
  if (notif.tab === "notif") loadNotifs(true);
}));
function renderAlTabs() {
  $$("#al-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.t === notif.tab));
  $("#al-pane-alerts").hidden = notif.tab !== "alerts";
  $("#al-pane-notif").hidden = notif.tab !== "notif";
}
async function loadNotifs(fresh) {
  if (notif.loading) return;
  notif.loading = true;
  try {
    const last = notif.items[notif.items.length - 1];
    const r = await api(`/api/notifications?limit=50${!fresh && last ? `&before=${last.id}` : ""}`);
    notif.items = fresh ? r.items : notif.items.concat(r.items);
    notif.more = r.more;
    renderNotifs();
  } catch (e) {
    if (e.message !== "auth") $("#al-notif").innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  } finally { notif.loading = false; }
}
function renderNotifs() {
  $("#al-notif").innerHTML = notif.items.length ? notif.items.map((x) => {
    const [cls, word] = NOTIF_PRIO[x.priority] || NOTIF_PRIO.default;
    return `<button class="row nt ${cls}" data-url="${esc(x.url || "/?v=alerts")}">
      <b>${esc(x.title || "Amper")}</b><span class="nt-msg">${esc(x.message)}</span>
      <span class="t">${dayTime(x.ts)} · <span>${word}</span></span></button>`;
  }).join("") : `<div class="empty">Nicio notificare până acum.</div>`;
  $$("#al-notif .nt").forEach((el) => (el.onclick = () => openNotifUrl(el.dataset.url)));
  $("#al-more").hidden = !notif.more;
}
$("#al-more").onclick = () => loadNotifs(false);

/* ---------- notificări direct în aplicația Amper (Web Push) ---------- */
const b64ToBytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - s.length % 4) % 4)), (c) => c.charCodeAt(0));
const jsonPost = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

async function renderPush() {
  const st = $("#push-state"), b = $("#push-on");
  $("#push-row").hidden = true;
  const HTTPS_URL = esc(state.info?.public_url || "adresa https a Pi-ului");
  if (!window.isSecureContext) {
    st.innerHTML = `Ca să primești notificări <b>direct în aplicația Amper</b>, deschide-o de la adresa
      <a href="${HTTPS_URL}">${HTTPS_URL}</a> și adaug-o pe ecranul principal (Partajare → Adaugă pe ecranul principal).`;
    return;
  }
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    st.textContent = "Pe iPhone, notificările merg doar din aplicația Amper de pe ecranul principal: în Safari, " +
      "Partajare → Adaugă pe ecranul principal, apoi deschide Amper de pe ecranul principal și revino aici.";
    return;
  }
  const sub = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
  if (Notification.permission === "denied") {
    st.textContent = "Notificările sunt blocate pentru Amper. Pornește-le din Setări iPhone → Notificări → Amper.";
    return;
  }
  $("#push-row").hidden = false;
  b.dataset.on = sub && Notification.permission === "granted" ? "1" : "";
  b.checked = !!b.dataset.on;
  st.textContent = b.dataset.on ? "Acest telefon primește notificările direct în aplicația Amper." :
    "Acest telefon nu primește încă notificări în aplicația Amper.";
}

$("#push-on").onclick = async () => {
  const b = $("#push-on");
  b.disabled = true;
  try {
    if (b.dataset.on) {
      const s = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
      if (s) { await api("/api/push/unsubscribe", jsonPost({ endpoint: s.endpoint })); await s.unsubscribe(); }
    } else {
      await subscribePush();
      $("#test-res").textContent = "Gata. Apasă „Trimite o notificare de test” ca să verifici.";
    }
    await renderPush();
  } catch (e) {
    if (e.message !== "auth") $("#push-state").textContent = e.message;
  } finally {
    b.disabled = false;
  }
};
async function subscribePush() {
  // întâi permisiunea, direct din apăsare (altfel iPhone-ul nu arată întrebarea)
  if ((await Notification.requestPermission()) !== "granted") throw new Error("Notificările nu au fost permise.");
  const { key, error } = await api("/api/push/key");
  if (!key) throw new Error(error || "Pi-ul nu are cheia pentru notificări.");
  const reg = await navigator.serviceWorker.ready;
  const s = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
  const r = await api("/api/push/subscribe", jsonPost({ subscription: s.toJSON() }));
  if (!r.ok) throw new Error(r.error || "Abonarea a eșuat.");
}
$("#test-notif").onclick = async () => {
  const r = await api("/api/test-notification", { method: "POST" });
  $("#test-res").textContent = r.ok ? "Trimisă. Ar trebui să apară pe telefon în câteva secunde." : r.error;
};

/* ------------------------------------------------------------------ ALERTELE MELE */
const UA_TEMPLATES = [
  { t: "Bateria a scăzut sub 25%", metric: "bank_soc", op: "<", value: 25, hold: 1, level: "warning", clear: true },
  { t: "Bateria s-a încărcat complet", metric: "bank_soc", op: ">", value: 99, hold: 5, level: "info", clear: false,
    name: "Bateria s-a încărcat complet" },
  { t: "Bateria aproape goală (sub 15%)", metric: "bank_soc", op: "<", value: 15, hold: 1, level: "critical", clear: true },
  { t: "O celulă a coborât sub 3,00 V", metric: "cell_min", op: "<", value: 3.0, hold: 1, level: "warning", clear: true },
  { t: "Consum mare (peste 3000 W)", metric: "load_power", op: ">", value: 3000, hold: 2, level: "info", clear: false },
  { t: "Rețeaua / generatorul a pornit", metric: "grid_voltage", op: ">", value: 100, hold: 1, level: "info", clear: true,
    name: "Rețeaua / generatorul a pornit" },
  { t: "Module prea calde (peste 45 °C)", metric: "pack_temp_max", op: ">", value: 45, hold: 2, level: "warning", clear: true },
  { t: "Altceva (completez eu)", metric: "bank_soc", op: "<", value: 20, hold: 1, level: "warning", clear: true },
];
const ua = { metrics: [], rules: [] };
const LEVELS = { info: "🔔 informare", warning: "🟠 atenție", critical: "🔴 critic" };

async function loadUserAlerts() {
  try {
    const r = await api("/api/user-alerts");
    Object.assign(ua, r);
  } catch { return; }
  const unit = (m) => ua.metrics.find((x) => x.id === m)?.unit || "";
  const mname = (m) => ua.metrics.find((x) => x.id === m)?.name || m;
  $("#ua-list").innerHTML = ua.rules.length ? ua.rules.map((r) => `
    <div class="row ua-rule ${r.enabled ? "" : "off"}"><span><b>${esc(r.name || `${mname(r.metric)} ${r.op === "<" ? "sub" : "peste"} ${num(r.value, r.value % 1 ? 2 : 0)} ${unit(r.metric)}`)}</b>
      <small>${esc(mname(r.metric))} ${r.op === "<" ? "<" : ">"} ${num(r.value, r.value % 1 ? 2 : 0)} ${esc(unit(r.metric))}${r.hold_s ? ` · cel puțin ${Math.round(r.hold_s / 60)} min` : ""} · ${LEVELS[r.level] || r.level}${r.notify_clear ? "" : " · fără „Rezolvat”"}</small></span>
      <span class="ua-act"><input type="checkbox" data-tog="${r.id}" ${r.enabled ? "checked" : ""} aria-label="Pornită">
      <button class="btn sm danger" data-del="${r.id}">Șterge</button></span></div>`).join("")
    : `<div class="empty">Nicio automatizare încă. Apasă „+ Adaugă automatizare”.</div>`;
  $$("[data-tog]", $("#ua-list")).forEach((b) => (b.onclick = async () => {
    const r = ua.rules.find((x) => x.id === +b.dataset.tog);
    await api(`/api/user-alerts/${r.id}`, jsonPost({ enabled: !r.enabled }));
    loadUserAlerts();
  }));
  $$("[data-del]", $("#ua-list")).forEach((b) => (b.onclick = async () => {
    if (!confirm(t("Ștergi această alertă?"))) return;
    await api(`/api/user-alerts/${b.dataset.del}`, { method: "DELETE" });
    loadUserAlerts();
  }));
}

function uaApplyTemplate(i) {
  const t = UA_TEMPLATES[i];
  $("#ua-metric").value = t.metric; $("#ua-op").value = t.op; $("#ua-value").value = t.value;
  $("#ua-hold").value = t.hold; $("#ua-level").value = t.level; $("#ua-clear").checked = t.clear;
  $("#ua-name").value = t.name || "";
  uaPreview();
}
function uaPreview() {
  const m = ua.metrics.find((x) => x.id === $("#ua-metric").value) || {};
  $("#ua-unit").textContent = m.unit || "";
  const v = parseFloat(String($("#ua-value").value).replace(",", "."));
  const hold = +$("#ua-hold").value || 0;
  $("#ua-preview").innerHTML = isNaN(v) ? `<span class="err">Scrie o valoare.</span>` :
    `Primești ${LEVELS[$("#ua-level").value]} când <b>${esc(m.name || "")}</b> e ${$("#ua-op").value === "<" ? "sub" : "peste"}
     <b>${num(v, v % 1 ? 2 : 0)} ${esc(m.unit || "")}</b>${hold ? ` cel puțin ${hold} min` : ""}.`;
  $("#ua-save").disabled = isNaN(v);
}
$("#ua-add").onclick = async () => {
  if (!ua.metrics.length) await loadUserAlerts();
  $("#ua-tpl").innerHTML = UA_TEMPLATES.map((t, i) => `<option value="${i}">${esc(t.t)}</option>`).join("");
  $("#ua-metric").innerHTML = ua.metrics.map((m) => `<option value="${m.id}">${esc(m.name)} (${esc(m.unit)})</option>`).join("");
  $("#ua-err").textContent = "";
  uaApplyTemplate(0);
  $("#ua").showModal();
};
$("#ua-tpl").onchange = () => uaApplyTemplate(+$("#ua-tpl").value);
for (const id of ["#ua-metric", "#ua-op", "#ua-value", "#ua-hold", "#ua-level"]) $(id).oninput = $(id).onchange = uaPreview;
$("#ua-close").onclick = () => closeDlg($("#ua"));
$("#ua-save").onclick = async () => {
  const body = { metric: $("#ua-metric").value, op: $("#ua-op").value,
    value: parseFloat(String($("#ua-value").value).replace(",", ".")), hold_min: +$("#ua-hold").value || 0,
    level: $("#ua-level").value, notify_clear: $("#ua-clear").checked, name: $("#ua-name").value.trim() };
  try {
    const r = await api("/api/user-alerts", jsonPost(body));
    if (!r.ok) throw new Error(r.error || "Nu am putut salva alerta.");
    closeDlg($("#ua"));
    loadUserAlerts();
  } catch (e) {
    if (e.message !== "auth") $("#ua-err").textContent = e.message;
  }
};

/* ------------------------------------------------------------------ preferințe (pe dispozitiv) */
function loadPref(k, d) { try { return localStorage.getItem(k) || d; } catch { return d; } }
function savePref(k, v) { try { localStorage.setItem(k, v); } catch {} }

boot();

/* ------------------------------------------------------------------ GHIDUL DE CONFIGURARE */
const SU_STEPS = [
  { k: "name", t: "Numele instalației" }, { k: "password", t: "Parola aplicației" }, { k: "remote", t: "Acces de oriunde" },
  { k: "devices", t: "Dispozitivele" }, { k: "capacity", t: "Capacitățile" }, { k: "notif", t: "Notificări" },
];
const DEV_NAME = DA_NAME;
const su = { i: 0, d: null, chosen: null, keep: false, again: false, pollT: 0 };

// Pi-ul nu răspunde (Amper oprit sau blocat, Pi fără curent/internet): un mesaj în loc de ecran negru.
// Paznicul de pe Pi repornește Amper după 5 minute și, dacă o actualizare recentă e de vină, revine singur.
let bootDown = 0;
function showDown() {
  if (!bootDown) bootDown = Date.now();
  if (Date.now() - bootDown < 5000) return;              // o clipă (repornire): nu speria pe nimeni
  const min = Math.floor((Date.now() - bootDown) / 60000);
  $("#app").hidden = true; $("#setup").hidden = true; $("#login").hidden = false;
  $("#pw").hidden = true; $("#pwgo").hidden = true; $('label[for="pw"]').hidden = true;
  $("#pwerr").innerHTML = `<b>Amper nu răspunde${min ? ` de ${min} min` : ""}.</b> Reîncerc singur…<br><br>
    Dacă Pi-ul are curent și internet, Amper se repornește singur în câteva minute; după o actualizare care nu
    merge, Pi-ul revine singur la versiunea anterioară. Dacă durează mult, scoate alimentarea Pi-ului câteva
    secunde și pornește-l din nou.`;
}

// parola ștearsă cu fișierul de pe card, iar telefonul e pe adresa publică: parola nouă se alege doar de acasă
function showResetLocal(msg) {
  $("#app").hidden = true; $("#setup").hidden = true; $("#login").hidden = false;
  $("#pw").hidden = true; $("#pwgo").hidden = true; $('label[for="pw"]').hidden = true;
  $("#pwerr").textContent = msg;
}

async function openSetup(again, step, reset = false) {
  su.again = again; su.chosen = null; su.keep = false; su.reset = reset;
  su.i = su.start = Math.max(0, SU_STEPS.findIndex((x) => x.k === step));     // „+ Adaugă dispozitiv” → direct la Dispozitive
  try { su.d = await api("/api/setup"); } catch { return; }
  try { su.cat = su.cat || (await api("/api/setup/catalog")); } catch { su.cat = { catalog: [], links: {} }; }
  su.found = []; su.pick = new Set(); su.mode = null; su.man = {};
  $("#app").hidden = true; $("#login").hidden = true; $("#setup").hidden = false;
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  suRender();
}
function suField(id, label, attrs = "") {
  return `<label class="su-l" for="${id}">${label}</label><input class="ed-in" id="${id}" ${attrs}>`;
}
function suRender() {
  const st = SU_STEPS[su.i], d = su.d;
  $("#su-step").textContent = `Pasul ${su.i + 1} din ${SU_STEPS.length}`;
  $("#su-dots").innerHTML = SU_STEPS.map((x, i) => `<i class="${i < su.i ? "done" : i === su.i ? "on" : ""}"></i>`).join("");
  $("#su-err").textContent = "";
  $("#su-back").hidden = (su.i === 0 && !su.again) || su.reset;
  $("#su-step").hidden = $("#su-dots").hidden = su.reset;
  $("#su-back").textContent = su.i === su.start ? "‹ Renunță" : "‹ Înapoi";
  $("#su-next").textContent = su.i === SU_STEPS.length - 1 ? "Gata" : "Mai departe";
  $("#su-next").disabled = false;
  const b = $("#su-body");
  if (st.k === "name") {
    b.innerHTML = `<h2>${su.again ? "Ghid de configurare" : "Bun venit în Amper!"}</h2>
      <p class="note">${su.again ? "Poți schimba orice pas; ce nu atingi rămâne cum e." :
        "Câțiva pași și Amper începe să-ți urmărească bateriile și invertorul."}</p>
      ${suField("su-name", "Cum se numește instalația?", `maxlength="60" placeholder="de ex. Casa de la munte" value="${esc(d.site_name)}"`)}
      <p class="note">Apare sus în aplicație și te ajută să deosebești instalațiile, dacă ai mai multe.</p>`;
  } else if (st.k === "password" && su.reset) {
    b.innerHTML = `<h2>Parolă nouă</h2>
      <p class="note">Parola a fost ștearsă cu fișierul de pe card. Alege una nouă (minim 8 caractere); telefoanele
        logate până acum o vor cere din nou.</p>
      ${suField("su-pw", "Parola nouă", 'type="password" autocomplete="new-password"')}
      ${suField("su-pw2", "Scrie-o încă o dată", 'type="password" autocomplete="new-password"')}`;
    $("#su-next").textContent = "Salvează";
  } else if (st.k === "password") {
    b.innerHTML = `<h2>Parola aplicației</h2>
      <p class="note">O vei scrie o singură dată pe fiecare telefon. E cerută din nou la schimbarea setărilor
        bateriilor, ale invertorului și la actualizări. Minim 8 caractere.</p>
      ${d.has_password ? `<p class="note"><b>Există deja o parolă.</b> Completează doar dacă vrei s-o schimbi.</p>
        ${suField("su-old", "Parola de acum", 'type="password" autocomplete="current-password"')}` : ""}
      ${suField("su-pw", d.has_password ? "Parola nouă" : "Alege parola", 'type="password" autocomplete="new-password"')}
      ${suField("su-pw2", "Scrie-o încă o dată", 'type="password" autocomplete="new-password"')}`;
  } else if (st.k === "remote") {
    b.innerHTML = `<h2>Acces de oriunde</h2><div id="su-ts"></div>
      <p class="note">Poți sări peste pasul ăsta („Mai departe”) și îl faci oricând din Setări → Acces de oriunde.</p>`;
    renderRemote($("#su-ts"));
  } else if (st.k === "devices") {
    suRenderDevices();
  } else if (st.k === "capacity") {
    const packs = (su.chosen || []).filter((c) => !INV_TYPES.has(c.type));
    b.innerHTML = `<h2>Numele și capacitățile</h2>
      <p class="note">Capacitatea fiecărui modul (Ah) — din ea se calculează SOC-ul total și energia rămasă.
        O găsești pe eticheta bateriei.</p>
      ${(su.chosen || []).map((c, i) => `<div class="card su-dev">
        ${suField(`su-n${i}`, `${esc(c.label || DEV_NAME[c.type])}${c.link ? ` · ${esc(c.link)}` : ""}`,
          `maxlength="40" value="${esc(c.name || "")}" placeholder="${esc(suDefaultName(c, i))}"`)}
        ${INV_TYPES.has(c.type) ? "" : suField(`su-c${i}`, "Capacitate (Ah)",
          `type="number" inputmode="decimal" min="1" max="2000" step="1" value="${c.capacity_ah || ""}"`)}</div>`).join("")}
      ${packs.length ? "" : `<p class="note">Niciun acumulator ales: nu e nimic de completat.</p>`}`;
  } else if (st.k === "notif") {
    const ok = window.isSecureContext && "PushManager" in window;
    b.innerHTML = `<h2>Notificări pe telefon</h2>
      <p class="note">Amper te anunță când un modul nu se mai încarcă, când un BMS oprește încărcarea, la baterie
        descărcată și la defectele invertorului.</p>
      ${ok ? `<button class="btn" id="su-push">Pornește notificările pe acest telefon</button>`
        : `<p class="note">Notificările direct în aplicație merg de la adresa https (accesul de oriunde). Le poți
           porni mai târziu din <b>Setări → Notificări</b>.</p>`}
      <p class="note" id="su-push-msg"></p>`;
    if (ok) $("#su-push").onclick = async () => {
      try {
        await subscribePush();
        await api("/api/test-notification", { method: "POST" });
        $("#su-push-msg").textContent = "Gata — ar trebui să primești acum o notificare de test.";
      } catch (e) { $("#su-push-msg").textContent = e.message; }
    };
  }
  const first = b.querySelector("input");
  if (first && st.k !== "capacity") first.focus();
}
function suCheck(c) {
  if (c.out_v != null || c.bat_v != null)                 // invertor: valori ușor de verificat pe afișajul lui
    return [c.out_v != null ? `ieșire ${num(c.out_v, 0)} V` : "", c.bat_v != null ? `baterie ${num(c.bat_v, 1)} V` : "",
      c.pv_w != null ? `panouri ${num(c.pv_w, 0)} W` : "", c.load_w != null ? `consum ${num(c.load_w, 0)} W` : ""].filter(Boolean).join(" · ");
  return [c.voltage != null ? `${num(c.voltage, 1)} V` : "", c.soc != null ? `SOC ${num(c.soc, 0)}%` : "",
    c.capacity_ah ? `${num(c.capacity_ah, 0)} Ah` : "fără capacitate", c.cells ? `${c.cells} celule` : "",
    c.cycles != null ? `${c.cycles} cicluri` : ""].filter(Boolean).join(" · ");
}
function suDefaultName(c, i) {
  const same = (su.chosen || []).filter((x) => x.type === c.type);
  return same.length > 1 || !INV_TYPES.has(c.type) ? `${DEV_NAME[c.type]} ${same.indexOf(c) + 1}` : DEV_NAME[c.type];
}
const suKey = (f) => f.ble ? `ble:${f.ble}` : `${f.port}|${f.type}|${f.address ?? ""}`;
function suMerge(found) {                     // rezultatele mai multor căutări se adună (ex. invertorul, apoi bateriile)
  for (const f of found || []) {
    const k = suKey(f);
    if (su.found.some((x) => suKey(x) === k)) continue;
    su.found.push(f);
    if (f.ok !== false) su.pick.add(k);
  }
}
// tipul unui dispozitiv găsit (după catalog): invertor sau BMS
const suKind = (f) => su.cat.catalog.find((e) => e.driver === f.type)?.kind || (INV_TYPES.has(f.type) ? "inverter" : "bms");
function suFoundHtml(kind, title) {
  const list = su.found.map((f, i) => [f, i]).filter(([f]) => suKind(f) === kind);
  if (!list.length) return title ? `<h3 class="su-h">${title}</h3><div class="empty">Nimic găsit.</div>` : "";
  return `${title ? `<h3 class="su-h">${title}</h3>` : ""}<div class="list">${list.map(([f, i]) => `<label class="row-check">
    <input type="checkbox" class="su-f" data-i="${i}" ${su.pick.has(suKey(f)) ? "checked" : ""}>
    <span><b>${esc(f.label)}</b><small>${esc(f.link)}${f.short ? " · " + esc(f.short) : ""}${f.rssi ? ` · semnal ${f.rssi} dBm` : ""}</small>
    ${f.check && Object.keys(f.check).length ? `<small>${esc(suCheck(f.check))} — corect?</small>` : ""}
    ${f.ok === false ? `<small class="warnc">Nu pare BMS (egalizator activ?) — nebifat.</small>` : ""}</span></label>
    ${f.binding ? `<button class="btn sm danger su-rej" data-rej="${i}">Respinge ${esc(f.name || "")}</button>` : ""}`).join("")}</div>`;
}
function suManualHtml(sc, running) {
  const kind = su.man.stage, cat = su.cat.catalog;
  const what = kind === "inverter" ? "invertorul" : "acumulatorii (BMS-urile)";
  const e = cat.find((x) => x.id === su.man.model && x.kind === kind);
  let h = `<p class="su-stage">${kind === "inverter" ? "Pasul 1 din 2 · Invertorul" : "Pasul 2 din 2 · Acumulatorii (BMS)"}</p>`;
  if (!e) {
    h += `<p class="note">Ce ${kind === "inverter" ? "invertor" : "BMS"} ai?</p>
      <div class="list">${cat.filter((x) => x.kind === kind).map((x) => `<button class="row su-model" data-model="${x.id}" ${x.supported ? "" : "disabled"}>
        <span><b>${esc(x.brand)}</b> · ${esc(x.model)}</span><span class="t">${x.supported ? "›" : "în curând"}</span></button>`).join("")}</div>`;
  } else {
    const link = su.man.link || e.links[0];
    h += `<div class="card su-pick"><b>${esc(e.brand)} · ${esc(e.model)}</b>
        <span class="su-l">Tipul conexiunii</span>
        <div class="su-links">${e.links.map((l) => `<button class="${l === link ? "on" : ""}" data-link="${l}">${esc(su.cat.links[l] || l)}</button>`).join("")}</div>
        ${e.hint ? `<p class="note">${esc(e.hint)}</p>` : ""}
        ${e.address && link === "cable" ? suField("su-addr", "Adresa (din comutatoarele DIP), dacă o știi",
          `type="number" inputmode="numeric" min="0" max="15" placeholder="toate (0–15)" value="${su.man.address ?? ""}"`) : ""}
        <button class="btn" id="su-scan" ${running ? "disabled" : ""}>${running ? "Caut…" : `Caută ${esc(e.brand)}`}</button>
      </div>
      <p class="note"><a href="#" class="su-up" data-up="model">‹ Alt model</a></p>`;
  }
  h += `<p class="note" id="su-scan-msg">${esc(running ? sc.message : sc.state === "failed" ? sc.message : sc.ble_note || "")}</p>`;
  h += suFoundHtml(kind, su.found.some((f) => suKind(f) === kind) ? (kind === "inverter" ? "Invertor găsit" : "BMS găsite") : "");
  if (kind === "bms" && su.found.some((f) => suKind(f) === "bms"))
    h += `<p class="note">Mai ai alte acumulatoare (alt model)? Alege-l din listă și caută din nou; se adaugă la cele de mai sus.</p>`;
  h += `<p class="note">${kind === "inverter" ? "Apasă „Mai departe” pentru acumulatori (și dacă n-ai invertor de legat)."
    : "Apasă „Mai departe” când ai găsit toate ce vrei să păstrezi."}</p>`;
  return h;
}
function suRenderDevices() {
  const d = su.d, sc = d.scan || {}, b = $("#su-body");
  const real = d.devices.filter((x) => !x.type.startsWith("sim_"));
  const running = sc.state === "running";
  if (sc.state === "done" && sc !== su.merged) { suMerge(sc.found); su.merged = sc; }
  let h = `<h2>Dispozitivele</h2>`;
  if (!su.mode) {
    h += `${real.length ? `<div class="list">${real.map((x) => `<div class="row"><span><b>${esc(x.name)}</b></span>
        <span class="t">${esc(x.port || x.ble || "")}${x.capacity_ah ? ` · ${x.capacity_ah} Ah` : ""}</span></div>`).join("")}</div>
        <label class="row-check"><input type="checkbox" id="su-keep" ${su.keep ? "checked" : ""}>
          <span><b>Păstrează dispozitivele de acum</b><small>Nu schimb nimic la dispozitive.</small></span></label>` : ""}
      <p class="note">Cum vrei să găsim invertorul și acumulatorii?</p>
      <div class="su-mode">
        <button data-m="auto"><b>Configurare automată</b><small>Amper încearcă singur toate tipurile cunoscute și îți arată ce a găsit (1–2 minute).</small></button>
        <button data-m="manual"><b>Configurare manuală</b><small>Alegi tu din listă invertorul, apoi BMS-urile, și tipul conexiunii; Amper caută doar ce ai ales.</small></button>
      </div>`;
  } else if (su.mode === "auto") {
    h += `<p class="su-stage">Configurare automată</p>
      <div class="card su-info"><b>Înainte de căutare</b>
        <p>1. Leagă la Pi cablurile USB: invertorul, adaptorul RS485 al bateriilor, cablurile BMS-urilor.</p>
        <p>2. Pornește modulele Bluetooth ale BMS-urilor (un BMS adormit se trezește dacă pornești un consumator).</p></div>
      <button class="btn" id="su-scan" ${running ? "disabled" : ""}>${running ? "Caut…" : su.found.length ? "Caută din nou" : "Caută dispozitivele"}</button>
      <p class="note" id="su-scan-msg">${esc(running ? sc.message : sc.state === "failed" ? sc.message : sc.ble_note || "")}</p>
      ${sc.state === "done" || su.found.length ? suFoundHtml("inverter", "Invertor") + suFoundHtml("bms", "BMS / acumulatori") +
        (su.found.length ? "" : `<p class="note">N-am găsit nimic? Verifică cablurile sau încearcă <a href="#" class="su-up" data-up="manual">configurarea manuală</a>.</p>`) : ""}`;
  } else {
    h += suManualHtml(sc, running);
  }
  b.innerHTML = h;
  if (su.mode) { $("#su-back").hidden = false; $("#su-back").textContent = "‹ Înapoi"; }
  $$(".su-mode button", b).forEach((x) => (x.onclick = () => {
    // modul ales de la capăt: rezultatele căutărilor de dinainte nu se amestecă
    su.mode = x.dataset.m; su.man = { stage: "inverter" }; su.found = []; su.pick = new Set(); su.d.scan = {};
    suRenderDevices();
  }));
  $$(".su-model", b).forEach((x) => (x.onclick = () => { su.man.model = x.dataset.model; su.man.link = null; su.man.address = null; suRenderDevices(); }));
  $$("[data-link]", b).forEach((x) => (x.onclick = () => { su.man.link = x.dataset.link; suRenderDevices(); }));
  $$(".su-up", b).forEach((x) => (x.onclick = (ev) => {
    ev.preventDefault();
    if (x.dataset.up === "model") { su.man.model = null; su.man.link = null; }
    else { su.mode = x.dataset.up; su.man = { stage: "inverter" }; }
    suRenderDevices();
  }));
  $$(".su-f", b).forEach((x) => (x.onchange = () => {
    const k = suKey(su.found[+x.dataset.i]);
    x.checked ? su.pick.add(k) : su.pick.delete(k);
  }));
  if ($("#su-scan")) $("#su-scan").onclick = async () => {
    su.keep = false;
    let body = {};
    if (su.mode === "manual") {
      const e = su.cat.catalog.find((x) => x.id === su.man.model);
      su.man.address = $("#su-addr") ? $("#su-addr").value : null;
      body = { model: e.id, link: su.man.link || e.links[0], address: su.man.address };
    }
    try {
      su.d.scan = await api("/api/setup/scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch (err) { $("#su-err").textContent = err.message; return; }
    if (su.d.scan.error) { $("#su-err").textContent = su.d.scan.error; su.d.scan = {}; return; }
    suRenderDevices(); suPollScan();
  };
  $$(".su-rej", b).forEach((x) => (x.onclick = async () => {
    const f = su.found[+x.dataset.rej];
    if (!confirm(tf("Respingi {0}? Nu va mai apărea la căutare (se poate permite din nou din Setări).", f.name))) return;
    try {
      const { r, j } = await securePost("/api/daly/reject", { keys: f.keys, binding: f.binding, label: f.label });
      if (!r.ok) throw new Error(j.error || "Nu a mers.");
      su.pick.delete(suKey(f)); su.found.splice(+x.dataset.rej, 1); suRenderDevices();
    } catch (err) { if (err.message !== "Anulat.") $("#su-err").textContent = err.message; }
  }));
  if ($("#su-keep")) $("#su-keep").onchange = (ev) => (su.keep = ev.target.checked);
  if (running) suPollScan();
}
function suPollScan() {
  clearTimeout(su.pollT);
  su.pollT = setTimeout(async () => {
    try { su.d.scan = await api("/api/setup/scan"); } catch {}
    if (SU_STEPS[su.i].k !== "devices") return;
    if (su.d.scan.state === "running") { $("#su-scan-msg").textContent = su.d.scan.message; suPollScan(); }
    else suRenderDevices();
  }, 1500);
}
async function suNext() {
  const st = SU_STEPS[su.i];
  const post = async (url, body) => {
    const r = await fetch(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `eroare ${r.status}`);
    return j;
  };
  if (st.k === "name") {
    await post("/api/setup/name", { name: $("#su-name").value });
    su.d.site_name = $("#su-name").value.trim();
  } else if (st.k === "password") {
    const pw = $("#su-pw").value, pw2 = $("#su-pw2").value;
    if (su.d.has_password && !pw && !pw2) { /* păstrează parola */ }
    else {
      if (pw.length < 8) throw new Error("Parola trebuie să aibă cel puțin 8 caractere.");
      if (pw !== pw2) throw new Error("Parolele nu sunt la fel.");
      await post("/api/setup/password", { password: pw, repeat: pw2, old: $("#su-old")?.value || "" });
      su.d.has_password = true;
      pwCache.v = pw; pwCache.until = Date.now() + 5 * 60000;
      if (su.reset) { location.reload(); return; }
    }
  } else if (st.k === "devices") {
    if (su.keep && !su.mode) { su.chosen = null; su.i += 2; return suRender(); }       // sari peste capacități
    if (!su.mode) throw new Error("Alege configurarea automată sau manuală.");
    if (su.mode === "manual" && su.man.stage === "inverter") {           // invertorul e gata: urmează BMS-urile
      su.man = { stage: "bms" }; su.d.scan = {}; return suRenderDevices();
    }
    const sel = su.found.filter((f) => su.pick.has(suKey(f))).map((f) => ({ ...f }));
    if (!sel.length) {
      if (su.d.devices.some((x) => !x.type.startsWith("sim_")))
        throw new Error("Alege dispozitivele găsite sau bifează „Păstrează dispozitivele de acum”.");
      if (!confirm(t("N-ai ales niciun dispozitiv. Continui fără? Le poți adăuga mai târziu din Setări → Ghid de configurare."))) return;
      su.chosen = []; su.i += 2; return suRender();
    }
    // ordinea: Daly, Seplos, invertor
    const order = { daly: 0, jk: 1, seplos: 2, pace: 3, growatt_spf: 4, deye: 4, voltronic: 4, srne: 4 };
    su.chosen = sel.sort((a, b) => order[a.type] - order[b.type]);
  } else if (st.k === "capacity") {
    su.chosen.forEach((c, i) => {
      c.name = $(`#su-n${i}`).value.trim() || suDefaultName(c, i);
      if (!INV_TYPES.has(c.type)) c.capacity_ah = parseFloat(($(`#su-c${i}`).value || "").replace(",", "."));
    });
    const bad = su.chosen.find((c) => !INV_TYPES.has(c.type) && !(c.capacity_ah >= 1 && c.capacity_ah <= 2000));
    if (bad) throw new Error(`Completează capacitatea pentru ${bad.name} (între 1 și 2000 Ah).`);
    await post("/api/setup/devices", { devices: su.chosen });
  } else if (st.k === "notif") {
    const j = await post("/api/setup/finish", {});
    $("#su-body").innerHTML = `<h2>Gata!</h2><p class="note">${j.restart
      ? "Amper repornește cu dispozitivele alese (cam 10 secunde)…" : "Deschid aplicația…"}</p>`;
    $(".su-nav").hidden = true;
    const go = () => location.replace(location.pathname);
    if (!j.restart) return setTimeout(go, 800);
    const t0 = Date.now();
    const wait = async () => {
      await new Promise((r) => setTimeout(r, 3000));
      try { const r = await fetch("/api/health", { cache: "no-store" }); if (r.ok && Date.now() - t0 > 4000) return go(); } catch {}
      if (Date.now() - t0 < 90000) wait(); else go();
    };
    return wait();
  }
  su.i++;
  suRender();
}
$("#su-next").onclick = async () => {
  const b = $("#su-next");
  b.disabled = true;
  try { await suNext(); } catch (e) { $("#su-err").textContent = e.message === "auth" ? "" : e.message; }
  b.disabled = false;
};
$("#su-back").onclick = () => {
  if (SU_STEPS[su.i].k === "devices" && su.mode) {                    // în pasul Dispozitivele: un sub-pas înapoi
    if (su.mode === "manual" && su.man.model) { su.man.model = null; su.man.link = null; }
    else if (su.mode === "manual" && su.man.stage === "bms") su.man = { stage: "inverter" };
    else su.mode = null;
    su.d.scan = su.d.scan?.state === "running" ? su.d.scan : {};
    return suRenderDevices();
  }
  if (su.i === su.start) { $("#setup").hidden = true; $("#app").hidden = false; return; }   // reluat din Setări: renunță
  su.i -= SU_STEPS[su.i].k === "notif" && !su.chosen ? 2 : 1;
  suRender();
};

/* atingerea unei notificări cu aplicația deja deschisă: service worker-ul trimite adresa */
function openNotifUrl(u) {
  if (u.includes("v=alerts")) show("alerts");
  if (u.includes("v=update")) { show("settings"); showPanel("update"); }
  if (u.includes("v=cells")) show("cells");
  if (u.includes("v=night")) show("report");
  if (u.includes("v=forecast")) show("forecast");
  if (u.includes("v=capacity")) show("capacity");
  if (u.includes("v=device")) openDevice(new URLSearchParams(u.split("?")[1] || "").get("id"));
}
navigator.serviceWorker?.addEventListener("message", (e) => {
  if ($("#app").hidden) return;
  openNotifUrl(String(e.data?.open || ""));
});

/* ---------- ecranul „Actualizez Amper”: cercul se umple după pașii serviciului de actualizare; cât Amper
   repornește, serverul nu răspunde (normal); aplicația se reîncarcă singură când versiunea nouă răspunde. */
const UPOV_PCT = { verify: 4, space: 7, download: 10, check: 55, backup: 62, install: 75, restart: 86, health: 93 };
const UPOV_MSG = { verify: "Verific semnătura…", space: "Verific spațiul liber…", download: "Descarc…",
  check: "Verific arhiva…", backup: "Fac copia de siguranță a datelor…", install: "Instalez versiunea nouă…",
  restart: "Repornesc Amper…", health: "Verific că pornește…" };
function upovSet(pct, msg) {
  pct = Math.max(state.upPct || 0, Math.min(100, Math.round(pct)));     // cercul doar înaintează
  state.upPct = pct;
  $("#upov-fill").style.transform = `translateY(${294 * (1 - pct / 100)}px)`;   // bateria se umple de jos în sus
  $("#upov-pct").textContent = `${pct}%`;
  if (msg) $("#upov-msg").textContent = msg;
}
function startUpdateOverlay(kind) {
  state.updating = true; state.upPct = 0;
  const from = state.info?.version || upd.data?.version;
  $("#upov-title").textContent = kind === "rollback" ? "Revin la versiunea anterioară" : "Actualizez Amper";
  $("#upov-close").hidden = true;
  $("#upov").hidden = false;
  upovSet(1, "Pornesc…");
  let down = 0;
  const tick = async () => {
    // 1) Amper răspunde cu altă versiune → gata
    try {
      const h = await (await fetch("/api/health", { cache: "no-store" })).json();
      if (h.version && from && h.version !== from) {
        upovSet(100, "Gata! Reîncarc aplicația…");
        return setTimeout(() => location.replace(location.pathname), 1200);
      }
    } catch {}
    // 2) pașii, de la serviciul de actualizare (prin Amper; nu răspunde cât Amper e oprit)
    try {
      const r = await (await fetch("/api/update/status", { credentials: "same-origin", cache: "no-store" })).json();
      const j = r.job?.state === "running" ? r.job : r.last_job || r.job || {};
      down = 0;
      if (j.state === "running") {
        const base = UPOV_PCT[j.step] ?? 0;
        const pct = j.step === "download" && j.progress != null ? 10 + j.progress * 0.45 : base;
        upovSet(pct, UPOV_MSG[j.step] || j.message);
      } else if (["failed", "rolled_back"].includes(j.state) && Date.now() / 1000 - (j.finished || 0) < 600) {
        $("#upov-title").textContent = j.state === "rolled_back" ? "Am revenit la versiunea veche" : "Actualizarea nu a reușit";
        $("#upov-msg").textContent = j.message;
        $("#upov-close").hidden = false;
        state.updating = false;
        return;
      } else if (j.state === "ok" && r.version && from && r.version !== from) {
        upovSet(100, "Gata! Reîncarc aplicația…");
        return setTimeout(() => location.replace(location.pathname), 1200);
      }
    } catch {
      // Amper e oprit/repornește: cercul înaintează încet, ca să se vadă că lucrează
      down++;
      upovSet(Math.max(state.upPct, 62) + (down < 40 ? 0.6 : 0), down > 3 ? "Repornesc Amper… (durează până la un minut)" : null);
      if (down > 150) {                                 // ~3 minute fără răspuns
        $("#upov-msg").textContent = "Pi-ul nu răspunde încă. Închide aplicația și redeschide-o peste un minut.";
        $("#upov-close").hidden = false;
      }
    }
    setTimeout(tick, 1200);
  };
  tick();
}
$("#upov-close").onclick = () => { $("#upov").hidden = true; state.updating = false; loadUpdate(); };

/* ------------------------------------------------------------------ ACCES DE ORIUNDE (Tailscale + Funnel; în aplicație: „server”) */
const remote = { timer: 0 };
async function renderRemote(el) {
  clearTimeout(remote.timer);
  if (!el || el.closest("[hidden]")) return;
  if (!el.innerHTML.trim()) el.innerHTML = `<p class="note">Verific conexiunea la server…</p>`;
  let r;
  try {
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 25000);
    r = await api("/api/remote", { signal: ctl.signal }).finally(() => clearTimeout(t));
  } catch (e) {
    if (e.message === "auth") return;
    el.innerHTML = `<p class="err">${e.name === "AbortError" ? "Pi-ul nu a răspuns în 25 de secunde (serverul nu răspunde)."
      : "Pi-ul nu răspunde."}</p><button class="btn" id="rm-retry">Încearcă din nou</button>`;
    $("#rm-retry", el).onclick = () => { el.innerHTML = ""; renderRemote(el); };
    return;
  }
  const job = r.job || {}, waiting = job.state === "running";
  let h = "";
  if (r.error) h = `<p class="note">${esc(r.error)}. Accesul de oriunde se pornește doar pe Pi-ul instalat cu install.sh.</p>`;
  else if (!r.installed) h = `<p class="note">Programul de conectare la server nu e instalat pe acest Pi.</p>`;
  else if (r.state !== "Running") {
    h = `<p class="note">Ca să deschizi Amper și când nu ești acasă, Pi-ul se conectează la un <b>server</b> securizat
      (gratuit; te conectezi cu contul tău Google). Contul e al tău; nimeni altcineva nu are acces.</p>`;
    h += waiting && (job.url || r.auth_url)
      ? `<p class="note"><b>1.</b> Deschide pagina de mai jos și loghează-te (cu Google). <b>2.</b> Revino aici: pagina se
           actualizează singură.</p><a class="btn ed-go rm-link" href="${esc(job.url || r.auth_url)}" target="_blank" rel="noopener">Deschide pagina de conectare</a>
         <p class="note">Aștept logarea…</p>`
      : `<button class="btn ed-go" id="rm-login">Conectare la server</button>`;
  } else {
    h = `<div class="list"><div class="row"><span>✓ Conectat la server${r.account ? ` (${esc(r.account)})` : ""}</span>
      <span class="t">${esc(r.url || "")}</span></div></div>`;
    if (r.funnel) {
      h += `<p class="up-ok">✓ Accesul de oriunde e pornit.</p>
        <p class="note">Deschide pe orice telefon, <b>fără nicio aplicație în plus</b>:<br><b class="rm-url">${esc(r.url)}</b><br>
          apoi adaug-o pe ecranul principal (Partajare → Adaugă pe ecranul principal). Intrarea cere parola aplicației.</p>
        <button class="btn danger" id="rm-off">Oprește accesul de oriunde</button>`;
    } else if (waiting && job.kind === "funnel" && job.url) {
      h += `<p class="note">Serverul cere o singură dată aprobarea ta pentru adresa publică.
          Deschide pagina, apasă „Enable” / „Approve”, apoi revino aici.</p>
        <a class="btn ed-go rm-link" href="${esc(job.url)}" target="_blank" rel="noopener">Aprobă pe server</a>
        <p class="note">Aștept aprobarea…</p>`;
    } else {
      h += `<p class="note">Acum adresa merge doar pe telefoanele conectate la server (cu aplicația lui). <b>Accesul de
          oriunde</b> o face să meargă pe orice telefon, fără nicio aplicație în plus. Adresa devine publică: o protejează parola aplicației, blocarea după
          parole greșite și notificarea la fiecare dispozitiv nou.</p>
        <button class="btn ed-go" id="rm-on" ${waiting ? "disabled" : ""}>${waiting ? "Pornesc…" : "Pornește accesul de oriunde"}</button>`;
    }
  }
  if (job.state === "failed" && job.message) h += `<p class="err">${esc(job.message)}</p>`;
  el.innerHTML = h;
  const act = async (url, body) => {
    try {
      const { r: res, j } = await securePost(url, body);
      if (!res.ok) throw new Error(j.error || `eroare ${res.status}`);
    } catch (e) { if (e.message !== "Anulat.") alert(t(e.message)); }
    renderRemote(el);
  };
  if ($("#rm-login", el)) $("#rm-login", el).onclick = () => act("/api/remote/login", {});
  if ($("#rm-on", el)) $("#rm-on", el).onclick = () => act("/api/remote/funnel", { on: true });
  if ($("#rm-off", el)) $("#rm-off", el).onclick = () =>
    confirm(t("Opresc accesul de oriunde? De la distanță, Amper se va deschide doar pe telefoanele conectate la server.")) && act("/api/remote/funnel", { on: false });
  if (waiting) remote.timer = setTimeout(() => renderRemote(el), 2500);
}

/* ------------------------------------------------------------------ PARTAJEAZĂ AMPER (Setări → Despre) */
async function loadShare() {
  const out = [];
  const [rm, sys] = await Promise.all([api("/api/remote").catch(() => ({})), api("/api/system").catch(() => ({}))]);
  if (rm.url && rm.funnel)
    out.push({ t: "De oriunde", d: "Merge pe orice telefon, acasă sau oriunde, fără altă aplicație.", url: rm.url });
  else if (rm.url && rm.state === "Running")
    out.push({ t: "De oriunde (doar telefoanele conectate la server)", d: "Merge doar pe telefoanele cu aplicația serverului, în contul tău. " +
      "Pornește „Acces de oriunde” din Setări ca să meargă pentru oricine.", url: rm.url });
  const port = state.info?.port || 8080;
  const ips = Object.entries(sys.network?.ip || {}).filter(([k, ip]) => k !== "lo" && !k.startsWith("tailscale") &&
    !ip.startsWith("100.") && !ip.startsWith("10.42.") && !ip.startsWith("127."));
  for (const [, ip] of ips.slice(0, 2))
    out.push({ t: "Acasă", d: "Merge doar pe telefoanele conectate la rețeaua de acasă.", url: `http://${ip}:${port}` });
  if (!out.length) out.push({ t: "Adresa de acum", d: "Adresa la care ai deschis acum aplicația.", url: location.origin });
  $("#share-list").innerHTML = out.map((x, i) => `<div class="row share-row"><span><b>${esc(x.t)}</b>
      <small class="share-url">${esc(x.url)}</small><small>${esc(x.d)}</small></span>
      <span class="share-act"><button class="btn sm" data-share="${i}">Trimite</button>
      <button class="btn sm" data-copy="${i}">Copiază</button></span></div>`).join("");
  $$("[data-share]").forEach((b) => (b.onclick = async () => {
    const x = out[+b.dataset.share];
    const text = `Amper — bateriile și invertorul: ${x.url}`;
    if (navigator.share) { try { await navigator.share({ title: "Amper", text, url: x.url }); } catch {} }
    else copyText(x.url);
  }));
  $$("[data-copy]").forEach((b) => (b.onclick = () => copyText(out[+b.dataset.copy].url)));
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); }
  catch {                                        // fără https: varianta veche
    const ta = Object.assign(document.createElement("textarea"), { value: t });
    document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
  $("#share-msg").textContent = `Copiat: ${t}`;
  setTimeout(() => ($("#share-msg").textContent = ""), 4000);
}
