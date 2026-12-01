"""Colours that keep their contrast in both light and dark window themes.

In plain words: this picks the colours for text and plots. It checks whether
the window background is light or dark and returns a matching set of colours,
so that nothing ends up dark blue on black or pale grey on white.

Tk on macOS follows the system appearance, so the window background can be
near-white or near-black. The navy and dark red the GUI used everywhere are
fine on white and nearly invisible on black. Every colour the GUI and the
plots use is therefore picked here, from the background Tk actually reports.
"""
import tkinter as tk

# Contrast against the respective background is at least 4.5:1 (WCAG AA) for
# all text colours; the dark set was checked against #1e1e1e, macOS's dark
# window background.
LIGHT = {"dark": False, "accent": "#154360", "mark": "#9B1C1C", "muted": "#555555",
         "error": "#9B1C1C", "grid": "#d9d9d9"}
DARK = {"dark": True, "accent": "#6CB4EE", "mark": "#FF7070", "muted": "#A8A8A8",
        "error": "#FF8A80", "grid": "#444444"}


def _rgb(widget: tk.Misc, colour: str) -> tuple:
    return tuple(c // 256 for c in widget.winfo_rgb(colour))


def to_hex(rgb) -> str:
    """'#rrggbb' from an (r, g, b) tuple of 0-255 ints."""
    r, g, b = rgb
    return f"#{r:02x}{g:02x}{b:02x}"


def is_dark(rgb) -> bool:
    """Relative luminance below the midpoint; perceptual weights, not a plain mean."""
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 128


def palette_for(widget: tk.Misc) -> dict:
    """The palette for this window's theme, plus its actual background and text colours."""
    try:
        bg = _rgb(widget, widget.cget("bg"))
        probe = tk.Label(widget)
        fg = _rgb(widget, probe.cget("fg"))
        probe.destroy()
    except tk.TclError:
        bg, fg = (255, 255, 255), (34, 34, 34)
    colours = dict(DARK if is_dark(bg) else LIGHT)
    colours.update(bg=to_hex(bg), fg=to_hex(fg))
    return colours
