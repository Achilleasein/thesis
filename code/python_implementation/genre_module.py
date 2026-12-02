"""Music genre estimate with a pretrained neural network (PANNs, AudioSet).

In plain words: everything else in this project is signal processing we can
explain line by line. This module is the exception: it asks a neural network
that others trained on two million YouTube clips "what kind of music is this?".
The network (PANNs MobileNetV1, Kong et al. 2020) scores 527 sound classes;
about fifty of them are music genres (rock, jazz, salsa, techno, ...), and the
module reports the strongest of those.

How it is used:

* The network file is ``models/panns_mobilenetv1.onnx`` (see models/README.md),
  run with onnxruntime, a small library, instead of PyTorch.
* The song is resampled to 32 kHz, the rate the network was trained at, and
  three 10-second windows (at 25%, 50% and 75% of the song) are scored and
  averaged, so an intro or outro does not decide alone.
* The scores are independent probabilities, not a share of 100%: AudioSet is
  multi-label, and a song can be both "Rock music" and "Pop music".

If onnxruntime or the model file is missing, ``is_available()`` is False and
the rest of the application works exactly as before, without a genre.

Besides the label, ``estimate_genre`` returns the network's 1024-number
*embedding*, its internal summary of the sound. The genre experiment
(genre_experiment.py) compares that summary with our own rhythm features.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from math import gcd

import numpy as np
from scipy.signal import resample_poly

import app_paths

logger = logging.getLogger(__name__)

MODEL_RATE = 32000          # the sample rate PANNs was trained at
WINDOW_S = 10.0             # AudioSet clips are 10 s long
WINDOW_POSITIONS = (0.25, 0.5, 0.75)
TOP_N = 3

# The AudioSet classes that are music genres (index -> name), from the
# ontology's "Music genre" branch as listed in PANNs' class_labels_indices.csv.
# "Beatboxing" (218) sits in that range but is a technique, not a genre.
GENRES: dict[int, str] = {
    216: "Pop music", 217: "Hip hop music", 219: "Rock music", 220: "Heavy metal",
    221: "Punk rock", 222: "Grunge", 223: "Progressive rock", 224: "Rock and roll",
    225: "Psychedelic rock", 226: "Rhythm and blues", 227: "Soul music", 228: "Reggae",
    229: "Country", 230: "Swing music", 231: "Bluegrass", 232: "Funk", 233: "Folk music",
    234: "Middle Eastern music", 235: "Jazz", 236: "Disco", 237: "Classical music",
    238: "Opera", 239: "Electronic music", 240: "House music", 241: "Techno",
    242: "Dubstep", 243: "Drum and bass", 244: "Electronica", 245: "Electronic dance music",
    246: "Ambient music", 247: "Trance music", 248: "Music of Latin America",
    249: "Salsa music", 250: "Flamenco", 251: "Blues", 252: "Music for children",
    253: "New-age music", 254: "Vocal music", 255: "A capella", 256: "Music of Africa",
    257: "Afrobeat", 258: "Christian music", 259: "Gospel music", 260: "Music of Asia",
    261: "Carnatic music", 262: "Music of Bollywood", 263: "Ska", 264: "Traditional music",
    265: "Independent music",
}


@dataclass
class GenreEstimate:
    """The strongest genres, with the network's raw outputs for further use."""
    top: list[tuple[str, float]]   # (genre, score in 0..1), strongest first
    scores: np.ndarray             # all 527 AudioSet scores, averaged over the windows
    embedding: np.ndarray          # the network's 1024-number summary of the sound

    @property
    def label(self) -> str:
        """The strongest genre, e.g. 'Rock music'."""
        return self.top[0][0]


_SESSION = None


def is_available() -> bool:
    """True if both onnxruntime and the model file are present."""
    if app_paths.genre_model_path() is None:
        return False
    try:
        import onnxruntime  # noqa: F401  pylint: disable=import-outside-toplevel,unused-import
    except ImportError:
        return False
    return True


def _session():
    """The onnxruntime session, created on first use (loading takes ~0.2 s)."""
    global _SESSION  # pylint: disable=global-statement
    if _SESSION is None:
        import onnxruntime as ort  # pylint: disable=import-outside-toplevel
        _SESSION = ort.InferenceSession(str(app_paths.genre_model_path()),
                                        providers=["CPUExecutionProvider"])
    return _SESSION


def analysis_windows(signal: np.ndarray, fs: int) -> np.ndarray:
    """The 32 kHz windows the network scores: shape (n_windows, samples).

    Three 10 s windows centred at 25%, 50% and 75% of the song. A song shorter
    than 10 s is scored once, whole.
    """
    factor = gcd(MODEL_RATE, int(fs))
    audio = resample_poly(np.asarray(signal, dtype=np.float64), MODEL_RATE // factor, int(fs) // factor)
    audio = np.clip(audio, -1.0, 1.0).astype(np.float32)
    length = int(WINDOW_S * MODEL_RATE)
    if audio.size <= length:
        return audio[np.newaxis, :]
    starts = [min(max(int(p * audio.size) - length // 2, 0), audio.size - length) for p in WINDOW_POSITIONS]
    return np.stack([audio[s:s + length] for s in starts])


def top_genres(scores: np.ndarray, n: int = TOP_N) -> list[tuple[str, float]]:
    """The n highest-scoring genre classes among the 527 AudioSet scores."""
    ranked = sorted(GENRES, key=lambda i: scores[i], reverse=True)[:n]
    return [(GENRES[i], float(scores[i])) for i in ranked]


def estimate_genre(signal: np.ndarray, fs: int) -> GenreEstimate | None:
    """Score a decoded mono signal; None when the model is unavailable."""
    if not is_available():
        return None
    windows = analysis_windows(signal, fs)
    clipwise, embedding = _session().run(None, {"waveform": windows})
    scores = clipwise.mean(axis=0)
    estimate = GenreEstimate(top=top_genres(scores), scores=scores, embedding=embedding.mean(axis=0))
    logger.info("Genre: %s", ", ".join(f"{g} {s:.2f}" for g, s in estimate.top))
    return estimate
