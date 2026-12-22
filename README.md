# Spotter

Voice-first workout logger that offers you ways to train next session, checks them, and explains why.
Generative AI course project (4036GENAIY, 2026–27).

## How it works
The browser records a set → **Whisper** (`large-v3-turbo`, local GPU or CPU) → **Qwen3.5-2B** (transcript → JSON)
→ exercise matching against an open dataset + SQLite log → **rules planner** (safe next weight + deterministic template explanation by default)
→ **Qwen3.5-2B** (proposes two alternative next sessions) → **rule checks** on every
proposed number → the lifter **picks one option or declines** them all.

The model proposes, the rules check, the lifter decides. After each saved set the app offers up to three plan
options for that lift: the rules' standard step and two Qwen alternatives (e.g. a heavier day, an extra set, a
technique day with a focus cue). Every Qwen number is held to the rules' caution (at most one plate step up,
never heavier after a grind, at most one set more or fewer and one more rep per set, no extra work at the same weight after a
grind; `backend/app/planner/options.py`); a trimmed option is marked "checked" and keeps Qwen's label only if it
still fits. The pick becomes the plan; each offer and answer is stored so the app is ready to measure plan
acceptance and follow-through in future user studies. Effort (RPE) is decided by
rules too: a spoken RPE number wins, then an explicit word list (`"tough"` = 8.5, `"easy"` = 6.5), and the
LLM's own guess only when neither appears (`backend/app/llm/effort.py`, chosen on the dev split). Standard plan
explanations default to the deterministic template (`USE_LLM_EXPLANATIONS = False` in `backend/app/config.py`)
after the 5/20 offline explanation check, while Qwen handles voice extraction and next-session plan options
(checked by fixed rules). If Ollama is not running, a regex parser and rule-based plan alternatives take over
automatically (and the regex parser doubles as the baseline in the extraction evaluation).

The app has three tabs:

| Tab | What it is for |
| --- | --- |
| **Voice** | Tap the button (it turns green), say the set, tap again, check the card, save. |
| **Manual** | Keypad/stepper logging like Strong or Hevy. |
| **You** | The individual view: next-session plan for every lift with a reason, personal records, progress, voice-vs-manual timing, history. |

Each lifter has their own log and plan. The app ships with 14 built-in core lifts; you can add your own
(see **Custom lifts** below) and they work in Voice, Manual and the planner like the built-in ones.

## Features
**Logging**
- **Voice**: say the set in one sentence, check the card, save. Whisper and Qwen run on this computer.
- **Manual**: steppers that start from your plan for that lift.
- **Reps per set**: when the sets were not all the same, enter each one (e.g. 6, 6, 5).
- **Full 1–10 RPE scale**: with half steps from 6 up, and a short description of each value.
- **Plate calculator**: for barbell lifts, shows the plates to load on each side (20 kg or 45 lb bar).
- **Custom lifts**: add your own lifts, with the names you say for them.

**Planning**
- **Progression rules**: add reps from 5 up to 8, then add one plate step and start again at 5. A near-failure session
  holds the weight, two in a row at the same weight drop it by about 10%, and a set that fell short of its reps
  repeats the session (`backend/app/planner/rules.py`).
- **Plan options**: pick the standard step or one of two Qwen ideas (rule-based ones when Qwen is off), or decline
  them all.
- **Plan explanations**: standard plan explanations default to the deterministic template (`USE_LLM_EXPLANATIONS = False`
  in `backend/app/config.py`) after the 5/20 offline check; if LLM explanations are enabled, any Qwen text that is too long,
  invents a number, writes a wrong weight or shows a code name such as `add_weight` is replaced by the fixed template
  (`backend/app/llm/checks.py`).

**During and after the workout**
- **Rest timer**: starts after each saved set: 3 min for a heavy set (weighted, 5 reps or fewer), 2 min for a
  moderate one, 90 s for bodyweight or 12+ reps, and 1 min more at RPE 9 or higher. You can add or take off 30 s, or skip it.
- **Spoken rest cues**: reads the saved set back, warns at 10 seconds and says when rest is over. On by default after a
  voice log; the speaker button turns it on or off.
- **Finish workout**: reviews the lifts, sets, reps and volume, then saves the workout with the plan for the whole next
  session.
- **Personal records**: a notice when you beat your heaviest weight or your estimated one-rep max, and the best of each
  lift on the You tab. The estimate uses the Epley formula, for sets of up to 12 reps.
- **Progress and history**: a trend line per lift, average logging time by voice and by hand, and every logged set.

## Requirements
- Python 3.11+ (developed with 3.12) and [uv](https://docs.astral.sh/uv/) for the setup commands below
- NVIDIA GPU recommended (developed on an RTX 4060 Ti, 8 GB); Whisper falls back to CPU (also tested on an
  Apple M1 Pro)
- [Ollama](https://ollama.com) with `qwen3.5:2b` (optional: without it, regex + templates are used).
  macOS: `brew install ollama`

## Setup (once)
Windows (PowerShell):
```powershell
uv venv --python 3.12 $HOME\.venvs\spotter
uv pip install --python $HOME\.venvs\spotter\Scripts\python.exe -r requirements.txt
ollama pull qwen3.5:2b
& $HOME\.venvs\spotter\Scripts\python.exe scripts\download_models.py
```
macOS/Linux: the same with `~/.venvs/spotter/bin/python`. Paths and model settings are hardcoded in
`backend/app/config.py`.

`data/exercises/exercises.json` is committed. To rebuild it from the open dataset:
`python scripts/seed_exercises.py`.

## Run
```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```
(`scripts/start.sh` on macOS/Linux.) The script starts Ollama if needed and serves the app on
http://localhost:8000. Everything runs on this computer; nothing is exposed to the network. Open the app in a
browser on the same computer: browsers allow the microphone on `localhost`, so Voice works there.

The first voice log after start-up takes a few seconds while Whisper loads (onto the GPU if there is one), and the first LLM
call up to ~40 s while Qwen loads. After that a spoken set takes about 1 s (Whisper ≈ 0.5 s, Qwen ≈ 0.7 s on
the RTX 4060 Ti; both together use about 5 of the 8 GB).

To check everything is up, open http://localhost:8000/api/health. It should show `"ok": true` for both
`stt` (Whisper) and `llm` (Qwen); `llm: false` means Ollama is off and the regex/template fallback is in use.
Each saved set also records which parser read it (`parser = llm` or `rules`) in `data/spotter.db`.

## How to use
1. Open the app and pick who is lifting (or add a name and kg or lb).
2. **Voice**: tap the mic button (it turns green while listening) and say e.g. *"squats, four sets of five at 80, the last one was a grind"*.
   Tap it again to stop (it also stops by itself after 30 s). Check the card (exercise, sets, reps, weight, effort), fix anything wrong, tap **Save set**.
   If the sets were not all the same, tap *Reps differed between sets?* and enter each one.
   The next-session plan for that lift appears with a short reason, and below it **Pick your next session**:
   the standard step plus two Qwen ideas (checked by the rules). Tap one to make it your plan, or
   *None of these* to plan it yourself.
3. **Manual**: pick the lift (it prefills from your plan), adjust with − / +, optionally tap an effort, **Save set**.
4. **Rest**: the timer starts when you save a set. Use −30 / +30 or **Skip**, and the speaker button for spoken cues.
5. **Finish workout**: when you are done, tap **Finish workout** to review it, then **End workout** to save it and see
   your whole next session. *Next workout plan* on the You tab opens it again.
6. **You**: your next session for every lift, why it changed, personal records, progress lines, how long logging took
   in each mode, and your full history (tap × to delete, with undo).
7. **Custom lifts**: tap **+** next to *Your lifts* (or **+ New lift** on the Voice/Manual card). Give it a
   name, the words you say for it (aliases, e.g. *"RDL"*), equipment, muscles and whether it is bodyweight.
   Custom lifts can be edited or deleted; deleting one keeps its logged sets in your history.
   Built-in lifts cannot be changed.

Effort is RPE from 1 to 10: 10 = nothing left, 9 = one rep left, 8 = two left. "A grind" is read as 9.5.

## Tests
```powershell
& $HOME\.venvs\spotter\Scripts\python.exe -m pytest            # LLM test is skipped if Ollama is off
```
GitHub Actions runs the tests and a syntax check of `frontend/app.js` on every push and pull request
(`.github/workflows/tests.yml`).

## Troubleshooting
- **`No module named backend.app.llm.extractor`** (or another file "missing"): if the repo sits in a synced
  folder such as Google Drive, the sync client can rename a file to `name (1).py`. Run `git status`, then
  `git restore <path>` to bring the original back and delete the copy.
- **pytest `PermissionError` on `pytest-of-<user>`**: pass a different temp folder, e.g.
  `pytest --basetemp $HOME\.pytest_tmp -p no:cacheprovider`.
- **"No speech heard"**: tap once before you start talking and again after you finish.
- **Voice says the mic is not available**: open the app at `http://localhost:8000` (not the computer's IP
  address); browsers only allow the microphone on `localhost` or HTTPS.

## Evaluation
The offline evaluation has three parts (plus built-in plan-acceptance logging ready for future user studies):

1. **Speech-to-text & extraction (recorded dataset):** The 100-line recording script is in
   `docs/recording_script.md` and its ground-truth labels are in `data/labelled/script.jsonl`. Four speakers
   with different accents (3 team members + 1 student volunteer) recorded 99 sentences (100 clips total, 4.9 MB
   in `data/recordings/<Speaker>/sNNN.<ext>`; `s056` was never recorded and is marked `excluded`; `s050` was
   recorded by two speakers). Every 5th line is the **dev** split (20 lines, used to tune); the other 79
   recorded lines are the **test** split.
2. **Plan explanation check (synthetic histories):** `eval/explanation_check.py` runs `explain()` on 20
   synthetic workout histories covering 5 of the 6 progression rules (`add_weight`, `add_rep`, `hold_after_grind`,
   `deload`, `bodyweight_add_rep`; `repeat_missed` needs the reps of each set, which these histories do not have),
   compares Qwen's output against the deterministic template, automatically
   checks word count (≤ 40 words), planned load mention, and no invented numbers, and writes
   `eval/outputs/explanation_check.csv` for reviewing rule-reasoning accuracy.
3. **Plan options check (synthetic histories):** `eval/options_check.py` runs `Qwen3.5-2B` (`temperature=0.7`)
   on the same 20 synthetic histories, comparing raw proposals against the output after `guard()`, deduplication,
   and rule fallbacks, and writes `eval/outputs/options_check.csv` and `eval/outputs/options_check.json`.
4. **Future user-study instrumentation (`eval/plan_acceptance.py`):** Counts plan acceptance, Qwen vs. rules
   picks, and next-session follow-through from `data/spotter.db` (same counting as `/api/users/{id}/stats`,
   `backend/app/planner/acceptance.py`).

To reproduce from the repo root (with Ollama running):
```powershell
# 1. Speech-to-text WER -> eval/outputs/wer_<split>.csv + transcripts_<split>.jsonl
python -m eval.wer --split test

# 2. Extraction on script text (isolates parsers) and on Whisper transcripts (end to end)
python -m eval.extraction_accuracy --split test
python -m eval.extraction_accuracy --source whisper --split test

# 3. Synthetic plan explanation check -> eval/outputs/explanation_check.csv
python -m eval.explanation_check

# 4. Synthetic plan options check -> eval/outputs/options_check.{csv,json}
python -m eval.options_check

# 5. Optional future user study: plan acceptance from DB -> eval/outputs/plan_acceptance.json
python -m eval.plan_acceptance                      # or --db <copy of spotter.db>, --exclude <test lifters>
```
`wer.py` and `extraction_accuracy.py` accept `--split test|dev|all` (default `test`), and
`extraction_accuracy.py` accepts `--tag NAME` so before/after runs do not overwrite each other.

### Results (test split, n = 79)
All CSVs and transcripts are in `eval/outputs/` (`_before` = before the effort rules, `_after` = current):

- **Whisper `large-v3-turbo` WER:** **8.0%** overall across the 4 speakers (Arya 3.9%, Irina 5.5%, Aaron 8.9%, Gabriel 14.7%); worst on shorthand, spoken RPE, decimals and pounds.

| Input | Parser | All fields correct | RPE correct (±0.5) | Failed to parse |
| --- | --- | ---: | ---: | ---: |
| Script text | Regex baseline | 88.6% (70/79) | 93.7% | 1 |
| Script text | Qwen3.5-2B (before effort rules) | 79.7% (63/79) | 88.6% | 0 |
| Script text | Qwen3.5-2B (with effort rules) | **87.3%** (69/79) | **96.2%** | 0 |
| Whisper audio | Regex baseline | 72.2% (57/79) | 77.2% | 12 |
| Whisper audio | Qwen3.5-2B (before effort rules) | 67.1% (53/79) | 88.6% | 0 |
| Whisper audio | Qwen3.5-2B (with effort rules) | **73.4%** (58/79) | **96.2%** | 0 |

Dev split RPE accuracy rose from 19/20 → 20/20 (script text) and 18/21 → 20/21 (Whisper audio; `s050` was
recorded by two speakers). *Report caveat:* test errors had been inspected before adding the effort rules,
though the rule change itself was chosen on dev lines only and reuses the pre-existing effort word list.

### Plan explanation results (synthetic, n = 20)
Results in `eval/outputs/explanation_check.csv` (4 synthetic histories per rule, median 0.51 s per call):

| Metric | Qwen3.5-2B | Template fallback |
| --- | ---: | ---: |
| Within 40-word limit | 55% (11/20) | 100% (20/20) |
| Mentions next load | 25% (5/20) | 100% (20/20) |
| No invented numbers | 95% (19/20) | 100% (20/20) |
| Rule reasoning accurate (manual review) | **25% (5/20)** | 100% (20/20) |

Although Qwen3.5-2B rarely invents numbers (1/20: `"1.5kg"` in `e03`), it frequently drops the target weight,
flips top/bottom of the rep range (`e02`, `e04`), misstates why a rep or weight was added (`e01`, `e05`–`e08`),
and once generated unsafe coaching advice (`e20`: *"keep pushing until your form breaks down completely"*).
This supports keeping all progression math deterministic and motivates using templates (or a stronger/tighter
explainer) in safety-sensitive fitness coaching.

### Plan options results (synthetic, n = 20, `temperature=0.7`)
Results in `eval/outputs/options_check.csv` and `eval/outputs/options_check.json` (run on a Google Colab Tesla T4 GPU, median 2.68 s per scenario):

| Measure | Count | Share |
| --- | ---: | ---: |
| Valid structured JSON returned | 20 / 20 | 100.0% |
| Scenarios keeping ≥ 1 Qwen alternative | 19 / 20 | 95.0% |
| Evaluated Qwen proposals (first 2 per scenario) | 39 | — |
| Passed `guard()` unchanged | 9 / 39 | 23.1% |
| Numbers trimmed by `guard()` (and reason replaced) | 30 / 39 | 76.9% |
| Labels rewritten by `guard()` | 19 / 39 | 48.7% |
| Dropped as duplicates after checks | 12 / 39 | 30.8% |
| Final alternative slots kept from Qwen / filled by rule fallback | 27 / 11 (of 38) | 71.1% / 28.9% |

### Open work
- Remaining extraction errors are mostly Whisper mishearing numbers (e.g. *"at fifty"* → *"and 50"*); shorthand and spoken RPE are the hardest categories.
- Standard plan explanations now default to the deterministic template (`USE_LLM_EXPLANATIONS = False` in `backend/app/config.py`) given the 5/20 (25%) rule-reasoning score from Qwen3.5-2B; testing a stricter prompt or larger model for natural-language explanations remains future work.

## Project layout
```
backend/app/
  config.py        hardcoded project paths and model constants
  main.py          FastAPI routes (users, sessions, audio logging, sets, plans, plan options, workouts, stats)
  pipeline.py      audio -> transcript -> SetEntry -> exercise id
  stt/             Whisper (faster-whisper), GPU with CPU fallback
  llm/             Ollama client, extractor (+ regex fallback), effort rules, explainer + checks, prompts
  planner/rules.py deterministic progression rules
  planner/options.py  plan options: Qwen alternatives + rule checks; acceptance.py counts picks vs declines
  planner/workout.py  Finish workout: totals and overview; records.py: personal records and estimated one-rep max
  exercises/       fuzzy matching of spoken names to the dataset and custom lifts
  db/              SQLite models (users, sessions, logged sets, reps per set, custom lifts, plan offers, saved workouts)
frontend/          web app (Voice / Manual / You), including the rest timer and plate calculator
scripts/           start, seed exercises, download models
eval/              wer.py, extraction_accuracy.py, explanation_check.py, options_check.py, plan_acceptance.py, outputs/
data/, docs/, tests/
.github/workflows/ runs the tests on GitHub
```

## Use of generative AI
- Inside the system: Whisper (`large-v3-turbo`) for speech-to-text and Qwen3.5-2B for extraction, plan alternatives and explanations, both run locally.
- Implementation: Claude Code (Anthropic) helped scaffold the server, web app and start scripts, and later implement the plan options, deterministic rule checks (`guard`) and acceptance script. We reviewed the code, checked it with automated tests (`pytest`) and interactive use, and rewrote parts of it.
- Final evaluation and report revision (22 Dec 2026): Antigravity with Gemini (Google) helped audit the evaluation design, write and run `eval/options_check.py` on Google Colab, restructure the report around the three offline evaluations, and verify numbers and references against the raw evaluation outputs.

## Milestones
| Date | Milestone |
| --- | --- |
| 4 Nov 2026 | Proposal submitted |
| 12 Nov 2026 | Repository scaffold: pipeline outline, rules planner, voice page |
| 18 Nov 2026 | Working pipeline: exercise dataset, per-user log, LLM with regex fallback, plans with explanations |
| 18 Nov 2026 | Web app with Voice, Manual and You tabs; runs on the home PC |
| Weeks 10–11 | Record 99 sentences (4 speakers), label them, run WER, extraction, and synthetic explanation evaluation |
| 2 Dec 2026 | Custom lifts, personas, UI fixes |
| 3 Dec 2026 | Final version: full end-to-end test with Whisper + Qwen3.5-2B on the home PC |
| 7 Dec 2026 | Demo slides |
| 9 / 11 Dec 2026 | Demo and results |
| 13 Dec 2026 | Finish workout, reps per set, plate calculator, rest timer, personal records, full RPE scale, explanation checks, tests on GitHub |
| 15 Dec 2026 | Plan options (Qwen proposes, rules check, lifter picks or declines) and plan-acceptance instrumentation |
| 22 Dec 2026 | Offline plan-options evaluation (`eval/options_check.py`) on Colab GPU and final report polish |
| 23 Dec 2026 | Final report |

## Task allocation
| Member | Area |
| --- | --- |
| Aaron | Phone app UI (Voice / Manual / You tabs, voice recording UI), custom lifts management, personas |
| Arya | Evaluation (WER, extraction accuracy, explanation check), recording dataset (script, labels, speaker recordings), rule-based effort/RPE word list, Finish workout, reps per set and the repeat-missed rule, full RPE scale, plate calculator, rest timer with spoken cues, personal records, explanation checks, tests on GitHub |
| Gabriel | Backend pipeline (Whisper, Qwen extraction, rules planner, explainer), local deployment, end-to-end testing |
