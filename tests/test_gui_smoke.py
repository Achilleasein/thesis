"""Headless checks for the GUI layer.

Nothing else in the suite touches the GUI, which makes it the easiest place for
breakage to go unnoticed: a bad relative import, a matplotlib backend that moved,
or a PEP 604 annotation on an unsupported Python only fail when someone actually
launches the window.

No Tk root is created here, so these run without a display. That does bound what
they can catch -- annotations inside a function body are evaluated when the
function runs, not at import -- but it covers module-level and signature-level
breakage, plus the one piece of image logic that is reachable without a window.
"""
# The GUI modules are imported inside the tests, after tkinter has been checked
# for, so that a runner whose Python lacks Tk skips rather than fails.
# pylint: disable=import-outside-toplevel
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
IMPL_DIR = REPO_ROOT / "code" / "python_implementation"
GUI_DIR = IMPL_DIR / "GUI"

# run.py launches GUI/rhythm_detector_gui.py as a script, so the GUI folder is
# sys.path[0] at runtime and the modules import each other by bare name. Mirror
# that here rather than the (also supported) 'GUI.<module>' package form.
# The implementation directory above it holds app_paths and rhythm_detection,
# which the GUI imports by bare name too.
sys.path.insert(0, str(IMPL_DIR))
sys.path.insert(0, str(GUI_DIR))

# Skip the whole module where Tk is unavailable: these tests exist to catch our
# own breakage, not to assert that the runner's Python was built with Tk.
pytest.importorskip("tkinter")


@pytest.fixture(name="hidden_root")
def _hidden_root():
    """A real but never-displayed Tk root, skipped where no display exists."""
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError as exc:  # e.g. headless Linux CI with no X server
        pytest.skip(f"no display available: {exc}")
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


def _label_texts(widget):
    """Every Label caption under `widget`, in layout order."""
    import tkinter as tk

    found = []
    for child in widget.winfo_children():
        if isinstance(child, tk.Label):
            found.append(child.cget("text"))
        else:
            found.extend(_label_texts(child))
    return found


def _buttons(widget):
    """Every Button under `widget`, keyed by its caption."""
    import tkinter as tk

    found = {}
    for child in widget.winfo_children():
        if isinstance(child, tk.Button):
            found[child.cget("text")] = child
        else:
            found.update(_buttons(child))
    return found


# Driving the controller means going through its queue and drain, which are
# internal by design -- there is no public seam for "pretend the worker spoke".
# pylint: disable=protected-access
def _pump(controller, lines):
    """Feed worker output through the real queue, then finalise as a run end would."""
    import GUI_functionality

    for line in lines:
        controller._enqueue_log(line, "stdout")
    controller._log_queue.put((GUI_functionality._RUN_FINISHED, "status"))
    controller._drain_log_queue()
    controller.root.update()
    if controller._log_after_id:
        controller.root.after_cancel(controller._log_after_id)


def test_tempo_panel_shows_one_row_per_result(hidden_root):
    """A TEMPO: line per track becomes a labelled BPM row, ignoring log noise."""
    import GUI_functionality
    from rhythm_detection import format_tempo_line

    controller = GUI_functionality.GUIController(hidden_root)
    controller.build_ui()
    assert "Run Detection" in _label_texts(controller.tempo_frame)[0]

    _pump(controller, [
        format_tempo_line("/music/pathfinder.mp3", 120.0) + "\n",
        "2026-01-01 [INFO] unrelated log line\n",
        format_tempo_line("/music/celebration.mp3", 80.0) + "\n",
    ])

    assert _label_texts(controller.tempo_frame) == [
        "pathfinder.mp3", "120 BPM", "celebration.mp3", "80 BPM",
    ]
    assert controller._tempo_results == [
        ("/music/pathfinder.mp3", 120.0), ("/music/celebration.mp3", 80.0),
    ]
    # The status bar echoes the most recent result.
    assert "80 BPM" in controller.status_var.get()


def test_tempo_panel_says_so_when_nothing_was_detected(hidden_root):
    """An empty panel is ambiguous with 'still running', so say it explicitly."""
    import GUI_functionality

    controller = GUI_functionality.GUIController(hidden_root)
    controller.build_ui()

    _pump(controller, ["2026-01-01 [ERROR] Failed to read audio file\n"])

    texts = _label_texts(controller.tempo_frame)
    assert texts == ["No tempo detected. See the execution log for details."]
    assert not controller._tempo_results


def test_default_execution_button_exists(hidden_root):
    """The bundled tracks are reachable from the window, and only on request."""
    import GUI_functionality

    controller = GUI_functionality.GUIController(hidden_root)
    controller.build_ui()

    buttons = _buttons(controller.root)
    assert "Default Execution" in buttons, sorted(buttons)
    assert buttons["Default Execution"].cget("command"), "button is not wired to anything"

    # Nothing is selected until it is pressed: the tracks must never be picked
    # for the user just because the window opened.
    assert controller.track1_path is None
    assert controller.track2_path is None
    assert controller.track1_var.get() == "Not selected"


def test_default_execution_fills_both_tracks_and_runs(hidden_root):
    """It selects the two samples and hands straight over to the normal run path.

    run_detection_clicked is stubbed out: this is about the selection and the
    delegation, not about spawning a real analysis subprocess.
    """
    import GUI_functionality

    controller = GUI_functionality.GUIController(hidden_root)
    controller.build_ui()

    started = []
    controller.run_detection_clicked = lambda: started.append(True)
    controller.run_default_execution()

    assert started == [True], "the run was not started"
    assert controller.track1_path is not None and controller.track2_path is not None
    assert Path(controller.track1_path).name == "pathfinder.mp3"
    assert Path(controller.track2_path).name == "celebration.mp3"
    # The labels must echo the selection, or the run looks like it came from nowhere.
    assert controller.track1_var.get() == controller.track1_path
    assert controller.track2_var.get() == controller.track2_path


def test_default_execution_reports_missing_samples(hidden_root, monkeypatch):
    """With no samples on disk it must explain itself, not start an empty run."""
    import app_paths
    import GUI_functionality

    monkeypatch.setattr(app_paths, "bundled_tracks", lambda: [])
    controller = GUI_functionality.GUIController(hidden_root)
    controller.build_ui()

    shown = []
    monkeypatch.setattr(GUI_functionality.messagebox, "showerror",
                        lambda title, message, **kw: shown.append((title, message)))
    controller.run_detection_clicked = lambda: pytest.fail("ran with no tracks selected")

    controller.run_default_execution()

    assert len(shown) == 1
    # The dialog has to say where it looked -- that differs between a checkout
    # and an unzipped download, so a bare "not found" is unactionable.
    assert "music_files" in shown[0][1]
    assert controller.track1_path is None


def test_gui_modules_import():
    """Every GUI module imports cleanly and exposes what its callers use."""
    import code_execution
    import file_picker
    import GUI_functionality
    import rhythm_detector_gui

    assert callable(code_execution.run_rhythm_detection)
    assert callable(file_picker.open_file_picker)
    assert callable(GUI_functionality.GUIController)
    assert callable(rhythm_detector_gui.main)
    # The entry point must not build a window at import time -- it used to, which
    # left a stray empty frame in the packed layout.
    assert not hasattr(rhythm_detector_gui, "root")


@pytest.mark.parametrize("path", [
    "/music/pathfinder.mp3",
    "/music/with spaces/my track 01.mp3",   # spaces must not truncate the path
    "relative/celebration.mp3",
])
@pytest.mark.parametrize("bpm", [120.0, 80.5, 60.0, 179.99])
def test_tempo_line_round_trips_from_worker_to_gui(path, bpm):
    """The worker's TEMPO: line must parse with the regex the GUI matches it against.

    This is a contract between two files that never import each other, so
    nothing else would notice if one side's format drifted -- the tempo would
    simply stop appearing in the window.
    """
    import GUI_functionality
    from rhythm_detection import format_tempo_line

    match = GUI_functionality.TEMPO_LINE_RE.match(format_tempo_line(path, bpm))

    assert match is not None, f"GUI cannot parse {format_tempo_line(path, bpm)!r}"
    assert float(match.group("bpm")) == pytest.approx(bpm, abs=0.005)
    assert match.group("path") == path


def test_tempo_line_ignores_unrelated_output():
    """Ordinary log lines must not be mistaken for results."""
    import GUI_functionality

    for line in ("INFO: analysing TEMPO: stuff\n",
                 "TEMPO: not-a-number BPM /x.mp3\n",
                 "SAVED: /results/celebration_total.png\n",
                 "Fundamental Tempo: 120.00 BPM\n"):  # the old format, no path
        assert GUI_functionality.TEMPO_LINE_RE.match(line) is None, line


@pytest.mark.parametrize("path", ["/results/pathfinder_beats.txt", "/with spaces/my track_beats.txt"])
def test_beats_line_round_trips_from_worker_to_gui(path):
    """Same contract as the TEMPO: line, for the beat count shown next to each tempo."""
    import GUI_functionality
    from rhythm_detection import format_beats_line

    match = GUI_functionality.BEATS_LINE_RE.match(format_beats_line(484, path))
    assert match is not None
    assert int(match.group("count")) == 484
    assert match.group("path") == path
    assert GUI_functionality.TEMPO_LINE_RE.match(format_beats_line(484, path)) is None


@pytest.mark.parametrize("method,flags", [("scheirer", ["--no-png"]), ("matlab", ["--no-png", "--matlab"])])
def test_method_toggle_selects_the_worker_flags(hidden_root, monkeypatch, method, flags):
    """Each Method button starts the worker with its own flags and labels the result panel."""
    import tkinter as tk

    import GUI_functionality

    controller = GUI_functionality.GUIController(hidden_root)
    controller.build_ui()

    radios = []
    stack = [controller.root]
    while stack:
        widget = stack.pop()
        if isinstance(widget, tk.Radiobutton):
            radios.append(widget)
        stack.extend(widget.winfo_children())
    assert sorted(r.cget("value") for r in radios) == sorted(GUI_functionality.METHODS)
    assert controller.method.get() == "scheirer"  # the default

    calls = []
    monkeypatch.setattr(GUI_functionality, "run_rhythm_detection",
                        lambda tracks, options: calls.append(list(options)))
    monkeypatch.setattr(controller, "_start_stream_readers", lambda proc: None)
    next(r for r in radios if r.cget("value") == method).invoke()
    controller.track1_path = "/music/pathfinder.mp3"
    controller.run_detection_clicked()

    assert calls == [flags]
    assert GUI_functionality.METHODS[method][0] in controller.tempo_frame.cget("text")


def test_meter_and_plotdata_lines_round_trip():
    """The METER: and PLOTDATA: lines parse with the GUI's regexes, spaces in paths included."""
    import GUI_functionality
    from rhythm_detection import format_meter_line, format_plotdata_line

    match = GUI_functionality.METER_LINE_RE.match(format_meter_line(2, "2/4 or 4/4", 0.9))
    assert match is not None
    assert (match.group("beats"), match.group("signature"), match.group("confidence")) == ("2", "2/4 or 4/4", "0.90")
    path = "/with spaces/my track_plot.npz"
    assert GUI_functionality.PLOTDATA_LINE_RE.match(format_plotdata_line(path)).group("path") == path


def _write_sample_plot_data(directory, method="scheirer"):
    """A small but complete plot_data file, as the worker would write it."""
    import numpy as np
    from plot_data import write_plot_data

    tempos = np.arange(60, 240, 0.5)
    rate = 200
    beats = np.arange(1, 59, 0.5) if method == "scheirer" else None
    return write_plot_data(
        str(directory), "/music/my track.mp3", method=method, signal=np.sin(np.arange(44100 * 60) / 50.0),
        fs=44100, bands=[(1, 200), (200, 400), (400, 800), (800, 1600), (1600, 3200), (3200, 5000)],
        tempo_range=tempos, per_band_energies=[np.exp(-((tempos - 120) / 5) ** 2)] * 6,
        total_energies=np.exp(-((tempos - 120) / 5) ** 2), total_label="score", tempo=120.0,
        onset=None if beats is None else np.abs(np.sin(np.arange(60 * rate) / 10.0)),
        onset_rate=rate, beat_times=beats, downbeats=None if beats is None else beats[::4],
        meter_text="4/4 (4 beats per bar, confidence 0.80)" if beats is not None else "")


@pytest.mark.parametrize("method", ["scheirer", "matlab"])
def test_every_view_draws_headless(tmp_path, method):
    """Each view renders from a written-and-read plot_data file, without a window."""
    from matplotlib.figure import Figure
    from plot_data import read_plot_data
    import plot_view

    data = read_plot_data(_write_sample_plot_data(tmp_path, method))
    for view in plot_view.VIEWS:
        fig = Figure()
        plot_view.draw_view(fig, data, view)
        assert fig.axes or view == "Beats", view
    assert plot_view.has_view(data, "Beats") == (method == "scheirer")
    out = tmp_path / "tempo.png"
    plot_view.save_view_png(data, "Tempo", str(out))
    assert out.stat().st_size > 0


def test_results_tab_and_meter_appear_from_worker_lines(hidden_root, tmp_path):
    """TEMPO/BEATS/METER/PLOTDATA lines become a tempo row with the meter and a plot tab."""
    import GUI_functionality
    from rhythm_detection import format_meter_line, format_plotdata_line, format_tempo_line

    controller = GUI_functionality.GUIController(hidden_root)
    controller.build_ui()
    _pump(controller, [
        format_tempo_line("/music/my track.mp3", 120.0) + "\n",
        format_meter_line(4, "4/4", 0.8) + "\n",
        format_plotdata_line(_write_sample_plot_data(tmp_path)) + "\n",
    ])
    assert "4/4 (4 beats per bar)" in _label_texts(controller.tempo_frame)
    tabs = controller.results_notebook.tabs()
    assert len(tabs) == 1
    assert controller.results_notebook.tab(tabs[0], "text") == "my track.mp3"
    controller._clear_results()
    assert not controller.results_notebook.tabs()


def test_palette_follows_the_window_background(hidden_root):
    """Dark window -> light-on-dark colours; light window -> the original navy/red."""
    import palette

    hidden_root.configure(bg="#1e1e1e")
    dark = palette.palette_for(hidden_root)
    hidden_root.configure(bg="#ececec")
    light = palette.palette_for(hidden_root)
    assert dark["dark"] and not light["dark"]
    assert dark["accent"] == palette.DARK["accent"] and light["accent"] == palette.LIGHT["accent"]
    assert dark["bg"] == "#1e1e1e"


def _contrast(a, b):
    def lum(hex_colour):
        channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme,background", [("LIGHT", "#ececec"), ("DARK", "#1e1e1e")])
def test_palette_text_colours_are_readable(theme, background):
    """Every text colour meets WCAG AA (4.5:1) on its theme's window background."""
    import palette

    colours = getattr(palette, theme)
    for key in ("accent", "mark", "muted", "error"):
        assert _contrast(colours[key], background) >= 4.5, (theme, key)


def test_toolbar_tooltips_are_ours_and_paired_correctly(hidden_root):
    """Every toolbar button gets our tooltip, with its own description."""
    import tkinter as tk
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure
    from palette import palette_for
    from tooltip import Tooltip, retip_toolbar

    canvas = FigureCanvasTkAgg(Figure(), master=hidden_root)
    toolbar = NavigationToolbar2Tk(canvas, hidden_root, pack_toolbar=False)
    tips = retip_toolbar(toolbar, toolbar.toolitems, palette_for(hidden_root))
    expected = [tip for name, tip, *_ in toolbar.toolitems if name is not None and tip]
    assert [t.text for t in tips] == expected
    assert all(isinstance(t, Tooltip) for t in tips)
    # Showing draws a plain frame inside the window (no separate pop-up window).
    tips[0]._show()  # pylint: disable=protected-access
    assert isinstance(tips[0].window, tk.Frame)
    assert tips[0].window.winfo_toplevel() is hidden_root
    tips[0]._hide()  # pylint: disable=protected-access
    assert tips[0].window is None
