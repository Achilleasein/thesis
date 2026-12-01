"""The numbers behind the analysis plots, handed from the worker to the GUI.

In plain words: the analysis and the window run as two separate programs, so
they cannot share memory. After analysing a track, the worker saves every
array the plots need (waveform, tempo scores, onsets, beats, bar starts) into
one compressed ``.npz`` file; the GUI loads that file and draws from it.
This module is the shared definition of that file, both writing and reading.

The worker runs in its own process, so the GUI cannot be passed figures, only
files. It used to be passed finished PNGs, which the GUI could only show as
pictures. Now the worker also writes the arrays the plots are made of to an
``.npz`` file and announces it with a ``PLOTDATA:`` line, and the GUI draws them
itself, live, in its own colours and with zoom and pan.

No matplotlib here: the worker writes these even when it draws no PNGs.
"""
import os
from typing import Optional, Sequence, Tuple

import numpy as np

# Waveform overview resolution: a min/max pair per block. 20 000 points draw in
# well under a second and stay sharp on a 4K screen, also when zoomed to a few
# seconds of a 4-minute track.
WAVEFORM_POINTS = 20000


def decimate_for_plot(
    time_axis: np.ndarray,
    signal: np.ndarray,
    max_points: int = 8000,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Reduce a waveform to a plottable overview without losing its extremes.

    Plotting every sample of a multi-minute track pushes millions of points at a
    few thousand pixels of axis -- ~0.8 GB of peak memory for a 4-minute file,
    and none of it visible. Taking every k-th sample would be cheap but would
    miss the peaks between samples and draw the track quieter than it is, so
    keep the min AND max of each block: the outline still spans the true
    amplitude range at every horizontal position.

    Returns the input unchanged when it is already small enough.
    """
    n = signal.size
    if n <= max_points or max_points < 2:
        return time_axis, signal

    block = int(np.ceil(n / (max_points // 2)))
    usable = (n // block) * block
    blocks = signal[:usable].reshape(-1, block)

    out = np.empty(blocks.shape[0] * 2, dtype=float)
    out[0::2] = blocks.min(axis=1)
    out[1::2] = blocks.max(axis=1)
    # Both the min and max of a block are drawn at the block's start time, so
    # each block becomes a short vertical stroke spanning its amplitude range.
    out_t = np.repeat(time_axis[:usable:block], 2)
    return out_t, out


def safe_basename(path: str) -> str:
    """File stem with anything but letters, digits, '-' and '_' replaced by '_'."""
    base = os.path.splitext(os.path.basename(path))[0]
    return "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in base)


def write_plot_data(  # pylint: disable=too-many-arguments  # keyword-only, one per stored field
    results_dir: str,
    input_filename: str,
    *,
    method: str,
    signal: np.ndarray,
    fs: float,
    bands: Sequence[Tuple[float, float]],
    tempo_range: np.ndarray,
    per_band_energies: Sequence[np.ndarray],
    total_energies: np.ndarray,
    total_label: str,
    tempo: float,
    onset: Optional[np.ndarray] = None,
    onset_rate: float = 0.0,
    beat_times: Optional[np.ndarray] = None,
    downbeats: Optional[np.ndarray] = None,
    meter_text: str = "",
) -> str:
    """Write one track's plot data to ``<results_dir>/<name>_plot.npz``; return the path."""
    os.makedirs(results_dir, exist_ok=True)
    signal = np.asarray(signal, dtype=float)
    wave_t, wave_y = decimate_for_plot(np.arange(signal.size) / float(fs), signal, WAVEFORM_POINTS)
    empty = np.empty(0)
    path = os.path.join(results_dir, f"{safe_basename(input_filename)}_plot.npz")
    np.savez_compressed(
        path,
        title=os.path.basename(input_filename),
        method=method,
        wave_t=wave_t.astype(np.float32),
        wave_y=wave_y.astype(np.float32),
        band_labels=np.array([f"{lo:g}-{hi:g} Hz" for lo, hi in bands]),
        tempo_range=np.asarray(tempo_range, dtype=float),
        band_energies=np.vstack([np.asarray(e, dtype=float) for e in per_band_energies]),
        total=np.asarray(total_energies, dtype=float),
        total_label=total_label,
        tempo=float(tempo),
        onset=(empty if onset is None else np.asarray(onset, dtype=np.float32)),
        onset_rate=float(onset_rate),
        beat_times=(empty if beat_times is None else np.asarray(beat_times, dtype=float)),
        downbeats=(empty if downbeats is None else np.asarray(downbeats, dtype=float)),
        meter_text=meter_text,
    )
    return path


def read_plot_data(path: str) -> dict:
    """Load a file written by write_plot_data into plain Python/NumPy values."""
    with np.load(path, allow_pickle=False) as data:
        out = {key: data[key] for key in data.files}
    for key in ("title", "method", "total_label", "meter_text"):
        out[key] = str(out[key])
    for key in ("tempo", "onset_rate"):
        out[key] = float(out[key])
    return out
