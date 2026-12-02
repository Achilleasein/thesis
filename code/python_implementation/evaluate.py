"""Score tempo and beat detectors against tracks with published BPMs.

In plain words: this is the report card. It runs a detector on a folder of
songs whose correct tempo is known, compares each answer with the truth, and
prints the share it got right. Getting "half" or "double" the tempo is counted
separately, because it is a different kind of mistake from a wrong rhythm.
If hand-tapped beat times exist, it also scores the beat positions.

    python evaluate.py                         # default pipeline, ../../music_files/eval/
    python evaluate.py --detector matlab       # the strict MATLAB reference
    python evaluate.py --detector librosa      # librosa.beat.beat_track, for comparison
    python evaluate.py --agreement             # our beats against librosa's beats
    python evaluate.py path/to/ground_truth.csv

The CSV needs at least the columns ``filename`` and ``bpm``. Filenames are
relative to the CSV.

Tempo metrics (Gouyon et al. 2006, as used by MIREX):

* Accuracy1: the estimate is within 4% of the true tempo.
* Accuracy2: the same, but an estimate at 2x, 3x, 1/2 or 1/3 of the true tempo
  also counts. These are metrical-level confusions (octave errors), not wrong
  rhythms.
* Tempo error: for every track that passes Accuracy2, the percentage distance
  from the true tempo at the matched level. It measures precision, separately
  from the choice of level.

Beat metric, only for tracks with a hand-tapped annotation in ``beats/<name>.txt``
next to the CSV (an Audacity label track; see beats/README.md):

* F-measure: an estimated beat is a hit if it lies within 70 ms of an
  annotated beat, each annotation matching at most one estimate. Beats in the
  first 5 s are ignored on both sides, as mir_eval does, because trackers are
  still settling there.

Beat agreement (``--agreement``), when there are no hand-tapped beats: the
same F-measure, but with librosa's beats in place of the annotations. This
measures how far two independent trackers agree on WHERE the beats are, not
whether either is right. Two numbers per track:

* F raw: our beats against librosa's, as they are.
* F level-matched: if one tracker runs at twice the other's tempo (an octave
  error, Section 5.3 of the thesis), the faster one is thinned to every other
  beat first, taking whichever of the two phases matches better. This
  separates "tapping in the same places" from "tapping at the same speed".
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
FACTORS = {1.0: "ok", 2.0: "x2", 3.0: "x3", 0.5: "x1/2", 1.0 / 3.0: "x1/3"}
BEAT_WINDOW = 0.07
SKIP_SECONDS = 5.0


def classify(estimate: float, truth: float) -> str:
    """Return 'ok', the confusion factor (e.g. 'x2', 'x1/2'), or 'wrong'."""
    for factor, name in FACTORS.items():
        if abs(estimate - factor * truth) <= TOLERANCE * factor * truth:
            return name
    return "wrong"


def read_beat_labels(path) -> np.ndarray:
    """Beat times from an Audacity label track (start<TAB>end<TAB>label per line)."""
    times = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            fields = line.split("\t")
            if fields and fields[0].strip():
                times.append(float(fields[0]))
    return np.sort(np.asarray(times))


def beat_f_measure(estimated, annotated, window=BEAT_WINDOW, skip=SKIP_SECONDS) -> float:
    """F-measure of estimated against annotated beats, one-to-one matching within ``window``.

    Matching is greedy in time order, which gives the same result as optimal
    matching whenever the window is shorter than half the beat period. At 70 ms
    that holds for every tempo below ~430 BPM.
    """
    est = np.asarray(estimated, dtype=float)
    ref = np.asarray(annotated, dtype=float)
    est, ref = est[est >= skip], ref[ref >= skip]
    if est.size == 0 or ref.size == 0:
        return 0.0
    used = np.zeros(ref.size, dtype=bool)
    hits = 0
    for t in est:
        j = int(np.argmin(np.abs(ref - t)))
        if not used[j] and abs(ref[j] - t) <= window:
            used[j] = True
            hits += 1
    precision, recall = hits / est.size, hits / ref.size
    return 0.0 if hits == 0 else 2 * precision * recall / (precision + recall)


def detect_default(path: Path):
    """The default pipeline: (tempo, beat times)."""
    signal, fs = read_audio(str(path))
    result = rhythm_detection.analyse_signal(signal, fs)
    return result.tempo, result.beat_times


def detect_matlab(path: Path):
    """The strict MATLAB port: tempo only (phasealign.m is not in the repository)."""
    signal, fs = read_audio(str(path))
    return matlab_reference.detect_tempo(signal, fs)[0], None


def detect_librosa(path: Path):
    """librosa's dynamic-programming beat tracker (Ellis 2007), with its defaults."""
    # Optional dependency (the "benchmark" extra), so imported here and not
    # installed in CI, where pylint would otherwise report import-error.
    import librosa  # pylint: disable=import-outside-toplevel,import-error

    y, sr = librosa.load(str(path), sr=22050, mono=True)
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
    return float(np.atleast_1d(tempo)[0]), np.asarray(beats)


DETECTORS = {"default": detect_default, "matlab": detect_matlab, "librosa": detect_librosa}


def level_matched_f(est, ref, est_bpm: float, ref_bpm: float) -> float:
    """Beat F-measure after bringing two trackers to the same metrical level.

    When one tempo is about 2x (or 3x) the other, the faster beat list is
    thinned to every 2nd (3rd) beat, trying each phase and keeping the best,
    so an octave error alone does not count as disagreement on beat positions.
    """
    est, ref = np.asarray(est, dtype=float), np.asarray(ref, dtype=float)
    ratio = est_bpm / ref_bpm
    for factor in (2, 3):
        if abs(ratio - factor) <= TOLERANCE * factor:
            return max(beat_f_measure(est[k::factor], ref) for k in range(factor))
        if abs(1 / ratio - factor) <= TOLERANCE * factor:
            return max(beat_f_measure(est, ref[k::factor]) for k in range(factor))
    return beat_f_measure(est, ref)


def run_agreement(rows, base_dir: Path) -> int:
    """Our beats against librosa's, per track and on average."""
    raw, matched = [], []
    print(f"{'track':34} {'ours':>7} {'librosa':>7}  {'F raw':>6} {'F level':>7}")
    for row in rows:
        path = base_dir / row["filename"]
        ours_bpm, ours = detect_default(path)
        lib_bpm, lib = detect_librosa(path)
        f_raw = beat_f_measure(ours, lib)
        f_matched = level_matched_f(ours, lib, ours_bpm, lib_bpm)
        raw.append(f_raw)
        matched.append(f_matched)
        print(f"{row['filename'][:34]:34} {ours_bpm:7.2f} {lib_bpm:7.2f}  {f_raw:6.2f} {f_matched:7.2f}",
              flush=True)
    print(f"\n{len(rows)} tracks | beat agreement with librosa: F raw mean {np.mean(raw):.2f} "
          f"median {np.median(raw):.2f} | F level-matched mean {np.mean(matched):.2f} "
          f"median {np.median(matched):.2f} | tracks with level-matched F >= 0.8: "
          f"{sum(f >= 0.8 for f in matched)}/{len(rows)}")
    return 0


def _evaluate_track(row, base_dir: Path, detector: str):
    """Run one detector on one CSV row. Returns (estimate, result, tempo error %, beat F)."""
    path = base_dir / row["filename"]
    truth = float(row["bpm"])
    try:
        estimate, beats = DETECTORS[detector](path)
    except Exception as exc:  # report and carry on with the next track
        return float("nan"), f"error: {exc}", None, None
    result = classify(estimate, truth)
    factor = next((k for k, v in FACTORS.items() if v == result), None)
    error = None if factor is None else 100 * abs(estimate - factor * truth) / (factor * truth)
    annotation = base_dir / "beats" / (Path(row["filename"]).stem + ".txt")
    f_score = None
    if beats is not None and annotation.is_file():
        f_score = beat_f_measure(beats, read_beat_labels(annotation))
    return estimate, result, error, f_score


def main() -> int:
    """Evaluate every track in the CSV and print a table plus the summary metrics."""
    default_csv = Path(__file__).resolve().parents[2] / "music_files" / "eval" / "ground_truth.csv"
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="?", default=str(default_csv))
    parser.add_argument("--detector", choices=sorted(DETECTORS), default="default")
    parser.add_argument("--matlab", action="store_true", help="shorthand for --detector matlab")
    parser.add_argument("--agreement", action="store_true",
                        help="compare our beat positions with librosa's (needs librosa)")
    parser.add_argument("-v", "--verbose", action="store_true", help="keep the pipeline's own logging")
    args = parser.parse_args()
    detector = "matlab" if args.matlab else args.detector
    if not args.verbose:
        logging.disable(logging.CRITICAL)

    csv_path = Path(args.csv)
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if args.agreement:
        return run_agreement(rows, csv_path.parent)

    outcomes, f_scores, errors = [], [], []
    print(f"{'track':34} {'true':>7} {'found':>7}  {'result':7} {'beat F':>6}   time")
    for row in rows:
        start = time.perf_counter()
        estimate, result, error, f_score = _evaluate_track(row, csv_path.parent, detector)
        outcomes.append(result)
        if error is not None:
            errors.append(error)
        if f_score is not None:
            f_scores.append(f_score)
        f_text = "" if f_score is None else f"{f_score:.2f}"
        print(f"{row['filename'][:34]:34} {float(row['bpm']):7.2f} {estimate:7.2f}  {result:7} {f_text:>6}"
              f" {time.perf_counter() - start:5.1f}s", flush=True)

    n = len(outcomes)
    acc1 = sum(o == "ok" for o in outcomes) / n if n else float("nan")
    acc2 = sum(o in FACTORS.values() for o in outcomes) / n if n else float("nan")
    beat_text = (f" | beat F-measure {np.mean(f_scores):.2f} over {len(f_scores)} annotated"
                 if f_scores else " | no beat annotations found")
    error_text = (f" | tempo error mean {np.mean(errors):.2f}% median {np.median(errors):.2f}%"
                  if errors else "")
    print(f"\n{n} tracks | Accuracy1 {100 * acc1:.0f}% | Accuracy2 {100 * acc2:.0f}%{error_text}{beat_text}"
          f" | detector: {detector}")
    return 0 if np.isfinite(acc1) else 1


if __name__ == "__main__":
    sys.exit(main())
