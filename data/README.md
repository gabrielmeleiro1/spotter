# Data

| Folder | Contents | In git? |
| --- | --- | --- |
| `exercises/` | Open exercise dataset (name, id, muscles, equipment) | Yes |
| `recordings/` | Scripted clips recorded by 4 speakers (3 team members + 1 student volunteer) across 99 sentences (100 clips, 4.9 MB) | Yes (with speakers' consent) |
| `labelled/` | Hand-labelled script (`script.jsonl`, 100 lines with ground-truth labels; `s056` excluded) | Yes |

## Recordings
Four speakers with different accents (3 team members: Aaron, Arya, Gabriel; plus 1 student volunteer: Irina) recorded 25 script lines each via WhatsApp (Aaron `s001`–`s025` as `.flac`; Arya `s026`–`s050`, Gabriel `s050`–`s075` skipping `s056`, and Irina `s076`–`s100` as `.ogg`). Irina's 25 files arrived with identical timestamps, so they were matched one-to-one to `s076`–`s100` by transcribing each clip with Whisper and picking the lowest-WER script line.

## Sources and licences
- Exercise dataset: [free-exercise-db](https://github.com/yuhonas/free-exercise-db) (Unlicense, public domain). We keep 14 core lifts and add spoken aliases (`scripts/seed_exercises.py`).
- Whisper (`large-v3-turbo`): MIT licence
- Qwen3.5-2B: Apache 2.0 licence
