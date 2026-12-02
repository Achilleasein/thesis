"""Readable hover tooltips for the window's buttons.

In plain words: when the mouse rests on a button, a small box with a short
explanation appears just above it. This replaces matplotlib's built-in
tooltips on the plot toolbar, which on macOS appear as a separate rounded
"help bubble" in system colours: in dark mode, close to unreadable.

Ours is a plain rectangle drawn inside the window itself, in the window's own
palette (palette.py): the same text and background colours as the rest of the
window and a thin border in the muted colour, so it keeps its contrast in
light and dark mode alike. It shows after a short delay, so moving the mouse
across the toolbar does not flash a box over every button.
"""
import tkinter as tk

DELAY_MS = 400


class Tooltip:  # pylint: disable=too-few-public-methods
    """A hover box for one widget. Create it and forget it: it binds itself."""

    def __init__(self, widget: tk.Misc, text: str, colors: dict):
        self.widget, self.text, self.colors = widget, text, colors
        self.window: tk.Frame | None = None
        self._pending: str | None = None
        # Replace (not add to) any existing hover bindings, so matplotlib's own
        # tooltip on the same button no longer appears.
        widget.bind("<Enter>", self._schedule)
        widget.bind("<Leave>", self._hide)
        widget.bind("<ButtonPress>", self._hide)

    def _schedule(self, _event=None) -> None:
        self._cancel()
        self._pending = self.widget.after(DELAY_MS, self._show)

    def _cancel(self) -> None:
        if self._pending is not None:
            self.widget.after_cancel(self._pending)
            self._pending = None

    def _show(self) -> None:
        self._pending = None
        if self.window is not None or not self.text:
            return
        # Drawn inside the main window rather than as a separate pop-up window:
        # macOS gives every separate window rounded corners and its own styling,
        # which is exactly what made the old tooltips hard to read.
        top = self.widget.winfo_toplevel()
        self.window = tk.Frame(top, background=self.colors["muted"], padx=1, pady=1)
        tk.Label(self.window, text=self.text, justify=tk.LEFT, background=self.colors["bg"],
                 foreground=self.colors["fg"], padx=6, pady=3).pack()
        self.window.update_idletasks()
        # Above the button (the plot toolbar sits at the bottom of the window),
        # left-aligned with it, and kept inside the window's right edge.
        x = self.widget.winfo_rootx() - top.winfo_rootx()
        y = self.widget.winfo_rooty() - top.winfo_rooty() - self.window.winfo_reqheight() - 4
        x = max(0, min(x, top.winfo_width() - self.window.winfo_reqwidth()))
        self.window.place(x=x, y=max(0, y))
        self.window.lift()

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self.window is not None:
            self.window.destroy()
            self.window = None


def retip_toolbar(toolbar: tk.Frame, toolitems, colors: dict) -> list[Tooltip]:
    """Give a matplotlib NavigationToolbar2Tk our tooltips instead of its own.

    The toolbar creates one button per entry of ``toolitems`` that has a name,
    in order (entries named None are separators), so the buttons and their
    descriptions can be paired without touching matplotlib's private fields.
    """
    buttons = [w for w in toolbar.winfo_children() if isinstance(w, (tk.Button, tk.Checkbutton))]
    tips = [tip for name, tip, *_ in toolitems if name is not None]
    return [Tooltip(button, tip, colors) for button, tip in zip(buttons, tips) if tip]
