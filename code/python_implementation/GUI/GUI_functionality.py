"""Tk controller for the Rhythm Detector: widgets, log streaming and results.

In plain words: this is the main window and everything its buttons do. It lets
you pick tracks and a method, starts the analysis as a separate program (so the
window stays responsive), shows that program's log as it runs, and watches the
log for the result lines (TEMPO:, BEATS:, METER:, GENRE:, PLOTDATA:) to fill in the
tempo panel and open a plot tab per track.

The module name keeps the capitalised form of its GUI/ package directory rather
than snake_case, so the naming check is suppressed for this file alone.
"""
# pylint: disable=invalid-name
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, filedialog, ttk

# Absolute imports when launched as a package, sibling imports when the GUI/
# folder is itself the script directory (which is how run.py starts it).
try:
    from GUI.file_picker import open_file_picker
    from GUI.code_execution import run_rhythm_detection
    from GUI.palette import palette_for
except ImportError:
    from file_picker import open_file_picker  # type: ignore
    from code_execution import run_rhythm_detection  # type: ignore
    from palette import palette_for  # type: ignore

# Must follow code_execution, which is what puts the implementation directory on
# sys.path -- app_paths lives there, one level up, alongside the worker.
import app_paths  # pylint: disable=wrong-import-position
from plot_data import read_plot_data  # pylint: disable=wrong-import-position

# Enqueued once the worker's streams are fully drained, so the UI finalises only
# after every real output line has been handled.
_RUN_FINISHED = object()

# The worker's machine-readable stdout lines. Module-level so the wire format can
# be tested without constructing a controller (which needs a live Tk root):
# rhythm_detection.format_tempo_line is the producer for TEMPO_LINE_RE. The
# tempo pattern puts the number before the path so a path containing spaces is
# still captured whole.
TEMPO_LINE_RE = re.compile(r"^\s*TEMPO:\s*(?P<bpm>[0-9]+(?:\.[0-9]+)?)\s*BPM\s+(?P<path>.+?)\s*$",
                           re.IGNORECASE)
# rhythm_detection.format_beats_line is the producer.
BEATS_LINE_RE = re.compile(r"^\s*BEATS:\s*(?P<count>[0-9]+)\s+(?P<path>.+?)\s*$", re.IGNORECASE)
# rhythm_detection.format_meter_line / format_plotdata_line are the producers.
METER_LINE_RE = re.compile(r"^\s*METER:\s*(?P<beats>[0-9]+)\s+(?P<signature>.+?)\s+(?P<confidence>[0-9.]+)\s*$",
                           re.IGNORECASE)
# rhythm_detection.format_genre_line is the producer: "Rock music 0.64 | Pop music 0.31".
GENRE_LINE_RE = re.compile(r"^\s*GENRE:\s*(?P<name>[^|]+?)\s+(?P<score>[0-9.]+)\s*(?:\||$)", re.IGNORECASE)
GENRE_UNCLEAR_BELOW = 0.10
PLOTDATA_LINE_RE = re.compile(r"^\s*PLOTDATA:\s*(?P<path>.+\.npz)\s*$", re.IGNORECASE)
# Always passed: the GUI draws the plots itself from the PLOTDATA: files.
WORKER_OPTIONS = ("--no-png",)

# The analysis methods the GUI can switch between: key -> (button caption, the
# worker flags that select it). The first entry is the default.
METHODS = {
    "scheirer": ("Scheirer 1998 (tempo + beats)", ()),
    "matlab": ("MATLAB reference (tempo only)", ("--matlab",)),
}


def open_with_system(path: str) -> None:
    """Open a file with the operating system's default application for it."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])  # pylint: disable=consider-using-with
    elif os.name == "nt":
        os.startfile(path)  # pylint: disable=no-member  # Windows only
    else:
        subprocess.Popen(["xdg-open", path])  # pylint: disable=consider-using-with


class GUIController:
    """Owns the main window: track selection, run control, log and results."""

    def __init__(self, root: tk.Tk, audio_extensions=(".mp3", ".wav", ".flac", ".ogg", ".m4a")) -> None:
        self.root = root
        self.colors: dict = {}  # set in build_ui from the window's theme (palette.py)
        self.audio_extensions = audio_extensions
        self.current_dir = os.getcwd()
        self.detection_proc = None  # track spawned process

        # Track selections
        self.track1_path: str | None = None
        self.track2_path: str | None = None
        self.track1_var = tk.StringVar(value="Not selected")
        self.track2_var = tk.StringVar(value="Not selected")
        # Which entry of METHODS the next run uses.
        self.method = tk.StringVar(value=next(iter(METHODS)))

        # UI elements and state
        self.controls_frame: tk.Frame | None = None
        self.status_var: tk.StringVar | None = None

        # Embedded log
        self.log_text: scrolledtext.ScrolledText | None = None
        self._log_queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._log_after_id: str | None = None

        # Results area: one notebook tab of live plots per analysed track
        self.results_notebook: ttk.Notebook | None = None
        self._results_placeholder: tk.Label | None = None
        self._plot_tabs: list = []  # plot_view.TrackPlots, in arrival order
        self._plot_theme: dict | None = None

        # Detected tempo area
        self.tempo_frame: tk.LabelFrame | None = None
        self._tempo_placeholder: tk.Label | None = None
        self._tempo_results: list[tuple[str, float]] = []


    def build_ui(self) -> None:
        """Construct every widget: controls bar, track rows, log and results gallery."""
        self.root.title("Rhythm Detector - File Selector")
        self._fit_to_screen()
        self.colors = palette_for(self.root)

        # Top controls bar
        self.controls_frame = tk.Frame(self.root, padx=10, pady=10)
        self.controls_frame.pack(fill=tk.X)

        # Left: primary actions
        btns_frame = tk.Frame(self.controls_frame)
        btns_frame.pack(side=tk.LEFT)

        # Leftmost: the one-click route through the whole pipeline, for a first
        # run with no file picking. The bundled tracks are never selected
        # implicitly -- pressing this is the only thing that chooses them.
        default_btn = tk.Button(btns_frame, text="Default Execution",
                                command=self.run_default_execution)
        default_btn.pack(side=tk.LEFT, padx=(0, 8))

        run_btn = tk.Button(btns_frame, text="Run Detection", command=self.run_detection_clicked)
        run_btn.pack(side=tk.LEFT, padx=(0, 8))

        clear_btn = tk.Button(btns_frame, text="Clear", command=self.clear_selection)
        clear_btn.pack(side=tk.LEFT, padx=(0, 8))

        close_btn = tk.Button(btns_frame, text="Close", command=self.on_close)
        close_btn.pack(side=tk.LEFT)

        self._build_method_toggle(self.controls_frame)

        # Right: compact track selection
        tracks_frame = tk.LabelFrame(self.controls_frame, text="Tracks", padx=6, pady=6)
        tracks_frame.pack(side=tk.RIGHT)

        font_small = ("TkDefaultFont", 9)

        # Track 1 row
        row1 = tk.Frame(tracks_frame)
        row1.pack(fill=tk.X, pady=2)
        tk.Label(row1, text="Track 1:", font=font_small).pack(side=tk.LEFT)
        tk.Label(row1, textvariable=self.track1_var, anchor="w", font=font_small, width=42).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 6)
        )
        tk.Button(row1, text="Choose...", command=self.select_track1).pack(side=tk.RIGHT)

        # Track 2 row
        row2 = tk.Frame(tracks_frame)
        row2.pack(fill=tk.X, pady=2)
        tk.Label(row2, text="Track 2:", font=font_small).pack(side=tk.LEFT)
        tk.Label(row2, textvariable=self.track2_var, anchor="w", font=font_small, width=42).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 6)
        )
        tk.Button(row2, text="Choose...", command=self.select_track2).pack(side=tk.RIGHT)

        # Detected tempo: the headline result, above the log so it is the first
        # thing read. fill=X without expand keeps it compact as rows are added.
        self.tempo_frame = tk.LabelFrame(self.root, text="Detected Tempo", padx=10, pady=8)
        self.tempo_frame.pack(fill=tk.X, padx=10, pady=(0, 10))
        self._clear_tempo_results()

        # Embedded Execution Log
        # Log and results share the remaining height in a split the user can
        # drag; the plots get most of it by default.
        split = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        split.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 6))
        log_frame = tk.LabelFrame(split, text="Execution Log", padx=8, pady=6)
        split.add(log_frame, weight=1)
        self.log_text = scrolledtext.ScrolledText(log_frame, wrap=tk.WORD, height=6)
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log_text.tag_configure("stdout", foreground=self.colors["accent"])
        self.log_text.tag_configure("stderr", foreground=self.colors["error"])
        self.log_text.tag_configure("status", foreground=self.colors["muted"])

        # Results: live plots, one tab per track
        results_outer = tk.LabelFrame(split, text="Results", padx=8, pady=6)
        split.add(results_outer, weight=4)
        results_actions = tk.Frame(results_outer)
        results_actions.pack(fill=tk.X, side=tk.TOP, pady=(0, 4))
        tk.Button(results_actions, text="Save All as PNG…", command=self._save_all_images_png).pack(side=tk.RIGHT)
        self.results_notebook = ttk.Notebook(results_outer)
        self.results_notebook.pack(fill=tk.BOTH, expand=True)
        self._clear_results()

        # Status bar
        self.status_var = tk.StringVar(value="Ready.")
        status_bar = tk.Label(self.root, textvariable=self.status_var, anchor="w", relief=tk.SUNKEN, padx=8)
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        # Close protocol
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _fit_to_screen(self) -> None:
        """Open at up to 1600x1200, but never larger than the screen.

        The fixed 1600x1200 cut the bottom off on a 1169-point-high laptop
        screen; leave room for the menu bar, the Dock and the title bar.
        """
        width = min(1600, self.root.winfo_screenwidth() - 60)
        height = min(1200, self.root.winfo_screenheight() - 140)
        self.root.geometry(f"{width}x{height}+{max(0, (self.root.winfo_screenwidth() - width) // 2)}+30")
        self.root.minsize(min(900, width), min(600, height))

    def start(self) -> None:
        self.build_ui()

    # -----------------------
    # Logging (embedded)
    # -----------------------
    def _append_log(self, text: str, tag: str | None = None) -> None:
        if self.log_text is None:
            return
        if tag:
            self.log_text.insert(tk.END, text, tag)
        else:
            self.log_text.insert(tk.END, text)
        self.log_text.see(tk.END)

    def _enqueue_log(self, text: str, tag: str) -> None:
        self._log_queue.put((text, tag))

    def _drain_log_queue(self) -> None:
        # Runs on the Tk main thread (driven by root.after), so it is safe to
        # touch widgets here -- including the tempo readout and the plot tabs
        # announced by the worker's TEMPO:/BEATS:/METER:/PLOTDATA: lines.
        try:
            while True:
                text, tag = self._log_queue.get_nowait()
                if text is _RUN_FINISHED:
                    self._finalise_tempo_results()
                    continue
                self._append_log(text, tag)
                self._maybe_show_tempo(text)
                self._maybe_show_beats(text)
                self._maybe_show_meter(text)
                self._maybe_show_genre(text)
                self._maybe_show_plot(text)
        except queue.Empty:
            pass
        finally:
            if self.root.winfo_exists():
                self._log_after_id = self.root.after(50, self._drain_log_queue)

    def _maybe_show_tempo(self, line: str) -> None:
        """Show the detected tempo as soon as the worker reports it."""
        match = TEMPO_LINE_RE.match(line)
        if match is None:
            return
        try:
            bpm = float(match.group("bpm"))
        except ValueError:  # not a number after all; leave it in the log only
            return
        self._add_tempo_result(match.group("path").strip(), bpm)

    def _maybe_show_beats(self, line: str) -> None:
        """Add the beat count, and a button for the label track, to the latest tempo row."""
        match = BEATS_LINE_RE.match(line)
        row = self._latest_tempo_row() if match else None
        if row is None:
            return
        labels_path = match.group("path").strip()
        tk.Label(row, text=f"{match.group('count')} beats", anchor="e",
                 fg=self.colors["muted"]).pack(side=tk.RIGHT, padx=(0, 12))
        if os.path.isfile(labels_path):
            tk.Button(row, text="Open beats (Audacity labels)",
                      command=lambda: open_with_system(labels_path)).pack(side=tk.RIGHT, padx=(0, 8))

    def _latest_tempo_row(self):
        if self.tempo_frame is None or not self._tempo_results:
            return None
        rows = [w for w in self.tempo_frame.winfo_children() if isinstance(w, tk.Frame)]
        return rows[-1] if rows else None

    def _maybe_show_meter(self, line: str) -> None:
        """Add the estimated time signature to the latest tempo row."""
        match = METER_LINE_RE.match(line)
        row = self._latest_tempo_row() if match else None
        if row is None:
            return
        confidence = float(match.group("confidence"))
        text = f"{match.group('signature')} ({match.group('beats')} beats per bar)"
        if confidence < 0.3:
            text += ", unclear"
        tk.Label(row, text=text, anchor="e", fg=self.colors["muted"]).pack(side=tk.RIGHT, padx=(0, 12))

    def _maybe_show_genre(self, line: str) -> None:
        """Add the strongest genre (from the neural network) to the latest tempo row."""
        match = GENRE_LINE_RE.match(line)
        row = self._latest_tempo_row() if match else None
        if row is None:
            return
        name = match.group("name").strip()
        # AudioSet labels end in "music" ("Rock music"); the row has little room.
        short = name[:-len(" music")] if name.lower().endswith(" music") else name
        score = float(match.group("score"))
        text = f"{short} ({score:.0%})"
        # Below this the network is not really naming a genre (e.g. production
        # music it has no class for); say so rather than present a guess.
        if score < GENRE_UNCLEAR_BELOW:
            text += ", unclear"
        tk.Label(row, text=text, anchor="e", fg=self.colors["muted"]).pack(side=tk.RIGHT, padx=(0, 12))

    def _maybe_show_plot(self, line: str) -> None:
        """Draw a track's plots in a new results tab once the worker announces its data."""
        match = PLOTDATA_LINE_RE.match(line)
        if match is None or self.results_notebook is None:
            return
        path = match.group("path").strip()
        try:
            data = read_plot_data(path)
            # Imported on first use: matplotlib adds about half a second to start-up.
            try:
                from GUI.plot_view import TrackPlots, theme_from  # pylint: disable=import-outside-toplevel
            except ImportError:
                from plot_view import TrackPlots, theme_from  # type: ignore  # pylint: disable=import-outside-toplevel
            if self._plot_theme is None:
                self._plot_theme = theme_from(self.root)
            if self._results_placeholder is not None:
                self._results_placeholder.destroy()
                self._results_placeholder = None
            tab = TrackPlots(self.results_notebook, data, self._plot_theme)
            self._plot_tabs.append(tab)
            self.results_notebook.add(tab, text=data["title"])
        except Exception as exc:  # pylint: disable=broad-exception-caught
            self._append_log(f"[could not draw plots from {path}: {exc}]\n", "stderr")

    def _start_log_pump_if_needed(self) -> None:
        if self._log_after_id is None and self.root.winfo_exists():
            self._drain_log_queue()

    def _reader_loop(self, fp, tag: str) -> None:
        try:
            for line in iter(fp.readline, ""):
                self._enqueue_log(line, tag)
        except Exception as e:
            self._enqueue_log(f"[reader error: {e}]\n", "stderr")

    def _start_stream_readers(self, proc) -> None:
        readers = []
        for stream, tag in (("stdout", "stdout"), ("stderr", "stderr")):
            fp = getattr(proc, stream, None)
            if fp is not None:
                thread = threading.Thread(target=self._reader_loop, args=(fp, tag), daemon=True)
                readers.append(thread)
                thread.start()

        def wait_and_mark():
            try:
                code = proc.wait()
                # Wait for the readers before announcing the end: proc.wait()
                # can return while the last lines are still being enqueued, and
                # finalising early would report "no tempo detected" for a run
                # whose TEMPO: line simply had not been processed yet.
                for thread in readers:
                    thread.join(timeout=5)
                self._enqueue_log(f"\n[process exited with code {code}]\n", "status")
                # Queued rather than scheduled directly, so it is handled after
                # every real line ahead of it in the same FIFO.
                self._log_queue.put((_RUN_FINISHED, "status"))
            except Exception as e:
                self._enqueue_log(f"\n[process wait error: {e}]\n", "stderr")

        threading.Thread(target=wait_and_mark, daemon=True).start()
        self._start_log_pump_if_needed()

    # -----------------------
    # Method
    # -----------------------
    def _build_method_toggle(self, parent: tk.Widget) -> None:
        """Radio buttons drawn as a pair of toggle buttons, so the active
        methodology is visible at a glance and one click swaps it."""
        method_frame = tk.LabelFrame(parent, text="Method", padx=6, pady=4)
        method_frame.pack(side=tk.LEFT, padx=(16, 0))
        for key, (caption, _) in METHODS.items():
            tk.Radiobutton(method_frame, text=caption, value=key, variable=self.method,
                           indicatoron=False, padx=10, pady=4,
                           command=self._method_changed).pack(side=tk.LEFT, padx=2)

    def _method_caption(self) -> str:
        return METHODS[self.method.get()][0]

    def _method_changed(self) -> None:
        """Report the switch; it applies from the next run."""
        if self.status_var:
            self.status_var.set(f"Method: {self._method_caption()}. Press Run Detection to analyse with it.")

    # -----------------------
    # Track selection
    # -----------------------
    def select_track1(self) -> None:
        def on_confirm(selected_files, chosen_dir):
            if not selected_files:
                return
            self.track1_path = selected_files[0]
            self.track1_var.set(self.track1_path)
            self.current_dir = chosen_dir
            if self.status_var:
                self.status_var.set("Track 1 selected.")
        open_file_picker(
            parent=self.root,
            initial_dir=self.current_dir,
            audio_extensions=self.audio_extensions,
            on_confirm=on_confirm,
            title="Select Track 1"
        )

    def select_track2(self) -> None:
        def on_confirm(selected_files, chosen_dir):
            if not selected_files:
                return
            self.track2_path = selected_files[0]
            self.track2_var.set(self.track2_path)
            self.current_dir = chosen_dir
            if self.status_var:
                self.status_var.set("Track 2 selected.")
        open_file_picker(
            parent=self.root,
            initial_dir=self.current_dir,
            audio_extensions=self.audio_extensions,
            on_confirm=on_confirm,
            title="Select Track 2"
        )

    # -----------------------
    # Run / Clear / Close
    # -----------------------
    def run_default_execution(self) -> None:
        """Load the two bundled sample tracks and start the run immediately.

        app_paths.bundled_tracks() returns only files that exist, so a short list
        means the samples were not shipped with this copy of the application --
        report where it looked, because the answer differs between a source
        checkout and an unzipped download.
        """
        tracks = app_paths.bundled_tracks()
        if len(tracks) < 2:
            messagebox.showerror(
                "Sample Tracks Not Found",
                "The bundled sample tracks could not be located.\n\n"
                f"Looked in:\n{app_paths.music_dir_hint()}\n\n"
                "Choose your own tracks with the 'Choose...' buttons instead.",
            )
            return

        self.track1_path, self.track2_path = tracks[0], tracks[1]
        self.track1_var.set(self.track1_path)
        self.track2_var.set(self.track2_path)
        if self.status_var:
            self.status_var.set("Default tracks selected.")
        self.run_detection_clicked()

    def run_detection_clicked(self) -> None:
        """Launch the detector on whichever tracks are selected and stream its output."""
        tracks = [p for p in (self.track1_path, self.track2_path) if p]
        if not tracks:
            messagebox.showerror("Selection Error",
                                 "Please select at least one track before running the detection.")
            return
        try:
            # Clear previous log and results
            if self.log_text is not None:
                self.log_text.delete("1.0", tk.END)
                self._append_log("Process started...\n", "status")
            self._clear_results()
            self._clear_tempo_results()
            if self.tempo_frame is not None:
                self.tempo_frame.configure(text=f"Detected Tempo - {self._method_caption()}")

            proc = run_rhythm_detection(tracks, [*WORKER_OPTIONS, *METHODS[self.method.get()][1]])
            self.detection_proc = proc

            # Hook up streaming
            self._start_stream_readers(proc)
            if self.status_var:
                self.status_var.set(f"Running: {self._method_caption()}...")
        except Exception as e:
            messagebox.showerror("Execution Error", f"Failed to start detection:\n{e}")

    def clear_selection(self) -> None:
        self.track1_path = None
        self.track2_path = None
        self.track1_var.set("Not selected")
        self.track2_var.set("Not selected")
        if self.status_var:
            self.status_var.set("Selection cleared.")
        if self.log_text is not None:
            self.log_text.delete("1.0", tk.END)
        self._clear_results()
        self._clear_tempo_results()

    def on_close(self) -> None:
        """Stop any running detection, cancel the log pump and destroy the window."""
        try:
            if self.detection_proc is not None:
                try:
                    if self.detection_proc.poll() is None:
                        if self.status_var:
                            self.status_var.set("Stopping detection...")
                        try:
                            self.detection_proc.terminate()
                            self.detection_proc.wait(timeout=3)
                        except Exception:
                            try:
                                self.detection_proc.kill()
                            except Exception:
                                pass
                except Exception:
                    pass
        finally:
            if self._log_after_id is not None:
                try:
                    self.root.after_cancel(self._log_after_id)
                except Exception:
                    pass
                self._log_after_id = None
            self.root.destroy()

    # -----------------------
    # Detected tempo
    # -----------------------
    def _clear_tempo_results(self) -> None:
        """Empty the tempo panel and put the placeholder back."""
        if self.tempo_frame is None:
            return
        for child in list(self.tempo_frame.children.values()):
            child.destroy()
        self._tempo_results = []
        self._tempo_placeholder = tk.Label(
            self.tempo_frame,
            text="Press Default Execution for the sample tracks, "
                 "or choose your own and press Run Detection.",
            anchor="w", fg=self.colors["muted"],
        )
        self._tempo_placeholder.pack(fill=tk.X)

    def _add_tempo_result(self, path: str, bpm: float) -> None:
        """Append one '<track>  <bpm> BPM' row, replacing the placeholder."""
        if self.tempo_frame is None:
            return
        if self._tempo_placeholder is not None:
            self._tempo_placeholder.destroy()
            self._tempo_placeholder = None

        self._tempo_results.append((path, bpm))

        row = tk.Frame(self.tempo_frame)
        row.pack(fill=tk.X, pady=2)
        tk.Label(row, text=os.path.basename(path), anchor="w",
                 font=("TkDefaultFont", 12)).pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(row, text=f"{bpm:g} BPM", anchor="e",
                 font=("TkDefaultFont", 20, "bold")).pack(side=tk.RIGHT)

        if self.status_var:
            self.status_var.set(f"{os.path.basename(path)}: {bpm:g} BPM")

    def _finalise_tempo_results(self) -> None:
        """After the worker exits, say so explicitly if nothing was detected.

        An empty panel is ambiguous -- it looks the same as 'still running' --
        so point at the log, which will hold the traceback.
        """
        if self.tempo_frame is None or self._tempo_results:
            return
        if self._tempo_placeholder is not None:
            self._tempo_placeholder.destroy()
        self._tempo_placeholder = tk.Label(
            self.tempo_frame,
            text="No tempo detected. See the execution log for details.",
            anchor="w", fg=self.colors["error"],
        )
        self._tempo_placeholder.pack(fill=tk.X)

    # -----------------------
    # Results (live plots)
    # -----------------------
    def _clear_results(self) -> None:
        if self.results_notebook is None:
            return
        for tab in self.results_notebook.tabs():
            self.results_notebook.forget(tab)
        for tab in self._plot_tabs:
            tab.destroy()
        self._plot_tabs = []
        if self._results_placeholder is None:
            self._results_placeholder = tk.Label(self.results_notebook, text="Plots appear here, one tab per track.",
                                                 fg=self.colors["muted"])
            self._results_placeholder.place(relx=0.5, rely=0.5, anchor="center")

    def _save_all_images_png(self) -> None:
        """Save every view of every track as a PNG into a chosen folder."""
        if not self._plot_tabs:
            messagebox.showinfo("No Plots", "There are no plots to save yet.")
            return
        folder = filedialog.askdirectory(title="Choose folder to save all plots as PNG")
        if not folder:
            return
        try:
            from GUI.plot_view import VIEWS, has_view, save_view_png  # pylint: disable=import-outside-toplevel
        except ImportError:
            from plot_view import VIEWS, has_view, save_view_png  # type: ignore  # pylint: disable=import-outside-toplevel
        saved, errors = 0, []
        for tab in self._plot_tabs:
            stem = os.path.splitext(tab.data["title"])[0]
            suffix = "_matlab" if tab.data["method"] == "matlab" else ""
            for view in VIEWS:
                if not has_view(tab.data, view):
                    continue
                try:
                    save_view_png(tab.data, view, os.path.join(folder, f"{stem}{suffix}_{view.lower()}.png"),
                                  self._plot_theme)
                    saved += 1
                except Exception as exc:  # pylint: disable=broad-exception-caught
                    errors.append(f"{stem} {view}: {exc}")
        if errors:
            messagebox.showwarning("Save Completed with Errors",
                                   f"Saved {saved} image(s).\nFailed {len(errors)}:\n" + "\n".join(errors[:10]))
        else:
            messagebox.showinfo("Save Completed", f"Saved {saved} image(s) to:\n{folder}")
