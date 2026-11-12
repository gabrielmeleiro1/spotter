"""Per-field accuracy of the extractor against hand labels (uses reference text, isolating the LLM)."""
import json
import sys
from collections import Counter

from backend.app.llm.extractor import extract

FIELDS = ["exercise", "sets", "reps", "weight", "rpe"]


def main(labels_path: str = "data/labelled/example.jsonl"):
    correct, n = Counter(), 0
    for line in open(labels_path):
        row = json.loads(line)
        pred = extract(row["reference_text"]).model_dump()
        n += 1
        for f in FIELDS:
            correct[f] += pred.get(f) == row["label"].get(f)  # TODO: fuzzy match for exercise, tolerance for rpe
    for f in FIELDS:
        print(f"{f:10s} {correct[f] / n:.0%}")


if __name__ == "__main__":
    main(*sys.argv[1:])
