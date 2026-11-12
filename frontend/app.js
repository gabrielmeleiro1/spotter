// Voice logging client. Needs HTTPS on a phone for microphone access.
const btn = document.getElementById("record");
const statusEl = document.getElementById("status");
const card = document.getElementById("card");
let recorder, chunks = [], startedAt;

async function start() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  recorder = new MediaRecorder(stream);
  chunks = [];
  startedAt = performance.now();
  recorder.ondataavailable = (e) => chunks.push(e.data);
  recorder.onstop = upload;
  recorder.start();
  statusEl.textContent = "Listening…";
}

function stop() {
  if (recorder && recorder.state === "recording") recorder.stop();
}

async function upload() {
  statusEl.textContent = "Thinking…";
  const form = new FormData();
  form.append("file", new Blob(chunks, { type: recorder.mimeType }), "set.webm");
  const res = await fetch("/api/log/audio", { method: "POST", body: form });
  const data = await res.json();
  showCard(data);
}

function showCard({ transcript, entry, exercise_id }) {
  for (const k of ["exercise", "sets", "reps", "weight", "rpe"]) card.elements[k].value = entry[k] ?? "";
  card.dataset.exerciseId = exercise_id ?? "";
  card.dataset.transcript = transcript;
  document.getElementById("transcript").textContent = `"${transcript}"`;
  card.hidden = false;
  statusEl.textContent = "Check and save";
}

card.addEventListener("submit", async (e) => {
  e.preventDefault();
  // TODO: POST to /api/sets (with session_id, edited_by_user, log_seconds), then GET /api/plan/{id}
});

btn.addEventListener("pointerdown", start);
btn.addEventListener("pointerup", stop);
btn.addEventListener("pointerleave", stop);
