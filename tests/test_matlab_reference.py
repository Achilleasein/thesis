"""Tests for the strict MATLAB port: each pins one documented behaviour of the .m files."""
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "code" / "python_implementation"))

# pylint: disable=wrong-import-position
import matlab_reference_module as ml  # noqa: E402
# pylint: enable=wrong-import-position

RATE = 2 * ml.MAXFREQ


def test_colon_matches_matlab_ranges():
    np.testing.assert_allclose(ml._colon(60, 2, 240)[[0, -1]], [60, 240])  # pylint: disable=protected-access
    assert ml._colon(60, 2, 240).size == 91  # pylint: disable=protected-access
    assert ml._colon(119.5, 0.1, 120.5).size == 11  # pylint: disable=protected-access


def test_filterbank_bands_are_disjoint_and_cover_the_positive_spectrum():
    rng = np.random.default_rng(1)
    x = rng.standard_normal(1000)
    bands = ml.filterbank(x)
    dft = np.fft.fft(x)
    positive = slice(1, 501)  # bins 1..n/2 (DC is zeroed by filterbank.m)
    np.testing.assert_allclose(bands[positive].sum(axis=1), dft[positive])
    assert np.count_nonzero(bands[positive], axis=1).max() == 1
    assert bands[0, 0] == 0


def test_filterbank_keeps_the_off_by_one_mirror():
    """filterbank.m mirrors bin i to n+1-i (1-based); the conjugate would be n+2-i."""
    n = 1000
    bands = ml.filterbank(np.random.default_rng(2).standard_normal(n))
    bl = int(np.floor(200 / ml.MAXFREQ * n / 2)) + 1  # band 2's first bin, 1-based
    assert bands[n - bl, 1] != 0       # MATLAB index n+1-bl, i.e. 0-based n-bl
    assert bands[n + 1 - bl, 1] == 0   # where the conjugate mirror would have gone


def test_diffrect_starts_at_sample_five():
    sig = np.arange(10, dtype=float)[:, None] ** 2
    out = ml.diffrect(sig)
    assert np.all(out[:4] == 0)
    np.testing.assert_allclose(out[4:, 0], np.diff(sig[:, 0])[3:])


def test_timecomb_finds_a_click_track():
    """An impulse train at 100 BPM, as an onset signal, gives 100 BPM in every pass."""
    n = int(ml.EXCERPT_SECONDS * RATE)
    nstep = int(np.floor(120 / 100 * ml.MAXFREQ))
    sig = np.zeros((n, 6))
    sig[::nstep, :] = 1.0
    d = ml.timecomb(sig, 2, 60, 240)
    g = ml.timecomb(sig, .01, d - 2, d + 2)
    assert abs(g - 100) < 1.0


def test_excerpt_is_the_middle_2_2_seconds():
    fs = 44100
    x = np.zeros(fs * 10)
    x[fs * 5] = 1.0  # a click exactly in the middle
    clip, rate = ml.excerpt(x, fs)
    assert rate == RATE
    assert clip.size == int(np.floor(ml.EXCERPT_SECONDS * RATE)) + 1  # x(start:stop) is inclusive
    assert abs(np.argmax(np.abs(clip)) - clip.size / 2) <= 2
