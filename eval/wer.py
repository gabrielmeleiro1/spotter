"""Word error rate of Whisper on labelled recordings."""
import json
import sys

import jiwer

from backend.app.stt import transcribe


def main(labels_path: str = "data/labelled/example.jsonl"):
    refs, hyps = [], []
    for line in open(labels_path):
        row = json.loads(line)
        refs.append(row["reference_text"])
        hyps.append(transcribe(f"data/recordings/{row['audio']}"))
    print(f"WER: {jiwer.wer(refs, hyps):.3f} on {len(refs)} clips")


if __name__ == "__main__":
    main(*sys.argv[1:])
