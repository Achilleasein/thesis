"""Beats-per-bar estimate from the tracked beats and the per-band onsets.

In plain words: once the beats are known, this module guesses how they group
into bars, e.g. "ONE two three four" (4/4) versus "ONE two three" (a waltz,
3/4). It looks at how strongly each band is hit on every beat and tries bar
lengths of 2, 3, 4, 5, 6, 7 and 9: the right one is the length at which the
same accent pattern (kick on one, snare on two and four, ...) keeps coming
back. This step is an addition of this project; Scheirer's paper stops at beats.

Scheirer's model finds the tempo and the beat positions; it says nothing about
how the beats group into bars. This module adds that grouping on top of its
output, with the same ingredients (the six band onset signals), in the spirit of
the accent-periodicity methods of Gouyon & Herrera (2003) and Klapuri et al.
(2006):

1. For every beat, take the strongest onset in each band within +-60 ms. That
   gives a six-number accent profile per beat: a kick drum on the downbeat
   shows up in the low band, a snare on the back-beats in the middle bands.
2. For every candidate bar length N, group the beats by their position in the
   bar (k mod N) and ask how much of the beat-to-beat variation in the profile
   the grouping explains. The score is the one-way ANOVA F statistic: between-
   position variance per degree of freedom over within-position variance per
   degree of freedom. Noise gives F ~ 1. A multiple of the true length (8 for a
   4-beat bar) explains no more variance but spends more degrees of freedom, so
   it scores lower, which is what keeps 8 from beating 4.
3. The grouping is fitted in windows of a few bars, each with its own position
   means. One beat dropped or added by the tracker would shift k mod N for the
   rest of the song; with windows it only spoils the window it falls in.

What audio cannot tell you: the lower number of a time signature (2/4, 4/4 and
2/2 sound the same), and whether a strong 2-beat pattern is 2/4 or 4/4 with a
kick on 1 and 3. Uneven meters such as 7/8 counted 3+2+2 break the even beat
the tracker assumes; the tracker then usually follows the eighth notes, and the
estimate is in eighths.
"""
from dataclasses import dataclass, field

import numpy as np

CANDIDATES = (2, 3, 4, 5, 6, 7, 9)
ACCENT_WINDOW_S = 0.06
BARS_PER_WINDOW = 8
# Conventional notation for each bar length, for display only.
SIGNATURES = {2: "2/4 or 4/4", 3: "3/4", 4: "4/4", 5: "5/4", 6: "6/8", 7: "7/8", 9: "9/8"}


@dataclass
class MeterEstimate:
    """The winning bar length and how clearly it won."""
    beats_per_bar: int
    confidence: float  # 0..1: how far ahead of the best unrelated candidate
    downbeats: np.ndarray  # times of the estimated first beats of each bar
    scores: dict = field(default_factory=dict)  # F statistic per candidate

    @property
    def signature(self) -> str:
        """Conventional time signature for display, e.g. '4/4'."""
        return SIGNATURES.get(self.beats_per_bar, f"{self.beats_per_bar}/4")


def regularise_beats(beat_times: np.ndarray, period: float) -> np.ndarray:
    """Fill gaps of whole periods and drop beats closer than half a period.

    The grouping counts beats, so a skipped beat would read as a bar line moving.
    """
    beats = np.sort(np.asarray(beat_times, dtype=float))
    if beats.size < 2 or period <= 0:
        return beats
    out = [beats[0]]
    for t in beats[1:]:
        gap = t - out[-1]
        if gap < 0.5 * period:
            continue
        steps = max(1, int(round(gap / period)))
        out.extend(out[-1] + gap * np.arange(1, steps + 1) / steps)
    return np.asarray(out)


def beat_accents(band_onsets, rate: float, beat_times: np.ndarray,
                 window: float = ACCENT_WINDOW_S) -> np.ndarray:
    """(beats x bands) matrix: the peak of each band's onset near each beat, z-scored per band."""
    half = max(1, int(round(window * rate)))
    columns = []
    for onset in band_onsets:
        if onset is None or np.std(onset) == 0:
            continue
        onset = np.asarray(onset, dtype=float)
        idx = np.round(beat_times * rate).astype(int)
        col = np.array([onset[max(0, i - half):min(onset.size, i + half + 1)].max()
                        if 0 <= i < onset.size else 0.0 for i in idx])
        columns.append(col)
    if not columns:
        return np.zeros((beat_times.size, 0))
    accents = np.log1p(np.maximum(np.column_stack(columns), 0) / np.std(np.column_stack(columns), axis=0))
    std = accents.std(axis=0)
    std[std == 0] = 1.0
    return (accents - accents.mean(axis=0)) / std


def grouping_f(accents: np.ndarray, n: int, bars_per_window: int = BARS_PER_WINDOW):
    """ANOVA F of grouping beats by position k mod n, within windows; plus the best phase.

    Parameters:
        accents (np.ndarray): (beats x bands) matrix from beat_accents, column
            0 being the lowest band.
        n (int): Candidate number of beats per bar.
        bars_per_window (int): Bars fitted together in each window (8).

    Intuitively: label the beats 1, 2, ..., n, 1, 2, ..., n, ... and ask whether
    beats with the same label sound alike and beats with different labels sound
    different. The F value is large when they do and about 1 when the labels
    are no better than random. It is 0.0 when it cannot be computed (no band
    columns, or fewer than 2 * n beats).

    Returns (F, phase) where phase is the beat index (mod n) with the strongest
    low-band accent summed over the windows, taken as the downbeat: kick drum and bass notes
    land on the first beat of the bar far more often than anywhere else, while
    snares and hi-hats do not mark it (column 0 is the lowest band).
    """
    k, dims = accents.shape
    size = n * bars_per_window
    if dims == 0 or k < 2 * n:
        return 0.0, 0
    between = within = 0.0
    df_between = df_within = 0
    phase_strength = np.zeros(n)
    for start in range(0, max(1, k - size + 1), max(n, size // 2)):
        block = accents[start:start + size]
        groups = np.arange(start, start + block.shape[0]) % n
        mean = block.mean(axis=0)
        for g in range(n):
            members = block[groups == g]
            if members.shape[0] == 0:
                continue
            g_mean = members.mean(axis=0)
            between += members.shape[0] * np.sum((g_mean - mean) ** 2)
            within += np.sum((members - g_mean) ** 2)
            phase_strength[g] += members[:, 0].sum()
        df_between += (n - 1) * dims
        df_within += (block.shape[0] - n) * dims
    if df_within <= 0 or within == 0:
        return 0.0, 0
    return (between / df_between) / (within / df_within), int(np.argmax(phase_strength))


def estimate_meter(band_onsets, rate: float, beat_times: np.ndarray, bpm: float,
                   candidates=CANDIDATES) -> MeterEstimate | None:
    """Estimate beats per bar; None when there are too few beats to tell.

    Parameters:
        band_onsets (Sequence[np.ndarray | None]): Each band's onset signal,
            sampled at ``rate`` (the 200 Hz signals in the default pipeline).
        rate (float): Sampling rate of ``band_onsets`` in Hz.
        beat_times (np.ndarray): Beat times in seconds, from track_beats.
        bpm (float): The detected tempo; sets the expected gap between beats.
        candidates (Sequence[int]): Bar lengths to try, in beats.

    Returns:
        MeterEstimate | None: The bar length with the highest grouping_f score,
        a 0-1 confidence (how far it is ahead of the best candidate that is not
        a multiple or divisor of it), the times of the bar starts in seconds,
        and every candidate's score. None if bpm <= 0, no band has onsets, or
        there are fewer than 4 * max(candidates) beats (36 by default).

    Intuitively: try each way of counting the beats in groups and keep the one
    whose accent pattern repeats most consistently.
    """
    if bpm <= 0:
        return None
    beats = regularise_beats(beat_times, 60.0 / bpm)
    accents = beat_accents(band_onsets, rate, beats)
    if accents.shape[1] == 0 or beats.size < 4 * max(candidates):
        return None
    results = {n: grouping_f(accents, n) for n in candidates}
    scores = {n: f for n, (f, _) in results.items()}
    best = max(scores, key=scores.get)
    # The competition is candidates that are not simply a multiple or divisor of
    # the winner: 2 vs 4 is a question of notation, 4 vs 3 or 5 is a real choice.
    rivals = [f for n, f in scores.items() if n % best and best % n]
    runner_up = max(rivals) if rivals else 1.0
    confidence = float(np.clip((scores[best] - runner_up) / max(scores[best], 1e-9), 0.0, 1.0))
    phase = results[best][1]
    return MeterEstimate(beats_per_bar=best, confidence=confidence,
                         downbeats=beats[phase::best], scores=scores)
