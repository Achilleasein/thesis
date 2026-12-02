"""Live, interactive analysis plots inside the Tk window.

In plain words: this draws the charts in each track's Results tab: the tempo
score curve, the beats over the onset signal, the six per-band curves and the
waveform. It reads the numbers from the worker's ``.npz`` file (plot_data.py)
and draws them with matplotlib inside the window, so you can zoom and pan.

The worker writes the numbers behind each plot (plot_data.write_plot_data); this
module draws them with matplotlib's Tk canvas instead of showing finished PNGs.
That keeps the plots in the window's own colours and fonts, and gives them zoom,
pan and a coordinate readout through matplotlib's standard toolbar.

``draw_view`` is kept free of Tk so the figures can be tested headless and
re-rendered off screen for "Save All".
"""
import os
import tkinter as tk
from tkinter import filedialog, messagebox, font as tkfont

import numpy as np
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

VIEWS = ("Tempo", "Beats", "Bands", "Signal")
BEAT_WINDOW_S = 12.0

# Light-theme defaults for headless use; theme_from() replaces them with the
# palette matching the running window (see palette.py), so the plots use the
# same colours as the log and keep their contrast in dark mode.
DEFAULT_THEME = {"bg": "#ffffff", "fg": "#222222", "grid": "#d9d9d9", "accent": "#154360",
                 "mark": "#9B1C1C", "muted": "#555555", "family": ["DejaVu Sans"], "size": 9}


def theme_from(widget: tk.Misc) -> dict:
    """Plot theme for the running window: its palette (light or dark) and a usable font."""
    try:
        from GUI.palette import palette_for  # pylint: disable=import-outside-toplevel
    except ImportError:
        from palette import palette_for  # type: ignore  # pylint: disable=import-outside-toplevel
    colours = palette_for(widget)
    # Tk's system font family (e.g. ".AppleSystemUIFont") is often not a file
    # matplotlib can load, so offer it first and fall back to common UI fonts.
    available = {f.name for f in font_manager.fontManager.ttflist}
    wanted = [tkfont.nametofont("TkDefaultFont").actual("family"),
              "Helvetica Neue", "Helvetica", "Segoe UI", "Arial", "DejaVu Sans"]
    family = [f for f in wanted if f in available] or DEFAULT_THEME["family"]
    return {**DEFAULT_THEME, **{k: colours[k] for k in ("bg", "fg", "grid", "accent", "mark", "muted")},
            "family": family}


def _style(ax, theme):
    ax.set_facecolor(theme["bg"])
    ax.grid(True, color=theme["grid"], linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(theme["grid"])
    ax.tick_params(colors=theme["fg"], labelsize=theme["size"])
    ax.xaxis.label.set_color(theme["fg"])
    ax.yaxis.label.set_color(theme["fg"])
    ax.title.set_color(theme["fg"])


def has_view(data: dict, view: str) -> bool:
    """Beats need onsets and beat times, which the MATLAB mode does not produce."""
    return view != "Beats" or (data["onset"].size > 0 and data["beat_times"].size > 0)


def _tempo(fig, data, theme):
    ax = fig.add_subplot(1, 1, 1)
    tempo, x, y = data["tempo"], data["tempo_range"], data["total"]
    ax.plot(x, y, color=theme["accent"], linewidth=1.2)
    # Half and double tempo: where the metrical-level confusions would land.
    for factor in (0.5, 2.0):
        if x.min() <= factor * tempo <= x.max():
            ax.axvline(factor * tempo, color=theme["fg"], linewidth=0.8, linestyle=":", alpha=0.6)
            ax.annotate(f"x{factor:g}", (factor * tempo, 1), xycoords=("data", "axes fraction"),
                        xytext=(3, -12), textcoords="offset points", color=theme["fg"],
                        fontsize=theme["size"], alpha=0.7)
    ax.axvline(tempo, color=theme["mark"], linewidth=1.2)
    ax.annotate(f"{tempo:.1f} BPM", (tempo, 1), xycoords=("data", "axes fraction"), xytext=(5, -14),
                textcoords="offset points", color=theme["mark"], fontweight="bold", fontsize=theme["size"] + 2)
    ax.set_xlabel("Tempo (BPM)")
    ax.set_ylabel(data["total_label"])
    ax.set_title("Combined tempo score across bands", loc="left")
    _style(ax, theme)


def _beats(fig, data, theme):
    onset, rate = data["onset"], data["onset_rate"]
    beats, downbeats = data["beat_times"], data["downbeats"]
    ax_wave, ax_onset = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": [1, 2]})
    ax_wave.plot(data["wave_t"], data["wave_y"], color=theme["accent"], linewidth=0.5)
    ax_wave.set_ylabel("Amplitude")
    ax_onset.plot(np.arange(onset.size) / rate, onset, color=theme["accent"], linewidth=0.8)
    ax_onset.set_ylabel("Onset strength")
    ax_onset.set_xlabel("Time (s)")
    down = set(np.round(downbeats, 4))
    for ax in (ax_wave, ax_onset):
        ax.vlines([b for b in beats if round(b, 4) not in down], 0, 1, transform=ax.get_xaxis_transform(),
                  color=theme["mark"], linewidth=0.7, alpha=0.55)
        if downbeats.size:
            ax.vlines(downbeats, 0, 1, transform=ax.get_xaxis_transform(), color=theme["mark"], linewidth=2.0)
        _style(ax, theme)
    # Open on 12 s from the middle, where the tracker has settled; pan for the rest.
    duration = float(onset.size / rate)
    start = max(0.0, duration / 2 - BEAT_WINDOW_S / 2)
    ax_onset.set_xlim(start, min(duration, start + BEAT_WINDOW_S))
    meter = data["meter_text"]
    ax_wave.set_title(f"{beats.size} beats" + (f" - meter {meter}; bold lines are bar starts" if meter else ""),
                      loc="left")


def _bands(fig, data, theme):
    labels, energies, x = data["band_labels"], data["band_energies"], data["tempo_range"]
    cols = 3 if len(labels) > 3 else len(labels)
    rows = int(np.ceil(len(labels) / cols))
    axes = np.atleast_1d(fig.subplots(rows, cols, sharex=True)).ravel()
    for ax, label, energy in zip(axes, labels, energies):
        ax.plot(x, energy, color=theme["accent"], linewidth=1.0)
        ax.axvline(data["tempo"], color=theme["mark"], linewidth=0.8, alpha=0.7)
        ax.set_title(str(label), loc="left", fontsize=theme["size"] + 1)
        _style(ax, theme)
    for ax in axes[len(labels):]:
        ax.set_visible(False)
    for ax in axes[-cols:]:
        ax.set_xlabel("Tempo (BPM)")


def _signal(fig, data, theme):
    ax = fig.add_subplot(1, 1, 1)
    ax.plot(data["wave_t"], data["wave_y"], color=theme["accent"], linewidth=0.5)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Amplitude")
    title = "Waveform" + (" (the 2.2 s excerpt the MATLAB reference analyses)" if data["method"] == "matlab" else "")
    ax.set_title(title, loc="left")
    _style(ax, theme)


_DRAWERS = {"Tempo": _tempo, "Beats": _beats, "Bands": _bands, "Signal": _signal}


def draw_view(fig: Figure, data: dict, view: str, theme: dict = None) -> None:
    """Draw one view of one track's data into ``fig``, replacing what was there."""
    theme = theme or DEFAULT_THEME
    fig.clear()
    fig.set_facecolor(theme["bg"])
    # Text colours set for the whole figure: a left-aligned title is a separate
    # artist from ax.title, so colouring artists one by one misses it.
    with_font = {"font.family": theme["family"], "font.size": theme["size"], "text.color": theme["fg"],
                 "axes.titlecolor": theme["fg"], "axes.labelcolor": theme["fg"],
                 "xtick.color": theme["fg"], "ytick.color": theme["fg"]}
    import matplotlib  # pylint: disable=import-outside-toplevel
    # Constrained layout re-fits the margins whenever the canvas is resized, so
    # axis labels are not clipped in a small window (tight_layout runs once).
    fig.set_layout_engine("constrained")
    with matplotlib.rc_context(with_font):
        if not has_view(data, view):
            fig.text(0.5, 0.5, f"No {view.lower()} for this method.", ha="center", color=theme["fg"])
        else:
            _DRAWERS[view](fig, data, theme)


def save_view_png(data: dict, view: str, path: str, theme: dict = None) -> None:
    """Render a view off screen, at print size, and save it as PNG."""
    fig = Figure(figsize=(11, 5.5), dpi=150)
    FigureCanvasAgg(fig)
    draw_view(fig, data, view, theme)
    fig.savefig(path, facecolor=fig.get_facecolor())


class TrackPlots(tk.Frame):  # pylint: disable=too-many-ancestors
    """One track's plots: a view switch, the live canvas and its toolbar."""

    def __init__(self, parent, data: dict, theme: dict):
        super().__init__(parent)
        self.data, self.theme = data, theme
        self.view = tk.StringVar(value="Tempo")

        view_bar = tk.Frame(self)
        view_bar.pack(fill=tk.X, pady=(4, 4))
        for name in VIEWS:
            tk.Radiobutton(view_bar, text=name, value=name, variable=self.view, indicatoron=False, padx=10, pady=3,
                           state=tk.NORMAL if has_view(data, name) else tk.DISABLED,
                           command=self.redraw).pack(side=tk.LEFT, padx=2)
        tk.Button(view_bar, text="Save PNG…", command=self.save_png).pack(side=tk.RIGHT)

        self.figure = Figure(figsize=(10, 4.5), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.figure, master=self)
        toolbar_frame = tk.Frame(self)
        toolbar_frame.pack(side=tk.BOTTOM, fill=tk.X)
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame, pack_toolbar=False)
        self.toolbar.pack(side=tk.LEFT)
        # matplotlib's own hover tips are unreadable in macOS dark mode; see tooltip.py.
        try:
            from GUI.tooltip import retip_toolbar  # pylint: disable=import-outside-toplevel
        except ImportError:
            from tooltip import retip_toolbar  # type: ignore  # pylint: disable=import-outside-toplevel
        self.tooltips = retip_toolbar(self.toolbar, self.toolbar.toolitems, theme)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.redraw()

    def redraw(self) -> None:
        """Draw the selected view; the zoom history starts over with it."""
        draw_view(self.figure, self.data, self.view.get(), self.theme)
        self.canvas.draw_idle()
        self.toolbar.update()

    def save_png(self) -> None:
        """Save the current view, as currently zoomed, to a PNG the user picks."""
        stem = os.path.splitext(self.data["title"])[0]
        target = filedialog.asksaveasfilename(title="Save plot as PNG", defaultextension=".png",
                                              filetypes=[("PNG image", "*.png")],
                                              initialfile=f"{stem}_{self.view.get().lower()}.png")
        if not target:
            return
        try:
            self.figure.savefig(target, dpi=150, facecolor=self.figure.get_facecolor())
        except Exception as exc:  # pylint: disable=broad-exception-caught
            messagebox.showerror("Save Error", f"Failed to save image:\n{exc}")
