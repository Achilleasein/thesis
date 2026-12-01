"""Strict port of the MATLAB reference (code/matlab_reference_codes/).

In plain words: the project started from a set of MATLAB scripts. This module
is a faithful Python copy of their tempo calculation, mistakes and all, so the
results can be compared with the original one-to-one. It is the "MATLAB
reference" method in the GUI. It is simpler than the default pipeline and only
listens to 2.2 s from the middle of the song, so it is usually less accurate.

Each function translates the .m file of the same name line for line, quirks
included, so its output can be compared with the MATLAB directly. Nothing here
is "improved". Where the MATLAB does something questionable, the comment says
so and the behaviour is kept:

* control.m assumes the audio is sampled at 2 * MAXFREQ = 8192 Hz, so the input
  is resampled to that rate first (the MATLAB relied on .wav files at that rate).
* control.m analyses only a 2.2 s excerpt from the middle of the song. Its
  comment says "5 seconds", but the code computes floor(2.2 * 2 * maxfreq).
* filterbank.m mirrors the negative-frequency bins with n+1-i instead of n+2-i,
  an off-by-one. The real() taken later in hwindow.m hides the asymmetry.
* The convolutions in hwindow.m are circular: the products are FFTs at the
  signal length, with no zero padding.
* timecomb.m sums raw band energies (the low band dominates). It keeps the
  first tempo whose energy strictly exceeds the running maximum, and it is
  called four times with ever-finer steps (2, 0.5, 0.1, 0.01 BPM).

MATLAB indices are 1-based; every index below has been shifted to 0-based.
"""
import logging

import numpy as np
from scipy.signal import resample_poly

logger = logging.getLogger(__name__)

BANDLIMITS = (0, 200, 400, 800, 1600, 3200)
MAXFREQ = 4096
EXCERPT_SECONDS = 2.2
WINLENGTH = 0.2  # control.m passes 0.2 s (hwindow.m's own default is 0.4)


def filterbank(sig, bandlimits=BANDLIMITS, maxfreq=MAXFREQ):
    """filterbank.m: ideal (brick-wall) FFT bands. Returns (n, nbands) spectra."""
    dft = np.fft.fft(sig)
    n = dft.size
    nbands = len(bandlimits)

    bl = np.empty(nbands, dtype=int)
    br = np.empty(nbands, dtype=int)
    for i in range(nbands - 1):
        bl[i] = int(np.floor(bandlimits[i] / maxfreq * n / 2)) + 1
        br[i] = int(np.floor(bandlimits[i + 1] / maxfreq * n / 2))
    bl[nbands - 1] = int(np.floor(bandlimits[nbands - 1] / maxfreq * n / 2)) + 1
    br[nbands - 1] = int(np.floor(n / 2))

    output = np.zeros((n, nbands), dtype=complex)
    for i in range(nbands):
        # MATLAB: output(bl:br, i) = dft(bl:br), 1-based inclusive.
        output[bl[i] - 1:br[i], i] = dft[bl[i] - 1:br[i]]
        # MATLAB: output(n+1-br : n+1-bl, i) = dft(n+1-br : n+1-bl). The
        # conjugate mirror would be n+2-i, so this is one bin off (kept as is).
        output[n - br[i]:n + 1 - bl[i], i] = dft[n - br[i]:n + 1 - bl[i]]
    output[0, 0] = 0
    return output


def hwindow(sig, winlength=WINLENGTH, maxfreq=MAXFREQ):
    """hwindow.m: rectify each band, then circularly convolve with a half-Hann window."""
    n = sig.shape[0]
    hannlen = winlength * 2 * maxfreq  # 1638.4 for the defaults: deliberately not rounded
    hann = np.zeros(n)
    a = np.arange(1, int(np.floor(hannlen)) + 1)  # MATLAB `for a = 1:hannlen`
    hann[a - 1] = np.cos(a * np.pi / hannlen / 2) ** 2

    wave = np.real(np.fft.ifft(sig, axis=0))
    freq = np.fft.fft(np.abs(wave), axis=0)
    return np.real(np.fft.ifft(freq * np.fft.fft(hann)[:, None], axis=0))


def diffrect(sig):
    """diffrect.m: positive part of the first difference, starting at sample 5."""
    output = np.zeros_like(sig)
    d = sig[4:] - sig[3:-1]  # MATLAB j = 5:n -> sig(j) - sig(j-1)
    output[4:] = np.maximum(d, 0.0)
    return output


def _colon(start, step, stop):
    """MATLAB's ``start:step:stop`` for non-integer steps."""
    count = int(np.floor((stop - start) / step + 1e-10)) + 1
    return start + step * np.arange(max(count, 0))


def timecomb_energies(sig, acc, minbpm, maxbpm, maxfreq=MAXFREQ, npulses=3):
    """The per-band energies timecomb.m computes. Returns (bpms, (len(bpms), nbands))."""
    n = sig.shape[0]
    dft = np.fft.fft(sig, axis=0)
    bpms = _colon(minbpm, acc, maxbpm)
    energies = np.zeros((bpms.size, sig.shape[1]))
    for t, bpm in enumerate(bpms):
        nstep = int(np.floor(120 / bpm * maxfreq))
        fil = np.zeros(n)
        idx = np.arange(npulses) * nstep
        if idx[-1] >= n:
            # MATLAB would grow `fil` here; this needs an excerpt shorter than
            # (npulses-1) periods, which control.m's 2.2 s at 60 BPM is not.
            fil = np.zeros(idx[-1] + 1)
        fil[idx] = 1
        dftfil = np.fft.fft(fil, n=max(n, fil.size))[:n]
        energies[t] = np.sum(np.abs(dftfil[:, None] * dft) ** 2, axis=0)
    return bpms, energies


def timecomb(sig, acc=1, minbpm=60, maxbpm=240, maxfreq=MAXFREQ):
    """timecomb.m: the tempo whose summed band energy is highest (first one on ties)."""
    bpms, energies = timecomb_energies(sig, acc, minbpm, maxbpm, maxfreq)
    total = energies.sum(axis=1)
    sbpm, maxe = None, 0.0
    for bpm, e in zip(bpms, total):
        if e > maxe:
            sbpm, maxe = bpm, e
    return sbpm


def excerpt(signal, fs, maxfreq=MAXFREQ, seconds=EXCERPT_SECONDS):
    """control.m's preprocessing: resample to 2*maxfreq, keep the middle excerpt."""
    rate = 2 * maxfreq
    g = np.gcd(int(fs), rate)
    x = resample_poly(np.asarray(signal, dtype=float), rate // g, int(fs) // g)
    sample_size = int(np.floor(seconds * 2 * maxfreq))
    short_length = x.size
    # MATLAB: start = floor(L/2 - S/2), stop = floor(L/2 + S/2), x(start:stop)
    start = int(np.floor(short_length / 2 - sample_size / 2))
    stop = int(np.floor(short_length / 2 + sample_size / 2))
    if start < 1:
        raise ValueError(f"Track shorter than the {seconds} s MATLAB excerpt.")
    return x[start - 1:stop], rate


def detect_tempo(signal, fs, seconds=EXCERPT_SECONDS):
    """control.m's tempo path for one song.

    Returns ``(bpm, coarse_bpms, coarse_band_energies)``. The coarse pass
    (60:2:240) is returned so it can be plotted the same way as the default
    pipeline's curves.
    """
    x, _ = excerpt(signal, fs, seconds=seconds)
    a = filterbank(x)
    b = hwindow(a)
    c = diffrect(b)
    d = timecomb(c, 2, 60, 240)
    e = timecomb(c, .5, d - 2, d + 2)
    f = timecomb(c, .1, e - .5, e + .5)
    g = timecomb(c, .01, f - .1, f + .1)
    coarse_bpms, coarse_energies = timecomb_energies(c, 2, 60, 240)
    logger.info("MATLAB reference: %.2f BPM (passes: %g -> %g -> %g -> %g)", g, d, e, f, g)
    return float(g), coarse_bpms, coarse_energies
