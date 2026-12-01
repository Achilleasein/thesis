"""Beats-per-bar estimation on synthetic drum patterns with a known bar length."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code" / "python_implementation"))

# pylint: disable=wrong-import-position
from meter_module import estimate_meter, regularise_beats

RATE = 200


def _pattern(beats_per_bar, bpm=120.0, bars=40, seed=0, drop_beat=None):
    """Six band onsets for a drum pattern, plus the beat times a tracker would report.

    Kick (low band) on the downbeat only, a snare (middle bands) on the last beat
    of the bar, a hi-hat (top band) on every beat, all with random level jitter
    and background noise, and +-10 ms timing jitter.
    """
    rng = np.random.default_rng(seed)
    period = 60.0 / bpm
    n_beats = beats_per_bar * bars
    beat_times = 1.0 + period * np.arange(n_beats) + rng.normal(0, 0.01, n_beats)
    length = int((beat_times[-1] + 2) * RATE)
    bands = [np.abs(rng.normal(0, 0.15, length)) for _ in range(6)]
    for k, t in enumerate(beat_times):
        i = int(t * RATE)
        pos = k % beats_per_bar
        if pos == 0:
            bands[0][i] += rng.uniform(0.8, 1.2)
        if pos == beats_per_bar - 1:
            bands[2][i] += rng.uniform(0.6, 1.0)
            bands[3][i] += rng.uniform(0.6, 1.0)
        bands[5][i] += rng.uniform(0.5, 0.9)
        bands[1][i] += rng.uniform(0.2, 0.4)
    reported = np.delete(beat_times, drop_beat) if drop_beat is not None else beat_times
    return bands, reported, bpm


@pytest.mark.parametrize("beats_per_bar", [3, 4, 5, 7, 9])
def test_finds_the_bar_length(beats_per_bar):
    """Odd meters included: the grouping is found, not assumed to be 4."""
    bands, beats, bpm = _pattern(beats_per_bar)
    meter = estimate_meter(bands, RATE, beats, bpm)
    assert meter is not None
    assert meter.beats_per_bar == beats_per_bar, meter.scores
    assert meter.confidence > 0.3


def test_downbeats_are_the_kicks():
    """The phase lands on the accented beat, not merely the right bar length."""
    bands, beats, bpm = _pattern(5, seed=3)
    meter = estimate_meter(bands, RATE, beats, bpm)
    assert np.allclose(meter.downbeats[:5], beats[0:25:5])


def test_a_dropped_beat_does_not_shift_the_whole_song():
    """The tracker missing one beat must not throw the grouping off for good."""
    bands, beats, bpm = _pattern(4, drop_beat=37, seed=5)
    meter = estimate_meter(bands, RATE, beats, bpm)
    assert meter.beats_per_bar == 4, meter.scores


def test_no_accent_pattern_means_low_confidence():
    """Identical beats carry no bar information, and the estimate has to say so."""
    rng = np.random.default_rng(1)
    period = 0.5
    beats = 1.0 + period * np.arange(160)
    bands = [np.abs(rng.normal(0, 0.15, int(90 * RATE))) for _ in range(6)]
    for t in beats:
        for b in bands:
            b[int(t * RATE)] += 1.0
    meter = estimate_meter(bands, RATE, beats, 120.0)
    assert meter is None or meter.confidence < 0.5


def test_regularise_fills_gaps_and_drops_doubles():
    """One missing beat is re-inserted and a spurious near-duplicate removed."""
    beats = np.array([0.0, 0.5, 1.5, 1.6, 2.0, 2.5])
    out = regularise_beats(beats, 0.5)
    assert np.allclose(out, [0.0, 0.5, 1.0, 1.5, 2.0, 2.5])


def test_too_few_beats_gives_no_estimate():
    """With under four bars of the longest candidate there is nothing to compare."""
    bands, beats, bpm = _pattern(4, bars=3)
    assert estimate_meter(bands, RATE, beats, bpm) is None
