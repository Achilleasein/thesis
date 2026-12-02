"""Tests for the evaluation metrics (no audio, no librosa needed)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code" / "python_implementation"))

# pylint: disable=wrong-import-position
from evaluate import beat_f_measure, classify, level_matched_f, read_beat_labels  # noqa: E402
from beat_tracking_module import write_beat_labels  # noqa: E402
# pylint: enable=wrong-import-position


def test_classify_metrical_levels():
    assert classify(122.0, 120) == "ok"        # within 4%
    assert classify(125.0, 120) == "wrong"     # 4.2% off
    assert classify(60.5, 120) == "x1/2"
    assert classify(241.0, 120) == "x2"
    assert classify(80.0, 120) == "wrong"      # 2/3 is not an accepted level


def test_beat_f_measure_perfect_and_tolerance():
    ref = np.arange(5, 65, 0.5)
    assert beat_f_measure(ref, ref) == 1.0
    assert beat_f_measure(ref + 0.069, ref) == 1.0   # inside 70 ms
    assert beat_f_measure(ref + 0.071, ref) == 0.0   # outside


def test_beat_f_measure_counts_each_annotation_once():
    """Double-time estimates: every annotation is hit, but half the estimates are extra."""
    ref = np.arange(5, 65, 0.5)
    est = np.arange(5, 65, 0.25)
    f = beat_f_measure(est, ref)
    assert np.isclose(f, 2 * 0.5 * 1.0 / 1.5)  # precision 0.5, recall 1.0


def test_beat_f_measure_skips_the_first_five_seconds():
    ref = np.arange(0, 30, 0.5)
    est = np.concatenate([ref[ref < 5] + 0.2, ref[ref >= 5]])  # wrong only while settling
    assert beat_f_measure(est, ref) == 1.0


def test_audacity_labels_round_trip(tmp_path):
    beats = [5.25, 5.75, 6.25]
    path = write_beat_labels(tmp_path / "t.txt", beats)
    np.testing.assert_allclose(read_beat_labels(path), beats)


def test_level_matched_f_forgives_an_octave_error():
    """Tapping every beat vs every other beat, in the same places, is agreement."""
    slow = np.arange(5, 65, 1.0)        # 60 BPM
    fast = np.arange(5, 65, 0.5)        # 120 BPM, includes every slow beat
    assert beat_f_measure(slow, fast) < 0.7
    assert level_matched_f(slow, fast, 60.0, 120.0) == 1.0
    assert level_matched_f(fast, slow, 120.0, 60.0) == 1.0


def test_level_matched_f_still_catches_the_offbeat():
    """Same tempo but half a beat apart: no amount of level matching helps."""
    on = np.arange(5, 65, 0.5)
    off = on + 0.25
    assert level_matched_f(on, off, 120.0, 120.0) == 0.0
