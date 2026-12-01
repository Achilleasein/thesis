"""Score the tempo detectors against tracks with published BPMs.

    python evaluate.py                      # ../../music_files/eval/ground_truth.csv
    python evaluate.py path/to/ground_truth.csv --matlab

The CSV needs at least the columns ``filename`` and ``bpm``. Filenames are
relative to the CSV. Two standard metrics (Gouyon et al. 2006, as used by MIREX)
are reported:

* Accuracy1: the estimate is within 4% of the true tempo.
* Accuracy2: the same, but an estimate at 2x, 3x, 1/2 or 1/3 of the true tempo
  also counts. These are metrical-level confusions (octave errors), not wrong
  rhythms.
"""
import argparse
import csv
import logging
import sys
import time
from pathlib import Path

import numpy as np

from filterbank_module import read_audio
import matlab_reference_module as matlab_reference
import rhythm_detection

TOLERANCE = 0.04
FACTORS = (1.0, 2.0, 3.0, 0.5, 1.0 / 3.0)


def classify(estimate: float, truth: float) -> str:
    """Return 'ok', the confusion factor (e.g. 'x2', 'x1/2'), or 'wrong'."""
    names = {1.0: "ok", 2.0: "x2", 3.0: "x3", 0.5: "x1/2", 1.0 / 3.0: "x1/3"}
    for factor in FACTORS:
        if abs(estimate - factor * truth) <= TOLERANCE * factor * truth:
            return names[factor]
    return "wrong"


def main() -> int:
    """Evaluate every track in the CSV and print a table plus the two accuracies."""
    default_csv = Path(__file__).resolve().parents[2] / "music_files" / "eval" / "ground_truth.csv"
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="?", default=str(default_csv))
    parser.add_argument("--matlab", action="store_true", help="evaluate the strict MATLAB reference instead")
    parser.add_argument("-v", "--verbose", action="store_true", help="keep the pipeline's own logging")
    args = parser.parse_args()
    if not args.verbose:
        logging.disable(logging.CRITICAL)

    csv_path = Path(args.csv)
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    outcomes = []
    print(f"{'track':38} {'true':>7} {'found':>7}  result   time")
    for row in rows:
        path = csv_path.parent / row["filename"]
        truth = float(row["bpm"])
        start = time.perf_counter()
        try:
            signal, fs = read_audio(str(path))
            if args.matlab:
                estimate = matlab_reference.detect_tempo(signal, fs)[0]
            else:
                estimate = rhythm_detection.analyse_signal(signal, fs).tempo
            result = classify(estimate, truth)
        except Exception as exc:  # report and carry on with the next track
            estimate, result = float("nan"), f"error: {exc}"
        outcomes.append(result)
        print(f"{row['filename'][:38]:38} {truth:7.2f} {estimate:7.2f}  {result:7}"
              f" {time.perf_counter() - start:5.1f}s", flush=True)

    n = len(outcomes)
    acc1 = sum(o == "ok" for o in outcomes) / n if n else float("nan")
    acc2 = sum(o in ("ok", "x2", "x3", "x1/2", "x1/3") for o in outcomes) / n if n else float("nan")
    print(f"\n{n} tracks | Accuracy1 {100 * acc1:.0f}% | Accuracy2 {100 * acc2:.0f}%"
          f" | mode: {'MATLAB reference' if args.matlab else 'default'}")
    return 0 if np.isfinite(acc1) else 1


if __name__ == "__main__":
    sys.exit(main())
