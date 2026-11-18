// Spotter phone client: Voice, Manual and You (individual plan).
// Microphone needs HTTPS on a phone: use the Tailscale https://<pc>.ts.net address.
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const state = {
  user: null,          // {id, name, unit}
  users: [],
  exercises: [],
  health: null,
  view: "voice",
  sessions: {},        // `${userId}:${mode}` -> {id, at}
};

const RPE_OPTIONS = [6, 7, 8, 9, 9.5, 10];
const RPE_HELP = {
  6: "Easy, 4+ reps left", 7: "3 reps left", 8: "2 reps left",
  9: "1 rep left", 9.5: "A grind, maybe 1 left", 10: "Nothing left",
};
const SESSION_GAP_MS = 3 * 60 * 60 * 1000; // a new workout after 3 hours

const ICON = {
  voice: '<svg viewBox="0 0 24 24"><path d="M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-2.08A7 7 0 0 0 19 12h-2Z"/></svg>',
  manual: '<svg viewBox="0 0 24 24"><path d="M5 4h4v4H5zM10 4h4v4h-4zM15 4h4v4h-4zM5 10h4v4H5zM10 10h4v4h-4zM15 10h4v4h-4zM5 16h4v4H5zM10 16h4v4h-4zM15 16h4v4h-4z"/></svg>',
};

// ---------- helpers ----------

async function api(path, opts = {}) {
  const init = { ...opts };
  if (opts.json !== undefined) {
    init.method = init.method || "POST";
    init.headers = { "Content-Type": "application/json" };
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

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

const fmtNum = (n) => (n == null ? "" : Number(n).toString());
const unit = () => state.user?.unit || "kg";
const fmtWeight = (w, u = unit()) => (w == null ? "BW" : `${fmtNum(w)} ${u}`);
// Server times are UTC; SQLite may hand them back without a zone, so add one if missing.
const toDate = (iso) => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
const exName = (id, fallback) => state.exercises.find((e) => e.id === id)?.name || fallback || "Unmatched";

let toastTimer;
function toast(msg, action) {
  const el = $("#toast");
  el.innerHTML = `<span>${esc(msg)}</span>`;
  if (action) {
    const b = document.createElement("button");
    b.textContent = action.label;
    b.onclick = () => { el.hidden = true; action.run(); };
    el.append(b);
  }
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), action ? 5000 : 2500);
}

// ---------- users ----------

function renderUserChip() {
  $("#user-name").textContent = state.user ? state.user.name : "Who's lifting?";
  $("#user-avatar").textContent = state.user ? state.user.name.slice(0, 1).toUpperCase() : "?";
  $$("[data-unit]").forEach((el) => (el.textContent = unit()));
  $$('.stepper[data-step="2.5"]').forEach((el) => (el.dataset.step = unit() === "lb" ? "5" : "2.5"));
}

async function openUserSheet() {
  state.users = await api("/api/users");
  const list = $("#user-list");
  list.innerHTML = state.users.length ? "" : '<p class="empty">No lifters yet. Add yourself below.</p>';
  for (const u of state.users) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("aria-current", String(u.id === state.user?.id));
    b.innerHTML = `<span class="avatar">${esc(u.name.slice(0, 1).toUpperCase())}</span><span>${esc(u.name)}</span><span class="unit-tag">${esc(u.unit)}</span>`;
    b.onclick = () => { selectUser(u); $("#user-sheet").close(); };
    list.append(b);
  }
  $("#user-sheet").showModal();
  if (!state.users.length) $("#user-form").elements.name.focus();
}

function selectUser(u) {
  state.user = u;
  store.set("spotter.user", u);
  renderUserChip();
  refreshCurrentView();
}

$("#user-chip").addEventListener("click", openUserSheet);
$("#user-form").addEventListener("submit", async (e) => {
  if (e.submitter?.value !== "add") return; // closing the dialog
  e.preventDefault();
  const f = e.target.elements;
  const name = f.name.value.trim();
  if (!name) return f.name.focus();
  const u = await api("/api/users", { json: { name, unit: f.unit.value } });
  f.name.value = "";
  selectUser(u);
  $("#user-sheet").close();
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
    const o = new Option(spoken ? `“${spoken}” – pick the lift` : "Pick a lift", "");
    o.disabled = true; o.selected = true;
    select.append(o);
  }
  for (const e of state.exercises) select.append(new Option(e.name, e.id, false, e.id === selectedId));
}

function buildRpe(container) {
  container.innerHTML = "";
  const help = document.createElement("p");
  help.className = "rpe-help";
  for (const v of RPE_OPTIONS) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", "false");
    b.dataset.value = v;
    b.textContent = v;
    b.onclick = () => setRpe(container, container.dataset.value == v ? null : v);
    container.append(b);
  }
  container.append(help);
}

function setRpe(container, v) {
  container.dataset.value = v ?? "";
  $$("button", container).forEach((b) => b.setAttribute("aria-checked", String(b.dataset.value == v)));
  $(".rpe-help", container).textContent = v != null ? `RPE ${v}: ${RPE_HELP[v] || ""}` : "Optional: how hard was the last set?";
}

const getRpe = (container) => (container.dataset.value ? Number(container.dataset.value) : null);

function planCard(p, { heading = "Next time" } = {}) {
  const w = p.next_weight == null ? "bodyweight" : `${fmtNum(p.next_weight)} ${p.unit}`;
  return `
    <article class="plan-card">
      <span class="eyebrow">${esc(heading)} · ${esc(p.exercise_name || p.exercise_id)}</span>
      <div class="plan-numbers">${p.next_sets} × ${p.next_reps} <small>@ ${esc(w)}</small></div>
      <p class="plan-why">${esc(p.explanation)}</p>
      <div class="plan-meta">
        <span class="chip rule-${esc(p.rule)}">${esc(p.rule.replaceAll("_", " "))}</span>
        <span class="chip">${p.explained_by === "llm" ? "explained by Qwen" : "template explanation"}</span>
      </div>
    </article>`;
}

function entryRow(s) {
  const rpe = s.rpe ? ` · RPE ${fmtNum(s.rpe)}` : "";
  const time = toDate(s.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const secs = s.log_seconds ? ` · ${Math.round(s.log_seconds)}s to log` : "";
  return `
    <div class="entry">
      <span class="entry-icon ${esc(s.mode)}" title="${esc(s.mode)}">${ICON[s.mode] || ""}</span>
      <div><div class="entry-name">${esc(exName(s.exercise_id, s.exercise_spoken))}</div>
        <div class="entry-sub">${time}${rpe}${secs}</div></div>
      <span class="entry-num">${s.sets}×${s.reps} · ${esc(fmtWeight(s.weight, s.unit))}</span>
      <button class="entry-del" data-del="${s.id}" aria-label="Delete">×</button>
    </div>`;
}

async function deleteSet(id) {
  const all = await api(`/api/users/${state.user.id}/sets?limit=500`);
  const s = all.find((x) => x.id === id);
  await api(`/api/sets/${id}`, { method: "DELETE" });
  refreshCurrentView();
  if (s) {
    toast("Set deleted", {
      label: "Undo",
      run: async () => {
        const { id: _id, created_at: _c, ...rest } = s;
        await api("/api/sets", { json: rest });
        refreshCurrentView();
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
  if (!state.user) { slot.innerHTML = ""; return; }
  const sets = await api(`/api/users/${state.user.id}/sets?limit=50`);
  const today = new Date().toDateString();
  const todays = sets.filter((s) => toDate(s.created_at).toDateString() === today);
  slot.innerHTML = todays.length
    ? `<h3>Today</h3>${todays.map(entryRow).join("")}`
    : "";
}

function showPlan(view, plan) {
  const slot = $(`[data-view="${view}"] [data-plan-slot]`);
  slot.innerHTML = plan ? planCard(plan) : "";
}

async function saveSet(payload) {
  const body = { user_id: state.user.id, session_id: await sessionId(payload.mode), unit: unit(), ...payload };
  const { plan } = await api("/api/sets", { json: body });
  return plan;
}

// ---------- VOICE ----------

const voice = {
  btn: $("#record"),
  label: $("#record-label"),
  status: $("#voice-status"),
  card: $("#confirm"),
  recorder: null,
  chunks: [],
  stream: null,
  pressedAt: 0,
  startedAt: null,   // first press for this set (for log_seconds)
  parsed: null,
  timer: null,
  wantStop: false,
};

function setVoiceStatus(msg, isError = false) {
  voice.status.textContent = msg;
  voice.status.classList.toggle("error", isError);
}

async function startRecording() {
  if (!requireUser()) return;
  if (voice.recorder?.state === "recording") return;
  if (!navigator.mediaDevices?.getUserMedia) {
    setVoiceStatus("Mic needs HTTPS. Open the Tailscale https:// link, or type below.", true);
    return;
  }
  voice.wantStop = false;
  voice.pressedAt = performance.now();
  voice.startedAt ??= voice.pressedAt;
  try {
    voice.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch (err) {
    setVoiceStatus("Microphone blocked. Allow it in the browser, or type below.", true);
    return;
  }
  voice.chunks = [];
  voice.recorder = new MediaRecorder(voice.stream);
  voice.recorder.ondataavailable = (e) => e.data.size && voice.chunks.push(e.data);
  voice.recorder.onstop = onRecordingStopped;
  voice.recorder.start();
  voice.btn.classList.add("recording");
  setVoiceStatus("Listening… let go when you're done");
  const t0 = performance.now();
  voice.timer = setInterval(() => (voice.label.textContent = `0:${String(Math.floor((performance.now() - t0) / 1000)).padStart(2, "0")}`), 250);
  if (voice.wantStop) stopRecording(); // released while the permission prompt was up
}

function stopRecording() {
  voice.wantStop = true;
  if (voice.recorder?.state === "recording") voice.recorder.stop();
}

async function onRecordingStopped() {
  clearInterval(voice.timer);
  voice.label.textContent = "Hold";
  voice.btn.classList.remove("recording");
  voice.stream?.getTracks().forEach((t) => t.stop());
  const held = performance.now() - voice.pressedAt;
  if (held < 600) {
    setVoiceStatus("Hold the button while you talk.", true);
    return;
  }
  const type = voice.recorder.mimeType || "audio/webm";
  const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
  const form = new FormData();
  form.append("file", new Blob(voice.chunks, { type }), `set.${ext}`);
  voice.btn.classList.add("busy");
  setVoiceStatus("Transcribing and reading your set…");
  try {
    showConfirm(await api("/api/log/audio", { method: "POST", body: form }));
  } catch (err) {
    setVoiceStatus(err.message, true);
  } finally {
    voice.btn.classList.remove("busy");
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
  setRpe($("[data-rpe]", voice.card), e.rpe ?? null);
  $("#transcript").textContent = result.transcript;
  const badge = $("#parser-badge");
  badge.textContent = result.parser === "llm" ? "Read by Qwen" : "Read by rules (LLM offline)";
  badge.classList.toggle("llm", result.parser === "llm");
  voice.card.hidden = false;
  showPlan("voice", null);
  setVoiceStatus(result.exercise_id ? "Looks right? Save it." : "Pick the lift, then save.");
  voice.card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function resetVoice() {
  voice.card.hidden = true;
  voice.parsed = null;
  voice.startedAt = null;
}

voice.btn.addEventListener("pointerdown", (e) => { e.preventDefault(); voice.btn.setPointerCapture?.(e.pointerId); startRecording(); });
voice.btn.addEventListener("pointerup", stopRecording);
voice.btn.addEventListener("pointercancel", stopRecording);
voice.btn.addEventListener("contextmenu", (e) => e.preventDefault());
voice.btn.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startRecording(); } });
voice.btn.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") stopRecording(); });

$("#type-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!requireUser()) return;
  const input = e.target.elements.text;
  if (!input.value.trim()) return;
  voice.startedAt ??= performance.now();
  setVoiceStatus("Reading your set…");
  try {
    showConfirm(await api("/api/log/text", { json: { text: input.value } }));
    input.value = "";
  } catch (err) {
    setVoiceStatus(err.message, true);
  }
});

$("[data-discard]").addEventListener("click", () => { resetVoice(); setVoiceStatus("Discarded."); });

voice.card.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = voice.card.elements;
  const p = voice.parsed;
  const entry = {
    exercise_id: f.exercise_id.value || null,
    sets: Number(f.sets.value),
    reps: Number(f.reps.value),
    weight: f.weight.value === "" ? null : Number(f.weight.value),
    rpe: getRpe($("[data-rpe]", voice.card)),
  };
  const e0 = p.entry;
  const edited = entry.exercise_id !== (p.exercise_id || null) || entry.sets !== e0.sets || entry.reps !== e0.reps
    || entry.weight !== (e0.weight ?? null) || entry.rpe !== (e0.rpe ?? null);
  try {
    const plan = await saveSet({
      ...entry, mode: "voice", exercise_spoken: e0.exercise, notes: e0.notes, transcript: p.transcript,
      parser: p.parser, edited_by_user: edited,
      log_seconds: voice.startedAt ? (performance.now() - voice.startedAt) / 1000 : null,
    });
    resetVoice();
    setVoiceStatus("Saved. Hold to log the next one.");
    showPlan("voice", plan);
    renderToday("voice");
  } catch (err) {
    setVoiceStatus(err.message, true);
  }
});

// ---------- MANUAL ----------

const manual = { form: $("#manual"), startedAt: null };

function markManualStart() { manual.startedAt ??= performance.now(); }

manual.form.addEventListener("pointerdown", markManualStart, true);
manual.form.addEventListener("focusin", markManualStart);

$$(".stepper", manual.form).forEach((st) => {
  const input = $("input", st);
  const step = () => Number(st.dataset.step);
  const clamp = (v) => Math.min(Number(st.dataset.max), Math.max(Number(st.dataset.min), v));
  $("[data-dec]", st).onclick = () => (input.value = clamp((Number(input.value) || 0) - step()));
  $("[data-inc]", st).onclick = () => (input.value = clamp((Number(input.value) || 0) + step()));
});

manual.form.elements.exercise_id.addEventListener("change", async (e) => {
  // Prefill with the plan for this lift, like Strong/Hevy show "previous".
  if (!state.user || !e.target.value) return;
  try {
    const p = await api(`/api/users/${state.user.id}/plan/${encodeURIComponent(e.target.value)}`);
    const f = manual.form.elements;
    f.sets.value = p.next_sets; f.reps.value = p.next_reps; f.weight.value = p.next_weight ?? 0;
  } catch { /* first time on this lift */ }
});

manual.form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!requireUser()) return;
  const f = manual.form.elements;
  if (!f.exercise_id.value) { toast("Pick a lift first"); return; }
  const weight = Number(f.weight.value);
  try {
    const plan = await saveSet({
      mode: "manual", parser: "manual", exercise_id: f.exercise_id.value,
      exercise_spoken: exName(f.exercise_id.value),
      sets: Number(f.sets.value), reps: Number(f.reps.value), weight: weight > 0 ? weight : null,
      rpe: getRpe($("[data-rpe]", manual.form)),
      log_seconds: manual.startedAt ? (performance.now() - manual.startedAt) / 1000 : null,
    });
    manual.startedAt = null;
    setRpe($("[data-rpe]", manual.form), null);
    toast("Set saved");
    showPlan("manual", plan);
    renderToday("manual");
  } catch (err) {
    toast(err.message);
  }
});

// ---------- YOU ----------

function sparkline(points) {
  const ys = points.map((p) => p.weight ?? p.reps);
  if (ys.length < 2) return "";
  const W = 120, H = 36, min = Math.min(...ys), max = Math.max(...ys), span = max - min || 1;
  const xy = ys.map((y, i) => [(i / (ys.length - 1)) * W, H - ((y - min) / span) * (H - 6) - 3]);
  const d = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  const [lx, ly] = xy[xy.length - 1];
  return `<svg viewBox="0 0 ${W} ${H}" aria-hidden="true"><path d="${d}"/><circle cx="${lx}" cy="${ly}" r="3"/></svg>`;
}

async function renderYou() {
  renderSystem();
  if (!state.user) {
    $("#you-title").textContent = "You";
    $("#tiles").innerHTML = $("#plans").innerHTML = $("#progress").innerHTML = $("#compare").innerHTML = "";
    $("#history").innerHTML = '<p class="empty">Pick who is lifting to see a plan.</p>';
    return;
  }
  $("#you-title").textContent = state.user.name;
  const [stats, plans, sets] = await Promise.all([
    api(`/api/users/${state.user.id}/stats`),
    api(`/api/users/${state.user.id}/plan`),
    api(`/api/users/${state.user.id}/sets?limit=200`),
  ]);

  $("#tiles").innerHTML = [
    [stats.training_days, "training days"],
    [stats.total_sets, "sets logged"],
    [stats.volume >= 10000 ? `${(stats.volume / 1000).toFixed(1)}t` : stats.volume, `volume (${unit()})`],
  ].map(([b, s]) => `<div class="tile"><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join("");

  $("#plans").innerHTML = plans.length
    ? plans.map((p) => planCard(p, { heading: "Next" })).join("")
    : '<p class="empty">Log a lift and your next session shows up here.</p>';

  const prog = Object.entries(stats.progress);
  $("#progress").innerHTML = prog.length
    ? prog.map(([id, pts]) => {
      const last = pts[pts.length - 1];
      return `<div class="card spark-row"><div><div class="entry-name">${esc(exName(id))}</div>
        <div class="entry-sub">${pts.length} log${pts.length > 1 ? "s" : ""} · last ${last.sets}×${last.reps} @ ${esc(fmtWeight(last.weight))}</div></div>
        ${sparkline(pts) || '<span class="entry-sub">log again to see a trend</span>'}</div>`;
    }).join("")
    : '<p class="empty">No lifts yet.</p>';

  const m = stats.by_mode;
  const tile = (mode, label) => {
    const x = m[mode];
    const t = x.avg_log_seconds != null ? `${x.avg_log_seconds}<small>s</small>` : "–";
    const ed = x.edited_rate != null && mode === "voice" ? ` · ${Math.round(x.edited_rate * 100)}% corrected` : "";
    return `<div class="tile"><b>${t}</b><span>${label}: ${x.entries} entr${x.entries === 1 ? "y" : "ies"}, avg time to log${ed}</span></div>`;
  };
  $("#compare").innerHTML = tile("voice", "Voice") + tile("manual", "Manual");

  const groups = {};
  for (const s of sets) {
    const d = toDate(s.created_at).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
    (groups[d] ||= []).push(s);
  }
  $("#history").innerHTML = sets.length
    ? Object.entries(groups).map(([d, xs]) => `<h3>${esc(d)}</h3>${xs.map(entryRow).join("")}`).join("")
    : '<p class="empty">Nothing logged yet.</p>';
}

async function renderSystem() {
  try { state.health = await api("/api/health"); } catch { state.health = null; }
  const h = state.health;
  $("#system").innerHTML = h ? `
    <div class="sys-row"><span><span class="dot ${h.stt.ok ? "ok" : ""}"></span>Speech-to-text</span><span>Whisper ${esc(h.stt.model)} (${esc(h.stt.backend)})</span></div>
    <div class="sys-row"><span><span class="dot ${h.llm.ok ? "ok" : ""}"></span>Language model</span><span>${h.llm.ok ? esc(h.llm.model) : "offline: rules parser + template explanations"}</span></div>
    <div class="sys-row"><span><span class="dot ok"></span>Exercises</span><span>${h.exercises} core lifts</span></div>
    <div class="sys-row"><span>Runs on</span><span>${esc(location.host)}</span></div>` : '<p class="empty">Server unreachable</p>';
}

// ---------- routing ----------

function refreshCurrentView() {
  if (state.view === "you") renderYou().catch((e) => toast(e.message));
  else renderToday(state.view).catch(() => {});
}

function route() {
  const v = (location.hash || "#voice").slice(1);
  state.view = ["voice", "manual", "you"].includes(v) ? v : "voice";
  $$(".view").forEach((s) => (s.hidden = s.dataset.view !== state.view));
  $$(".tabbar a").forEach((a) => a.setAttribute("aria-current", a.dataset.tab === state.view ? "page" : "false"));
  refreshCurrentView();
}
window.addEventListener("hashchange", route);

// ---------- boot ----------

(async function boot() {
  state.sessions = store.get("spotter.sessions", {});
  try {
    state.exercises = await api("/api/exercises");
  } catch {
    toast("Can't reach the Spotter server");
  }
  fillExerciseSelect($("#manual").elements.exercise_id, null);
  $$("[data-rpe]").forEach(buildRpe);
  $$("[data-rpe]").forEach((c) => setRpe(c, null));

  const saved = store.get("spotter.user");
  if (saved) {
    try {
      const users = await api("/api/users");
      state.user = users.find((u) => u.id === saved.id) || null;
    } catch { state.user = null; }
  }
  renderUserChip();
  route();
  if (!state.user) openUserSheet();

  // Tell the lifter early if voice won't work here (needs HTTPS or localhost).
  if (!window.isSecureContext) setVoiceStatus("Voice needs the https:// Tailscale link. You can still type below.", true);
})();
