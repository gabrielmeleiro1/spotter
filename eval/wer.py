"""Word error rate of Whisper on the recorded script clips.

Run from the repo root:  python -m eval.wer [--split test|dev|all]
Writes eval/outputs/transcripts_<split>.jsonl (input for `extraction_accuracy --source whisper`) and wer_<split>.csv.
"""
import argparse
import csv
import json
import time
from collections import defaultdict

import jiwer

from backend.app.config import WHISPER_MODEL
from backend.app.stt import transcribe
from eval.common import OUTPUTS, normalise, recorded_clips


def main(split: str = "test"):
    clips = recorded_clips(split)
    if not clips:
        raise SystemExit("No recordings found in data/recordings/<speaker>/<id>.*")

    rows = []
    for i, c in enumerate(clips, 1):
        t0 = time.perf_counter()
        hyp = transcribe(str(c["audio"]))
        secs = time.perf_counter() - t0
        ref_n, hyp_n = normalise(c["reference_text"]), normalise(hyp)
        rows.append({"id": c["id"], "speaker": c["speaker"], "category": c["category"],
                     "reference": c["reference_text"], "transcript": hyp, "seconds": round(secs, 3),
                     "wer": round(jiwer.wer(ref_n, hyp_n), 4), "ref_norm": ref_n, "hyp_norm": hyp_n,
                     "label": c["label"]})
        print(f"[{i}/{len(clips)}] {c['speaker']}/{c['id']}  wer={rows[-1]['wer']:.2f}  {secs:.2f}s  {hyp}")

    OUTPUTS.mkdir(exist_ok=True)
    with open(OUTPUTS / f"transcripts_{split}.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({k: r[k] for k in ("id", "speaker", "category", "transcript", "label")}) + "\n")
    with open(OUTPUTS / f"wer_{split}.csv", "w", newline="", encoding="utf-8") as f:
        cols = ["id", "speaker", "category", "wer", "seconds", "reference", "transcript", "ref_norm", "hyp_norm"]
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    # Corpus WER: total errors / total reference words (not the mean of per-clip WERs).
    overall = jiwer.wer([r["ref_norm"] for r in rows], [r["hyp_norm"] for r in rows])
    print(f"\nWhisper {WHISPER_MODEL}, split={split}: WER {overall:.3f} on {len(rows)} clips, "
          f"median {sorted(r['seconds'] for r in rows)[len(rows) // 2]:.2f}s per clip")
    for key in ("speaker", "category"):
        groups = defaultdict(list)
        for r in rows:
            groups[r[key]].append(r)
        for name, g in sorted(groups.items()):
            print(f"  {key} {name:12s} WER {jiwer.wer([r['ref_norm'] for r in g], [r['hyp_norm'] for r in g]):.3f}"
                  f"  ({len(g)} clips)")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--split", default="test", choices=["test", "dev", "all"])
    main(p.parse_args().split)
