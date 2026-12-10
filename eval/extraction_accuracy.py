"""Per-field accuracy of the extractors (LLM vs regex baseline) against the script labels.

Run from the repo root:
  python -m eval.extraction_accuracy                      # both parsers on the script text (isolates extraction)
  python -m eval.extraction_accuracy --source whisper     # on Whisper transcripts from `python -m eval.wer` (end to end)
Options: --parser llm|rules|both  --split test|dev|all  --tag NAME (added to the output file name, so a
re-run after a change does not overwrite earlier results). Writes eval/outputs/extraction_<source>_<split>[_<tag>].csv.
"""
import argparse
import csv
import json
import time
from collections import defaultdict

import httpx
from pydantic import ValidationError

from backend.app.config import LLM_MODEL
from backend.app.llm import client
from backend.app.llm.extractor import extract
from backend.app.llm.rules_parser import parse
from eval.common import FIELDS, OUTPUTS, compare, load_script

PARSERS = {"llm": extract, "rules": lambda text: parse(text, default_unit="kg")}


def load_rows(source: str, split: str) -> list[dict]:
    """Items to parse, each with a "text" field: the script sentence itself, or Whisper's transcript of it."""
    if source == "reference":
        return [{**r, "speaker": "script", "text": r["reference_text"]} for r in load_script(split)]
    path = OUTPUTS / f"transcripts_{split}.jsonl"
    if not path.exists():
        raise SystemExit(f"No Whisper transcripts at {path}: run `python -m eval.wer --split {split}` first")
    ids = {r["id"] for r in load_script(split)}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [{**r, "text": r["transcript"]} for r in rows if r["id"] in ids]


def run(parser: str, rows: list[dict]) -> list[dict]:
    """Parse every item with one parser and score each field against its label. One result row per item."""
    out = []
    for r in rows:
        t0 = time.perf_counter()
        try:
            pred, error = PARSERS[parser](r["text"]), ""
        except (ValueError, ValidationError, httpx.HTTPError) as e:  # unparseable counts as all fields wrong
            pred, error = None, str(e)[:120]
        ok = compare(pred, r["label"])
        out.append({"parser": parser, "id": r["id"], "speaker": r["speaker"], "category": r["category"],
                    "text": r["text"], "seconds": round(time.perf_counter() - t0, 3), "all_correct": all(ok.values()),
                    **{f"ok_{f}": v for f, v in ok.items()},
                    "pred": pred.model_dump_json() if pred else "", "label": json.dumps(r["label"]), "error": error})
    return out


def report(parser: str, results: list[dict]) -> None:
    """Print per-field accuracy, all-fields accuracy and accuracy per script category."""
    n = len(results)
    name = f"LLM ({LLM_MODEL})" if parser == "llm" else "Regex baseline"
    print(f"\n{name}: {n} items, median {sorted(r['seconds'] for r in results)[n // 2]:.2f}s each")
    for f in FIELDS:
        print(f"  {f:10s} {sum(r['ok_' + f] for r in results) / n:6.1%}")
    print(f"  {'all fields':10s} {sum(r['all_correct'] for r in results) / n:6.1%}"
          f"   (failed to parse: {sum(bool(r['error']) for r in results)})")
    by_cat = defaultdict(list)
    for r in results:
        by_cat[r["category"]].append(r["all_correct"])
    print("  all fields correct by category: "
          + ", ".join(f"{c} {sum(v) / len(v):.0%}" for c, v in sorted(by_cat.items())))


def main(parser: str = "both", source: str = "reference", split: str = "test", tag: str = ""):
    rows = load_rows(source, split)
    parsers = ["rules", "llm"] if parser == "both" else [parser]
    if "llm" in parsers and not client.available():
        raise SystemExit(f"LLM not reachable ({LLM_MODEL}): start Ollama or use --parser rules")
    results = []
    for p in parsers:
        res = run(p, rows)
        report(p, res)
        results += res
    OUTPUTS.mkdir(exist_ok=True)
    out = OUTPUTS / f"extraction_{source}_{split}{'_' + tag if tag else ''}.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)
    print(f"\nPer-item results: {out.relative_to(OUTPUTS.parent.parent)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--parser", default="both", choices=["llm", "rules", "both"])
    p.add_argument("--source", default="reference", choices=["reference", "whisper"])
    p.add_argument("--split", default="test", choices=["test", "dev", "all"])
    p.add_argument("--tag", default="", help="suffix for the output file, e.g. before / after")
    a = p.parse_args()
    main(a.parser, a.source, a.split, a.tag)
