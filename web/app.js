"use strict";
// Télécommande web du tuner Denon : état en direct (flux /api/events), actions par /api/action.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

let S = {};             // état de l'ampli
let L = { presets: {}, catalogue: [], fm: [], favorites: [], settings: {}, version: "" };
let online = false;
let editFav = false;
let dragging = false;
let tab = location.hash.slice(1) || localStorage.getItem("tab") || "favorites";

const SOURCES = { TUNER: "Tuner", TV: "TV" };
const LOCK = {
  locked: ["Calé", "ok"], searching: ["Recherche…", "warn blink"], weak: ["Signal faible", "off"],
  noservice: ["Hors service", "off"], idle: ["–", ""],
};

// ------------------------------------------------------------------ réseau
async function act(action, extra = {}) {
  try {
    const r = await fetch("api/action", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, ...extra }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) toast(j.error || `Erreur ${r.status}`, true);
    return r.ok ? j : false;
  } catch {
    toast("Serveur injoignable", true);
    return false;
  }
}

let es;
function connect() {
  if (es) es.close();
  es = new EventSource("api/events");
  es.addEventListener("hello", (e) => { const d = JSON.parse(e.data); S = d.state; setLib(d); online = true; render(); });
  es.addEventListener("state", (e) => { Object.assign(S, JSON.parse(e.data)); render(); });
  es.addEventListener("library", (e) => { setLib(JSON.parse(e.data)); render(); });
  es.addEventListener("notice", (e) => { const n = JSON.parse(e.data); toast(n.message, !n.ok); });
  es.onerror = () => { online = false; renderConn(); };
}
function setLib(d) { for (const k of ["presets", "catalogue", "fm", "favorites", "settings", "version"]) if (d[k]) L[k] = d[k]; }
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && (!es || es.readyState === 2)) connect();
});

let toastTimer;
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 3500);
}

// ------------------------------------------------------------------ aides
const db = (v) => (v == null ? "–" : v === 0 ? "min" : `${(v - 80).toFixed(1).replace(".0", "")} dB`);
const fmt = (mhz) => Number(mhz).toFixed(2);
const isOn = () => S.power === "ON" && S.zone === "ON";
const onTuner = () => isOn() && S.source === "TUNER";
const presetName = (n) => L.presets[n]?.name || `Présélection ${n}`;
const presetOf = (name) => Object.keys(L.presets).find((n) => L.presets[n].name === name);
const fmName = (mhz) => L.fm.find((f) => Math.abs(f.mhz - mhz) < 0.01)?.name;

// Favori d'un service DAB : sa présélection s'il en a une (accès direct), sinon le service (navigation).
const favOfService = (name) => { const n = presetOf(name); return n ? { type: "preset", n, label: "" } : { type: "service", name, label: "" }; };
const favNameOf = (f) => (f.type === "service" ? f.name : f.type === "preset" ? L.presets[f.n]?.name : null);
const isFavService = (name) => L.favorites.some((f) => favNameOf(f) === name);
function toggleFavService(name) {
  saveFavs(isFavService(name) ? L.favorites.filter((f) => favNameOf(f) !== name) : [...L.favorites, favOfService(name)]);
}

function currentFav() {
  if (S.band === "FM" && S.fm_freq) return { type: "fm", mhz: S.fm_freq, label: S.fm_name || fmName(S.fm_freq) || "" };
  if (S.preset) return { type: "preset", n: S.preset, label: "" };
  const name = S.dab?.name;
  return name && name !== "No Service" ? favOfService(name) : null;
}
const sameFav = (a, b) => a && b && a.type === b.type &&
  (a.type === "fm" ? Math.abs(a.mhz - b.mhz) < 0.01 : a.type === "service" ? a.name === b.name : a.n === b.n);
const isCurrent = (f) => onTuner() && (f.type === "fm" ? S.band === "FM" && Math.abs(S.fm_freq - f.mhz) < 0.01
  : f.type === "service" ? S.band === "DAB" && S.dab?.name === f.name : S.band === "DAB" && S.preset === f.n);

function saveFavs(list) { L.favorites = list; renderFav(); act("favorites", { favorites: list }); }

function play(f) {
  if (!isOn()) return toast("L'ampli est en veille : touchez ⏻ pour l'allumer", true);
  if (f.type === "fm") act("fm_freq", { mhz: f.mhz });
  else if (f.type === "service") act("play_service", { name: f.name });
  else act("preset", { n: Number(f.n) });
}

// ------------------------------------------------------------------ rendu
function renderBanner() {
  const b = S.banner;
  $("#banner").classList.toggle("hidden", !b);
  if (!b) return;
  $("#bannerText").textContent = b.text;
  $("#bannerSpin").classList.toggle("hidden", b.kind !== "busy");
  $("#bannerClose").classList.toggle("hidden", b.kind === "busy");
}

function render() {
  renderBanner();
  renderConn();
  renderTop();
  renderNow();
  renderVol();
  renderFav();
  renderPresets();
  renderCat();
  renderFm();
  renderSettings();
}

function renderConn() {
  $("#ampName").textContent = L.settings.denon_name || "Denon";
  $("#appVersion").textContent = L.version ? `v${L.version}` : "";
  document.title = L.settings.denon_name || "Denon Tuner";
  const ok = online && S.connected;
  $("#connDot").className = "dot " + (ok ? (isOn() ? "ok" : "warn") : "err");
  $("#connText").textContent = !online ? "Serveur injoignable" : !S.host ? "Aucun ampli configuré" : !S.connected ? "Ampli injoignable"
    : isOn() ? "Allumé" : "En veille";
}

function renderTop() {
  document.body.classList.toggle("off", !isOn());
  document.body.classList.toggle("notuner", !onTuner());
  const p = $("#btnPower");
  p.classList.toggle("on", isOn());
  p.title = isOn() ? "Éteindre (zone principale)" : "Allumer (le volume passe à -50 dB)";
  const seg = $("#sourceSeg");
  const srcs = L.settings.sources || Object.keys(SOURCES);
  if (seg.children.length !== srcs.length) {
    seg.innerHTML = srcs.map((s) => `<button data-src="${s}">${SOURCES[s] || s}</button>`).join("");
  }
  $$("button", seg).forEach((b) => b.classList.toggle("active", isOn() && S.source === b.dataset.src));
  $("#statSource").textContent = !isOn() ? "Veille" : SOURCES[S.source] || S.source || "–";
  $("#statBand").textContent = onTuner() ? S.band || "–" : "–";
  $("#statVolume").textContent = S.mute ? "Muet" : db(S.volume);
  const q = onTuner() && S.band === "DAB" && ["locked", "weak"].includes(S.lock) ? S.dab?.quality : null;
  $("#statQuality").textContent = S.band === "FM" ? "n.d." : q == null ? "–" : `${q} %`;
}

function renderNow() {
  const fm = S.band === "FM";
  const d = S.dab || {};
  const pill = $("#lockPill");
  let name, meta = "", q = null;
  if (online && !S.host) {
    pill.textContent = "À configurer";
    pill.className = "pill warn";
    name = "Aucun ampli";
    meta = "Onglet Réglages → Ampli : touchez « Rechercher » pour trouver l'ampli sur le réseau.";
  } else if (!onTuner()) {
    pill.textContent = isOn() ? "Tuner inactif" : "Veille";
    pill.className = "pill";
    name = isOn() ? `Source ${SOURCES[S.source] || S.source || "–"}` : "Ampli en veille";
    meta = isOn() ? "Choisissez Tuner en haut, ou touchez une station pour l'écouter." : "Touchez ⏻ pour allumer.";
  } else if (fm) {
    pill.textContent = S.fm_mode === "MANUAL" ? "FM · pas à pas" : "FM";
    pill.className = "pill ok";
    name = S.fm_freq ? `${fmt(S.fm_freq)} MHz` : "–";
    const rds = S.fm_name || fmName(S.fm_freq);
    meta = rds ? `<b>${esc(rds)}</b>${S.fm_name ? " · RDS" : ""}` : "Pas de nom RDS";
  } else {
    const [txt, cls] = LOCK[S.lock] || LOCK.idle;
    pill.textContent = txt;
    pill.className = "pill " + cls;
    name = d.name || (S.lock === "searching" ? "Calage…" : "–");
    if (S.lock === "locked" || S.lock === "weak") {
      meta = [d.ensemble && `<b>${esc(d.ensemble)}</b>`, esc(d.freq), d.pty && d.pty !== "None" && esc(d.pty), d.info && esc(d.info)]
        .filter(Boolean).join(" · ");
      q = d.quality;
    } else if (S.lock === "searching") meta = "Recherche du multiplex…";
    else if (S.lock === "noservice") meta = "Service non reçu. ◀◀ ▶▶ rappelle la dernière présélection.";
  }
  $("#nowName").textContent = name;
  $("#nowName").classList.toggle("dim", !onTuner() || (!fm && S.lock !== "locked"));
  $("#nowMeta").innerHTML = meta;
  $("#nowPreset").textContent = onTuner() && !fm && S.preset ? `P${S.preset}` : "";
  $("#nowBandTag").textContent = onTuner() ? S.band || "" : "";
  $("#qualWrap").classList.toggle("hidden", fm || !onTuner());
  const fill = $("#qualFill");
  fill.style.width = q == null ? "100%" : `${q}%`;
  fill.className = "qual-fill " + (q == null ? "na" : q >= 60 ? "" : q >= 35 ? "warn" : "bad");
  $("#qualLabel").textContent = q == null ? (S.lock === "searching" ? "…" : "") : `${q} / 100`;
  $("#pending").textContent = S.pending_steps ? (S.pending_steps > 0 ? `+${S.pending_steps}` : S.pending_steps) : "";
  if (S.walk && onTuner()) {
    $("#nowMeta").innerHTML = S.walk.mode === "presets"
      ? `Relecture des présélections · <b>${S.walk.count}</b> / ${S.walk.total}`
      : `Parcours de la liste · <b>${S.walk.count}</b> services relevés`;
    $("#pending").textContent = "…";
  }
  if (S.nav && onTuner()) {
    $("#nowMeta").innerHTML = `Vers <b>${esc(S.nav.target)}</b> · pas ${S.nav.step} / ${S.nav.total}`;
    $("#pending").textContent = "…";
  }
  $$("[data-preset-step]").forEach((b) => b.classList.toggle("hidden", fm));
  const cur = currentFav();
  const star = $("#favNow");
  const on = L.favorites.some((f) => sameFav(f, cur));
  star.classList.toggle("on", on);
  star.innerHTML = on ? "&#9733;" : "&#9734;";
  star.classList.toggle("hidden", !onTuner());
}

function renderVol() {
  const lim = Number(L.settings.volume_limit ?? 60);
  const sl = $("#volSlider");
  sl.max = lim;
  if (!dragging && S.volume != null) sl.value = S.volume;
  $("#volDb").textContent = db(dragging ? Number(sl.value) : S.volume);
  $("#volLimit").textContent = `max ${db(lim)}`;
  $("#btnMute").classList.toggle("on", !!S.mute);
  $("#btnMute").textContent = S.mute ? "Muet" : "Sourdine";
}

function favLabel(f) {
  if (f.label) return f.label;
  return f.type === "fm" ? fmName(f.mhz) || `${fmt(f.mhz)} MHz` : f.type === "service" ? f.name : presetName(f.n);
}

function renderFav() {
  const box = $("#favTiles");
  $("#favEdit").textContent = editFav ? "Terminé" : "Organiser";
  $("#favEdit").classList.toggle("hidden", !L.favorites.length);
  $("#favHint").textContent = L.favorites.length ? "" : "";
  if (!L.favorites.length) {
    box.innerHTML = `<div class="empty">Aucun favori. Touchez ☆ sur la station en cours, ou dans les onglets Présélections, Services DAB et FM.</div>`;
    return;
  }
  box.innerHTML = L.favorites.map((f, i) => {
    const sub = f.type === "fm" ? `FM ${fmt(f.mhz)}`
      : f.type === "service" ? esc(L.catalogue.find((c) => c.name === f.name)?.ensemble || "DAB")
      : `P${f.n} · ${esc(L.presets[f.n]?.ensemble || "DAB")}`;
    const dot = f.type === "preset" && L.presets[f.n] ? `<span class="dot ${L.presets[f.n].sound === false ? "warn" : "ok"}"></span>` : "";
    const edit = editFav ? `<div class="tile-edit">
        <button class="btn" data-fmove="${i}" data-d="-1" ${i === 0 ? "disabled" : ""}>◀</button>
        <button class="btn" data-frename="${i}">Nom</button>
        <button class="btn" data-fdel="${i}">✕</button>
        <button class="btn" data-fmove="${i}" data-d="1" ${i === L.favorites.length - 1 ? "disabled" : ""}>▶</button></div>` : "";
    return `<div class="tile ${isCurrent(f) && !editFav ? "current" : ""}" data-fav="${i}">${dot}
      <div class="tile-num">${f.type === "fm" ? "FM" : "DAB"}</div>
      <div class="tile-name">${esc(favLabel(f))}</div><div class="tile-sub">${sub}</div>${edit}</div>`;
  }).join("");
}

function renderPresets() {
  const nums = Object.keys(L.presets).sort();
  $("#presetTiles").innerHTML = nums.map((n) => {
    const p = L.presets[n];
    const fav = L.favorites.some((f) => f.type === "preset" && f.n === n);
    return `<div class="tile ${onTuner() && S.band === "DAB" && S.preset === n ? "current" : ""} ${p.sound === false ? "dim" : ""}" data-preset="${n}">
      <span class="dot ${p.sound === false ? "warn" : p.sound ? "ok" : ""}" title="${p.sound === false ? "Pas de son au dernier essai" : p.sound ? "Son au dernier essai" : "Réception non vérifiée"}"></span>
      <div class="tile-num">P${n} <span data-pfav="${n}" style="color:${fav ? "var(--yellow)" : "var(--muted)"}">${fav ? "★" : "☆"}</span></div>
      <div class="tile-name">${esc(p.name)}</div><div class="tile-sub">${esc(p.ensemble || "")}</div></div>`;
  }).join("") || `<div class="empty">Aucune présélection connue. Touchez « Relire les présélections » pour les relever sur l'ampli.</div>`;
}

function renderCat() {
  const term = $("#catSearch").value.trim().toLowerCase();
  const onlyActive = $("#catActive").checked;
  const sort = $("#catSort").value;
  // une recherche par nom montre tous les services correspondants, même masqués par le filtre
  let rows = L.catalogue.filter((s) => (term ? true : onlyActive ? s.status === "active" || s.status === "unknown" : s.status !== "absent")
    && (!term || s.name.toLowerCase().includes(term) || (s.ensemble || "").toLowerCase().includes(term)));
  const key = { name: (s) => s.name.toLowerCase(), ensemble: (s) => (s.ensemble || "") + s.name.toLowerCase(), quality: (s) => -(s.quality ?? -1) };
  rows.sort((a, b) => { const x = key[sort](a), y = key[sort](b); return x < y ? -1 : x > y ? 1 : 0; });
  const active = L.catalogue.filter((s) => s.status === "active").length;
  renderWalk();
  if (!L.catalogue.length) {
    $("#catHint").textContent = "Liste vide : touchez « Actualiser la liste » pour relever les services DAB de l'ampli.";
    $("#catTable tbody").innerHTML = "";
    return;
  }
  $("#catHint").textContent = `${rows.length} affichés · ${active} actifs sur ${L.catalogue.length} services connus. Touchez un service pour l'écouter : direct s'il est en présélection, sinon en quelques secondes en partant de la présélection la plus proche.`;
  $("#catTable tbody").innerHTML = rows.map((s) => {
    const n = presetOf(s.name);
    const st = { active: `<span class="pill ok">Actif</span>`, silent: `<span class="pill warn">Sans son</span>`,
      absent: `<span class="pill off">Absent</span>` }[s.status] || `<span class="pill">Non vérifié</span>`;
    const cur = onTuner() && S.band === "DAB" && S.dab?.name === s.name;
    return `<tr class="${cur ? "current" : ""} ${S.nav?.target === s.name ? "going" : ""}" data-service="${esc(s.name)}"><td><b>${esc(s.name)}</b>${n ? ` <span class="ptag">P${n}</span>` : ""}</td><td>${esc(s.ensemble || "–")}</td>
      <td class="mono hide-s">${esc((s.freq || "").split(":")[0] || "–")}</td><td>${st}${s.quality != null ? ` <span class="mono hide-s">${s.quality}</span>` : ""}</td>
      <td class="mono hide-s">${esc((s.checked || "").slice(5, 16))}</td>
      <td class="hide-s"><span class="btn play">${n ? `P${n} ▶` : "▶"}</span></td>
      <td class="star-cell"><button class="star ${isFavService(s.name) ? "on" : ""}" data-sfav="${esc(s.name)}" aria-label="Favori">${isFavService(s.name) ? "★" : "☆"}</button></td></tr>`;
  }).join("");
}

function renderWalk() {
  const w = S.walk;
  $("#walkInfo").textContent = w
    ? (w.mode === "presets" ? `Relecture des présélections : ${w.count} / ${w.total}…` : `Parcours en cours : ${w.count} services… ${w.name || ""}`)
    : "Après une recherche DAB faite avec la télécommande, actualisez la liste pour y ajouter les nouveaux services.";
  $("#walkQuick").classList.toggle("hidden", !!w);
  $("#walkCheck").classList.toggle("hidden", !!w);
  $("#walkStop").classList.toggle("hidden", !w);
}

function renderFm() {
  $$("#fmModeSeg button").forEach((b) => b.classList.toggle("active", S.fm_mode === b.dataset.mode));
  if (!L.fm.length) {
    $("#fmTiles").innerHTML = `<div class="empty">Aucune station FM enregistrée. Utilisez la fréquence directe ou la recherche (◀◀ ▶▶), puis ☆ sur la station en cours.</div>`;
    return;
  }
  $("#fmTiles").innerHTML = L.fm.map((f) => {
    const fav = L.favorites.some((x) => x.type === "fm" && Math.abs(x.mhz - f.mhz) < 0.01);
    return `<div class="tile ${onTuner() && S.band === "FM" && Math.abs(S.fm_freq - f.mhz) < 0.01 ? "current" : ""}" data-fm="${f.mhz}">
      <div class="tile-num">${fmt(f.mhz)} MHz <span data-fmfav="${f.mhz}" style="color:${fav ? "var(--yellow)" : "var(--muted)"}">${fav ? "★" : "☆"}</span></div>
      <div class="tile-name">${esc(f.name)}</div></div>`;
  }).join("");
}

function renderSettings() {
  for (const seg of $$("[data-setting]")) {
    $$("button", seg).forEach((b) => b.classList.toggle("active", S[seg.dataset.setting] === b.dataset.v));
  }
  const lim = $("#setLimit");
  if (!lim.options.length) {
    for (let v = 30; v <= 80; v += 5) lim.add(new Option(`${v - 80} dB (MV${v})`, v));
  }
  if (document.activeElement !== lim) lim.value = String(L.settings.volume_limit ?? 60);
  const host = $("#ampHost");
  if (document.activeElement !== host && !host.dataset.edited) host.value = L.settings.denon_host || S.host || "";
  $("#ampHint").textContent = S.host
    ? `${S.connected ? "Connecté" : "Injoignable"} : ${S.host}${L.settings.denon_name ? " · " + L.settings.denon_name : ""}`
    : "Aucun ampli configuré. Touchez « Rechercher » pour le trouver sur le réseau.";
  const keep = $("#setKeep");
  if (document.activeElement !== keep) keep.value = String(L.settings.keepalive_minutes ?? 180);
  $("#setInfo").textContent = [
    S.connected ? "connecté" : "non connecté", S.power && `alimentation ${S.power}`, S.standby && `veille auto ${S.standby}`,
    S.sound_mode && `mode ${S.sound_mode}`, S.order && `ordre DAB ${S.order === "ALP" ? "alphabétique" : "par multiplex"}`,
    S.zone2 && `zone 2 ${S.zone2}`,
  ].filter(Boolean).join(" · ");
}

// ------------------------------------------------------------------ interactions
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-sfav], button, [data-preset], [data-fav], [data-fm], [data-pfav], [data-fmfav], [data-service]");
  if (!t) return;
  const ds = t.dataset;

  if (ds.sfav) {
    e.stopPropagation();
    toggleFavService(ds.sfav);
    renderCat();
  } else if (ds.pfav) {
    e.stopPropagation();
    const f = { type: "preset", n: ds.pfav, label: "" };
    const i = L.favorites.findIndex((x) => sameFav(x, f));
    saveFavs(i >= 0 ? L.favorites.filter((_, j) => j !== i) : [...L.favorites, f]);
  } else if (ds.fmfav) {
    e.stopPropagation();
    const f = { type: "fm", mhz: Number(ds.fmfav), label: "" };
    const i = L.favorites.findIndex((x) => sameFav(x, f));
    saveFavs(i >= 0 ? L.favorites.filter((_, j) => j !== i) : [...L.favorites, f]);
  } else if (ds.fmove) {
    const i = Number(ds.fmove), j = i + Number(ds.d), list = [...L.favorites];
    [list[i], list[j]] = [list[j], list[i]];
    saveFavs(list);
  } else if (ds.fdel) {
    saveFavs(L.favorites.filter((_, j) => j !== Number(ds.fdel)));
  } else if (ds.frename) {
    const i = Number(ds.frename), f = L.favorites[i];
    const name = prompt("Nom affiché (vide = nom de la station)", f.label || favLabel(f));
    if (name !== null) saveFavs(L.favorites.map((x, j) => (j === i ? { ...x, label: name.trim() } : x)));
  } else if (ds.fav && !editFav) {
    play(L.favorites[Number(ds.fav)]);
  } else if (ds.service) {
    if (!isOn()) toast("L'ampli est en veille : touchez ⏻ pour l'allumer", true);
    else act("play_service", { name: ds.service });
  } else if (ds.preset) {
    play({ type: "preset", n: ds.preset });
  } else if (ds.fm) {
    play({ type: "fm", mhz: Number(ds.fm) });
  } else if (ds.step) {
    if (onTuner()) act("step", { dir: Number(ds.step) });
  } else if (ds.presetStep) {
    if (onTuner()) act("preset_step", { dir: Number(ds.presetStep) });
  } else if (ds.src) {
    act("source", { source: ds.src });
  } else if (ds.tab) {
    tab = ds.tab;
    localStorage.setItem("tab", tab);
    showTab();
  } else if (ds.mode) {
    act("fm_mode", { mode: ds.mode });
  } else if (ds.v && t.parentElement.dataset.setting) {
    act(t.parentElement.dataset.setting, { value: ds.v });
  }
});

function showTab() {
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $$(".tabpanel").forEach((p) => p.classList.toggle("hidden", p.dataset.panel !== tab));
}

$("#btnPower").addEventListener("click", async () => {
  const on = !isOn();
  if (!on && !confirm("Éteindre l'ampli ?")) return;
  $("#btnPower").classList.add("busy");
  if (await act("power", { on }) && on) toast("Allumage : l'ampli règle le volume à -50 dB");
  setTimeout(() => $("#btnPower").classList.remove("busy"), 5000);
});
$("#favNow").addEventListener("click", () => {
  const cur = currentFav();
  if (!cur) return toast("Ce service n'est pas en présélection : seul un service en présélection peut être un favori.", true);
  const i = L.favorites.findIndex((f) => sameFav(f, cur));
  saveFavs(i >= 0 ? L.favorites.filter((_, j) => j !== i) : [...L.favorites, cur]);
});
$("#favEdit").addEventListener("click", () => { editFav = !editFav; renderFav(); });

const sl = $("#volSlider");
sl.addEventListener("input", () => { dragging = true; $("#volDb").textContent = db(Number(sl.value)); });
sl.addEventListener("change", () => { dragging = false; act("volume", { value: Number(sl.value) }); });
$("#volUp").addEventListener("click", () => act("volume_step", { dir: 1 }));
$("#volDown").addEventListener("click", () => act("volume_step", { dir: -1 }));
$("#btnMute").addEventListener("click", () => act("mute", { on: !S.mute }));

$("#fmGo").addEventListener("click", () => {
  const v = Number(String($("#fmFreq").value).replace(",", "."));
  if (!(v >= 87.5 && v <= 108)) return toast("Fréquence entre 87,5 et 108 MHz", true);
  play({ type: "fm", mhz: v });
});
for (const id of ["#catSearch", "#catActive", "#catSort"]) $(id).addEventListener("input", renderCat);
$("#setLimit").addEventListener("change", (e) => act("settings", { volume_limit: Number(e.target.value) }));
$("#setKeep").addEventListener("change", (e) => act("settings", { keepalive_minutes: Number(e.target.value) }));
$("#btnRefresh").addEventListener("click", () => act("refresh"));
$("#ampHost").addEventListener("input", (e) => { e.target.dataset.edited = "1"; });
$("#ampSave").addEventListener("click", async () => {
  const host = $("#ampHost").value.trim();
  if (await act("settings", { denon_host: host, denon_name: "" })) { delete $("#ampHost").dataset.edited; toast(host ? `Ampli : ${host}` : "Ampli retiré"); }
});
$("#ampSearch").addEventListener("click", async () => {
  const box = $("#ampFound");
  box.innerHTML = `<span class="hint">Recherche sur le réseau…</span>`;
  const r = await act("discover");
  const list = (r && r.devices) || [];
  box.innerHTML = list.length
    ? list.map((d) => `<button class="btn" data-amp="${esc(d.host)}" data-amp-name="${esc(d.model || d.name)}">${esc(d.model || d.name)} · ${esc(d.host)}</button>`).join("")
    : `<span class="hint">Aucun ampli Denon ou Marantz trouvé. Saisissez son adresse IP (menu de l'ampli : Réseau → Informations).</span>`;
});
$("#ampFound").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-amp]");
  if (!b) return;
  e.stopPropagation();
  if (await act("settings", { denon_host: b.dataset.amp, denon_name: b.dataset.ampName })) {
    $("#ampHost").value = b.dataset.amp; delete $("#ampHost").dataset.edited;
    $("#ampFound").innerHTML = "";
    toast(`Ampli : ${b.dataset.ampName}`);
  }
});
$("#walkQuick").addEventListener("click", () => {
  if (confirm("Parcourir toute la liste DAB de l'ampli (environ 5 min) ?\n\nL'ampli passe en sourdine et change de station en continu, puis revient sur la station actuelle.")) act("walk", { check: false });
});
$("#walkCheck").addEventListener("click", () => {
  if (confirm("Parcourir la liste en vérifiant la réception de chaque service (20 à 30 min) ?\n\nL'ampli passe en sourdine et change de station en continu, puis revient sur la station actuelle.")) act("walk", { check: true });
});
$("#walkStop").addEventListener("click", () => act("stop"));
$("#bannerClose").addEventListener("click", () => act("banner_close"));
$("#presetsRefresh").addEventListener("click", () => {
  if (confirm("Rappeler toutes les présélections pour relever leur vrai nom (environ 1 min) ?\n\nL'ampli passe en sourdine, puis revient sur la station actuelle.")) act("presets_refresh");
});

// Raccourcis clavier (Windows)
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, select, textarea")) return;
  const k = { ArrowRight: () => act("step", { dir: 1 }), ArrowLeft: () => act("step", { dir: -1 }),
    ArrowUp: () => act("volume_step", { dir: 1 }), ArrowDown: () => act("volume_step", { dir: -1 }),
    m: () => act("mute", { on: !S.mute }) }[e.key];
  if (k && isOn()) { e.preventDefault(); k(); }
});

showTab();
connect();
