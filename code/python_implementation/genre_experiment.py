"""Does rhythm tell you the genre? An experiment for the thesis (chapter on genre).

In plain words: the app asks a neural network for the genre. Here we ask a
different question: how much of "what kind of music is this" can be guessed
from the rhythm alone (tempo, beats per bar, how steady the beat is), which
the rest of this project measures by hand, and how does that compare with,
and add to, the network's own summary of the sound?

No network is trained. The network's 1024-number summary (its *embedding*)
and our handful of rhythm numbers are fed to two very simple classifiers that
"learn" in under a second: nearest neighbours (what genre are the 5 most
similar songs?) and logistic regression (a weighted vote of the features).
Each is scored by 10-fold cross-validation: train on 90% of the songs, test
on the other 10%, ten times over, so no song is ever judged by a model that
has heard it.

Two data sets:

* ``ballroom``: the Ballroom data set (Gouyon et al. 2004; 698 clips of 30 s,
  8 dances: cha-cha, jive, quickstep, rumba, samba, tango, Viennese waltz,
  waltz) with the beat and bar annotations of Krebs et al. (2013). Dance style
  is tied to tempo and metre, which makes it the natural test of "rhythm vs.
  genre". The same annotations also give real accuracy figures for our tempo,
  beats and metre. Research-only audio: it lives in music_files/local/ballroom/
  and is never committed (see music_files/local/README.md).
* ``eval22``: the network's genre on our 22 evaluation tracks, against the
  genre named by their source.

Usage (from this folder; needs the benchmark extra: librosa, scikit-learn):

    python genre_experiment.py ballroom
    python genre_experiment.py eval22
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from pathlib import Path

import numpy as np

import evaluate
import genre_module
import rhythm_detection
from filterbank_module import read_audio

REPO = Path(__file__).resolve().parents[2]
BALLROOM = REPO / "music_files" / "local" / "ballroom"
RESULTS = Path(__file__).resolve().parent / "results"
CACHE = RESULTS / "ballroom_features.npz"
METER_CANDIDATES = (2, 3, 4)
FOLDS = 10


# --------------------------------------------------------------------------
# Ballroom data
# --------------------------------------------------------------------------

def ballroom_clips() -> list[tuple[Path, str, Path]]:
    """(audio, dance, annotation) for every clip that has an annotation.

    The three rumba folders (Rumba-American, -International, -Misc) are one
    dance, as in the literature, which leaves 8 classes.
    """
    clips = []
    for wav in sorted((BALLROOM / "BallroomData").glob("*/*.wav")):
        dance = wav.parent.name.split("-")[0]
        beats = BALLROOM / "annotations" / (wav.stem + ".beats")
        if beats.is_file():
            clips.append((wav, dance, beats))
    return clips


def read_annotation(path: Path) -> tuple[np.ndarray, int]:
    """Beat times and beats per bar from a Krebs et al. .beats file (time, position)."""
    rows = np.loadtxt(path, ndmin=2)
    return rows[:, 0], int(rows[:, 1].max())


def regularity(beats: np.ndarray, bpm: float) -> float:
    """Share of beat intervals within 15% of the beat period (thesis 7.5)."""
    if beats.size < 3:
        return 0.0
    period = 60.0 / bpm
    return float(np.mean(np.abs(np.diff(beats) - period) < 0.15 * period))


def extract(clips) -> dict[str, np.ndarray]:
    """Run every analysis on every clip once, and cache the numbers."""
    if CACHE.is_file():
        data = dict(np.load(CACHE, allow_pickle=False))
        if len(data["dance"]) == len(clips):
            return data
    rows: dict[str, list] = {k: [] for k in (
        "name", "dance", "true_bpm", "true_bar", "bpm", "meter", "meter_conf", "regular",
        "beat_f", "lib_bpm", "lib_beat_f", "embedding", "scores")}
    for i, (wav, dance, ann) in enumerate(clips, start=1):
        signal, fs = read_audio(str(wav))
        true_beats, true_bar = read_annotation(ann)
        result = rhythm_detection.analyse_signal(signal, fs)
        lib_bpm, lib_beats = evaluate.detect_librosa(wav)
        genre = genre_module.estimate_genre(signal, fs)
        meter = result.meter
        rows["name"].append(wav.stem)
        rows["dance"].append(dance)
        rows["true_bpm"].append(60.0 / float(np.median(np.diff(true_beats))))
        rows["true_bar"].append(true_bar)
        rows["bpm"].append(result.tempo)
        rows["meter"].append(0 if meter is None else meter.beats_per_bar)
        rows["meter_conf"].append(0.0 if meter is None else meter.confidence)
        rows["regular"].append(regularity(result.beat_times, result.tempo))
        rows["beat_f"].append(evaluate.beat_f_measure(result.beat_times, true_beats))
        rows["lib_bpm"].append(lib_bpm)
        rows["lib_beat_f"].append(evaluate.beat_f_measure(lib_beats, true_beats))
        rows["embedding"].append(genre.embedding)
        rows["scores"].append(genre.scores)
        print(f"{i:3}/{len(clips)} {dance:14} {wav.stem[:30]:30} ours {result.tempo:6.1f} "
              f"librosa {lib_bpm:6.1f} true {rows['true_bpm'][-1]:6.1f}", flush=True)
    data = {k: np.asarray(v) for k, v in rows.items()}
    RESULTS.mkdir(exist_ok=True)
    np.savez(CACHE, **data)
    return data


# --------------------------------------------------------------------------
# Rhythm evaluation with real annotations
# --------------------------------------------------------------------------

def tempo_accuracy(found: np.ndarray, truth: np.ndarray) -> tuple[float, float]:
    """Accuracy1 and Accuracy2, as in thesis 7.2."""
    results = [evaluate.classify(f, t) for f, t in zip(found, truth)]
    acc1 = np.mean([r == "ok" for r in results])
    acc2 = np.mean([r in evaluate.FACTORS.values() for r in results])
    return float(acc1), float(acc2)


def meter_correct(found: np.ndarray, truth: np.ndarray) -> np.ndarray:
    """Right bar length; "2" counts for a 4-beat bar (the app shows "2/4 or 4/4")."""
    return (found == truth) | ((found == 2) & (truth == 4))


def rhythm_report(d) -> dict:
    """Tempo, beat and metre accuracy against the Krebs et al. annotations."""
    ours = tempo_accuracy(d["bpm"], d["true_bpm"])
    lib = tempo_accuracy(d["lib_bpm"], d["true_bpm"])
    meter_ok = meter_correct(d["meter"], d["true_bar"])
    report = {
        "clips": int(len(d["dance"])),
        "tempo": {"ours": ours, "librosa": lib},
        "beat_f": {"ours": float(np.mean(d["beat_f"])), "librosa": float(np.mean(d["lib_beat_f"]))},
        "meter_accuracy": float(np.mean(meter_ok)),
        "per_dance": {},
    }
    for dance in sorted(set(d["dance"])):
        m = d["dance"] == dance
        report["per_dance"][dance] = {
            "clips": int(m.sum()),
            "true_bpm_median": float(np.median(d["true_bpm"][m])),
            "bar": int(np.bincount(d["true_bar"][m]).argmax()),
            "acc1_ours": tempo_accuracy(d["bpm"][m], d["true_bpm"][m])[0],
            "acc1_librosa": tempo_accuracy(d["lib_bpm"][m], d["true_bpm"][m])[0],
            "beat_f_ours": float(np.mean(d["beat_f"][m])),
            "beat_f_librosa": float(np.mean(d["lib_beat_f"][m])),
            "meter_ok": float(np.mean(meter_ok[m])),
            "network_top_genre": _majority_genre(d["scores"][m]),
        }
    return report


def _majority_genre(scores: np.ndarray) -> str:
    """The AudioSet genre the network names most often for a group of clips."""
    labels = [genre_module.top_genres(s, 1)[0][0] for s in scores]
    values, counts = np.unique(labels, return_counts=True)
    return f"{values[counts.argmax()]} ({counts.max()}/{len(labels)})"


# --------------------------------------------------------------------------
# Genre from rhythm, from the network, from both
# --------------------------------------------------------------------------

def rhythm_features(d) -> np.ndarray:
    """Our numbers: log2 tempo, beats-per-bar indicators, metre confidence, regularity."""
    meter = np.stack([(d["meter"] == n).astype(float) for n in METER_CANDIDATES], axis=1)
    return np.column_stack([np.log2(d["bpm"]), meter, d["meter_conf"], d["regular"]])


def classify_report(d) -> dict:
    """10-fold cross-validated accuracy of each feature set with each classifier."""
    # Optional dependency (the "benchmark" extra), so imported here and not
    # installed in CI, where pylint would otherwise report import-error.
    # pylint: disable=import-outside-toplevel,import-error
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import confusion_matrix
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    from sklearn.neighbors import KNeighborsClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    y = d["dance"]
    sets = {
        "tempo only": np.log2(d["bpm"])[:, None],
        "rhythm (ours)": rhythm_features(d),
        "network embedding": d["embedding"],
        "embedding + rhythm": np.column_stack([d["embedding"], rhythm_features(d)]),
    }
    models = {
        "5 nearest neighbours": lambda: make_pipeline(StandardScaler(), KNeighborsClassifier(5)),
        "logistic regression": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=5000)),
    }
    folds = StratifiedKFold(n_splits=FOLDS, shuffle=True, random_state=0)
    report: dict = {"accuracy": {}, "confusion": {}}
    labels = sorted(set(y))
    for set_name, x in sets.items():
        for model_name, make in models.items():
            predicted = cross_val_predict(make(), x, y, cv=folds)
            report["accuracy"][f"{set_name} / {model_name}"] = float(np.mean(predicted == y))
            if model_name == "logistic regression":
                report["confusion"][set_name] = {
                    "labels": labels, "matrix": confusion_matrix(y, predicted, labels=labels).tolist()}
    return report


def run_ballroom() -> int:
    """Extract (or load) the features, then print and save both reports."""
    clips = ballroom_clips()
    if not clips:
        print(f"No Ballroom data in {BALLROOM}. See music_files/local/README.md for the download.")
        return 1
    if not genre_module.is_available():
        print("The genre model is missing: run tools/export_genre_model.sh first (models/README.md).")
        return 1
    data = extract(clips)
    report = {"rhythm": rhythm_report(data), "genre": classify_report(data)}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "genre_experiment.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def run_eval22() -> int:
    """The network's top genres on the 22 evaluation tracks, next to the source's genre."""
    if not genre_module.is_available():
        print("The genre model is missing: run tools/export_genre_model.sh first (models/README.md).")
        return 1
    csv_path = REPO / "music_files" / "eval" / "ground_truth.csv"
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        signal, fs = read_audio(str(csv_path.parent / row["filename"]))
        top = genre_module.estimate_genre(signal, fs).top
        print(f"{row['filename'][:28]:28} {row['genre']:12} " + " | ".join(f"{g} {s:.2f}" for g, s in top))
    return 0


def main() -> int:
    """Pick the experiment from the command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("experiment", choices=["ballroom", "eval22"])
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    return run_ballroom() if args.experiment == "ballroom" else run_eval22()


if __name__ == "__main__":
    sys.exit(main())
