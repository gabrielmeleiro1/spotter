"""Build data/exercises/exercises.json from the open free-exercise-db dataset.

Source: https://github.com/yuhonas/free-exercise-db (Unlicense / public domain).
We keep only the core lifts used in v1, plus their muscles and equipment, and add
the spoken names / gym slang people actually say ("bench", "OHP", "RDL").

Usage:
    python scripts/seed_exercises.py                 # downloads the dataset
    python scripts/seed_exercises.py path/to/exercises.json   # use a local copy
"""
import json
import sys
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/dist/exercises.json"
OUT = Path("data/exercises/exercises.json")

# dataset id -> (short display name, spoken aliases)
CORE = {
    "Barbell_Squat": ("Back squat", ["squat", "squats", "back squat", "barbell squat"]),
    "Front_Barbell_Squat": ("Front squat", ["front squat", "front squats"]),
    "Barbell_Bench_Press_-_Medium_Grip": ("Bench press", ["bench", "bench press", "flat bench", "barbell bench"]),
    "Barbell_Incline_Bench_Press_-_Medium_Grip": ("Incline bench press", ["incline bench", "incline press", "incline"]),
    "Barbell_Deadlift": ("Deadlift", ["deadlift", "deadlifts", "conventional deadlift", "deads"]),
    "Romanian_Deadlift": ("Romanian deadlift", ["rdl", "rdls", "romanian deadlift", "romanian deadlifts"]),
    "Standing_Military_Press": ("Overhead press", ["ohp", "overhead press", "military press", "shoulder press", "press"]),
    "Bent_Over_Barbell_Row": ("Barbell row", ["row", "rows", "barbell row", "bent over row", "bent over rows"]),
    "Pullups": ("Pull-up", ["pull up", "pull ups", "pullups", "pull-ups", "chin up", "chin ups"]),
    "Dips_-_Triceps_Version": ("Dip", ["dip", "dips"]),
    "Wide-Grip_Lat_Pulldown": ("Lat pulldown", ["lat pulldown", "pulldown", "pulldowns", "lat pull down"]),
    "Leg_Press": ("Leg press", ["leg press"]),
    "Barbell_Hip_Thrust": ("Hip thrust", ["hip thrust", "hip thrusts"]),
    "Barbell_Curl": ("Barbell curl", ["curl", "curls", "bicep curl", "biceps curl", "barbell curl"]),
}


def main(src: str | None = None) -> None:
    if src:
        items = json.loads(Path(src).read_text(encoding="utf-8"))
    else:
        with urllib.request.urlopen(URL, timeout=30) as r:
            items = json.loads(r.read().decode("utf-8"))

    by_id = {e["id"]: e for e in items}
    out = []
    for ex_id, (display, aliases) in CORE.items():
        e = by_id.get(ex_id)
        if e is None:
            print(f"warning: {ex_id} not in dataset, skipped")
            continue
        out.append({
            "id": ex_id,
            "name": display,
            "dataset_name": e["name"],
            "aliases": aliases,
            "equipment": e.get("equipment"),
            "primary_muscles": e.get("primaryMuscles", []),
            "secondary_muscles": e.get("secondaryMuscles", []),
            "level": e.get("level"),
            "bodyweight": e.get("equipment") == "body only",
        })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(out)} exercises to {OUT}")


if __name__ == "__main__":
    main(*sys.argv[1:])
