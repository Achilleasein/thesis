"""Beat positions: Scheirer's resonator phase determination (JASA 1998, Sec. II.C).

In plain words: knowing the tempo (say 120 BPM, one beat every 0.5 s) is not
the same as knowing *where* the beats fall; that is like knowing a bus comes
every ten minutes but not at which minute. This module finds the exact times
of the beats, the moments you would tap your foot, by letting a "swing" tuned
to the tempo be pushed by the music and watching where its peak lands.

Once the tempo is known, the beat *phase* is read off a comb-filter resonator
tuned to that tempo. The resonator

    y[t] = a * y[t - T] + (1 - a) * x[t]

keeps the last T outputs in its delay line. With no further input those values
are exactly what it would emit over the next period, so the delay line is a
prediction of the coming beat period, and its peak is the predicted time of the
next beat. Following the paper, this prediction is taken every 25 ms. A beat is
assigned once several consecutive predictions agree within a tolerance, and its
time is the average of those predictions.

This stage runs on band envelopes decimated to 200 Hz, the rate the paper uses
for everything after envelope extraction. The envelope has almost no energy
above ~10 Hz once the half-Hann window has smoothed it, so the decimation loses
nothing. It also makes the resonator cheap enough to run over the whole track.
"""
import logging
from math import gcd

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import resample_poly

logger = logging.getLogger(__name__)

# Paper values: 200 Hz envelope rate (Sec. II.A) and phase analysis every 25 ms
# (Sec. II.C / III.4).
ENVELOPE_RATE = 200
ANALYSIS_HOP = 0.025
# Deliberately longer than the paper's 1.5-2 s. That range was tuned for the
# tempo resonators, and on the 22-track evaluation set it is still the best
# value there. For *phase*, a short memory lets strong off-beat accents pull the
# tracker half a beat sideways. That shows up as interval pairs of 0.5 and 1.5
# periods, worst on syncopated Latin tracks. Share of beat intervals within 15%
# of the period, over the set:
#   1.5 s: 82%   2 s: 86%   3 s: 91%   4 s: 94%   6 s: 96%   8 s: 96%
# Longer memory also adapts more slowly to a drifting tempo, and the set is all
# studio productions at a constant tempo, which flatters long memories. 4 s
# takes most of the gain and still re-locks within about two bars.
HALF_ENERGY_TIME = 4.0


def downsample_envelope(envelope, fs, target_rate=ENVELOPE_RATE):
    """Decimate a smoothed band envelope from ``fs`` to ``target_rate`` Hz.

    resample_poly applies a linear-phase anti-aliasing filter and compensates
    its delay, so the decimated envelope does not shift relative to the audio.
    That matters here because beat times are read directly off this signal.
    """
    envelope = np.asarray(envelope, dtype=float)
    g = gcd(int(fs), int(target_rate))
    return resample_poly(envelope, int(target_rate) // g, int(fs) // g)


def combine_band_onsets(per_band_onsets):
    """Sum per-band onset signals after scaling each to unit standard deviation.

    This mirrors combine_band_energies: without the scaling, the 1-200 Hz band
    would dominate the phase decision exactly as it used to dominate the tempo.
    Only the scale changes, not the mean. The signals stay non-negative, as an
    onset strength should. The resonator is linear, so resonating this sum is
    the same as resonating each band and summing the outputs, which is how the
    paper describes it.
    """
    onsets = [np.asarray(o, dtype=float) for o in per_band_onsets if o is not None]
    if not onsets:
        raise ValueError("combine_band_onsets needs at least one band.")
    n = min(o.size for o in onsets)
    total = np.zeros(n)
    for onset in onsets:
        spread = onset[:n].std()
        if np.isfinite(spread) and spread > 0.0:
            total += onset[:n] / spread
    return total


def run_resonator(x, period, alpha):
    """Run the comb resonator ``y[t] = alpha*y[t-period] + (1-alpha)*x[t]`` over x.

    Parameters:
        x (np.ndarray): Input signal (the combined onset strength).
        period (int): Delay of the feedback loop, in samples (one beat).
        alpha (float): Feedback gain between 0 and 1; closer to 1 means a
            longer memory.

    Returns:
        np.ndarray: The resonator output, same length and sample rate as ``x``.

    Each output sample is mostly what came out exactly one beat earlier plus a
    little of the new input, so onsets that keep arriving one period apart pile
    up and grow, while onsets at other spacings fade away.

    The recursion only reaches back exactly one period, so a whole block of
    ``period`` samples depends only on the block before it. That lets each block
    be computed in one vector operation. The result is identical to the
    per-sample loop but about ``period`` times faster in Python.
    """
    x = np.asarray(x, dtype=float)
    period = int(period)
    if period < 1:
        raise ValueError("period must be at least one sample")
    y = np.empty_like(x)
    y[:period] = (1.0 - alpha) * x[:period]
    for start in range(period, x.size, period):
        end = min(start + period, x.size)
        y[start:end] = alpha * y[start - period:end - period] + (1.0 - alpha) * x[start:end]
    return y


def track_beats(onset, rate, bpm, half_energy_time=HALF_ENERGY_TIME, hop=ANALYSIS_HOP,
                tolerance=0.1, min_agreement=0.25, min_spacing=0.5):
    """Beat times (seconds) of an onset-strength signal whose tempo is ``bpm``.

    A resonator with a delay of one beat period runs over the whole signal.
    Every ``hop`` seconds the last period of its output (its delay line) is
    inspected, and the position of its peak is taken as a prediction of when
    the next beat will land. When enough consecutive predictions agree, a beat
    is placed at their average. Intuitively: a metronome that keeps nudging
    itself into line with the music, and only commits to a beat once it has
    made the same guess several times in a row.

    Parameters:
        onset (np.ndarray): Combined onset strength, sampled at ``rate`` Hz.
        rate (float): Sampling rate of ``onset`` (the envelope rate).
        bpm (float): Tempo from the comb-filter stage.
        half_energy_time (float): Time in seconds for the resonator's impulse
            response to fall to half energy. It sets how quickly the beat phase
            can follow a drifting performance; see HALF_ENERGY_TIME for why the
            default is longer than the paper's 1.5-2 s.
        hop (float): Seconds between phase analyses (25 ms in the paper).
        tolerance (float): Fraction of a beat period within which consecutive
            predictions count as naming the same beat.
        min_spacing (float): Beats closer than this fraction of a period are
            rival phase hypotheses; only the better-supported one is kept.
        min_agreement (float): Fraction of the analyses in one beat period
            that must consecutively agree before a beat is assigned. With 25 ms
            hops at 120 BPM there are 20 analyses per period, so 0.25 means 5.
            The paper only says "several", but a fixed small count lets a delay
            line that flips between two competing phases emit a beat on every
            flip.

    Returns:
        np.ndarray: Sorted beat times in seconds from the start of ``onset``
        (empty when the signal is shorter than one beat period).
    """
    onset = np.asarray(onset, dtype=float)
    # Integer delay, as in the paper. At 200 Hz this is at most 0.75% off the
    # requested tempo (at 180 BPM). The resonator absorbs that: its state keeps
    # getting re-centred on the actual onsets, so the error never accumulates
    # into drift (see test_track_beats_follows_non_integer_period).
    period = max(1, int(round(rate * 60.0 / float(bpm))))
    if onset.size <= period:
        logger.warning("track_beats: signal shorter than one beat period; no beats")
        return np.empty(0)

    # Paper: a^(t/T) = 0.5 at the half-energy time t, so a = 0.5^(T/t).
    alpha = 0.5 ** (period / (half_energy_time * rate))
    y = run_resonator(onset, period, alpha)

    # The delay line at time t holds y[t-T+1 .. t]. With zero input the next T
    # outputs are alpha times those same values, so the next beat is predicted
    # (argmax + 1) samples after t.
    step = max(1, int(round(hop * rate)))
    frames = np.arange(period - 1, y.size, step)
    states = sliding_window_view(y, period)[frames - period + 1]  # (F, T) views, no copy
    peaks = states.max(axis=1)
    predicted = frames + np.argmax(states, axis=1) + 1

    # A silent passage leaves the delay line empty, and argmax of zeros would
    # predict a spurious beat one sample ahead. Ignore those frames.
    live = peaks > 1e-9 * max(float(peaks.max()), 1e-300)

    tol = max(1.0, tolerance * period)
    needed = max(3, int(round(min_agreement * period / step)))
    beats: list[tuple[float, int]] = []  # (predicted sample, supporting analyses)
    cluster: list[int] = []

    def flush():
        if len(cluster) < needed:
            return
        beat = (float(np.mean(cluster)), len(cluster))
        # Two beats less than half a period apart are rival phase hypotheses,
        # not two beats. Keep the one more analyses agreed on.
        if beats and beat[0] - beats[-1][0] < min_spacing * period:
            if beat[1] > beats[-1][1]:
                beats[-1] = beat
            return
        beats.append(beat)

    for p, ok in zip(predicted, live):
        if not ok:
            flush()
            cluster = []
            continue
        if cluster and abs(p - np.mean(cluster)) > tol:
            flush()
            cluster = []
        cluster.append(int(p))
    flush()

    times = np.asarray([b for b, _ in beats]) / float(rate)
    times = times[times < onset.size / float(rate)]  # no predictions past the end
    logger.info("track_beats: %d beat(s) at %.2f BPM (period=%d samples @ %g Hz, alpha=%.4f)",
                times.size, float(bpm), period, rate, alpha)
    return times


def write_beat_labels(path, beat_times):
    """Write beats as an Audacity label track (File > Import > Labels...).

    Each line is ``start<TAB>end<TAB>label``. Importing the file next to the
    audio lets you check the beats by ear and by eye.
    """
    with open(path, "w", encoding="utf-8") as f:
        for i, t in enumerate(beat_times, start=1):
            f.write(f"{t:.4f}\t{t:.4f}\t{i}\n")
    return path
