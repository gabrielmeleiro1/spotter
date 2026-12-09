"""Shared helpers for the evaluation scripts: the labelled script, recorded clips and field comparison."""
import json
import re

from backend.app.config import EVAL_OUTPUTS_DIR, RECORDINGS_DIR, SCRIPT_PATH
from backend.app.exercises.matcher import match
from backend.app.llm.rules_parser import words_to_numbers
from backend.app.schemas import SetEntry

OUTPUTS = EVAL_OUTPUTS_DIR
# Audio files in data/recordings that count as clips. The current set is .flac and .ogg; the rest are
# formats phones and chat apps commonly produce (.opus is how WhatsApp saves voice notes).
AUDIO_EXT = {".webm", ".m4a", ".mp4", ".ogg", ".opus", ".aac", ".wav", ".flac", ".mp3", ".aiff"}
FIELDS = ["exercise", "sets", "reps", "weight", "unit", "rpe"]
RPE_TOLERANCE = 0.5  # effort words are fuzzy: "hard" may fairly be 8 or 9
FILLERS = {"um", "uh", "erm", "hmm", "ah"}


def load_script(split: str = "all") -> list[dict]:
    """split: test | dev | all (= test + dev) | every (also lines marked "excluded", e.g. never recorded)."""
    rows = [json.loads(line) for line in SCRIPT_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    if split == "every":
        return rows
    if split == "all":
        return [r for r in rows if r["split"] != "excluded"]
    return [r for r in rows if r["split"] == split]


def recorded_clips(split: str = "all") -> list[dict]:
    """Every recorded clip that matches a script line: the script row plus speaker and audio path."""
    script = {r["id"]: r for r in load_script(split)}
    clips = []
    for path in sorted(RECORDINGS_DIR.glob("*/*")):
        if path.suffix.lower() in AUDIO_EXT and path.stem in script:
            clips.append({**script[path.stem], "speaker": path.parent.name, "audio": path})
    return clips


def normalise(text: str) -> str:
    """Make Whisper output and the script comparable, so WER counts only words that were actually misheard.
    Numbers become digits, units get one spelling, '4x5' becomes '4 by 5', punctuation and fillers go:
    'Four sets of five, 80kg' and 'four sets of five 80 kilos' both become '4 sets of 5 80 kilos'."""
    t = words_to_numbers(text.lower())
    t = re.sub(r"(\d)\s*(kgs?|kilos?|kilograms?)\b", r"\1 kilos", t)
    t = re.sub(r"(\d)\s*(lbs?|pounds?)\b", r"\1 pounds", t)
    t = re.sub(r"(\d)\s*x\s*(\d)", r"\1 by \2", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)|[^\w\s.]", " ", t)  # punctuation, but keep decimal points
    return " ".join(w for w in t.split() if w not in FILLERS)


def compare(pred: SetEntry | None, label: dict) -> dict[str, bool]:
    """Per-field correctness. The exercise counts as right when it maps to the labelled dataset id."""
    if pred is None:
        return {f: False for f in FIELDS}
    w, lw = pred.weight, label["weight"]
    rpe, lrpe = pred.rpe, label["rpe"]
    return {
        "exercise": match(pred.exercise)[0] == label["exercise_id"],
        "sets": pred.sets == label["sets"],
        "reps": pred.reps == label["reps"],
        "weight": (w is None and lw is None) or (w is not None and lw is not None and abs(w - lw) < 0.01),
        "unit": lw is None or pred.unit == label["unit"],  # unit only matters when there is a weight
        "rpe": (rpe is None and lrpe is None) or (rpe is not None and lrpe is not None
                                                  and abs(rpe - lrpe) <= RPE_TOLERANCE),
    }
