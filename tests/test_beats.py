"""Tests for beat positions: Scheirer's resonator phase determination."""
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
IMPL_DIR = REPO_ROOT / "code" / "python_implementation"
MUSIC_DIR = REPO_ROOT / "music_files"
sys.path.insert(0, str(IMPL_DIR))

# pylint: disable=wrong-import-position
from beat_tracking_module import (  # noqa: E402
    ENVELOPE_RATE,
    combine_band_onsets,
    downsample_envelope,
    run_resonator,
    track_beats,
    write_beat_labels,
)
from diff_rect_module import diff_rect  # noqa: E402
from envelope_module import get_envelope  # noqa: E402
from filterbank_module import create_filterbank, read_audio  # noqa: E402
from rhythm_detection import get_scheirer_bands  # noqa: E402
# pylint: enable=wrong-import-position

RATE = ENVELOPE_RATE


def _clicks(bpm: float, seconds: float, offset: float = 0.37) -> tuple[np.ndarray, np.ndarray]:
    """A click-track onset signal at RATE Hz, and the true click times in seconds."""
    times = np.arange(offset, seconds, 60.0 / bpm)
    onset = np.zeros(int(seconds * RATE))
    onset[np.round(times * RATE).astype(int)] = 1.0
    return onset, times


def _nearest_error(beats: np.ndarray, truth: np.ndarray) -> np.ndarray:
    return np.abs(truth[np.argmin(np.abs(truth[None, :] - beats[:, None]), axis=1)] - beats)


def test_block_resonator_matches_per_sample_recursion():
    """The block-vectorised resonator must equal the textbook per-sample loop."""
    rng = np.random.default_rng(0)
    x = rng.random(1234)
    period, alpha = 97, 0.8
    expected = np.zeros_like(x)
    for t, xt in enumerate(x):
        expected[t] = (alpha * expected[t - period] if t >= period else 0.0) + (1 - alpha) * xt
    np.testing.assert_allclose(run_resonator(x, period, alpha), expected, rtol=1e-12)


def test_beats_land_on_clicks():
    """At an exact tempo, every beat after warm-up sits on a click (+/- one sample)."""
    onset, truth = _clicks(120, 30)
    beats = track_beats(onset, RATE, 120)
    settled = beats[beats > 3.0]
    assert settled.size >= 50
    assert _nearest_error(settled, truth).max() <= 1.0 / RATE + 1e-9
    np.testing.assert_allclose(np.median(np.diff(settled)), 0.5, atol=1e-9)


def test_track_beats_follows_non_integer_period():
    """A tempo between grid points (and between integer delays) must not drift.

    123.4 BPM is 97.24 samples at 200 Hz. The tracker is told 123 BPM and has to
    use a 98-sample delay, which is 0.8% off. A fixed grid at that period would
    be a full beat out after ~2 minutes. The resonator keeps re-centring on the
    input, so the error stays bounded for the whole minute.
    """
    onset, truth = _clicks(123.4, 60)
    beats = track_beats(onset, RATE, 123)
    settled = beats[beats > 5.0]
    assert settled.size >= 100
    assert _nearest_error(settled, truth).max() <= 0.03  # 30 ms, well inside the usual 70 ms
    np.testing.assert_allclose(np.median(np.diff(settled)), 60 / 123.4, rtol=0.02)


def test_rival_phases_do_not_double_the_beats():
    """Weak off-beat clicks must not yield beats closer than half a period."""
    onset, _ = _clicks(100, 40)
    off, _ = _clicks(100, 40, offset=0.37 + 0.3)
    beats = track_beats(onset + 0.8 * off, RATE, 100)
    assert np.diff(beats).min() >= 0.5 * 60 / 100


def test_silence_and_short_input_give_no_beats():
    assert track_beats(np.zeros(10 * RATE), RATE, 120).size == 0
    assert track_beats(np.ones(10), RATE, 120).size == 0


def test_downsample_envelope_keeps_timing():
    """Decimation must not shift the onset in time; beat times are read off it."""
    fs = 44100
    env = np.zeros(fs * 4)
    env[int(1.5 * fs):] = 1.0  # a step at 1.5 s
    low = downsample_envelope(env, fs)
    assert abs(low.size - 4 * RATE) <= 1
    step_at = np.argmax(np.diff(low)) / RATE
    assert abs(step_at - 1.5) <= 1.0 / RATE


def test_combine_band_onsets_equalises_and_skips_missing():
    loud = np.array([0.0, 100.0, 0.0, 100.0])
    quiet = np.array([0.0, 1.0, 0.0, 1.0])
    total = combine_band_onsets([loud, None, quiet, np.zeros(4)])
    np.testing.assert_allclose(total, 2 * quiet / quiet.std())


def test_write_beat_labels_is_audacity_format(tmp_path):
    path = write_beat_labels(tmp_path / "b.txt", [0.5, 1.0])
    assert Path(path).read_text(encoding="utf-8").splitlines() == ["0.5000\t0.5000\t1", "1.0000\t1.0000\t2"]


def test_bundled_track_beat_spacing():
    """End to end: pathfinder's beats are evenly spaced at its detected 120 BPM."""
    signal, fs = read_audio(str(MUSIC_DIR / "pathfinder.mp3"))
    signal = signal[: fs * 20]
    onsets = [diff_rect(downsample_envelope(get_envelope(band, fs), fs))
              for band in create_filterbank(signal, fs, get_scheirer_bands(fs))]
    beats = track_beats(combine_band_onsets(onsets), RATE, 120)
    intervals = np.diff(beats[beats > 3.0])
    assert intervals.size >= 25
    np.testing.assert_allclose(np.median(intervals), 0.5, rtol=0.02)
    assert np.mean(np.abs(intervals - 0.5) < 0.05) >= 0.9
