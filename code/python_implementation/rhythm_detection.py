"""Command-line entry point for the filterbank-based rhythm detector.

Decodes each input file, splits it into frequency bands, extracts an onset
signal per band and scores it against a bank of comb filters, then writes the
analysis plots and reports the detected fundamental tempo.

Files to analyse must be named explicitly, either as arguments or via
``--default-tracks`` for the two bundled samples.
"""
import logging
import os
import sys
from dataclasses import dataclass

import numpy as np
from scipy.signal import resample_poly

import app_paths
from beat_tracking_module import (ENVELOPE_RATE, combine_band_onsets, downsample_envelope,
                                  track_beats, write_beat_labels)
from comb_filter_module import (combine_band_energies, find_fundamental_tempo, onset_autocorrelation,
                                resonator_energies)
from diff_rect_module import diff_rect
from envelope_module import get_envelope
from filterbank_module import read_audio, bandpass_filter
import matlab_reference_module as matlab_reference

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("rhythm_detection")

def get_scheirer_bands(fs: int) -> list[tuple[float, float]]:
    """
    Define the frequency bands for analysis (can be expanded as needed).

    Every edge must stay strictly below Nyquist -- butter() rejects a normalised
    cutoff of exactly 1.0 -- so bands are clipped against the sample rate rather
    than assumed to fit. At 44.1 kHz all six survive untouched; at low rates the
    bands that no longer fit are narrowed or dropped instead of raising.
    """
    edges = [1, 200, 400, 800, 1600, 3200, 5000]
    # Stay a hair under Nyquist so the top edge normalises to < 1.0.
    limit = 0.999 * (fs / 2)

    bands: list[tuple[float, float]] = []
    for lowcut, highcut in zip(edges, edges[1:]):
        if lowcut >= limit:
            break  # band starts at or above Nyquist: nothing left to analyse
        bands.append((float(lowcut), float(min(highcut, limit))))

    if not bands:
        raise ValueError(f"Sample rate {fs} Hz is too low for any analysis band.")
    logger.debug("Bands for fs=%d Hz: %s", fs, bands)
    return bands

def format_tempo_line(filename: str, bpm: float) -> str:
    """Build the machine-readable result line the GUI parses off stdout.

    The GUI matches these with ``GUI_functionality.TEMPO_LINE_RE``. Defined as a
    function so the format lives in exactly one place and the producer/consumer
    agreement can be tested; the BPM precedes the path so that a path containing
    spaces is still captured whole.
    """
    return f"TEMPO: {bpm:.2f} BPM {filename}"


def format_beats_line(count: int, labels_path: str) -> str:
    """Build the BEATS: line the GUI parses; see GUI_functionality.BEATS_LINE_RE.

    It is always printed straight after the same track's TEMPO: line, and a
    track that fails before its tempo prints neither. So the GUI can safely
    attach it to the latest tempo row.
    """
    return f"BEATS: {count} {labels_path}"


DEFAULT_TRACKS_FLAG = "--default-tracks"


def default_tracks() -> list[str]:
    """Paths to the bundled sample tracks that are present on this machine.

    Thin wrapper over app_paths.bundled_tracks(), which knows the several places
    the audio can live depending on whether this is a source checkout, a bundle
    with the tracks embedded, or an unzipped download with a sibling
    music_files/ folder. Only existing paths come back, so a short list here
    means the samples are genuinely unavailable.
    """
    return app_paths.bundled_tracks()


def resolve_input_files(argv: list[str]) -> tuple[list[str], int]:
    """Turn command-line arguments into the list of files to analyse.

    Returns ``(files, exit_code)``; a non-zero exit code means nothing should be
    analysed and the reason has already been logged.

    Selecting the bundled samples is deliberate, never implicit: an empty
    command line used to quietly analyse them, which made the two sample tracks
    look like part of every run's output.
    """
    args = [a for a in argv if a.strip()]

    if DEFAULT_TRACKS_FLAG in args:
        file_paths = default_tracks()
        if len(file_paths) < len(app_paths.SAMPLE_TRACK_NAMES):
            logger.error("%s was given but the bundled sample tracks are not available. "
                         "Looked in:\n%s", DEFAULT_TRACKS_FLAG, app_paths.music_dir_hint())
            return [], 2
        logger.info("Using the %d bundled sample track(s):\n%s", len(file_paths),
                    "\n".join(f"  {i}) {p}" for i, p in enumerate(file_paths, start=1)))
        # Any other arguments are analysed too, so the samples can be compared
        # against a track of your own in a single run.
        file_paths += [a for a in args if a != DEFAULT_TRACKS_FLAG]
        return file_paths, 0

    if not args:
        logger.error("No input files given.")
        logger.error("Pass the audio files to analyse as arguments, e.g. "
                     "`python rhythm_detection.py track1.mp3 track2.mp3`, "
                     "or use %s for the two bundled samples.", DEFAULT_TRACKS_FLAG)
        return [], 2

    logger.info("Using %d CLI-provided file(s):\n%s", len(args),
                "\n".join(f"  {i}) {p}" for i, p in enumerate(args, start=1)))
    return args, 0


MATLAB_FLAG = "--matlab"

# Tempo search grid of the default pipeline: 60-240 BPM as in the paper and in
# timecomb.m, in 0.1 BPM steps (the scoring uses fractional lags, so a fine grid
# is real resolution, not repeated values).
TEMPO_RANGE = np.round(np.arange(600, 2400) / 10.0, 1)
# Onset rate for the tempo stage. The envelope has nothing left above ~10 Hz, so
# 1 kHz loses nothing. At 44.1 kHz, the 16 s of autocorrelation lags the
# resonators need would cost ~5 MB per band; at 1 kHz they cost 128 kB.
TEMPO_RATE = 1000
MAX_RESONATOR_LAG_S = 16.0
# The top band ends at 5 kHz, so the filterbank needs a sample rate a little
# above 10 kHz and nothing more. Decimating by the largest integer factor that
# stays at or above this rate (44.1 kHz -> 11.025 kHz, 48 kHz -> 12 kHz) cuts
# the filterbank and envelope work, and their memory, by that factor.
MIN_ANALYSIS_RATE = 11025


def decimate_for_analysis(signal: np.ndarray, fs: int, min_rate: int = MIN_ANALYSIS_RATE) -> tuple[np.ndarray, int]:
    """Decimate by the largest integer factor that keeps the rate at or above ``min_rate``.

    resample_poly applies a linear-phase anti-aliasing filter and compensates
    its delay, so the decimated signal is not shifted in time.
    """
    factor = max(1, int(fs // min_rate))
    if factor == 1:
        return np.asarray(signal, dtype=float), int(fs)
    return resample_poly(np.asarray(signal, dtype=float), 1, factor), int(fs) // factor


@dataclass
class Analysis:
    """Everything the default pipeline works out for one signal."""
    bands: list[tuple[float, float]]
    tempo_range: np.ndarray
    per_band_energies: list[np.ndarray]
    total_energies: np.ndarray
    comb_tempo: float  # strongest interior peak of the combined comb curve
    onset: np.ndarray | None  # combined onset strength at ENVELOPE_RATE
    beat_times: np.ndarray
    tempo: float  # the reported tempo


def analyse_signal(signal: np.ndarray, fs: int, tempo_range: np.ndarray = TEMPO_RANGE) -> Analysis:
    """Run the default pipeline on a decoded mono signal. No plotting, no I/O.

    One band at a time rather than create_filterbank's full list: each filtered
    copy is the same size as the input (86 MB for a 4-minute track), so holding
    all six costs ~0.5 GB for nothing. Each intermediate is dropped as soon as
    the next stage has used it. The 200 Hz onsets kept for the beat tracker are
    about 200 kB per band.
    """
    original_fs = fs
    signal, fs = decimate_for_analysis(signal, fs)
    if fs != original_fs:
        logger.info("Decimated %d Hz -> %d Hz for the filterbank", original_fs, fs)
    bands = get_scheirer_bands(fs)
    logger.info("Bands: %s", ", ".join(f"{lo:g}-{hi:g} Hz" for (lo, hi) in bands))

    per_band_energies: list[np.ndarray] = []
    per_band_onsets: list[np.ndarray | None] = []
    for b_idx, (lo, hi) in enumerate(bands, start=1):
        logger.info("Band %d/%d (%g-%g Hz): filter -> envelope -> diff-rect -> resonator energies",
                    b_idx, len(bands), lo, hi)
        onset_low = None
        try:
            filtered_signal = bandpass_filter(signal, lo, hi, fs)
            envelope = get_envelope(filtered_signal, fs)
            del filtered_signal
            onset_low = diff_rect(downsample_envelope(envelope, fs, ENVELOPE_RATE))
            onset_tempo = diff_rect(downsample_envelope(envelope, fs, TEMPO_RATE))
            del envelope
            autocorr = onset_autocorrelation(onset_tempo, int(MAX_RESONATOR_LAG_S * TEMPO_RATE))
            energies = resonator_energies(autocorr, TEMPO_RATE, tempo_range)
        except Exception:
            logger.exception("Failed processing band %d (%g-%g Hz)", b_idx, lo, hi)
            energies = np.zeros_like(tempo_range)
        per_band_energies.append(energies)
        per_band_onsets.append(onset_low)

    total = combine_band_energies(per_band_energies)
    comb_tempo = find_fundamental_tempo(tempo_range, total)

    onset, beat_times = None, np.empty(0)
    try:
        onset = combine_band_onsets(per_band_onsets)
        beat_times = track_beats(onset, ENVELOPE_RATE, comb_tempo)
    except Exception:
        logger.exception("Beat tracking failed")

    return Analysis(bands=bands, tempo_range=tempo_range, per_band_energies=per_band_energies,
                    total_energies=total, comb_tempo=comb_tempo, onset=onset,
                    beat_times=beat_times, tempo=comb_tempo)


def _analyse_file_default(filename, signal, fs, results_dir) -> None:
    # Imported here rather than at module scope so that importing this module
    # (e.g. from the tests) does not pull in matplotlib.
    # pylint: disable-next=import-outside-toplevel
    from plot_handler import beat_labels_path, save_beat_plot, save_plots

    result = analyse_signal(signal, fs)
    t = np.arange(len(signal)) / fs
    save_plots(
        input_filename=filename,
        time_axis=t,
        original_signal=signal,
        bands=result.bands,
        tempo_range=result.tempo_range,
        per_band_energies=result.per_band_energies,
        results_dir=results_dir,
        combined=(result.total_energies, result.tempo,
                  "Combined Tempo Energies Across All Bands (per-band standardised)"),
    )
    # Machine-readable result line on stdout, alongside the SAVED: lines that
    # plot_handler prints. The GUI parses these to show the tempo, so the path
    # is included: a file that fails earlier prints nothing at all, which would
    # silently shift a positional match.
    logger.info("Fundamental Tempo: %.2f BPM", result.tempo)
    print(format_tempo_line(filename, result.tempo))

    if result.onset is None:
        return
    labels_path = write_beat_labels(beat_labels_path(results_dir, filename), result.beat_times)
    save_beat_plot(
        input_filename=filename,
        time_axis=t,
        original_signal=signal,
        onset=result.onset,
        onset_rate=ENVELOPE_RATE,
        beat_times=result.beat_times,
        results_dir=results_dir,
    )
    print(format_beats_line(result.beat_times.size, os.path.abspath(labels_path)))


def _analyse_file_matlab(filename, signal, fs, results_dir) -> None:
    """Tempo exactly as code/matlab_reference_codes/control.m computes it.

    There are no beat positions in this mode: control.m finds the first beat
    with phasealign.m, which is not in the repository, so there is nothing to
    port.
    """
    # pylint: disable-next=import-outside-toplevel
    from plot_handler import save_plots

    bpm, coarse_bpms, coarse = matlab_reference.detect_tempo(signal, fs)
    excerpt, rate = matlab_reference.excerpt(signal, fs)
    save_plots(
        input_filename=filename,
        time_axis=np.arange(excerpt.size) / rate,
        original_signal=excerpt,
        bands=list(zip(matlab_reference.BANDLIMITS,
                       (*matlab_reference.BANDLIMITS[1:], matlab_reference.MAXFREQ))),
        tempo_range=coarse_bpms,
        per_band_energies=list(coarse.T),
        # A subfolder, so the default pipeline's plots of the same track survive.
        results_dir=os.path.join(results_dir, "matlab"),
        combined=(coarse.sum(axis=1), bpm, "MATLAB timecomb.m, raw band sum (2 BPM pass shown)"),
    )
    logger.info("Fundamental Tempo (MATLAB reference): %.2f BPM", bpm)
    print(format_tempo_line(filename, bpm))


def main() -> int:
    """Analyse each input file and write its plots. Returns a process exit code."""
    argv = sys.argv[1:]
    matlab = MATLAB_FLAG in argv
    file_paths, exit_code = resolve_input_files([a for a in argv if a != MATLAB_FLAG])
    if exit_code:
        return exit_code
    if matlab:
        logger.info("Strict MATLAB reference mode (%s): control.m's tempo path, no beats.", MATLAB_FLAG)

    # Frozen builds cannot write next to the executable (see app_paths.results_dir).
    results_dir = app_paths.ensure_results_dir()
    logger.info("Results directory: %s", results_dir)

    for idx, filename in enumerate(file_paths, start=1):
        logger.info("(%d/%d) Processing file: %s", idx, len(file_paths), filename)
        try:
            signal, fs = read_audio(filename)
        except Exception:
            logger.exception("Failed to read audio file: %s", filename)
            continue
        try:
            if matlab:
                _analyse_file_matlab(filename, signal, fs, results_dir)
            else:
                _analyse_file_default(filename, signal, fs, results_dir)
        except Exception:
            logger.exception("Failed to analyse: %s", filename)

    logger.info("Processing completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
