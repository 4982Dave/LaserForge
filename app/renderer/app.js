"use strict";
/* LaserForge – Oberfläche (Etappe 1). Das Rendern passiert komplett im Backend,
   damit Vorschau und Export dieselbe Pipeline nutzen. */

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const uid = () => Math.random().toString(36).slice(2, 9);

const DEFAULT_PROC = {
  method: "floyd", threshold: 128, strength: 1, brightness: 0, contrast: 0, gamma: 1, sharpen: 0,
  invert: false, auto: true, lpi: 60, angle: 45, shape: "dot",
};
const DEFAULT_TEXT = { style: "modern", font: "segoeui", size_mm: 12 };
const METHODS = [
  ["threshold", "Schwellwert"], ["halftone", "Halftone"], ["floyd", "Floyd-<br>Steinberg"],
  ["jarvis", "Jarvis"], ["stucki", "Stucki"],
];

const S = {
  project: { name: "", width_cm: 20, height_cm: 15, dpi: 300, elements: [] },
  sel: null, styles: [], presets: [], layout: {}, info: null,
  zoom: 1, detail: false, dcx: 0, dcy: 0, showOriginal: false,
  lastProc: { ...DEFAULT_PROC }, lastText: { ...DEFAULT_TEXT },
};
const selEl = () => S.project.elements.find((e) => e.id === S.sel);
const getPath = (o, p) => p.split(".").reduce((a, k) => (a == null ? a : a[k]), o);
const setPath = (o, p, v) => { const ks = p.split("."); const l = ks.pop(); ks.reduce((a, k) => a[k], o)[l] = v; };
const fmtNum = (v) => (Math.abs(v) >= 100 || Number.isInteger(+v) ? String(Math.round(v)) : (+v).toFixed(2).replace(/\.?0+$/, ""));

/* ------------------------------------------------------------------ Toast */
let toastT;
function toast(msg, kind = "") {
  const t = $("#toast");
  t.className = "toast " + kind; t.innerHTML = msg; t.hidden = false;
  clearTimeout(toastT); toastT = setTimeout(() => (t.hidden = true), kind === "err" ? 6000 : 3800);
}

/* ------------------------------------------------------------- Geometrie */
const pxSize = () => {
  const k = S.project.dpi / 2.54;
  return [Math.round(S.project.width_cm * k), Math.round(S.project.height_cm * k)];
};
function fitScale() { // Bildschirm-Pixel pro cm bei Zoom 1
  const st = $("#stage");
  return Math.max(2, Math.min((st.clientWidth - 96) / S.project.width_cm, (st.clientHeight - 96) / S.project.height_cm));
}
const scale = () => (S.detail ? S.project.dpi / 2.54 : fitScale() * S.zoom);

function layoutPaper() {
  const st = $("#stage"), p = $("#paper");
  if (S.detail) { p.style.width = p.style.height = "auto"; return; }
  const k = scale(), w = S.project.width_cm * k, h = S.project.height_cm * k;
  p.style.width = w + "px"; p.style.height = h + "px";
  p.style.left = Math.max(48, (st.clientWidth - w) / 2) + "px";
  p.style.top = Math.max(48, (st.clientHeight - h) / 2) + "px";
}

/* ------------------------------------------------------------- Rendern */
let seq = 0, timer = null, lastURL = null;
const schedule = (d = 90) => { clearTimeout(timer); timer = setTimeout(doRender, d); };

async function doRender() {
  const my = ++seq, st = $("#stage"), p = S.project;
  $("#busy").hidden = false;
  layoutPaper();
  const body = { project: p, preview_original: S.showOriginal && selEl()?.type === "image" ? S.sel : null };
  if (S.detail) {
    const k = p.dpi / 2.54, sw = st.clientWidth, sh = st.clientHeight;
    body.crop = { x_cm: Math.max(0, S.dcx - sw / 2 / k), y_cm: Math.max(0, S.dcy - sh / 2 / k), w_px: sw, h_px: sh };
  } else {
    const pw = p.width_cm * scale(), ph = p.height_cm * scale();
    body.max_px = clamp(Math.round(Math.max(pw, ph) * (window.devicePixelRatio || 1)), 700, 3600);
  }
  try {
    const r = await fetch("/api/render", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (my !== seq) return;
    if (!r.ok) { const j = await r.json().catch(() => ({})); toast(esc(j.detail || "Rendern fehlgeschlagen"), "err"); return; }
    const meta = JSON.parse(r.headers.get("X-Meta"));
    const blob = await r.blob();
    if (my !== seq) return;
    const url = URL.createObjectURL(blob);
    const img = $("#pimg");
    img.onload = () => {
      if (S.detail) { // Ausschnitt mittig platzieren, falls kleiner als Fenster
        const pp = $("#paper");
        pp.style.left = Math.max(0, (st.clientWidth - img.naturalWidth) / 2) + "px";
        pp.style.top = Math.max(0, (st.clientHeight - img.naturalHeight) / 2) + "px";
      }
    };
    img.src = url;
    if (lastURL) URL.revokeObjectURL(lastURL);
    lastURL = url;
    S.layout = Object.fromEntries(meta.layout.map((l) => [l.id, l]));
    S.info = meta.info;
    renderOverlay();
  } catch (e) {
    toast("Backend nicht erreichbar: " + esc(e.message), "err");
  } finally {
    if (my === seq) $("#busy").hidden = true;
  }
}

/* ---------------------------------------------------- Overlay (Auswahl) */
function renderOverlay() {
  const ov = $("#overlay");
  ov.innerHTML = "";
  $("#emptyHint").hidden = S.project.elements.length > 0;
  if (S.detail) return;
  const k = scale();
  for (const el of S.project.elements) {
    const l = S.layout[el.id];
    if (!l || el.hidden) continue;
    const b = document.createElement("div");
    b.className = "box" + (el.id === S.sel ? " sel" : "");
    b.dataset.id = el.id;
    b.style.cssText = `left:${(el.x_cm - l.w_cm / 2) * k}px;top:${(el.y_cm - l.h_cm / 2) * k}px;width:${l.w_cm * k}px;height:${l.h_cm * k}px`;
    b.innerHTML = '<div class="handle"></div>';
    ov.appendChild(b);
  }
}

let drag = null;
$("#overlay").addEventListener("pointerdown", (e) => {
  const box = e.target.closest(".box");
  if (!box) { select(null); return; }
  const el = S.project.elements.find((x) => x.id === box.dataset.id);
  if (!el) return;
  if (S.sel !== el.id) select(el.id);
  const k = scale(), rect = $("#paper").getBoundingClientRect();
  const cx = rect.left + el.x_cm * k, cy = rect.top + el.y_cm * k;
  const live = $(`.box[data-id="${el.id}"]`);
  if (e.target.classList.contains("handle")) {
    const isImg = el.type === "image";
    drag = { mode: "size", el, live, cx, cy, d0: Math.hypot(e.clientX - cx, e.clientY - cy) || 1,
             v0: isImg ? el.w_cm : el.size_mm, w0: live.offsetWidth, h0: live.offsetHeight, k };
  } else {
    drag = { mode: "move", el, live, sx: e.clientX, sy: e.clientY, x0: el.x_cm, y0: el.y_cm, k };
  }
  live.setPointerCapture(e.pointerId);
  e.preventDefault();
});
window.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const { el, live, k } = drag, P = S.project;
  if (drag.mode === "move") {
    let x = drag.x0 + (e.clientX - drag.sx) / k, y = drag.y0 + (e.clientY - drag.sy) / k;
    const gv = $("#gv"), gh = $("#gh"), r = $("#paper"), off = r.offsetLeft, offT = r.offsetTop;
    const sx = Math.abs(x - P.width_cm / 2) < 0.15, sy = Math.abs(y - P.height_cm / 2) < 0.15;
    if (sx) x = P.width_cm / 2;
    if (sy) y = P.height_cm / 2;
    gv.hidden = !sx; gh.hidden = !sy;
    gv.style.left = off + x * k + "px"; gh.style.top = offT + y * k + "px";
    el.x_cm = +x.toFixed(3); el.y_cm = +y.toFixed(3);
    const l = S.layout[el.id];
    live.style.left = (el.x_cm - l.w_cm / 2) * k + "px";
    live.style.top = (el.y_cm - l.h_cm / 2) * k + "px";
  } else {
    const f = Math.hypot(e.clientX - drag.cx, e.clientY - drag.cy) / drag.d0;
    if (el.type === "image") el.w_cm = +clamp(drag.v0 * f, 0.3, 300).toFixed(2);
    else el.size_mm = +clamp(drag.v0 * f, 2, 300).toFixed(1);
    live.style.width = drag.w0 * f + "px"; live.style.height = drag.h0 * f + "px";
    live.style.left = drag.cx - $("#paper").getBoundingClientRect().left - drag.w0 * f / 2 + "px";
    live.style.top = drag.cy - $("#paper").getBoundingClientRect().top - drag.h0 * f / 2 + "px";
  }
  schedule(60);
});
window.addEventListener("pointerup", () => {
  if (!drag) return;
  drag = null; $("#gv").hidden = $("#gh").hidden = true;
  renderInspector();
});

/* ------------------------------------------------------------- Auswahl */
function select(id) {
  S.sel = id;
  renderList(); renderInspector(); renderOverlay();
  $("#btnOriginal").hidden = selEl()?.type !== "image";
}

function renderList() {
  const box = $("#elList");
  if (!S.project.elements.length) { box.innerHTML = '<div class="none">Noch nichts auf der Fläche.</div>'; return; }
  box.innerHTML = [...S.project.elements].reverse().map((el) => {
    const name = el.type === "text" ? (el.text.split("\n")[0] || "(leer)") : el.name || "Bild";
    return `<div class="el-row ${el.id === S.sel ? "sel" : ""}" data-id="${el.id}">
      <span class="ic">${el.type === "text" ? "T" : "▦"}</span><span class="nm">${esc(name)}</span>
      <button class="x" data-del="${el.id}" title="Entfernen">✕</button></div>`;
  }).join("");
}
$("#elList").addEventListener("click", (e) => {
  const d = e.target.closest("[data-del]");
  if (d) { removeEl(d.dataset.del); return; }
  const r = e.target.closest(".el-row");
  if (r) select(r.dataset.id);
});

function removeEl(id) {
  S.project.elements = S.project.elements.filter((e) => e.id !== id);
  if (S.sel === id) S.sel = null;
  select(S.sel); schedule(0);
}

/* ------------------------------------------------------------ Inspektor */
const row = (label, key, min, max, step, val, def, methods) =>
  `<label class="row" ${methods ? `data-methods="${methods}"` : ""}><span>${label}</span>
   <input type="range" data-k="${key}" min="${min}" max="${max}" step="${step}" value="${val}" data-def="${def}">
   <output>${fmtNum(val)}</output></label>`;

function renderInspector() {
  const el = selEl(), box = $("#inspector");
  if (!el) { box.innerHTML = ""; return; }
  box.innerHTML = el.type === "text" ? textInspector(el) : imageInspector(el);
  applyMethodVisibility();
}

function posFields(el) {
  return `<div class="two" style="margin-top:6px">
    <label class="field"><span>Position X (cm)</span><input type="number" step="0.1" data-k="x_cm" value="${fmtNum(el.x_cm)}"></label>
    <label class="field"><span>Position Y (cm)</span><input type="number" step="0.1" data-k="y_cm" value="${fmtNum(el.y_cm)}"></label></div>`;
}

function textInspector(el) {
  const style = S.styles.find((s) => s.id === el.style) || S.styles[0];
  const sample = esc((el.text.split("\n")[0] || "Aa").slice(0, 12));
  return `<section class="card"><h3>Text</h3>
    <div class="field"><textarea data-k="text" spellcheck="false" placeholder="Text eingeben …">${esc(el.text)}</textarea></div>
    <div class="field"><span>Schriftstil</span></div>
    <div class="styles">${S.styles.map((s) => `
      <button class="style ${s.id === el.style ? "on" : ""}" data-style="${s.id}">
        <span class="sample" style="font-family:'lf-${s.fonts[0].id}',serif">${sample}</span><small>${s.label}</small></button>`).join("")}</div>
    <label class="field"><span>Schrift</span><select data-k="font">${(style?.fonts || []).map((f) =>
      `<option value="${f.id}" ${f.id === el.font ? "selected" : ""}>${esc(f.label)}</option>`).join("")}</select></label>
    ${row("Größe (mm)", "size_mm", 3, 150, 0.5, el.size_mm, 12)}
    ${row("Laufweite (mm)", "letter_spacing", -3, 15, 0.1, el.letter_spacing, 0)}
    ${row("Zeilenabstand", "line_spacing", 0.7, 2.5, 0.05, el.line_spacing, 1.1)}
    ${row("Drehung (°)", "rot", -180, 180, 1, el.rot, 0)}
    <div class="seg" style="margin-top:4px">${["left", "center", "right"].map((a, i) =>
      `<button data-align="${a}" class="${el.align === a ? "on" : ""}">${["Links", "Mitte", "Rechts"][i]}</button>`).join("")}</div>
    ${posFields(el)}</section>`;
}

function imageInspector(el) {
  const p = el.proc, W = S.project.width_cm;
  return `<section class="card"><h3>Umwandlung · Schwarz/Weiß</h3>
    <div class="methods">${METHODS.map(([id, l]) => `<button class="method ${p.method === id ? "on" : ""}" data-method="${id}">${l}</button>`).join("")}</div>
    ${row("Schwelle", "proc.threshold", 0, 255, 1, p.threshold, 128, "threshold floyd jarvis stucki")}
    ${row("Stärke", "proc.strength", 0.3, 1, 0.05, p.strength, 1, "floyd jarvis stucki")}
    ${row("Raster (lpi)", "proc.lpi", 15, 150, 1, p.lpi, 60, "halftone")}
    ${row("Winkel (°)", "proc.angle", 0, 90, 1, p.angle, 45, "halftone")}
    <label class="row" data-methods="halftone"><span>Form</span>
      <select data-k="proc.shape" style="grid-column: 2 / 4">${[["dot", "Punkt"], ["line", "Linie"], ["diamond", "Raute"]].map(([v, l]) =>
        `<option value="${v}" ${p.shape === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <div class="sub"><h3>Bild verbessern</h3>
      <div class="checks">
        <label class="chk"><input type="checkbox" data-k="proc.auto" ${p.auto ? "checked" : ""}> Auto-Optimierung</label>
        <label class="chk"><input type="checkbox" data-k="proc.invert" ${p.invert ? "checked" : ""}> Invertieren</label></div>
      ${row("Helligkeit", "proc.brightness", -100, 100, 1, p.brightness, 0)}
      ${row("Kontrast", "proc.contrast", -100, 100, 1, p.contrast, 0)}
      ${row("Gamma", "proc.gamma", 0.3, 3, 0.05, p.gamma, 1)}
      ${row("Schärfe", "proc.sharpen", 0, 100, 1, p.sharpen, 0)}
      <button class="mini" data-act="reset" style="margin-top:4px">Anpassungen zurücksetzen</button></div>
    <div class="sub"><h3>Größe &amp; Lage</h3>
      ${row("Breite (cm)", "w_cm", 0.5, Math.max(W * 1.5, 5), 0.1, el.w_cm, el.w_cm)}
      ${row("Drehung (°)", "rot", -180, 180, 1, el.rot, 0)}
      ${posFields(el)}</div></section>`;
}

function applyMethodVisibility() {
  const el = selEl();
  if (!el || el.type !== "image") return;
  document.querySelectorAll("#inspector [data-methods]").forEach((n) => {
    n.hidden = !n.dataset.methods.split(" ").includes(el.proc.method);
  });
}

const insp = $("#inspector");
insp.addEventListener("input", (e) => {
  const t = e.target, k = t.dataset.k, el = selEl();
  if (!k || !el) return;
  let v = t.type === "checkbox" ? t.checked : t.type === "range" || t.type === "number" ? parseFloat(t.value) : t.value;
  if (typeof v === "number" && isNaN(v)) return;
  setPath(el, k, v);
  const out = t.nextElementSibling;
  if (out && out.tagName === "OUTPUT") out.value = fmtNum(v);
  if (k.startsWith("proc.")) S.lastProc = { ...el.proc };
  if (k === "text") { renderList(); document.querySelectorAll(".style .sample").forEach((s) => (s.textContent = (el.text.split("\n")[0] || "Aa").slice(0, 12))); }
  if (k === "font" || k === "size_mm") S.lastText = { style: el.style, font: el.font, size_mm: el.size_mm };
  schedule(60);
  if (k === "x_cm" || k === "y_cm" || k === "w_cm") renderOverlay();
});
insp.addEventListener("click", (e) => {
  const el = selEl(); if (!el) return;
  const m = e.target.closest("[data-method]"), st = e.target.closest("[data-style]"),
        al = e.target.closest("[data-align]"), ac = e.target.closest("[data-act]");
  if (m) { el.proc.method = m.dataset.method; S.lastProc = { ...el.proc }; renderInspector(); schedule(0); }
  if (st) {
    const s = S.styles.find((x) => x.id === st.dataset.style);
    el.style = s.id; el.font = s.fonts[0].id; S.lastText = { style: el.style, font: el.font, size_mm: el.size_mm };
    renderInspector(); schedule(0);
  }
  if (al) { el.align = al.dataset.align; renderInspector(); schedule(0); }
  if (ac && ac.dataset.act === "reset") {
    Object.assign(el.proc, { brightness: 0, contrast: 0, gamma: 1, sharpen: 0, invert: false, auto: true });
    S.lastProc = { ...el.proc }; renderInspector(); schedule(0);
  }
});
insp.addEventListener("dblclick", (e) => { // Doppelklick auf Regler = Standardwert
  const t = e.target;
  if (t.type === "range" && t.dataset.def !== undefined) {
    t.value = t.dataset.def; t.dispatchEvent(new Event("input", { bubbles: true }));
  }
});

/* --------------------------------------------------------------- Format */
function syncFormat() {
  const P = S.project, [w, h] = pxSize();
  if (document.activeElement !== $("#fW")) $("#fW").value = fmtNum(P.width_cm);
  if (document.activeElement !== $("#fH")) $("#fH").value = fmtNum(P.height_cm);
  document.querySelectorAll("#dpiSeg button").forEach((b) => b.classList.toggle("on", +b.dataset.dpi === P.dpi));
  const big = w * h > 120e6;
  $("#pxInfo").innerHTML = `<b>${w.toLocaleString("de-DE")} × ${h.toLocaleString("de-DE")} px</b> bei ${P.dpi} dpi${big ? " · ⚠ sehr groß, Export dauert länger" : ""}`;
  $("#fmtInfo").innerHTML = `<b>${fmtNum(P.width_cm)} × ${fmtNum(P.height_cm)} cm</b> · ${P.dpi} dpi · ${w.toLocaleString("de-DE")} × ${h.toLocaleString("de-DE")} px`;
  renderPresets();
}
const onFormat = () => {
  const P = S.project;
  P.width_cm = clamp(parseFloat($("#fW").value) || P.width_cm, 0.5, 200);
  P.height_cm = clamp(parseFloat($("#fH").value) || P.height_cm, 0.5, 200);
  syncFormat(); schedule(120);
};
$("#fW").addEventListener("input", onFormat);
$("#fH").addEventListener("input", onFormat);
$("#fW").addEventListener("blur", syncFormat);
$("#fH").addEventListener("blur", syncFormat);
$("#dpiSeg").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  S.project.dpi = +b.dataset.dpi; syncFormat(); schedule(0);
});
$("#projName").addEventListener("input", (e) => (S.project.name = e.target.value));

/* -------------------------------------------------------------- Presets */
async function loadPresets() {
  S.presets = await (await fetch("/api/presets")).json();
  renderPresets();
}
function renderPresets() {
  const P = S.project, box = $("#presetList");
  if (!S.presets.length) { box.innerHTML = '<div class="empty-presets">Noch keine Formate. Größe &amp; Parameter einstellen, dann „+ Speichern“.</div>'; return; }
  box.innerHTML = S.presets.map((p) => {
    const d = p.data, on = d.width_cm === P.width_cm && d.height_cm === P.height_cm && d.dpi === P.dpi;
    return `<button class="preset ${on ? "active" : ""}" data-name="${esc(p.name)}"><b>${esc(p.name)}</b>
      <small>${fmtNum(d.width_cm)} × ${fmtNum(d.height_cm)} cm · ${d.dpi} dpi${d.proc ? " · " + (METHODS.find((m) => m[0] === d.proc.method)?.[1] || "").replace("<br>", "") : ""}</small>
      <span class="del" data-del="${esc(p.name)}" title="Format löschen">✕</span></button>`;
  }).join("");
}
$("#presetList").addEventListener("click", async (e) => {
  const d = e.target.closest("[data-del]");
  if (d) {
    if (confirm(`Format „${d.dataset.del}“ löschen?`)) {
      await fetch("/api/presets/" + encodeURIComponent(d.dataset.del), { method: "DELETE" });
      loadPresets();
    }
    return;
  }
  const b = e.target.closest(".preset"); if (!b) return;
  const p = S.presets.find((x) => x.name === b.dataset.name), P = S.project;
  Object.assign(P, { width_cm: p.data.width_cm, height_cm: p.data.height_cm, dpi: p.data.dpi });
  if (p.data.proc) S.lastProc = { ...DEFAULT_PROC, ...p.data.proc };
  if (p.data.text) S.lastText = { ...DEFAULT_TEXT, ...p.data.text };
  if (!P.name) { P.name = p.name; $("#projName").value = p.name; }
  syncFormat(); schedule(0);
  toast(`Format <b>${esc(p.name)}</b> geladen – neue Bilder nutzen die gespeicherten Parameter.`, "ok");
});
$("#btnSavePreset").addEventListener("click", () => {
  $("#presetName").value = S.project.name || "";
  $("#modal").hidden = false; $("#presetName").focus();
});
const closeModal = () => ($("#modal").hidden = true);
$("#mCancel").addEventListener("click", closeModal);
async function savePreset() {
  const name = $("#presetName").value.trim(); if (!name) return;
  const P = S.project;
  await fetch("/api/presets/" + encodeURIComponent(name), { method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ data: { width_cm: P.width_cm, height_cm: P.height_cm, dpi: P.dpi, proc: S.lastProc, text: S.lastText } }) });
  closeModal(); await loadPresets(); toast(`Format <b>${esc(name)}</b> gespeichert.`, "ok");
}
$("#mOk").addEventListener("click", savePreset);
$("#presetName").addEventListener("keydown", (e) => { if (e.key === "Enter") savePreset(); if (e.key === "Escape") closeModal(); });

/* ------------------------------------------------------------- Elemente */
function addText() {
  const P = S.project, t = S.lastText;
  const el = { id: uid(), type: "text", text: "Text", style: t.style, font: t.font, size_mm: t.size_mm,
    x_cm: P.width_cm / 2, y_cm: P.height_cm / 2, rot: 0, align: "center", letter_spacing: 0, line_spacing: 1.1 };
  P.elements.push(el); select(el.id); schedule(0);
  setTimeout(() => { const ta = document.querySelector('#inspector textarea'); ta && (ta.focus(), ta.select()); }, 30);
}
$("#btnAddText").addEventListener("click", addText);
$("#btnAddImage").addEventListener("click", () => $("#fileIn").click());
$("#fileIn").addEventListener("change", (e) => { handleFiles(e.target.files); e.target.value = ""; });

async function handleFiles(files) {
  for (const f of files) {
    if (!f.type.startsWith("image/") && !/\.(tiff?|png|jpe?g|webp|bmp|gif)$/i.test(f.name)) {
      toast(`„${esc(f.name)}“ ist kein unterstütztes Bild (PNG, JPG, TIFF, WebP, BMP, GIF).`, "err"); continue;
    }
    $("#busy").hidden = false;
    const fd = new FormData(); fd.append("file", f);
    const r = await fetch("/api/upload", { method: "POST", body: fd });
    if (!r.ok) { const j = await r.json().catch(() => ({})); toast(esc(j.detail || "Upload fehlgeschlagen"), "err"); $("#busy").hidden = true; continue; }
    const m = await r.json(), P = S.project, asp = m.height / m.width;
    const w = +Math.min(P.width_cm * 0.7, (P.height_cm * 0.7) / asp).toFixed(1);
    const el = { id: uid(), type: "image", image_id: m.image_id, name: m.name, x_cm: P.width_cm / 2, y_cm: P.height_cm / 2,
      w_cm: w, rot: 0, proc: { ...S.lastProc } };
    P.elements.push(el); select(el.id); schedule(0);
  }
}

/* ------------------------------------------------------- Drag & Drop */
let dragDepth = 0;
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
window.addEventListener("dragenter", (e) => { if (hasFiles(e)) { dragDepth++; $("#drop").classList.add("show"); } });
window.addEventListener("dragleave", (e) => { if (hasFiles(e) && --dragDepth <= 0) { dragDepth = 0; $("#drop").classList.remove("show"); } });
window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener("drop", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault(); dragDepth = 0; $("#drop").classList.remove("show");
  handleFiles(e.dataTransfer.files);
});

/* ------------------------------------------------- Ansicht / Werkzeuge */
$("#zIn").addEventListener("click", () => { S.zoom = clamp(S.zoom * 1.25, 0.3, 4); layoutPaper(); schedule(150); renderOverlay(); });
$("#zOut").addEventListener("click", () => { S.zoom = clamp(S.zoom / 1.25, 0.3, 4); layoutPaper(); schedule(150); renderOverlay(); });
$("#zFit").addEventListener("click", () => { S.zoom = 1; layoutPaper(); schedule(150); renderOverlay(); });
$("#stage").addEventListener("wheel", (e) => {
  if (!e.ctrlKey || S.detail) return;
  e.preventDefault();
  S.zoom = clamp(S.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1), 0.3, 4); layoutPaper(); schedule(150); renderOverlay();
}, { passive: false });

$("#btnDetail").addEventListener("click", () => {
  S.detail = !S.detail;
  const el = selEl();
  S.dcx = el ? el.x_cm : S.project.width_cm / 2; S.dcy = el ? el.y_cm : S.project.height_cm / 2;
  $("#stage").classList.toggle("detail", S.detail);
  $("#btnDetail").classList.toggle("on", S.detail);
  $("#detailNote").hidden = !S.detail;
  $("#stage").scrollTo(0, 0);
  layoutPaper(); renderOverlay(); schedule(0);
});
let pan = null;
$("#pimg").addEventListener("pointerdown", (e) => {
  if (!S.detail) return;
  pan = { x: e.clientX, y: e.clientY }; $("#pimg").setPointerCapture(e.pointerId); e.preventDefault();
});
$("#pimg").addEventListener("pointermove", (e) => {
  if (pan) $("#pimg").style.transform = `translate(${e.clientX - pan.x}px,${e.clientY - pan.y}px)`;
});
$("#pimg").addEventListener("pointerup", (e) => {
  if (!pan) return;
  const k = S.project.dpi / 2.54, P = S.project;
  S.dcx = clamp(S.dcx - (e.clientX - pan.x) / k, 0, P.width_cm);
  S.dcy = clamp(S.dcy - (e.clientY - pan.y) / k, 0, P.height_cm);
  pan = null; $("#pimg").style.transform = ""; schedule(0);
});

const orig = $("#btnOriginal");
const setOrig = (v) => { if (S.showOriginal !== v) { S.showOriginal = v; orig.classList.toggle("on", v); schedule(0); } };
orig.addEventListener("pointerdown", () => setOrig(true));
orig.addEventListener("pointerup", () => setOrig(false));
orig.addEventListener("pointerleave", () => setOrig(false));

new ResizeObserver(() => { layoutPaper(); renderOverlay(); schedule(200); }).observe($("#stage"));

/* --------------------------------------------------------------- Export */
$("#btnSave").addEventListener("click", (e) => { e.stopPropagation(); $("#saveMenu").hidden = !$("#saveMenu").hidden; });
document.addEventListener("click", () => ($("#saveMenu").hidden = true));
$("#saveMenu").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) doExport(b.dataset.fmt); });

async function doExport(fmt = "png") {
  const P = S.project, ext = fmt === "png" ? "png" : "tif";
  const base = (P.name || "Gravur").replace(/[\\/:*?"<>|]/g, "_");
  let path = "";
  if (window.laserforge?.saveDialog) {
    path = await window.laserforge.saveDialog({ defaultName: `${base}_${P.dpi}dpi.${ext}`, ext });
    if (!path) return;
  }
  $("#busy").hidden = false;
  try {
    const r = await fetch("/api/export", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ project: P, path, format: fmt }) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || "Export fehlgeschlagen");
    toast(`<b>Gespeichert:</b> ${esc(j.path)}<br>${j.width_px.toLocaleString("de-DE")} × ${j.height_px.toLocaleString("de-DE")} px · ${(j.bytes / 1024).toFixed(0)} KB`, "ok");
  } catch (e) { toast(esc(e.message), "err"); }
  $("#busy").hidden = true;
}

/* ------------------------------------------------- KI: Higgsfield & Co. */
const ASPECTS = ["1:1", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "16:9", "9:16", "21:9"];
$("#genAspect").innerHTML += ASPECTS.map((a) => `<option>${a}</option>`).join("");
const usd = (v) => (v == null ? "–" : "$" + (+v).toFixed(v < 1 ? 3 : 2));
let provider = null;

async function loadProviders() {
  provider = (await (await fetch("/api/providers")).json()).higgsfield;
  const u = provider.usage, row = $("#crHf");
  row.classList.remove("warn", "bad");
  let pct = 0, txt = usd(u.month_usd);
  if (u.budget_usd) {
    pct = clamp((u.month_usd / u.budget_usd) * 100, 0, 100);
    txt = `${usd(u.month_usd)} / $${u.budget_usd}`;
    if (pct >= 100) row.classList.add("bad"); else if (pct >= 80) row.classList.add("warn");
  }
  row.querySelector("b").style.width = pct + "%";
  row.querySelector("small").textContent = provider.configured ? txt : "kein Zugang";
  row.title = `Higgsfield: geschätzter Verbrauch (lokal mitgezählt)\nHeute: ${usd(u.today_usd)} · ${u.today_images} Bilder\n` +
    `Monat: ${usd(u.month_usd)} · ${u.month_images} Bilder` + (u.budget_usd ? `\nRest im Budget: ${usd(u.remaining_usd)}` : "\nKein Budget gesetzt (Einstellungen)");
  return provider;
}

/* Einstellungen */
async function openSettings() {
  const p = await loadProviders();
  $("#setMode").value = p.mode; $("#setPay").value = p.pay || ""; showMode();
  $("#setState").innerHTML = p.configured ? (p.mode === "mcp" ? "✔ Angemeldet" : "✔ Zugang gespeichert (Secret wird nie angezeigt)") : "Noch kein Zugang eingerichtet.";
  $("#setKeyId").value = ""; $("#setKeySecret").value = "";
  $("#setKeyId").placeholder = p.configured ? "•••• gespeichert – nur zum Ersetzen ausfüllen" : "";
  $("#setBudget").value = p.usage.budget_usd || ""; $("#setRes").value = p.resolution; $("#setModel").value = p.model;
  $("#setModal").hidden = false;
}
function showMode() {
  const m = $("#setMode").value === "mcp";
  $("#setApiBox").hidden = m; $("#setMcpBox").hidden = !m; $("#setModel").parentElement.hidden = m;
}
$("#setMode").addEventListener("change", showMode);
$("#setLogin").addEventListener("click", async () => {
  const b = $("#setLogin"); b.disabled = true; b.textContent = "Warte auf Anmeldung im Browser …";
  try {
    const r = await fetch("/api/providers/higgsfield/mcp/login", { method: "POST" });
    const j = await r.json(); if (!r.ok) throw new Error(j.detail);
    toast("Bei Higgsfield angemeldet.", "ok"); await openSettings();
  } catch (e) { toast(esc(e.message || e), "err"); }
  b.disabled = false; b.textContent = "Bei Higgsfield anmelden";
});
$("#btnSettings").addEventListener("click", openSettings);
$("#setClose").addEventListener("click", () => ($("#setModal").hidden = true));
$("#setSave").addEventListener("click", async () => {
  const kid = $("#setKeyId").value.trim(), sec = $("#setKeySecret").value.trim();
  const J = { "Content-Type": "application/json" };
  try {
    if (kid || sec) {
      const r = await fetch("/api/providers/higgsfield/keys", { method: "PUT", headers: J, body: JSON.stringify({ key_id: kid, key_secret: sec }) });
      if (!r.ok) throw new Error((await r.json()).detail);
    }
    const r2 = await fetch("/api/providers/higgsfield/settings", { method: "PUT", headers: J,
      body: JSON.stringify({ budget_usd: parseFloat($("#setBudget").value) || 0, resolution: $("#setRes").value, model: $("#setModel").value,
        mode: $("#setMode").value, pay: $("#setPay").value }) });
    if (!r2.ok) throw new Error((await r2.json()).detail);
    $("#setModal").hidden = true; await loadProviders(); toast("Einstellungen gespeichert.", "ok");
  } catch (e) { toast(esc(e.message || e), "err"); }
});
$("#setRemove").addEventListener("click", async () => {
  if (!confirm("Higgsfield-Zugang aus dem Windows-Tresor entfernen?")) return;
  await fetch("/api/providers/higgsfield/keys", { method: "DELETE" });
  await fetch("/api/providers/higgsfield/mcp", { method: "DELETE" });
  $("#setModal").hidden = true; loadProviders(); toast("Zugang entfernt.");
});

/* Generieren */
const genBody = (extra = {}) => ({
  prompt: $("#genPrompt").value, num_images: +$("#genN").value, aspect_ratio: $("#genAspect").value || null,
  width_cm: S.project.width_cm, height_cm: S.project.height_cm, engraving_hint: $("#genHint").checked, ...extra,
});
async function estimateGen() {
  if (!$("#genPrompt").value.trim()) { $("#genEst").textContent = "Prompt eingeben, dann Kosten schätzen."; return; }
  $("#genEst").textContent = "schätze …";
  const r = await fetch("/api/generate/higgsfield", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(genBody({ estimate_only: true })) });
  const j = await r.json();
  $("#genEst").innerHTML = r.ok
    ? (j.credits != null ? `Geschätzte Kosten: <b>${j.credits} Credits</b> für ${$("#genN").value} Bild(er) · ${j.aspect_ratio}` : j.usd != null ? `Geschätzte Kosten: <b>${usd(j.usd)}</b> für ${$("#genN").value} Bild(er) · ${j.aspect_ratio}` : "Keine Kostenschätzung verfügbar für dieses Modell.")
    : esc(j.detail || "Fehler");
}
async function openGen() {
  const p = await loadProviders();
  if (!p.configured) { toast("Erst den Higgsfield-Zugang unter ⚙ Einstellungen eintragen.", "err"); openSettings(); return; }
  $("#genResults").hidden = true; $("#genResults").innerHTML = ""; $("#genEst").textContent = "";
  $("#genModal").hidden = false; $("#genPrompt").focus();
}
$("#btnGen").addEventListener("click", openGen);
$("#genClose").addEventListener("click", () => ($("#genModal").hidden = true));
$("#genEstBtn").addEventListener("click", estimateGen);
$("#genGo").addEventListener("click", async () => {
  if (!$("#genPrompt").value.trim()) { $("#genEst").textContent = "Bitte zuerst einen Prompt eingeben."; return; }
  const go = $("#genGo"); go.disabled = true; go.textContent = "Generiere … (bis ca. 1 Min.)";
  $("#genEst").textContent = "";
  try {
    const r = await fetch("/api/generate/higgsfield", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(genBody()) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || "Generierung fehlgeschlagen");
    const box = $("#genResults");
    box.innerHTML = j.images.map((im, i) => `<figure data-i="${i}"><img src="/api/imagefile/${im.image_id}" alt=""><figcaption>In Projekt einfügen</figcaption></figure>`).join("");
    box.hidden = false;
    box.onclick = (e) => {
      const f = e.target.closest("figure"); if (!f) return;
      addGenerated(j.images[+f.dataset.i]); toast("Bild eingefügt – du kannst weitere wählen.", "ok");
    };
    $("#genEst").innerHTML = `Fertig · ${j.usd != null ? `ca. <b>${usd(j.usd)}</b>` : "Credits"} verbraucht. Klicke ein Bild, um es einzufügen.`;
    loadProviders();
  } catch (e) { $("#genEst").innerHTML = `<span style="color:#ffb0b0">${esc(e.message)}</span>`; }
  go.disabled = false; go.textContent = "Generieren";
});
function addGenerated(m) {
  const P = S.project, asp = m.height / m.width;
  const w = +Math.min(P.width_cm * 0.7, (P.height_cm * 0.7) / asp).toFixed(1);
  const el = { id: uid(), type: "image", image_id: m.image_id, name: m.name, x_cm: P.width_cm / 2, y_cm: P.height_cm / 2,
    w_cm: w, rot: 0, proc: { ...S.lastProc } };
  P.elements.push(el); select(el.id); schedule(0);
}

/* ------------------------------------------------------------ Tastatur */
window.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); doExport("png"); return; }
  if (typing) return;
  const el = selEl(); if (!el) return;
  if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); removeEl(el.id); }
  else if (e.key === "Escape") select(null);
  else if (e.key.startsWith("Arrow")) {
    e.preventDefault();
    const d = e.shiftKey ? 1 : 0.1;
    if (e.key === "ArrowLeft") el.x_cm -= d; if (e.key === "ArrowRight") el.x_cm += d;
    if (e.key === "ArrowUp") el.y_cm -= d; if (e.key === "ArrowDown") el.y_cm += d;
    renderOverlay(); schedule(60);
  }
});

/* ---------------------------------------------------------------- Start */
async function init() {
  S.styles = await (await fetch("/api/fonts")).json();
  await Promise.all(S.styles.flatMap((s) => s.fonts).map(async (f) => {
    try { const ff = new FontFace("lf-" + f.id, `url(/api/fontfile/${f.id})`); document.fonts.add(await ff.load()); } catch (_) {}
  }));
  if (!S.styles.some((s) => s.fonts.some((f) => f.id === DEFAULT_TEXT.font)) && S.styles[0]) {
    Object.assign(S.lastText, { style: S.styles[0].id, font: S.styles[0].fonts[0].id });
  }
  syncFormat(); renderList(); renderOverlay();
  await loadPresets();
  loadProviders();
  layoutPaper(); schedule(0);
}
init();
window.__S = S; // zum Debuggen
