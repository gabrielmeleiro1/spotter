# Spotter

Voice-first workout logger that adapts your next session and explains why.
Generative AI course project (4036GENAIY, 2026–27).

## How it works
Phone browser records a set → **Whisper** (speech-to-text, local GPU) → **Qwen3.5-2B** (transcript → JSON)
→ exercise matching against an open dataset + SQLite log → **rules planner** (safe next weight)
→ **Qwen3.5-2B** (explains the change in plain words).

The rules decide every number; the LLM only reads the set and explains the plan. If the LLM is not
running, a regex parser and template explanations take over, so the app still works (and the regex
parser doubles as the baseline in the extraction evaluation).

The app has three tabs:

| Tab | What it is for |
| --- | --- |
| **Voice** | Hold the button, say the set, check the card, save. Can also type a sentence. |
| **Manual** | Keypad/stepper logging like Strong or Hevy: the baseline for the user study. |
| **You** | The individual view: next-session plan for every lift with a reason, progress, voice-vs-manual timing, history. |

Each lifter (or study participant code, e.g. `P03`) has their own log and plan.

## Requirements
- Python 3.11+ (developed with 3.12)
- NVIDIA GPU recommended (developed on an RTX 4060 Ti, 8 GB); Whisper falls back to CPU
- [Ollama](https://ollama.com) for the LLM (optional: without it the rules parser is used)
- [Tailscale](https://tailscale.com) to reach the server from a phone over HTTPS (the mic needs HTTPS)

## Setup (once)
Windows (PowerShell):
```powershell
uv venv --python 3.12 $HOME\.venvs\spotter
uv pip install --python $HOME\.venvs\spotter\Scripts\python.exe -r requirements.txt
copy .env.example .env
ollama pull qwen3.5:2b
& $HOME\.venvs\spotter\Scripts\python.exe scripts\download_models.py
```
macOS/Linux: the same with `~/.venvs/spotter/bin/python`. The venv lives outside the repo on purpose
(the repo sits in Google Drive, which should not sync thousands of package files).

`data/exercises/exercises.json` is committed. To rebuild it from the open dataset:
`python scripts/seed_exercises.py`.

## Run
```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```
(`scripts/start.sh` on macOS/Linux.) The script starts Ollama if needed, runs
`tailscale serve --bg --https=443 8000`, prints the phone link and starts the server on
`127.0.0.1:8000`. Tailscale serve keeps the app private to our tailnet; nothing is exposed to the internet.

- On the PC: http://localhost:8000
- On a phone: install Tailscale, sign in to the same tailnet, open `https://<pc-name>.<tailnet>.ts.net`
  (the start script prints it). Add it to the home screen for a full-screen app.
- Stop sharing: `tailscale serve --https=443 off`

The first voice log after start-up can take a few seconds while Whisper loads onto the GPU.

## How to use
1. Open the app and pick who is lifting (or add a name / participant code and kg or lb).
2. **Voice**: hold the orange button and say e.g. *"squats, four sets of five at 80, the last one was a grind"*.
   Let go. Check the card (exercise, sets, reps, weight, effort), fix anything wrong, tap **Save set**.
   The next-session plan for that lift appears with a short reason.
3. **Manual**: pick the lift (it prefills from your plan), adjust with − / +, optionally tap an effort, **Save set**.
4. **You**: your next session for every lift, why it changed, progress lines, how long logging took
   in each mode, and your full history (tap × to delete, with undo).

Effort is RPE: 10 = nothing left, 9 = one rep left, 8 = two left. "A grind" is read as 9.5.

## Tests
```powershell
& $HOME\.venvs\spotter\Scripts\python.exe -m pytest            # LLM test is skipped if Ollama is off
```

## Evaluation
- `eval/wer.py` – word error rate of Whisper on recorded logs
- `eval/extraction_accuracy.py` – field accuracy vs hand labels
- `eval/user_study/` – voice vs manual logging, Creativity Support Index

Every saved set stores `mode`, `log_seconds`, `parser` and `edited_by_user`, which the study analysis uses.

## Project layout
```
backend/app/
  main.py          FastAPI routes (users, sessions, logging, sets, plans, stats)
  pipeline.py      audio -> transcript -> SetEntry -> exercise id
  stt/             Whisper (faster-whisper), GPU with CPU fallback
  llm/             Ollama client, extractor (+ regex fallback), explainer, prompts
  planner/rules.py deterministic progression rules
  exercises/       fuzzy matching of spoken names to the dataset
frontend/          phone web app (Voice / Manual / You)
scripts/           start, seed exercises, download models
eval/, data/, docs/, tests/
```

## Milestones
| Date | Milestone |
| --- | --- |
| 4 Nov 2026 | Proposal submitted |
| 12 Nov 2026 | Repository scaffold: pipeline outline, rules planner, voice page |
| 18 Nov 2026 | Working pipeline: exercise dataset, per-user log, LLM with regex fallback, plans with explanations |
| 18 Nov 2026 | Phone app with Voice, Manual and You tabs; runs from the home PC over Tailscale HTTPS |
| Weeks 10–11 | Record ~100 clips, label them, run WER and extraction evaluation; user study (8–10 people) |
| 9 / 11 Dec 2026 | Demo and results |
| 23 Dec 2026 | Final report |

## Task allocation
| Member | Area |
| --- | --- |
| Aaron | TODO |
| Arya | TODO |
| Gabriel | Backend pipeline, phone app, home-PC/Tailscale deployment |

## Use of generative AI
- Development: Claude Code (Anthropic) helped write the 18 Nov backend, phone app and start scripts;
  we reviewed the code and checked it with the tests and by using the app. TODO: add the rest of the team's use.
Inside the system: Whisper (speech-to-text) and Qwen3.5-2B (extraction and explanations), both run locally.
