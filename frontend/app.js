// Spotter web client: Voice, Manual and You (individual plan).
// Runs on this computer at http://localhost:8000 (browsers allow the microphone on localhost).
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  user: null,
  users: [],
  exercises: [],
  health: null,
  view: "voice",
  sessions: {},   // `${userId}:${mode}` -> {id, at}
  plans: {},      // exercise_id -> latest PlanSuggestion for current user
  lastPlan: {},   // view -> plan shown in the side panel
  newUnit: "kg",
};

// The full 1-10 effort scale. Halves from 6 up, because that is where lifters (and the voice parser:
// "easy" 6.5, "moderate" 7.5, "hard" 8.5, "a grind" 9.5) tell sets apart.
const RPE_OPTIONS = [1, 2, 3, 4, 5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5, 10];
const RPE_HELP = {
  1: "Barely any effort", 2: "Very light", 3: "Light, warm-up pace", 4: "Light, many reps left",
  5: "Comfortable, 5+ reps left", 6: "Easy, 4 reps left", 6.5: "Easy, 3–4 reps left", 7: "Moderate, 3 reps left",
  7.5: "Solid, 2–3 reps left", 8: "2 reps left", 8.5: "Hard, 1–2 reps left",
  9: "1 rep left", 9.5: "A grind, maybe 1 left", 10: "Nothing left",
};
const SESSION_GAP_MS = 3 * 60 * 60 * 1000; // start a new workout after 3 hours without a logged set
const CELLS = 28;

// ---------- helpers ----------

async function api(path, opts = {}) {
  const init = { ...opts, headers: {} };
  if (opts.json !== undefined) {
    init.method = init.method || "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.json);
  }
  const res = await fetch(path, init);
  if (!res.ok) {
    let msg = `${res.status}`;
    try { msg = (await res.json()).detail || msg; } catch { /* not json */ }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json();
}

const store = {
  get(k, fallback = null) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : fallback; } catch { return fallback; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (id) => `<svg class="icon"><use href="#i-${id}"/></svg>`;
const fmtNum = (n) => (n == null ? "" : Number(n).toString());
const unit = () => state.user?.unit || "kg";
const fmtWeight = (w, u = unit()) => (w == null ? "BW" : `${fmtNum(w)} ${u}`);
// Server times are UTC; SQLite may hand them back without a zone, so add one if missing.
const toDate = (iso) => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
const hhmm = (iso) => toDate(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
const exName = (id, fallback) => state.exercises.find((e) => e.id === id)?.name || fallback || "Unmatched";
const initials = (name) => name.split(/[\s-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");

function cells(filled, total = CELLS) {
  const n = Math.max(0, Math.min(total, Math.round(filled)));
  return `<span class="on">${"▮".repeat(n)}</span><span class="off">${"▮".repeat(total - n)}</span>`;
}

function notice(msg, action) {
  const el = document.createElement("div");
  el.className = "notice";
  el.innerHTML = `<span>${esc(msg)}</span>`;
  if (action) {
    const b = document.createElement("button");
    b.className = "btn btn-secondary btn-sm";
    b.textContent = action.label;
    b.onclick = () => { el.remove(); action.run(); };
    el.append(b);
  }
  $("#notices").append(el);
  setTimeout(() => el.remove(), action ? 6000 : 2600);
}

// ---------- users ----------

function renderUser() {
  $$("[data-user-name]").forEach((el) => (el.textContent = state.user ? state.user.name : "Who's lifting?"));
  $$("[data-avatar]").forEach((el) => (el.textContent = state.user ? state.user.name.slice(0, 1).toUpperCase() : "?"));
  $$("[data-unit]").forEach((el) => (el.textContent = `(${unit()})`));
  $$("[data-weight]").forEach((el) => (el.dataset.step = unit() === "lb" ? "5" : "2.5"));
}

// Opens the lifter list.
async function openUserSheet() {
  state.users = await api("/api/users");
  const list = $("#user-list");
  list.innerHTML = state.users.length ? "" : '<p class="side-empty">No lifters yet. Add yourself below.</p>';
  for (const u of state.users) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("aria-current", String(u.id === state.user?.id));
    b.innerHTML = `<span class="lifter-mark">${esc(u.name.slice(0, 1).toUpperCase())}</span><span>${esc(u.name)}</span><span class="unit">${esc(u.unit)}</span>`;
    b.onclick = () => pickUser(u);
    list.append(b);
  }
  if (!$("#user-sheet").open) $("#user-sheet").showModal();
  if (!state.users.length) $("#user-form").elements.name.focus();
}

function pickUser(u) {
  selectUser(u);
  $("#user-sheet").close();
}

function selectUser(u) {
  state.user = u;
  state.plans = {};
  state.lastPlan = {};
  store.set("spotter.user", u);
  renderUser();
  refresh();
}

$$("[data-open-users]").forEach((b) => b.addEventListener("click", openUserSheet));
$$("[data-unit-opt]").forEach((b) => b.addEventListener("click", () => {
  state.newUnit = b.dataset.unitOpt;
  $$("[data-unit-opt]").forEach((x) => {
    x.classList.toggle("is-active", x === b);
    x.setAttribute("aria-checked", String(x === b));
  });
}));
$("#user-form").addEventListener("submit", async (e) => {
  if (e.submitter?.value === "close") { if (!state.user) e.preventDefault(); return; }
  e.preventDefault();
  const f = e.target.elements;
  const name = f.name.value.trim();
  if (!name) return f.name.focus();
  try {
    const u = await api("/api/users", { json: { name, unit: state.newUnit } });
    f.name.value = "";
    selectUser(u);
    $("#user-sheet").close();
  } catch (err) {
    notice(err.message);
  }
});
// Enter in the name box would otherwise "click" the first submit button in the form, which is the close button.
$("#user-form").elements.name.addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  e.preventDefault();
  $("#user-form").requestSubmit($('#user-form button[value="add"]'));
});
$("#user-sheet").addEventListener("cancel", (e) => { if (!state.user) e.preventDefault(); });

function requireUser() {
  if (state.user) return true;
  openUserSheet();
  return false;
}

async function sessionId(mode) {
  const key = `${state.user.id}:${mode}`;
  const s = state.sessions[key];
  if (s && Date.now() - s.at < SESSION_GAP_MS) { s.at = Date.now(); return s.id; }
  const created = await api("/api/sessions", { json: { user_id: state.user.id, mode } });
  state.sessions[key] = { id: created.id, at: Date.now() };
  store.set("spotter.sessions", state.sessions);
  return created.id;
}

// ---------- shared widgets ----------

function fillExerciseSelect(select, selectedId, spoken) {
  select.innerHTML = "";
  if (!selectedId) {
    const o = new Option(spoken ? `“${spoken}” — pick or add lift` : "Pick a lift", "");
    o.disabled = true; o.selected = true;
    select.append(o);
  }
  const custom = state.exercises.filter((e) => e.custom);
  const core = state.exercises.filter((e) => !e.custom);
  if (custom.length) {
    const cg = document.createElement("optgroup");
    cg.label = "Custom lifts";
    for (const e of custom) cg.append(new Option(e.name, e.id, false, e.id === selectedId));
    const bg = document.createElement("optgroup");
    bg.label = "Core lifts";
    for (const e of core) bg.append(new Option(e.name, e.id, false, e.id === selectedId));
    select.append(cg, bg);
  } else {
    for (const e of core) select.append(new Option(e.name, e.id, false, e.id === selectedId));
  }
}

function buildRpe(seg) {
  seg.innerHTML = RPE_OPTIONS.map((v) =>
    `<button type="button" class="seg-control-btn" role="radio" aria-checked="false" data-value="${v}">${v}</button>`).join("");
  $$("button", seg).forEach((b) => (b.onclick = () => setRpe(seg, seg.dataset.value == b.dataset.value ? null : b.dataset.value)));
}

function setRpe(seg, v) {
  seg.dataset.value = v ?? "";
  $$("button", seg).forEach((b) => {
    const on = v != null && b.dataset.value == v;
    b.classList.toggle("is-active", on);
    b.setAttribute("aria-checked", String(on));
  });
  const help = $("[data-rpe-help]", seg.closest(".field"));
  if (help) help.textContent = v != null ? [`RPE ${v}`, RPE_HELP[v]].filter(Boolean).join(" · ") : "Optional. How hard was the last set?";
}

const getRpe = (seg) => (seg.dataset.value ? Number(seg.dataset.value) : null);

// ---------- set by set ----------
// Optional: when the sets did not all hit the same reps (e.g. 5, 5, 5, 4), the lifter opens this and
// fixes the short ones. Boxes the lifter has not touched follow the Reps field.

function renderSetReps(form) {
  const box = $("[data-set-reps]", form);
  if (box.hidden) return;
  const f = form.elements;
  const n = Math.min(20, Math.max(1, Number(f.sets.value) || 1));
  const target = Number(f.reps.value) || 1;
  const old = $$("input", box);
  box.innerHTML = Array.from({ length: n }, (_, i) => {
    const kept = old[i]?.dataset.edited ? old[i].value : target;
    const edited = old[i]?.dataset.edited ? " data-edited=\"1\"" : "";
    return `<label class="set-rep"><span>Set ${i + 1}</span>
      <input class="field-input mono" type="number" inputmode="numeric" min="0" max="100" value="${esc(kept)}"${edited} aria-label="Reps in set ${i + 1}"></label>`;
  }).join("");
}

function openSetReps(form, open) {
  const box = $("[data-set-reps]", form);
  box.hidden = !open;
  if (!open) box.innerHTML = "";
  $("[data-set-toggle]", form).textContent = open ? "All sets the same" : "Reps differed between sets?";
  renderSetReps(form);
}

// Reps per set, or null when the editor is closed or every set matches the Reps field.
function getSetReps(form) {
  const box = $("[data-set-reps]", form);
  if (box.hidden) return null;
  const reps = $$("input", box).map((i) => Math.max(0, Math.min(100, Math.round(Number(i.value) || 0))));
  const target = Number(form.elements.reps.value);
  return reps.every((r) => r === target) ? null : reps;
}

for (const form of [$("#confirm"), $("#manual")]) {
  $("[data-set-toggle]", form).addEventListener("click", () => openSetReps(form, $("[data-set-reps]", form).hidden));
  form.addEventListener("input", (e) => {
    if (e.target.closest("[data-set-reps]")) e.target.dataset.edited = "1";
    else if (e.target.name === "sets" || e.target.name === "reps") renderSetReps(form);
  });
}

const setsText = (s) => (s.set_reps?.length ? s.set_reps.join("/") : `${s.sets} × ${s.reps}`);

// ---------- plate calculator ----------

// Standard Olympic bar and the plates most gyms have, heaviest first.
const BAR = { kg: 20, lb: 45 };
const PLATES = { kg: [25, 20, 15, 10, 5, 2.5, 1.25], lb: [45, 35, 25, 10, 5, 2.5] };

const isBarbell = (exId) => state.exercises.find((e) => e.id === exId)?.equipment === "barbell";

// Plates to load on each side of the bar, heaviest first. Works in hundredths so 1.25 adds up exactly.
// Returns null when the weight is below the bar; `rest` is what the plates cannot make (per side).
function platesPerSide(weight, u) {
  const bar = BAR[u] ?? BAR.kg;
  if (weight == null || weight < bar) return null;
  let left = Math.round(((weight - bar) / 2) * 100);
  const plates = [];
  for (const p of PLATES[u] ?? PLATES.kg) {
    const step = Math.round(p * 100);
    while (left >= step) { plates.push(p); left -= step; }
  }
  return { bar, plates, rest: left / 100 };
}

// "Per side: 25 · 5 · 1.25" as plate chips, for barbell lifts only. Empty string otherwise.
function plateLine(exId, weight, u) {
  if (!isBarbell(exId)) return "";
  const r = platesPerSide(weight, u);
  if (!r) return "";
  const chips = r.plates.length
    ? r.plates.map((p) => `<span class="plate" data-size="${PLATES[u]?.indexOf(p) ?? 0}">${fmtNum(p)}</span>`).join("")
    : '<span class="plates-empty">empty bar</span>';
  const rest = r.rest ? `<span class="plates-rest">+${fmtNum(r.rest)} ${esc(u)} each side not possible</span>` : "";
  return `<span class="plates" title="${fmtNum(r.bar)} ${esc(u)} bar">
    <span class="plates-label">Per side</span>${chips}${rest}</span>`;
}

// Tag for how a plan was made: the rule that fired, or "your pick" when the lifter chose an alternative.
const ruleTag = (p) => (p.rule === "chosen_option" ? "your pick" : p.rule.replaceAll("_", " "));

function planBlock(p, heading = "Next time") {
  const w = p.next_weight == null ? "bodyweight" : `${fmtNum(p.next_weight)} ${p.unit}`;
  if (p.choice?.decision === "accepted" && p.choice.key !== "a") heading = `Your pick · ${p.choice.label}`;
  if (p.choice?.decision === "declined") heading = "Suggested · you're planning this one";
  const last = p.last || {};
  const lastW = last.weight == null ? "BW" : `${fmtNum(last.weight)} ${p.unit}`;
  return `
    <div class="plan">
      <span class="eyebrow">${esc(heading)}</span>
      <span class="plan-lift">${esc(p.exercise_name || p.exercise_id)}</span>
      <div class="plan-numbers">${p.next_sets} × ${p.next_reps} <small>@ ${esc(w)}</small></div>
      ${plateLine(p.exercise_id, p.next_weight, p.unit)}
      ${p.choice?.focus && p.choice.decision === "accepted" ? `<p class="plan-focus">Focus: ${esc(p.choice.focus)}</p>` : ""}
      <p class="plan-why">${esc(p.explanation)}</p>
      <div class="plan-meta">
        <span class="tag">${esc(ruleTag(p))}</span>
        <span class="tag">${p.explained_by === "llm" ? "qwen" : "template"}</span>
      </div>
      <div class="plan-delta">
        <span>Last</span><b>${last.sets != null ? esc(setsText(last)) : "–"} @ ${esc(lastW)}${last.rpe ? ` · RPE ${fmtNum(last.rpe)}` : ""}</b>
        <span>Next</span><b>${p.next_sets} × ${p.next_reps} @ ${esc(w)}</b>
      </div>
    </div>`;
}

const HOW = {
  voice: ["Tap the button. It turns green while it listens.", "Say the lift, sets × reps and weight, e.g. “squats, four sets of five at 80”.",
    "Add how it felt: easy, hard, a grind.", "Tap again to stop, check the card and save.",
    "Pick one of the next-session options, or decline and plan it yourself.", "Done for the day? Tap Finish workout."],
  manual: ["Pick the lift. It fills in from your plan.", "Adjust sets, reps and weight.", "Tap an effort if you want.", "Save set.",
    "Pick one of the next-session options, or decline and plan it yourself.", "Done for the day? Tap Finish workout."],
};

// The side panel only shows a plan; when there is none it stays empty and the page uses one column.
function renderSide(view) {
  const side = $(`[data-view="${view}"] [data-side]`);
  if (!side) return;
  const p = state.lastPlan[view];
  side.innerHTML = p ? planBlock(p) + '<div class="plan-options" data-options></div>' : "";
  if (p && state.user) loadOptions(view, p.exercise_id);
}

// ---------- plan options: Qwen proposes, the rules check, the lifter picks one or declines ----------
// Every offer and answer is stored by the server: it is the data for the user evaluation.

function optionCard(o, offer) {
  const w = o.weight == null ? "bodyweight" : `${fmtNum(o.weight)} ${o.unit}`;
  const chosen = offer.decision === "accepted" && offer.chosen_key === o.key;
  return `
    <button type="button" class="option ${chosen ? "is-chosen" : ""}" data-pick="${esc(o.key)}" aria-pressed="${chosen}">
      <span class="option-head"><b>${esc(o.label)}</b>
        <span class="tag">${o.source === "qwen" ? "qwen idea" : "rules"}</span>
        ${o.adjusted ? '<span class="tag" title="The rules changed a number Qwen proposed">checked</span>' : ""}</span>
      <span class="option-numbers">${o.sets} × ${o.reps} <small>@ ${esc(w)}</small></span>
      ${o.focus ? `<span class="option-focus">Focus: ${esc(o.focus)}</span>` : ""}
      ${o.why ? `<span class="option-why">${esc(o.why)}</span>` : ""}
    </button>`;
}

function offerBlock(offer) {
  const declined = offer.decision === "declined";
  return `
    <div class="section-head"><span class="eyebrow">Pick your next session</span>
      <span class="section-note">${offer.generated_by === "qwen" ? "Ideas from Qwen, checked by the rules" : "Qwen is off: rule options"}</span></div>
    <div class="option-list">${offer.options.map((o) => optionCard(o, offer)).join("")}</div>
    <button type="button" class="btn btn-ghost btn-sm option-decline ${declined ? "is-chosen" : ""}" data-pick="" aria-pressed="${declined}">
      ${declined ? "You're planning this one yourself" : "None of these, I'll plan it myself"}</button>`;
}

async function loadOptions(view, exerciseId) {
  const slot = $(`[data-view="${view}"] [data-side] [data-options]`);
  if (!slot) return;
  slot.innerHTML = '<p class="side-empty">Asking Qwen for other ways to do it…</p>';
  let offer;
  try {
    offer = await api(`/api/users/${state.user.id}/plan/${encodeURIComponent(exerciseId)}/options`);
  } catch {
    slot.innerHTML = "";
    return;
  }
  if (state.lastPlan[view]?.exercise_id !== exerciseId) return; // the panel moved on meanwhile
  slot.innerHTML = offerBlock(offer);
  $$("[data-pick]", slot).forEach((b) => b.addEventListener("click", async () => {
    const key = b.dataset.pick || null;
    try {
      const plan = await api(`/api/plan-offers/${offer.id}/choice`, { json: { chosen_key: key } });
      state.plans[plan.exercise_id] = plan;
      for (const v of ["voice", "manual"]) if (state.lastPlan[v]?.exercise_id === plan.exercise_id) state.lastPlan[v] = plan;
      renderSide(view);
      renderRail();
      notice(key ? "Plan saved for next time" : "Got it: you'll plan this lift yourself");
    } catch (err) {
      notice(err.message);
    }
  }));
}

$$("[data-how]").forEach((b) => b.addEventListener("click", () => {
  $("#how-steps").innerHTML = (HOW[state.view] || HOW.voice).map((s) => `<li>${esc(s)}</li>`).join("");
  $("#how-sheet").showModal();
}));

function setRow(s) {
  const bits = [hhmm(s.created_at)];
  if (s.rpe) bits.push(`RPE ${fmtNum(s.rpe)}`);
  if (s.log_seconds) bits.push(`${Math.round(s.log_seconds)}s to log`);
  return `
    <div class="row">
      <span class="tile-mark ${s.mode === "voice" ? "is-voice" : ""}" title="${esc(s.mode)}">${icon(s.mode === "voice" ? "mic" : "keys")}</span>
      <div class="row-text"><span class="row-title">${esc(exName(s.exercise_id, s.exercise_spoken))}</span>
        <span class="row-sub">${esc(bits.join(" · "))}</span></div>
      <span class="row-end">${esc(setsText(s))} · ${esc(fmtWeight(s.weight, s.unit))}</span>
      <button class="btn btn-ghost btn-icon btn-sm row-del" data-del="${s.id}" aria-label="Delete set">${icon("x")}</button>
    </div>`;
}

async function deleteSet(id) {
  const all = await api(`/api/users/${state.user.id}/sets?limit=500`);
  const s = all.find((x) => x.id === id);
  await api(`/api/sets/${id}`, { method: "DELETE" });
  if (s?.exercise_id) {
    const plans = await api(`/api/users/${state.user.id}/plan`);
    state.plans = Object.fromEntries(plans.map((p) => [p.exercise_id, p]));
    const updated = state.plans[s.exercise_id] || null;
    for (const v of ["voice", "manual"]) {
      if (state.lastPlan[v]?.exercise_id === s.exercise_id) state.lastPlan[v] = updated;
    }
  }
  refresh();
  if (s) {
    notice("Set deleted", {
      label: "Undo",
      run: async () => {
        const { id: _id, created_at: _c, ...rest } = s;
        const { plan } = await api("/api/sets", { json: rest });
        if (plan) {
          state.plans[plan.exercise_id] = plan;
          if (state.view === "voice" || state.view === "manual") state.lastPlan[state.view] = plan;
        }
        refresh();
      },
    });
  }
}

document.addEventListener("click", (e) => {
  const del = e.target.closest("[data-del]");
  if (del) deleteSet(Number(del.dataset.del));
});

async function renderToday(view) {
  const slot = $(`[data-view="${view}"] [data-today]`);
  const meta = $(`#${view}-meta`);
  if (!state.user) { slot.innerHTML = ""; meta.textContent = ""; return; }
  const sets = await api(`/api/users/${state.user.id}/sets?limit=60`);
  const today = new Date().toDateString();
  const todays = sets.filter((s) => toDate(s.created_at).toDateString() === today);
  meta.textContent = todays.length ? `${todays.length} today` : "";
  const ids = workoutSessionIds();
  const current = sets.filter((s) => s.session_id != null && ids.includes(s.session_id));
  slot.innerHTML = (current.length ? workoutBar(current) : "") + (todays.length
    ? `<div class="section-head"><span class="eyebrow">Today</span><span class="section-note mono">${todays.reduce((a, s) => a + s.sets, 0)} sets</span></div>
       <div class="rows">${todays.map(setRow).join("")}</div>`
    : "");
}

async function saveSet(payload) {
  const body = { user_id: state.user.id, session_id: await sessionId(payload.mode), unit: unit(), ...payload };
  const { plan, records: prs = [] } = await api("/api/sets", { json: body });
  if (plan) state.plans[plan.exercise_id] = plan;
  startRest(body);
  if (prs.length) celebrate(body, prs);
  return plan;
}

// ---------- personal records ----------

// "New PR · Back squat · e1RM 102.5 kg (was 98)". Shown longer than a normal notice, with a trophy.
function celebrate(set, prs) {
  const e = prs.find((p) => p.kind === "e1rm");
  const w = prs.find((p) => p.kind === "weight");
  const parts = [w && `heaviest ${fmtNum(w.value)} ${w.unit}`, e && `e1RM ${fmtNum(e.value)} ${e.unit} (was ${fmtNum(e.previous)})`].filter(Boolean);
  const el = document.createElement("div");
  el.className = "notice notice-pr";
  el.innerHTML = `${icon("trophy")}<span><b>New PR · ${esc(exName(set.exercise_id, set.exercise_spoken))}</b> ${esc(parts.join(" · "))}</span>`;
  $("#notices").append(el);
  setTimeout(() => el.remove(), 5000);
}

function recordRows(recs) {
  const list = Object.entries(recs).filter(([, r]) => r.e1rm || r.heaviest);
  if (!list.length) return '<p class="empty">Log a weighted lift twice to start setting records.</p>';
  return list.map(([id, r]) => {
    const e = r.e1rm;
    const h = r.heaviest;
    return `<div class="row record-row">
      <span class="tile-mark">${icon("trophy")}</span>
      <div class="row-text"><span class="row-title">${esc(exName(id))}</span>
        <span class="row-sub mono">heaviest ${esc(fmtNum(h.weight))} ${esc(r.unit)} × ${h.reps} · ${esc(shortDate(h.date))}</span></div>
      <span class="record-end">${e ? `<b>${esc(fmtNum(e.value))}</b><span>e1RM ${esc(r.unit)}</span>` : '<span class="row-sub">—</span>'}</span>
    </div>`;
  }).join("");
}

const shortDate = (iso) => toDate(iso).toLocaleDateString([], { day: "numeric", month: "short" });

// ---------- rest timer ----------
// Starts when a set is saved. Counts down from an end time, so it stays right if the phone sleeps.

const rest = { bar: $("#rest-bar"), end: 0, total: 0, timer: null, set: null, warned: false };
const mmss = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

// Common strength-training guidance: heavy low-rep work needs the longest rest, light or bodyweight work
// the shortest, and a near-failure set gets an extra minute. The lifter can still adjust it with -30/+30.
function restSeconds(set) {
  const heavy = set.weight != null && set.reps <= 5;
  const light = set.weight == null || set.reps >= 12;
  const base = heavy ? 180 : light ? 90 : 120;
  return base + (set.rpe != null && set.rpe >= 9 ? 60 : 0);
}

function restReason(set) {
  const kind = set.weight != null && set.reps <= 5 ? "heavy set" : set.weight == null ? "bodyweight set"
    : set.reps >= 12 ? "light set" : "moderate set";
  return set.rpe != null && set.rpe >= 9 ? `${kind}, near failure` : kind;
}

function startRest(set) {
  rest.set = set;
  rest.total = restSeconds(set);
  rest.end = Date.now() + rest.total * 1000;
  $("#rest-sub").textContent = `After ${exName(set.exercise_id, set.exercise_spoken)} ${set.sets} × ${set.reps} · ${restReason(set)}`;
  showRestBar(true);
  rest.bar.classList.remove("is-done");
  clearInterval(rest.timer);
  rest.timer = setInterval(tickRest, 250);
  rest.warned = rest.total <= 20;
  renderSpeakToggle();
  say(`Saved. ${spokenSet(set)}. Rest ${spokenTime(rest.total)}.`);
  tickRest();
}

function tickRest() {
  const left = Math.max(0, Math.ceil((rest.end - Date.now()) / 1000));
  $("#rest-left").textContent = mmss(left);
  $("#rest-progress").style.transform = `scaleX(${rest.total ? 1 - left / rest.total : 1})`;
  if (left === 10 && !rest.warned) { rest.warned = true; say("10 seconds."); }
  if (left === 0) finishRest();
}

function finishRest() {
  clearInterval(rest.timer);
  rest.bar.classList.add("is-done");
  $("#rest-left").textContent = "Go";
  say("Rest over. Time for your next set.");
  navigator.vibrate?.([200, 100, 200]);
  setTimeout(() => { if (rest.bar.classList.contains("is-done")) showRestBar(false); }, 8000);
}

function stopRest() {
  clearInterval(rest.timer);
  window.speechSynthesis?.cancel();
  showRestBar(false);
}

// The page lifts its notices above the bar while it is showing.
function showRestBar(on) {
  rest.bar.hidden = !on;
  document.body.classList.toggle("has-rest", on);
}

$$("[data-rest-add]", rest.bar).forEach((b) => b.addEventListener("click", () => {
  if (rest.bar.classList.contains("is-done")) return;
  const add = Number(b.dataset.restAdd) * 1000;
  rest.end = Math.max(Date.now(), rest.end + add);
  rest.total = Math.max(1, rest.total + add / 1000);
  tickRest();
}));
$("[data-rest-skip]", rest.bar).addEventListener("click", stopRest);

// ---------- spoken cues ----------
// Hands-free: the phone says the saved set and the rest time, warns at 10 seconds and says when rest is over.
// On by default for sets logged by voice; the speaker button turns it on or off for good.

function speechOn() {
  const choice = store.get("spotter.speak");
  return choice ?? rest.set?.mode === "voice";
}

function say(text) {
  if (!speechOn() || !window.speechSynthesis) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-US";
  window.speechSynthesis.speak(u);
}

const spokenNum = (n) => String(n).replace(".", " point ");
function spokenSet(s) {
  const load = s.weight == null ? "bodyweight" : `at ${spokenNum(s.weight)} ${s.unit === "lb" ? "pounds" : "kilos"}`;
  return `${exName(s.exercise_id, s.exercise_spoken)}, ${s.sets} by ${s.reps} ${load}`;
}
function spokenTime(sec) {
  const m = Math.floor(sec / 60), s = sec % 60;
  const mins = m ? `${m} minute${m === 1 ? "" : "s"}` : "";
  return [mins, s ? `${s} seconds` : ""].filter(Boolean).join(" and ") || "0 seconds";
}

function renderSpeakToggle() {
  const on = speechOn();
  const b = $("#rest-speak");
  b.setAttribute("aria-pressed", String(on));
  b.setAttribute("aria-label", on ? "Stop speaking rest cues" : "Speak rest cues");
  b.innerHTML = icon(on ? "sound" : "mute");
  b.classList.toggle("is-on", on);
}

$("#rest-speak").addEventListener("click", () => {
  store.set("spotter.speak", !speechOn());
  if (!speechOn()) window.speechSynthesis?.cancel();
  renderSpeakToggle();
});

// ---------- end of workout ----------

// Sessions of the workout in progress: this lifter's voice and manual sessions that have not timed out.
function workoutSessionIds() {
  if (!state.user) return [];
  return ["voice", "manual"]
    .map((m) => state.sessions[`${state.user.id}:${m}`])
    .filter((s) => s && Date.now() - s.at < SESSION_GAP_MS)
    .map((s) => s.id);
}

function workoutBar(current) {
  const lifts = new Set(current.map((s) => s.exercise_id || s.exercise_spoken)).size;
  const first = current.reduce((a, s) => (toDate(s.created_at) < toDate(a.created_at) ? s : a));
  return `
    <div class="workout-bar">
      <span class="tile-mark is-live">${icon("bar")}</span>
      <div class="row-text"><span class="row-title">Workout in progress</span>
        <span class="row-sub mono">${lifts} lift${lifts === 1 ? "" : "s"} · ${current.reduce((a, s) => a + s.sets, 0)} sets · since ${hhmm(first.created_at)}</span></div>
      <button type="button" class="btn btn-primary btn-sm" data-finish-workout>${icon("check")}Finish workout</button>
    </div>`;
}

// How next time differs from last time, as a short coloured badge.
function changeBadge(p) {
  const last = p.last || {};
  const dw = p.next_weight != null && last.weight != null ? p.next_weight - last.weight : 0;
  const dr = (p.next_reps ?? 0) - (last.reps ?? 0);
  if (dw > 0) return `<span class="delta is-up">+${fmtNum(dw)} ${esc(p.unit)}</span>`;
  if (dw < 0) return `<span class="delta is-down">−${fmtNum(-dw)} ${esc(p.unit)}</span>`;
  if (dr > 0) return `<span class="delta is-up">+${dr} rep${dr === 1 ? "" : "s"}</span>`;
  return '<span class="delta is-hold">hold</span>';
}

const entryText = (e) => `${e.set_reps?.length ? e.set_reps.join("/") : `${e.sets}×${e.reps}`} @ ${fmtWeight(e.weight, e.unit)}${e.rpe ? ` · RPE ${fmtNum(e.rpe)}` : ""}`;
const whenText = (w) => {
  const day = toDate(w.started_at).toLocaleDateString([], { weekday: "long", day: "numeric", month: "short" });
  return `${day} · ${hhmm(w.started_at)}–${hhmm(w.ended_at)} · ${w.minutes} min`;
};

// Finish workout: what was done, before anything is saved.
function renderReview(w) {
  $("#workout-when").textContent = whenText(w);
  const t = w.totals;
  const vol = t.volume >= 10000 ? `${(t.volume / 1000).toFixed(1)}k` : t.volume;
  const stats = [[t.lifts, "Lifts"], [t.sets, "Sets"], [t.reps, "Reps"], [vol, `Volume (${w.unit})`]]
    .map(([b, s]) => `<div class="stat"><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join("");
  const done = w.lifts.map((lf) => `
    <div class="done-item">
      <div class="row-text"><span class="row-title">${esc(lf.exercise_name)}</span>
        <span class="row-sub mono">${lf.entries.map((e) => esc(entryText(e))).join("<br>")}</span></div>
      <span class="row-sub mono">${lf.volume ? `${esc(fmtNum(lf.volume))} ${esc(w.unit)}` : "BW"}</span>
    </div>`).join("");
  $("#workout-body").innerHTML = `
    <div class="stats stats-compact">${stats}</div>
    <div class="section-head"><span class="eyebrow">What you did</span></div>
    <div class="done-list">${done}</div>
    <p class="sheet-note workout-hint">End the workout to save it and get the full plan for your next session.</p>`;
}

// End workout: the saved plan for next time, one card per lift.
function renderNext(w, { fresh = false } = {}) {
  const saved = w.saved_at ? toDate(w.saved_at).toLocaleDateString([], { day: "numeric", month: "short" }) : "";
  $("#next-when").innerHTML = fresh
    ? '<span class="dot is-ok"></span>Saved to your account'
    : `<span class="mono">From your workout on ${esc(saved)}</span>`;
  const plans = w.next_session.map((p, i) => `
    <div class="next-item">
      <span class="row-num">${String(i + 1).padStart(2, "0")}</span>
      <div class="row-text">
        <span class="row-title">${esc(p.exercise_name || p.exercise_id)}</span>
        ${p.choice?.focus && p.choice.decision === "accepted" ? `<span class="row-sub">Focus: ${esc(p.choice.focus)}</span>` : ""}
        <span class="row-sub why">${esc(p.explanation)}</span>
      </div>
      <div class="next-end">
        <span class="next-numbers">${p.next_sets} × ${p.next_reps}</span>
        <span class="row-sub mono">${esc(fmtWeight(p.next_weight, p.unit))}</span>
        ${changeBadge(p)}
      </div>
    </div>`).join("");
  const unplanned = w.lifts.filter((lf) => !lf.exercise_id).map((lf) => lf.exercise_name);
  const n = w.next_session.length;
  const sets = w.next_session.reduce((a, p) => a + p.next_sets, 0);
  $("#next-body").innerHTML = `
    <div class="workout-overview"><p>${esc(w.overview)}</p></div>
    <div class="section-head"><span class="eyebrow">${n} lift${n === 1 ? "" : "s"} · ${sets} sets</span><span class="section-note">Rules check every number</span></div>
    ${plans ? `<div class="next-list">${plans}</div>` : '<p class="empty">No recognised lifts to plan. Pick a lift on each set to get a plan.</p>'}
    ${unplanned.length ? `<p class="sheet-note">Not planned (no matching lift): ${esc(unplanned.join(", "))}.</p>` : ""}`;
}

async function finishWorkout(btn) {
  if (!requireUser()) return;
  const label = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = "Reviewing workout…";
  try {
    renderReview(await api("/api/workouts/end", { json: { user_id: state.user.id, session_ids: workoutSessionIds() } }));
    $("#workout-sheet").showModal();
  } catch (err) {
    notice(err.message);
  } finally {
    btn.disabled = false;
    btn.innerHTML = label;
  }
}

// Save the workout and its plan to the account, close this lifter's sessions so the next set starts a
// new workout, then show the plan for next time.
async function endWorkout(btn) {
  btn.disabled = true;
  btn.textContent = "Saving…";
  try {
    const saved = await api("/api/workouts", { json: { user_id: state.user.id, session_ids: workoutSessionIds() } });
    for (const m of ["voice", "manual"]) delete state.sessions[`${state.user.id}:${m}`];
    store.set("spotter.sessions", state.sessions);
    state.lastPlan = {};
    $("#workout-sheet").close();
    renderNext(saved, { fresh: true });
    $("#next-sheet").showModal();
    refresh();
  } catch (err) {
    notice(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "End workout";
  }
}

document.addEventListener("click", (e) => {
  const fin = e.target.closest("[data-finish-workout]");
  if (fin) finishWorkout(fin);
});
$$("[data-workout-close]").forEach((b) => b.addEventListener("click", () => $("#workout-sheet").close()));
$$("[data-next-close]").forEach((b) => b.addEventListener("click", () => $("#next-sheet").close()));
$("[data-workout-done]").addEventListener("click", (e) => endWorkout(e.currentTarget));
$("#last-workout-btn").addEventListener("click", async () => {
  if (!state.user) return;
  try {
    renderNext(await api(`/api/users/${state.user.id}/workouts/latest`));
    $("#next-sheet").showModal();
  } catch (err) {
    notice(err.message);
  }
});

// ---------- rail ----------

async function renderRail() {
  renderStatus();
  const list = $("#rail-lifts");
  if (!state.user) { state.plans = {}; list.innerHTML = '<p class="rail-empty">Pick a lifter.</p>'; $("#rail-count").textContent = "0"; return; }
  const plans = await api(`/api/users/${state.user.id}/plan`);
  state.plans = Object.fromEntries(plans.map((p) => [p.exercise_id, p]));
  $("#rail-count").textContent = plans.length;
  list.innerHTML = plans.length
    ? plans.map((p) => `
        <button type="button" class="rail-lift" data-jump-lift="${esc(p.exercise_id)}" title="${esc(p.explanation)}">
          <span class="tile-mark">${esc(initials(p.exercise_name || p.exercise_id))}</span>
          <span class="rail-lift-text"><span class="rail-lift-title">${esc(p.exercise_name)}</span>
          <span class="rail-lift-sub">${p.choice?.decision === "declined" ? "you plan this one"
            : `next ${p.next_sets}×${p.next_reps} @ ${esc(fmtWeight(p.next_weight, p.unit))}`}</span></span>
        </button>`).join("")
    : '<p class="rail-empty">Lifts you log show up here.</p>';
}

async function renderStatus() {
  try { state.health = await api("/api/health"); } catch { state.health = null; }
  const h = state.health;
  const rows = h
    ? [
      [h.stt.ok ? "is-ok" : "is-error", "Whisper", h.stt.ok ? "local" : "off"],
      [h.llm.ok ? "is-ok" : "is-warn", "Qwen", h.llm.ok ? "local" : "rules"],
    ]
    : [["is-error", "Server", "offline"]];
  $("#rail-status").innerHTML = rows.map(([c, a, b]) => `<div class="status-row"><span class="dot ${c}"></span><span>${a}</span><span>${b}</span></div>`).join("");
  renderSystem(); // the You tab may have rendered before this fetch finished
}

// ---------- VOICE ----------

const voice = {
  btn: $("#record"),
  label: $("#record-label"),
  status: $("#voice-status"),
  level: $("#level"),
  card: $("#confirm"),
  recorder: null, chunks: [], stream: null, audio: null,
  pressedAt: 0, startedAt: null, parsed: null, timer: null, raf: null, wantStop: false,
};

function setVoiceStatus(msg, isError = false) {
  voice.status.textContent = msg;
  voice.status.classList.toggle("is-error", isError);
}

function showLevel(mode, value = 0) {
  voice.level.classList.toggle("is-pulse", mode === "busy");
  voice.level.innerHTML = mode === "off" ? "" : cells(value);
}

function startMeter(stream) {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const an = ctx.createAnalyser();
    an.fftSize = 512;
    ctx.createMediaStreamSource(stream).connect(an);
    const buf = new Uint8Array(an.fftSize);
    voice.audio = ctx;
    const tick = () => {
      an.getByteTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += ((v - 128) / 128) ** 2;
      const rms = Math.sqrt(sum / buf.length);
      showLevel("live", Math.min(1, rms * 6) * CELLS);
      voice.raf = requestAnimationFrame(tick);
    };
    tick();
  } catch { showLevel("live", 0); }
}

function stopMeter() {
  cancelAnimationFrame(voice.raf);
  voice.audio?.close().catch(() => {});
  voice.audio = null;
}

const IDLE_LABEL = "Tap to talk";
const MAX_RECORD_MS = 30000; // a spoken set takes ~5 s; never keep the mic open longer than this

// Tap to start, tap again to stop. Also stops on its own after MAX_RECORD_MS or if the page is hidden.
function toggleRecording() {
  if (voice.btn.classList.contains("busy")) return;
  if (voice.starting || voice.recorder?.state === "recording") stopRecording();
  else startRecording();
}

async function startRecording() {
  if (!requireUser()) return;
  if (voice.starting || voice.recorder?.state === "recording") return;
  if (!navigator.mediaDevices?.getUserMedia) {
    setVoiceStatus("This browser can't use the mic here. Open http://localhost:8000, or use Manual.", true);
    return;
  }
  voice.wantStop = false;
  voice.starting = true;
  voice.pressedAt = performance.now();
  voice.startedAt ??= voice.pressedAt;
  try {
    voice.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    setVoiceStatus("Microphone blocked. Allow it in the browser, or use Manual.", true);
    return;
  } finally {
    voice.starting = false;
  }
  if (voice.wantStop) { // tapped again while the permission prompt was up: don't start at all
    voice.stream.getTracks().forEach((t) => t.stop());
    voice.label.textContent = IDLE_LABEL;
    return;
  }
  voice.chunks = [];
  voice.recorder = new MediaRecorder(voice.stream);
  voice.recorder.ondataavailable = (e) => e.data.size && voice.chunks.push(e.data);
  voice.recorder.onstop = onRecordingStopped;
  voice.recorder.start();
  voice.btn.classList.add("recording");
  voice.btn.setAttribute("aria-pressed", "true");
  voice.btn.setAttribute("aria-label", "Stop recording");
  setVoiceStatus("Listening. Tap again when you're done.");
  startMeter(voice.stream);
  const t0 = performance.now();
  const tickLabel = () => {
    const s = Math.floor((performance.now() - t0) / 1000);
    voice.label.textContent = `Recording 0:${String(s).padStart(2, "0")} · tap to stop`;
    if (performance.now() - t0 >= MAX_RECORD_MS) stopRecording();
  };
  tickLabel();
  voice.timer = setInterval(tickLabel, 250);
}

function stopRecording() {
  voice.wantStop = true;
  if (voice.recorder?.state === "recording") voice.recorder.stop();
}

async function onRecordingStopped() {
  clearInterval(voice.timer);
  stopMeter();
  voice.btn.classList.remove("recording");
  voice.btn.setAttribute("aria-pressed", "false");
  voice.btn.setAttribute("aria-label", "Start recording");
  voice.stream?.getTracks().forEach((t) => t.stop());
  if (performance.now() - voice.pressedAt < 600) {
    voice.label.textContent = IDLE_LABEL;
    showLevel("off");
    setVoiceStatus("Too short. Tap, say the set, then tap again to stop.", true);
    return;
  }
  const type = voice.recorder.mimeType || "audio/webm";
  const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
  const form = new FormData();
  form.append("file", new Blob(voice.chunks, { type }), `set.${ext}`);
  voice.btn.classList.add("busy");
  voice.label.textContent = "Reading your set";
  setVoiceStatus("Whisper is transcribing, then the set gets parsed.");
  showLevel("busy", 0);
  try {
    showConfirm(await api("/api/log/audio", { method: "POST", body: form }));
  } catch (err) {
    voice.label.textContent = IDLE_LABEL;
    setVoiceStatus(err.message, true);
  } finally {
    voice.btn.classList.remove("busy");
    showLevel("off");
  }
}

function showConfirm(result) {
  voice.parsed = result;
  const f = voice.card.elements;
  const e = result.entry;
  fillExerciseSelect(f.exercise_id, result.exercise_id, e.exercise);
  f.sets.value = e.sets ?? "";
  f.reps.value = e.reps ?? "";
  f.weight.value = e.weight ?? "";
  const uEl = $("[data-unit]", voice.card);
  if (uEl) uEl.textContent = `(${e.unit || unit()})`;
  setRpe($("[data-rpe]", voice.card), e.rpe ?? null);
  openSetReps(voice.card, false);
  renderVoicePlates();
  $("#transcript").textContent = result.transcript;
  const llm = result.parser === "llm";
  $("#parser-badge").innerHTML = `<span class="dot ${llm ? "is-ok" : "is-warn"}"></span>${llm ? "Read by Qwen" : "Read by rules"}`;
  const addBtn = $("#voice-add-lift");
  if (addBtn) {
    const unmatched = !result.exercise_id && e.exercise;
    addBtn.textContent = unmatched ? `+ Add “${e.exercise}”` : "+ New lift";
    addBtn.classList.toggle("is-accent", Boolean(unmatched));
  }
  voice.card.hidden = false;
  voice.label.textContent = "Check the card";
  setVoiceStatus(result.exercise_id ? "Fix anything that's wrong, then save." : "Pick a lift or add it as a new lift, then save.");
  voice.card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function renderVoicePlates() {
  const f = voice.card.elements;
  const w = Number(f.weight.value);
  $("#voice-plates").innerHTML = w > 0 ? plateLine(f.exercise_id.value, w, voice.parsed?.entry?.unit || unit()) : "";
}
voice.card.elements.weight.addEventListener("input", renderVoicePlates);
voice.card.elements.exercise_id.addEventListener("change", renderVoicePlates);

function resetVoice() {
  openSetReps(voice.card, false);
  voice.card.hidden = true;
  voice.parsed = null;
  voice.startedAt = null;
  voice.label.textContent = IDLE_LABEL;
}

// A click covers mouse, touch, and Enter/Space on the focused button.
voice.btn.addEventListener("click", toggleRecording);
voice.btn.addEventListener("contextmenu", (e) => e.preventDefault());
// Leaving the app (switching tabs, locking the phone) ends the recording instead of leaving the mic on.
document.addEventListener("visibilitychange", () => { if (document.hidden) stopRecording(); });

$("[data-discard]").addEventListener("click", () => { resetVoice(); setVoiceStatus("Discarded. Tap to try again."); });

voice.card.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = voice.card.elements;
  const p = voice.parsed;
  if (!f.exercise_id.value) { f.exercise_id.focus(); return; }
  const entry = {
    exercise_id: f.exercise_id.value,
    sets: Number(f.sets.value),
    reps: Number(f.reps.value),
    weight: f.weight.value === "" ? null : Number(f.weight.value),
    rpe: getRpe($("[data-rpe]", voice.card)),
    set_reps: getSetReps(voice.card),
  };
  const e0 = p.entry;
  const edited = entry.exercise_id !== (p.exercise_id || null) || entry.sets !== e0.sets || entry.reps !== e0.reps
    || entry.weight !== (e0.weight ?? null) || entry.rpe !== (e0.rpe ?? null);
  try {
    const plan = await saveSet({
      ...entry, unit: e0.unit || unit(), mode: "voice", exercise_spoken: e0.exercise, notes: e0.notes, transcript: p.transcript,
      parser: p.parser, edited_by_user: edited,
      log_seconds: voice.startedAt ? (performance.now() - voice.startedAt) / 1000 : null,
    });
    resetVoice();
    setVoiceStatus("Saved. Tap to log the next one.");
    state.lastPlan.voice = plan;
    renderSide("voice");
    renderToday("voice");
    renderRail();
  } catch (err) {
    setVoiceStatus(err.message, true);
  }
});

// ---------- MANUAL ----------

const manual = { form: $("#manual"), startedAt: null };
const markManualStart = () => { manual.startedAt ??= performance.now(); };
manual.form.addEventListener("pointerdown", markManualStart, true);
manual.form.addEventListener("focusin", markManualStart);

function renderManualPlates() {
  const f = manual.form.elements;
  const w = Number(f.weight.value);
  $("#manual-plates").innerHTML = w > 0 ? plateLine(f.exercise_id.value, w, unit()) : "";
}

$$(".stepper", manual.form).forEach((st) => {
  const input = $("input", st);
  const step = () => Number(st.dataset.step);
  const clamp = (v) => Math.min(Number(st.dataset.max), Math.max(Number(st.dataset.min), v));
  const set = (v) => { input.value = clamp(v); input.dispatchEvent(new Event("input", { bubbles: true })); };
  $("[data-dec]", st).onclick = () => set((Number(input.value) || 0) - step());
  $("[data-inc]", st).onclick = () => set((Number(input.value) || 0) + step());
});
manual.form.elements.weight.addEventListener("input", renderManualPlates);

manual.form.elements.exercise_id.addEventListener("change", (e) => {
  // Prefill with the plan for this lift, like Strong/Hevy show "previous".
  const id = e.target.value;
  if (!state.user || !id) return;
  const f = manual.form.elements;
  const p = state.plans[id] || null;
  if (p) {
    // Declined the options: start from last time, the lifter plans it themselves.
    const own = p.choice?.decision === "declined" && p.last;
    f.sets.value = own ? p.last.sets : p.next_sets;
    f.reps.value = own ? p.last.reps : p.next_reps;
    const w = own ? p.last.weight : p.next_weight;
    f.weight.value = (w == null || p.unit === unit()) ? (w ?? "") : "";
    renderSetReps(manual.form);
  } else {
    const ex = state.exercises.find((x) => x.id === id);
    if (ex?.bodyweight) f.weight.value = "";
    else if (f.weight.value === "") f.weight.value = "20";
  }
  state.lastPlan.manual = p;
  renderSide("manual");
  renderManualPlates();
});

manual.form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!requireUser()) return;
  const f = manual.form.elements;
  if (!f.exercise_id.value) { notice("Pick a lift first"); f.exercise_id.focus(); return; }
  const weight = Number(f.weight.value);
  try {
    const plan = await saveSet({
      mode: "manual", parser: "manual", exercise_id: f.exercise_id.value,
      exercise_spoken: exName(f.exercise_id.value),
      sets: Number(f.sets.value), reps: Number(f.reps.value), weight: weight > 0 ? weight : null,
      rpe: getRpe($("[data-rpe]", manual.form)),
      set_reps: getSetReps(manual.form),
      log_seconds: manual.startedAt ? (performance.now() - manual.startedAt) / 1000 : null,
    });
    manual.startedAt = null;
    openSetReps(manual.form, false);
    setRpe($("[data-rpe]", manual.form), null);
    notice("Set saved");
    state.lastPlan.manual = plan;
    renderSide("manual");
    renderToday("manual");
    renderRail();
  } catch (err) {
    notice(err.message);
  }
});

// ---------- YOU ----------

function sparkline(points) {
  const ys = points.map((p) => p.weight ?? p.reps);
  if (ys.length < 2) return "";
  const W = 96, H = 28, min = Math.min(...ys), max = Math.max(...ys), span = max - min || 1;
  const xy = ys.map((y, i) => [(i / (ys.length - 1)) * W, H - ((y - min) / span) * (H - 6) - 3]);
  const d = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  const [lx, ly] = xy[xy.length - 1];
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" aria-hidden="true"><path d="${d}"/><circle cx="${lx}" cy="${ly}" r="2.5"/></svg>`;
}

async function renderYou() {
  renderSystem();
  if (!state.user) {
    $("#you-h").textContent = "You";
    $("#you-meta").textContent = "";
    $("#stats").innerHTML = $("#plans").innerHTML = $("#records").innerHTML = $("#progress").innerHTML = $("#compare").innerHTML = "";
    $("#history").innerHTML = '<p class="empty">Pick who is lifting to see a plan.</p>';
    $("#last-workout-btn").hidden = true;
    return;
  }
  $("#you-h").textContent = state.user.name;
  $("#you-meta").textContent = unit();
  const [stats, plans, sets, workouts] = await Promise.all([
    api(`/api/users/${state.user.id}/stats`),
    api(`/api/users/${state.user.id}/plan`),
    api(`/api/users/${state.user.id}/sets?limit=200`),
    api(`/api/users/${state.user.id}/workouts?limit=1`),
  ]);
  $("#last-workout-btn").hidden = !workouts.length;

  const vol = stats.volume >= 10000 ? `${(stats.volume / 1000).toFixed(1)}k` : stats.volume;
  $("#stats").innerHTML = [
    [stats.training_days, "Training days"], [stats.total_sets, "Sets logged"],
    [plans.length, "Lifts"], [vol, `Volume (${unit()})`],
  ].map(([b, s]) => `<div class="stat"><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join("");

  $("#plans").innerHTML = plans.length
    ? plans.map((p, i) => `
        <div class="row plan-row">
          <span class="row-num">${String(i + 1).padStart(2, "0")}</span>
          <div class="row-text"><span class="row-title">${esc(p.exercise_name)}</span>
            ${p.choice?.focus && p.choice.decision === "accepted" ? `<span class="row-sub">Focus: ${esc(p.choice.focus)}</span>` : ""}
            <span class="row-sub why">${esc(p.explanation)}</span>
            ${plateLine(p.exercise_id, p.next_weight, p.unit)}
            <span class="plan-meta" style="margin-top:8px"><span class="tag">${esc(p.choice?.decision === "declined" ? "you plan this one" : ruleTag(p))}</span><span class="tag">${p.explained_by === "llm" ? "qwen" : "template"}</span></span></div>
          <span class="row-end">${p.choice?.decision === "declined" ? "your plan" : `${p.next_sets} × ${p.next_reps} · ${esc(fmtWeight(p.next_weight, p.unit))}`}</span>
        </div>`).join("")
    : '<p class="empty">Log a lift and your next session shows up here.</p>';

  $("#records").innerHTML = recordRows(stats.records || {});

  const prog = Object.entries(stats.progress);
  $("#progress").innerHTML = prog.length
    ? prog.map(([id, pts]) => {
      const last = pts[pts.length - 1];
      return `<div class="row" style="grid-template-columns:auto minmax(0,1fr) auto">
        <span class="tile-mark">${esc(initials(exName(id)))}</span>
        <div class="row-text"><span class="row-title">${esc(exName(id))}</span>
          <span class="row-sub mono">${pts.length} log${pts.length > 1 ? "s" : ""} · last ${last.sets}×${last.reps} @ ${esc(fmtWeight(last.weight, last.unit))}</span></div>
        ${sparkline(pts) || '<span class="row-sub">log again for a trend</span>'}</div>`;
    }).join("")
    : '<p class="empty">No lifts yet.</p>';

  const m = stats.by_mode;
  const maxT = Math.max(m.voice.avg_log_seconds || 0, m.manual.avg_log_seconds || 0, 1);
  const bar = (mode, label) => {
    const x = m[mode];
    const t = x.avg_log_seconds;
    const extra = mode === "voice" && x.edited_rate != null ? ` · ${Math.round(x.edited_rate * 100)}% corrected` : "";
    return `<div class="compare-row">
      <div class="compare-top"><span>${label} <span class="section-note">${x.entries} entr${x.entries === 1 ? "y" : "ies"}${extra}</span></span><span>${t != null ? `${t}s` : "–"}</span></div>
      <span class="pbar-ascii">${cells(t != null ? (t / maxT) * CELLS : 0)}</span></div>`;
  };
  $("#compare").innerHTML = bar("voice", "Voice") + bar("manual", "Manual");

  const groups = {};
  for (const s of sets) {
    const d = toDate(s.created_at).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
    (groups[d] ||= []).push(s);
  }
  $("#history").innerHTML = sets.length
    ? Object.entries(groups).map(([d, xs]) => `<div class="day">${esc(d)}</div>${xs.map(setRow).join("")}`).join("")
    : '<p class="empty">Nothing logged yet.</p>';
}

function renderSystem() {
  const h = state.health;
  const customCount = state.exercises.filter((e) => e.custom).length;
  const coreCount = state.exercises.length - customCount;
  const exLabel = customCount ? `${coreCount} core · ${customCount} custom` : `${coreCount} core lifts`;
  $("#system").innerHTML = h ? `
    <div class="status-row"><span class="dot ${h.stt.ok ? "is-ok" : "is-error"}"></span><span>Speech to text</span><span>whisper ${esc(h.stt.model)}</span></div>
    <div class="status-row"><span class="dot ${h.llm.ok ? "is-ok" : "is-warn"}"></span><span>Language model</span><span>${h.llm.ok ? esc(h.llm.model) : "offline · rules + templates"}</span></div>
    <div class="status-row"><span class="dot is-ok"></span><span>Exercises</span><span><button type="button" class="link-inline" data-open-lifts>${esc(exLabel)}</button></span></div>
    <div class="status-row"><span class="dot is-ok"></span><span>Host</span><span>${esc(location.host)}</span></div>`
    : '<div class="status-row"><span class="dot is-error"></span><span>Server unreachable</span><span></span></div>';
}

// ---------- custom lifts ----------

const lifts = {
  sheet: $("#lifts-sheet"),
  form: $("#lift-form"),
  cancelBtn: $("#lift-cancel-edit"),
  submitBtn: $("#lift-submit"),
  target: null,
};

const capFirst = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");

function resetLiftForm(prefillName = "") {
  const f = lifts.form.elements;
  f.edit_id.value = "";
  f.name.value = prefillName;
  f.aliases.value = "";
  f.equipment.value = "barbell";
  f.muscle.value = "";
  lifts.submitBtn.textContent = "Add lift";
  lifts.cancelBtn.hidden = true;
}

function renderLiftsSheet() {
  const custom = state.exercises.filter((e) => e.custom);
  const core = state.exercises.filter((e) => !e.custom);
  $("#custom-lifts-count").textContent = custom.length;
  $("#custom-lifts-list").innerHTML = custom.length
    ? custom.map((e) => {
        const meta = [e.bodyweight ? "bodyweight" : e.equipment, ...(e.primary_muscles || [])].filter(Boolean);
        if (e.aliases?.length) meta.push(`aka ${e.aliases.join(", ")}`);
        return `
          <div class="lift-item">
            <span class="tile-mark">${esc(initials(e.name))}</span>
            <div class="row-text">
              <span class="row-title">${esc(e.name)}</span>
              <span class="row-sub">${esc(meta.join(" · "))}</span>
            </div>
            <div class="lift-item-actions">
              <button type="button" class="btn btn-ghost btn-icon btn-sm" data-edit-lift="${esc(e.id)}" aria-label="Edit ${esc(e.name)}">${icon("edit")}</button>
              <button type="button" class="btn btn-ghost btn-icon btn-sm lift-item-del" data-del-lift="${esc(e.id)}" aria-label="Delete ${esc(e.name)}">${icon("x")}</button>
            </div>
          </div>`;
      }).join("")
    : '<p class="side-empty">No custom lifts yet. Add one above.</p>';

  $("#core-lifts-summary").textContent = `${core.length} built-in core lifts`;
  $("#core-lifts-list").innerHTML = core.map((e) => {
    const meta = [e.bodyweight ? "bodyweight" : e.equipment, e.aliases?.length ? `aka ${e.aliases.join(", ")}` : ""].filter(Boolean);
    return `
      <div class="lift-item">
        <span class="tile-mark">${esc(initials(e.name))}</span>
        <div class="row-text">
          <span class="row-title">${esc(e.name)}</span>
          <span class="row-sub">${esc(meta.join(" · "))}</span>
        </div>
      </div>`;
  }).join("");
}

async function reloadExercises({ selectManual = null, selectVoice = null } = {}) {
  const curManual = selectManual ?? manual.form.elements.exercise_id.value;
  const curVoice = selectVoice ?? voice.card.elements.exercise_id.value;
  state.exercises = await api("/api/exercises");
  fillExerciseSelect(manual.form.elements.exercise_id, state.exercises.some((e) => e.id === curManual) ? curManual : null);
  if (!voice.card.hidden) {
    const validVoice = state.exercises.some((e) => e.id === curVoice) ? curVoice : null;
    fillExerciseSelect(voice.card.elements.exercise_id, validVoice, voice.parsed?.entry?.exercise);
  }
  renderLiftsSheet();
}

function openLiftsSheet(target = null, prefillName = "") {
  lifts.target = target || null;
  resetLiftForm(prefillName);
  renderLiftsSheet();
  lifts.sheet.showModal();
  lifts.form.elements.name.focus();
}

$("[data-close-lifts]").addEventListener("click", () => lifts.sheet.close());
lifts.cancelBtn.addEventListener("click", () => resetLiftForm());

lifts.form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = lifts.form.elements;
  const name = f.name.value.trim();
  if (!name) return f.name.focus();
  const editId = f.edit_id.value;
  const aliases = f.aliases.value.split(",").map((s) => s.trim()).filter(Boolean);
  const equipment = f.equipment.value || "barbell";
  const payload = {
    name,
    aliases,
    equipment,
    primary_muscles: f.muscle.value ? [f.muscle.value] : [],
    bodyweight: equipment === "body only",
  };
  try {
    const saved = editId
      ? await api(`/api/exercises/${encodeURIComponent(editId)}`, { method: "PATCH", json: payload })
      : await api("/api/exercises", { json: payload });
    const target = lifts.target;
    await reloadExercises({
      selectManual: !editId && target === "manual" ? saved.id : null,
      selectVoice: !editId && target === "voice" ? saved.id : null,
    });
    refresh();
    resetLiftForm();
    if (!editId && target === "manual") {
      manual.form.elements.exercise_id.dispatchEvent(new Event("change"));
      lifts.sheet.close();
    } else if (!editId && target === "voice" && !voice.card.hidden) {
      const addBtn = $("#voice-add-lift");
      if (addBtn) { addBtn.textContent = "+ New lift"; addBtn.classList.remove("is-accent"); }
      setVoiceStatus("Fix anything that's wrong, then save.");
      lifts.sheet.close();
    }
    notice(editId ? `Updated ${saved.name}` : `Added ${saved.name}`);
  } catch (err) {
    notice(err.message);
  }
});

document.addEventListener("click", async (e) => {
  const openBtn = e.target.closest("[data-open-lifts]");
  if (openBtn) {
    const target = openBtn.dataset.openLifts || null;
    const prefill = target === "voice" && !voice.parsed?.exercise_id && voice.parsed?.entry?.exercise
      ? capFirst(voice.parsed.entry.exercise)
      : "";
    openLiftsSheet(target, prefill);
    return;
  }
  const jump = e.target.closest("[data-jump-lift]");
  if (jump) {
    const id = jump.dataset.jumpLift;
    if (location.hash !== "#manual") location.hash = "#manual";
    manual.form.elements.exercise_id.value = id;
    manual.form.elements.exercise_id.dispatchEvent(new Event("change"));
    return;
  }
  const editBtn = e.target.closest("[data-edit-lift]");
  if (editBtn) {
    const ex = state.exercises.find((x) => x.id === editBtn.dataset.editLift);
    if (!ex) return;
    const f = lifts.form.elements;
    f.edit_id.value = ex.id;
    f.name.value = ex.name;
    f.aliases.value = (ex.aliases || []).join(", ");
    f.equipment.value = ex.bodyweight ? "body only" : (ex.equipment || "other");
    f.muscle.value = ex.primary_muscles?.[0] || "";
    lifts.submitBtn.textContent = "Save changes";
    lifts.cancelBtn.hidden = false;
    lifts.sheet.scrollTop = 0;
    f.name.focus();
    return;
  }
  const delBtn = e.target.closest("[data-del-lift]");
  if (delBtn) {
    const id = delBtn.dataset.delLift;
    const ex = state.exercises.find((x) => x.id === id);
    try {
      await api(`/api/exercises/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (lifts.form.elements.edit_id.value === id) resetLiftForm();
      for (const v of ["voice", "manual"]) {
        if (state.lastPlan[v]?.exercise_id === id) state.lastPlan[v] = null;
      }
      delete state.plans[id];
      await reloadExercises();
      refresh();
      notice(ex ? `Deleted ${ex.name}` : "Lift deleted");
    } catch (err) {
      notice(err.message);
    }
  }
});

// ---------- routing ----------

function refresh() {
  renderRail().catch(() => {});
  if (state.view === "you") renderYou().catch((e) => notice(e.message));
  else { renderToday(state.view).catch(() => {}); renderSide(state.view); }
}

function route() {
  const v = (location.hash || "#voice").slice(1);
  state.view = ["voice", "manual", "you"].includes(v) ? v : "voice";
  $$(".page").forEach((s) => (s.hidden = s.dataset.view !== state.view));
  $$("[data-tab]").forEach((a) => a.setAttribute("aria-current", a.dataset.tab === state.view ? "page" : "false"));
  $(".main").scrollTop = 0;
  refresh();
}
window.addEventListener("hashchange", route);

// ---------- boot ----------

(async function boot() {
  state.sessions = store.get("spotter.sessions", {});
  try {
    state.exercises = await api("/api/exercises");
  } catch {
    notice("Can't reach the Spotter server");
  }
  fillExerciseSelect(manual.form.elements.exercise_id, null);
  $$("[data-rpe]").forEach((seg) => { buildRpe(seg); setRpe(seg, null); });

  const saved = store.get("spotter.user");
  if (saved) {
    try {
      const users = await api("/api/users");
      state.user = users.find((u) => u.id === saved.id) || null;
    } catch { state.user = null; }
  }
  renderUser();
  route();
  if (!state.user) openUserSheet();
  if (!window.isSecureContext) setVoiceStatus("Voice needs http://localhost:8000 on this computer. Manual works here.", true);
})();
