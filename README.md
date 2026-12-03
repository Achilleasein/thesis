# thesis

Filterbank-based musical beat and tempo detection, following the Scheirer /
"Beat This" approach with the MATLAB reference implementations in
`code/matlab_reference_codes/` as the starting point.

## How it works

New to signal processing? Start with the plain-language guide,
[`code/python_implementation/README.md`](code/python_implementation/README.md):
every stage explained in everyday words, a pipeline diagram and a glossary.
The thesis text (`writing/thesis.md`, in Greek) has a "Με απλά λόγια" box
after each technical section and a glossary in Appendix A.

The pipeline runs once per input file:

| Stage | Module | What it does |
| --- | --- | --- |
| decode | `filterbank_module.read_audio` | soundfile, falling back to audioread; downmixed to mono |
| decimate | `rhythm_detection.decimate_for_analysis` | integer factor down to ≥ 11 025 Hz (44.1 → 11.025 kHz); the top band ends at 5 kHz |
| filterbank | `filterbank_module.bandpass_filter` | six Butterworth bands (1–200 … 3200–5000 Hz), one at a time |
| envelope | `envelope_module.get_envelope` | full-wave rectify, then smooth with a decaying half-Hann window |
| decimate | `beat_tracking_module.downsample_envelope` | envelope to 1 kHz (tempo) and 200 Hz (beats); nothing is left above ~10 Hz |
| onsets | `diff_rect_module.diff_rect` | differentiate, then half-wave rectify |
| tempo | `comb_filter_module.resonator_energies` | Scheirer's resonator score at every 0.1 BPM over 60–240 BPM |
| combine | `comb_filter_module.combine_band_energies` | standardise each band, then sum, so all six get an equal vote |
| pick | `comb_filter_module.find_fundamental_tempo` | strongest *interior* peak of the combined curve |
| beats | `beat_tracking_module.track_beats` | envelopes decimated to 200 Hz; beat phase read from a comb resonator's delay line (Scheirer 1998, §II.C) |
| meter | `meter_module.estimate_meter` | beats per bar (2, 3, 4, 5, 6, 7, 9) from which grouping of the beats best explains their per-band accents; an extension, not in the paper |

`resonator_energies` evaluates Scheirer's feedback comb resonators
`y[t] = a·y[t−T] + (1−a)·x[t]` (half-energy time 1.5 s) in closed form, from one
autocorrelation per band. That works out to the autocorrelation at *every*
multiple of the period, weighted by a decaying exponential. The 3-impulse comb
of `timecomb.m` (still available as `analyze_tempo`, and used by `--matlab`)
looks only at lags T and 2T. Lags are fractional, so the 0.1 BPM grid has real
resolution and is not rounded to whole samples.

The final step deliberately ignores the range boundaries. A comb at half the
true tempo still lands on every other beat, so an octave alias scores highly —
and when that alias sits on the first grid point (60 BPM aliasing a true 120) no
left-hand neighbour exists to disqualify it, so a plain `argmax` reports the
boundary rather than a peak.

On the two bundled tracks the detector reports **pathfinder 120 BPM** and
**celebration 120 BPM**. Both are pinned by `tests/test_smoke.py`; see the
caveat under "Tests" before trusting them as ground truth.

## Evaluation

`music_files/eval/` holds 22 CC BY 4.0 tracks by Kevin MacLeod (incompetech.com)
whose tempo is published by the source (`ground_truth.csv`, attributions in
`LICENSES.md`). They cover 64–200 BPM across rock, electronic, funk, jazz/swing,
Latin, reggae, blues, hip-hop, orchestral and ambient. Run:

```sh
cd code/python_implementation
python evaluate.py                       # default pipeline
python evaluate.py --detector matlab     # the strict MATLAB reference
python evaluate.py --detector librosa    # needs: pip install -e ".[benchmark]"
python evaluate.py --agreement           # our beat positions vs librosa's
```

Accuracy1 counts estimates within 4% of the published tempo. Accuracy2 also
accepts 2x, 3x, 1/2 and 1/3 (metrical-level errors), as in MIREX.

| Detector | Accuracy1 | Accuracy2 | Tempo error (mean / median) |
| --- | --- | --- | --- |
| Strict MATLAB reference (`--matlab`) | 27% | 41% | 0.77% / 0.19% |
| 3-impulse comb, 60–179 BPM, 1 BPM grid (previous default) | 59% | 95% | — |
| Resonators, 60–240 BPM, 0.1 BPM grid (current default) | **68%** | **95%** | **0.14% / 0.00%** |
| librosa 1.0.1 `beat_track`, defaults (for comparison) | 68% | 91% | 1.13% / 0.94% |

Tempo error is measured on the tracks that pass Accuracy2, at the matched
metrical level, so it measures precision separately from the choice of level.
librosa makes the opposite level error to ours: it doubles the slow tracks
(e.g. 70 → 143.6), while ours halves the fast ones.

**Beat positions** are scored with the standard F-measure (±70 ms, first 5 s
ignored) for every track that has a hand-tapped annotation in
`music_files/eval/beats/`. None are there yet; `music_files/eval/beats/README.md`
explains how to tap one in Audacity.

Until then, `--agreement` scores our beats against librosa's with the same
F-measure. That measures agreement between two independent trackers, not
accuracy. After matching the metrical level (thinning the faster tracker to
every other beat when one runs at double tempo), the mean F is 0.70 and the
median 0.80, with 11 of 22 tracks at 0.8 or above. The disagreements are the
syncopated Latin and swing tracks (F 0.25–0.42), one track where the two
trackers sit half a beat apart (Overcast, 0.23), and two with a 1–2% tempo
difference that makes the beats drift apart. Full table in thesis §7.5; the full comparison with librosa is §7.10.

Six of the seven remaining Accuracy1 misses are at half the published tempo
(e.g. 85 for 170, 100 for 200). That is a choice of metrical level, and the
source's own convention is not always the quarter note. Neither a perceptual
tempo prior nor a rule comparing the score at double tempo separated those
misses from correct answers on this set, so neither was added. 

## Running the app

You need a system Python (3.10 or newer) that includes Tk; everything else is
installed automatically into a local virtual environment. Works on Windows,
macOS and Linux.

```sh
python run.py
```

This creates `.venv/`, installs `requirements.txt` (again only when that file
changes), verifies Tk is importable and launches the GUI.

`run.py` is also the one command for everything else, always with the
project's own Python, from any folder:

| Command | What it does |
| --- | --- |
| `python run.py` | open the GUI |
| `python run.py analyse song.mp3 [--matlab]` | tempo, beats and meter of one or more files |
| `python run.py evaluate [--detector matlab\|librosa]` | accuracy on the 22-track set |
| `python run.py test` | the test suite |
| `python run.py lint` | pylint, as CI runs it |
| `python run.py thesis` | `writing/thesis.md` → LaTeX → `writing/latex/main.pdf` |
| `python run.py all` | test + lint + evaluate + thesis, then an OK/FAILED summary |

Add `--recreate` before the command to rebuild `.venv/` from scratch, or
`--skip-install` to skip the dependency check. To type less, make an alias,
e.g. in fish `alias rd "python3 ~/path/to/thesis/run.py"; funcsave rd`, or in
bash/zsh `alias rd='python3 ~/path/to/thesis/run.py'` in `~/.zshrc`; then
`rd`, `rd all`, `rd analyse song.mp3`.

If the launcher reports that Tkinter is missing, it prints the exact install
command for your platform (e.g. `sudo apt install python3-tk`,
`sudo dnf install python3-tkinter`, `brew install python-tk`, or re-running the
python.org installer on Windows with the Tcl/Tk option enabled).

In the GUI: press **Default Execution** to analyse the two bundled sample tracks
straight away, or pick one or two of your own with the *Choose…* buttons and
press **Run Detection**. The samples are only ever selected by pressing that
button — nothing is chosen for you when the window opens. A **Detected Tempo**
panel at the top shows one large `<n> BPM`
readout per track as soon as each result arrives, the latest also appearing in
the status bar. Below it the worker's log streams live. If a run produces no
tempo at all the panel says so explicitly rather than staying blank, and the
log holds the reason.

The **Method** toggle in the top bar switches between the Scheirer pipeline
(tempo, beats and time signature) and the strict MATLAB reference (tempo only);
the choice applies from the next run, and the tempo panel's title names the
method that produced its numbers.

**Results** has one tab per track, drawn live by matplotlib inside the window
(`GUI/plot_view.py`) rather than as pictures, so the plots use the window's
colours, and zoom, pan and the cursor readout work through the toolbar under
each plot (hover a button for a tooltip; `GUI/tooltip.py` draws them inside the
window so they stay readable in dark mode). Each tab switches between four views: **Tempo** (the combined score
with the chosen tempo and its half/double marked), **Beats** (beats over the
onset signal, bar starts in bold; opens on 12 s mid-track, pan for the rest),
**Bands** (the six per-band scores) and **Signal** (the waveform). *Save PNG…*
saves the current view as zoomed; *Save All as PNG…* writes every view of every
track.

### Time signature

Each tempo row also shows an estimated time signature, e.g. `4/4 (4 beats per
bar)`. `meter_module` takes, for every beat, the peak onset in each of the six
bands (kick drums show in the low band, snares in the middle ones) and scores
each bar length N by how much of the variation in those accent profiles is
explained by the beat's position k mod N: a one-way ANOVA F statistic, fitted in
8-bar windows so one dropped beat cannot shift the grouping for the rest of the
song. Multiples of the true length explain no more but spend more degrees of
freedom, so 8 does not beat 4. The bar start is the position with the strongest
low-band accent.

Limits worth stating in the thesis: audio does not carry the lower number, so
2/4 and 4/4 (and 3/4 vs 6/8) are a matter of notation and the display says
"2/4 or 4/4" when two beats win; uneven meters (7/8 as 3+2+2, zeibekiko 9/8)
break the even beat the tracker assumes; and a tempo found at half or double the
true value halves or doubles the bar. On the 22 evaluation tracks, all in 4/4,
every confident estimate is 4 or "2/4 or 4/4"; synthetic patterns in 3, 4, 5, 7
and 9 are recovered exactly (`tests/test_meter.py`). Put your own recordings in
`music_files/local/` (git-ignored; see its README) to try Hadjidakis or Tool.

### Genre

The row also shows the most likely genre, e.g. `Rock (64%)`, from a pretrained
neural network: PANNs MobileNetV1 (Kong et al. 2020), trained on Google's
AudioSet, converted once to ONNX and run with onnxruntime (no PyTorch). It
scores three 10 s windows at 32 kHz and keeps the strongest of AudioSet's ~50
music-genre classes (`genre_module.py`; worker line
`GENRE: Rock music 0.64 | Pop music 0.31 | Blues 0.05`). The scores are
independent probabilities, not shares of 100%. The model file,
`models/panns_mobilenetv1.onnx`, is built by `bash tools/export_genre_model.sh`
(see `models/README.md`); without it the app simply shows no genre.

`genre_experiment.py` asks how much of the genre the rhythm alone gives away:
on the Ballroom dance set (local only, see `music_files/local/README.md`) it
compares our rhythm numbers, the network's 1024-number embedding and both,
with nearest-neighbour and logistic-regression classifiers (no network
training), and scores our tempo, beats and meter against the Krebs et al. beat
and bar annotations. Thesis chapter 8.

## Running the analysis without the GUI

The detector is a plain CLI program and needs no Tk. It accepts any number of
audio files, and analyses nothing unless you name what to analyse:

```sh
cd code/python_implementation
python rhythm_detection.py track1.mp3 track2.mp3 # your own files, any count
python rhythm_detection.py --default-tracks      # the two bundled samples
python rhythm_detection.py --default-tracks mine.mp3   # both, for comparison
```

An empty command line exits 2 with a usage hint rather than quietly analysing
the samples, which used to make them look like part of every run's output.

Two PNGs per input are written to `code/python_implementation/results/`, a
per-band breakdown (`<name>_analysis.png`) and the combined curve
(`<name>_total.png`), each announced on stdout as `SAVED: <path>`. The result
itself is printed as:

```
TEMPO: 120.00 BPM /path/to/pathfinder.mp3
```

Beat positions follow, on a third line, along with a third PNG
(`<name>_beats.png`, 12 s from mid-track with the beats marked) and an Audacity
label track (`<name>_beats.txt`; in Audacity use *File → Import → Labels…* next
to the audio to check the beats by ear):

```
BEATS: 485 /path/to/results/pathfinder_beats.txt
```

The beat tracker follows the paper. A resonator at the detected tempo runs over
the band-equalised onset signal at 200 Hz. Every 25 ms the peak of its delay line
predicts the next beat. A beat is assigned where enough consecutive predictions
agree, and its time is their average. Because the resonator keeps re-centring on
the actual onsets, its whole-sample delay does not build up into drift over a
track. Its half-energy time is 4 s, not the paper's 1.5 s. With 1.5 s, strong
off-beat accents pull the phase half a beat sideways. On the evaluation set, the
share of beat intervals within 15% of the period rose from 82% to 94% (see
`HALF_ENERGY_TIME`).

When a time signature can be estimated, and for every file, two more lines
follow:

```
METER: 4 4/4 0.75
PLOTDATA: /path/to/results/pathfinder_plot.npz
```

`METER:` gives beats per bar, the conventional signature and a 0–1 confidence.
`PLOTDATA:` names an `.npz` holding the arrays behind every plot
(`plot_data.write_plot_data`), which the GUI draws live. `--no-png` skips the
PNGs (about a second per track); the GUI always passes it.

These line formats are the interface the GUI reads to populate its tempo
panel and results tabs, so they are machine-readable on purpose: the BPM
precedes the path so that paths containing spaces still parse, and the path is
included because a file that fails earlier prints nothing at all, which would
silently shift any positional match. `rhythm_detection.format_tempo_line` is the
single definition of the tempo format, and a test asserts the GUI's regex parses
what it produces.

Expect roughly 3.2 s and ~0.87 GB of peak memory for 6.5 minutes of audio at
44.1 kHz, plots included. The audio is decimated to ~11 kHz before the
filterbank. The tempo and beat stages run on the envelopes decimated further,
to 1 kHz and 200 Hz.

In the GUI, each track's row in the **Detected Tempo** panel also shows its beat
count and time signature, plus a button that opens the Audacity label track.

### Strict MATLAB reference mode

```sh
python rhythm_detection.py --matlab track.mp3
```

In the GUI, press **MATLAB reference (tempo only)** in the **Method** toggle
(**Scheirer 1998** switches back); it applies from the next run. This runs
`matlab_reference_module`, a line-by-line port of `control.m`'s tempo path. It
resamples to 8192 Hz, takes the 2.2 s excerpt from mid-song, and uses brick-wall
FFT bands, `hwindow`, `diffrect` and the four `timecomb` passes down to 0.01 BPM.
The port keeps the reference's quirks too (circular convolutions, an off-by-one
mirror bin), each noted in the module docstring. It reports tempo only:
`control.m` places the beats with `phasealign.m`, which is not in the
repository. Plots go to `results/matlab/`.

## Standalone application

The app icon (four beats, the downbeat in red) is drawn by
`packaging/icon/make_icon.py`, which writes `icon.png` (window), `icon.ico`
(Windows) and `icon.icns` (macOS); re-run it after changing the design.

`rhythm_detector_gui.spec` builds a self-contained, windowed application with
PyInstaller — no Python installation needed on the target machine:

```sh
python -m pip install pyinstaller
pyinstaller rhythm_detector_gui.spec      # run from the repository root
```

Output is `dist/RhythmDetector` (`dist/RhythmDetector.exe` on Windows), plus
`dist/Rhythm Detector.app` on macOS. The two sample tracks are embedded, so
**Default Execution** works even from a bundle that has been moved somewhere
else entirely.

The same binary is also its own analysis worker. Frozen, there is no
`rhythm_detection.py` on disk to spawn, so the application re-executes itself
with `--run-detection`; that is also the quickest way to check a build:

```sh
"dist/Rhythm Detector.app/Contents/MacOS/RhythmDetector" --run-detection --default-tracks
```

Frozen builds write their plots to `~/RhythmDetector/results`
(`%USERPROFILE%\RhythmDetector\results` on Windows) rather than next to the
executable, which would be read-only under `/Applications` or `Program Files`
and, on macOS, would invalidate the code signature.

### Downloads and the unsigned-application warnings

PyInstaller cannot cross-compile, so the `Build executables` workflow builds
each platform on its own runner. It runs on pushes to `main` and on manual
dispatch, and pushing a `v*` tag additionally publishes the zips as a GitHub
Release. Each zip contains the application, a visible `music_files/` folder and
a `README-FIRST.txt` (the per-platform files under `packaging/`).

Neither the macOS nor the Windows build is signed with a real certificate —
both require a paid developer account, and this is a thesis project — so both
operating systems will object on first launch:

- **macOS**: the bundle is *ad-hoc* signed in CI, which is what lets it execute
  at all on Apple Silicon, but Gatekeeper still blocks it. Right-click → **Open**
  (macOS 15+: System Settings → Privacy & Security → **Open Anyway**), or run
  `xattr -dr com.apple.quarantine "Rhythm Detector.app"` once.
- **Windows**: SmartScreen shows "Windows protected your PC" — click **More
  info** → **Run anyway**.

The macOS zip is built with `ditto` rather than `zip`, because `zip` flattens
the `.app`'s symlinks and drops the signature, which would leave the download
broken in exactly the way the signing step exists to prevent.

## Tests

```sh
python -m pip install -r requirements.txt pytest
python -m pytest
```

The headless smoke tests run in the `CI` workflow on Linux and Windows across
Python 3.10–3.13, and on macOS with 3.10 and 3.13 (macOS runners are scarce;
the oldest and newest version catch version-specific breakage there). They cover:

- the full pipeline (decode → filterbank → envelope → onsets → tempo), with two
  tests pinning the detected tempo of the bundled tracks so that changes to the
  envelope window, the comb-filter maths, the band weighting or the peak picking
  cannot silently regress accuracy;
- the analysis helpers in isolation — band weighting, peak picking and plot
  decimation, each with the failure mode it exists to prevent;
- the GUI layer (`tests/test_gui_smoke.py`), which imports every GUI module,
  checks the **Default Execution** button selects both samples and hands over to
  the normal run path, and exercises the image-flattening helper. These tests
  skip automatically if the interpreter has no Tk or no display;
- the build-and-packaging contracts (`tests/test_packaging.py`): where the
  sample tracks are looked up, that an empty command line analyses nothing, and
  that the two halves of the `--run-detection` worker handshake agree. Those
  frozen code paths cannot be exercised from a checkout, so what is pinned is
  the agreement between the modules that implement them.

**Caveat on those expected values.** Neither track has a published tempo.
`celebration` used to be pinned at 80, which is what a 3-impulse comb and a
spectral-flux estimate (79.5) give. But its onset autocorrelation is 0.65 at
2.0 s and −0.03 at 3 × 0.75 = 2.25 s. So the bar repeats every 2 s, with 3+3+2
accents, and 0.75 s is not a period that keeps repeating. That fits 120 BPM.
`pathfinder = 120` is confirmed only up to the octave. If you know the notated
tempi, correct `expected_bpm` in `test_detects_known_tempo`.

## Linting

```sh
python -m pip install pylint
pylint $(git ls-files '*.py')
```

Run from the repository root so pylint picks up `[tool.pylint.*]` in
`pyproject.toml`. That config pins `py-version = "3.10"` so results do not
depend on which interpreter runs the linter, raises the design thresholds
rather than disabling them, and documents the one project-wide suppression
(`broad-exception-caught`, deliberate: the GUI and the batch loop isolate
failures per widget and per file). The `lint` job in the `CI` workflow enforces
a clean run.

## Continuous integration

Two workflows:

- **`CI`** — the test matrix plus the `lint` job. Runs on pushes to `main` and
  on pull requests. It intentionally does *not* run on pushes to every branch,
  which would build each PR commit twice; open the PR (a draft is enough) to get
  CI on a branch.
- **`Build executables`** — the three PyInstaller applications, on pushes to
  `main`, manual dispatch, and `v*` tags (which also publish a Release). Each
  runner verifies Tk is importable before building (PyInstaller only *warns*
  about a module it cannot find, so a broken Tk would otherwise ship a GUI
  application with no GUI), then runs the frozen binary in `--run-detection`
  mode three times: the default method (`TEMPO:`, `SAVED:`, `BEATS:`),
  `--matlab` (`TEMPO:` and no `BEATS:`) and the GUI's `--no-png`
  (`PLOTDATA:`, `METER:`, no `SAVED:`). A missing hidden import produces a
  window that fails on every run, and that is the only step that would catch it
  before a user did.

A third, **`Thesis PDF`**, runs on changes under `writing/`: it checks that
`writing/latex/generated/` matches `writing/thesis.md` and typesets the LaTeX
version with Tectonic, uploading `thesis-pdf` as an artifact. On `main` it then
replaces the `thesis-latest` pre-release, so the newest PDF is always at
https://github.com/Achilleasein/thesis/releases/download/thesis-latest/thesis.pdf
and versioned releases (`v*`) attach that PDF too (see
[`writing/latex/README.md`](writing/latex/README.md)).

Both code workflows cache pip downloads and cancel superseded runs for the same ref, except
tag builds, which are never cancelled because they publish release assets.

pylint fails the job on any message, even when the printed score rounds to
10.00/10, so read the messages rather than the score. The plain-language
version of this section is in
[`code/python_implementation/README.md`](code/python_implementation/README.md#7-how-the-app-is-built-tested-and-shipped),
and the thesis covers it in §5.10–5.11.

# Notes:
Detecting beat from a song with drums is easy, will do it with fitlerbank
Its different to detect the rhythm in a purely instrumental song.
Beat is different than rhythm

Band weighting matters more than expected: with a plain sum of band energies the
1–200 Hz band carried ~47% of the decision and the top three bands ~1–4% each,
so the filterbank was effectively a two-band analysis. Standardising each band
before summing gives all six an equal vote.

# Sources:

- [Audio Analysis using the Discrete Wavelet Transform](https://soundlab.cs.princeton.edu/publications/2001_amta_aadwt.pdf)
- [Beat This > Beat Detection Algorithm](https://www.clear.rice.edu/elec301/Projects01/beat_sync/beatalgo.html)
- https://dictionary.onmusic.org/appendix/topics/meters
- http://web.media.mit.edu/~tristan/Blog/WASPAA05_Tristan.pdf
- http://www-labs.iro.umontreal.ca/~pift6080/H09/documents/papers/scheirer_jasa.pdf
- https://ccrma.stanford.edu/~jos/r320/Analytic_Signals_Hilbert_Transform.html
- https://music.stackexchange.com/questions/77868/how-many-octaves-exist
- http://web.media.mit.edu/~tristan/phd/dissertation/chapter3.html
- https://www.algorithm-archive.org/contents/cooley_tukey/cooley_tukey.html
- https://github.com/TUIlmenauAMS/FilterBanks_FastPythonImplementation
- https://github.com/wil-j-wil/py_bank
- https://ismir2001.ismir.net/pdf/tzanetakis.pdf
- http://marsyas.info/
- https://github.com/marsyas/marsyas
- https://core.ac.uk/download/pdf/81077583.pdf
- https://www.iccs-meeting.org/archive/iccs2023/papers/140730692.pdf

# Music used:

- https://soundcloud.com/creatorchords/pathfinder (see `music_licenses.md`)
- `music_files/eval/`: 22 tracks by Kevin MacLeod, CC BY 4.0 (see `music_files/eval/LICENSES.md`)


# TO-DO:
Detect simple beat 4/4 from a Pop song.

Known gaps in the current implementation:

- Metrical level: 6 of 22 evaluation tracks come out at half the published
  tempo. A tempo prior was tried and made things worse; see "Evaluation".
- Beat positions need hand-tapped annotations before their accuracy can be
  reported (see `music_files/eval/beats/README.md`).
