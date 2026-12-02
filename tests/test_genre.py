"""The genre estimate: windowing, label selection, the GENRE: line, and graceful absence."""
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "code" / "python_implementation"))
sys.path.insert(0, str(REPO / "code" / "python_implementation" / "GUI"))

# pylint: disable=wrong-import-position
import app_paths
import genre_module
import rhythm_detection


def test_windows_are_three_ten_second_slices_at_32k():
    """A 60 s song at 44.1 kHz gives three 10 s windows at the network's rate."""
    signal = np.random.default_rng(0).uniform(-0.5, 0.5, 44100 * 60)
    windows = genre_module.analysis_windows(signal, 44100)
    assert windows.shape == (3, 320000)
    assert windows.dtype == np.float32


def test_short_song_is_scored_whole():
    """Under 10 s there is nothing to slice: one window, the whole song."""
    windows = genre_module.analysis_windows(np.zeros(22050 * 4), 22050)
    assert windows.shape == (1, 32000 * 4)


def test_top_genres_ignores_non_genre_classes():
    """Speech (class 0) scoring highest must not be reported as a genre."""
    scores = np.zeros(527)
    scores[0] = 0.99        # Speech
    scores[218] = 0.95      # Beatboxing: in the genre range, but not a genre
    scores[249] = 0.6       # Salsa music
    scores[235] = 0.3       # Jazz
    top = genre_module.top_genres(scores, n=2)
    assert top == [("Salsa music", 0.6), ("Jazz", 0.3)]


def test_genre_line_round_trips_through_the_gui_regex():
    """What the worker prints is what the window parses."""
    from GUI_functionality import GENRE_LINE_RE  # pylint: disable=import-outside-toplevel
    line = rhythm_detection.format_genre_line([("Rock music", 0.643), ("Pop music", 0.31)])
    assert line == "GENRE: Rock music 0.64 | Pop music 0.31"
    match = GENRE_LINE_RE.match(line)
    assert match.group("name") == "Rock music"
    assert float(match.group("score")) == pytest.approx(0.64)
    single = GENRE_LINE_RE.match("GENRE: Music of Latin America 0.52")
    assert single.group("name") == "Music of Latin America"


def test_no_model_means_no_genre_and_no_error(monkeypatch):
    """Without the model file the estimate is simply absent."""
    monkeypatch.setattr(app_paths, "genre_model_path", lambda: None)
    assert not genre_module.is_available()
    assert genre_module.estimate_genre(np.zeros(44100), 44100) is None


def test_a_failing_network_never_costs_the_other_results(monkeypatch):
    """The worker logs a genre failure and carries on."""
    def broken(*_args):
        raise RuntimeError("model exploded")
    monkeypatch.setattr(rhythm_detection, "estimate_genre", broken)
    assert rhythm_detection._estimate_genre_safely(np.zeros(10), 44100) is None  # pylint: disable=protected-access


@pytest.mark.skipif(not genre_module.is_available(), reason="models/panns_mobilenetv1.onnx not present")
def test_real_model_on_a_bundled_track():
    """With the model present: valid scores, a genre label, a 1024-number embedding."""
    from filterbank_module import read_audio  # pylint: disable=import-outside-toplevel
    signal, fs = read_audio(str(REPO / "music_files" / "pathfinder.mp3"))
    estimate = genre_module.estimate_genre(signal, fs)
    assert estimate.scores.shape == (527,)
    assert np.all((estimate.scores >= 0) & (estimate.scores <= 1))
    assert estimate.embedding.shape == (1024,)
    assert estimate.label in genre_module.GENRES.values()
