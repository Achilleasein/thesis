# A guided tour of the code

This folder holds the whole rhythm detector: the analysis pipeline (the
`*_module.py` files and `rhythm_detection.py`) and the desktop window (`GUI/`).
This page explains what each piece does and why, in everyday language, for
someone who has never studied signal processing. The repository's top-level
`README.md` has the condensed technical version and the evaluation numbers.

Every claim here can be checked against the code; each section names the file
and function to open.

---

## 1. The big picture

### Three words: tempo, beat, bar

- **Tempo** is how fast the music goes, counted in **beats per minute (BPM)**.
  120 BPM means one beat every half second.
- A **beat** is one of the evenly spaced moments where you would naturally tap
  your foot or clap. Knowing the tempo tells you how far apart the beats are;
  it does not tell you *where* they are. That is like knowing a bus comes every
  ten minutes without knowing at which minute.
- A **bar** (or measure) is a group of beats that repeats, usually with a
  stronger first beat: "ONE two three four, ONE two three four" is four beats
  per bar (4/4); a waltz, "ONE two three", is three (3/4).

The program answers all three questions for an audio file: the tempo, the time
of every beat, and how many beats make up a bar.

### The idea in one paragraph

Music is a mix of many instruments at once. So the program first splits the
sound into six **frequency bands**, from deep bass to treble, so that a kick
drum and a hi-hat can be examined separately. In each band it traces how loud
the sound is over time, and then keeps only the moments where the loudness
*jumps up*: these are the **onsets**, the starts of notes and drum hits.
Finally it tries every tempo from 60 to 240 BPM and asks which one the onsets
fit best.

That last step works like pushing a child on a swing. If you push exactly in
time with the swing, every push adds to the last and the swing goes higher and
higher. Push at the wrong rhythm and your pushes fight each other and the swing
barely moves. The program builds one imaginary swing per tempo (a
**resonator**, also called a **comb filter**) and lets the onsets push all of
them. The swing that ends up moving the most is the tempo. A swing tuned to the
right tempo also tells you *when* its next peak will come, which is how the
beats are placed.

---

## 2. The pipeline at a glance

```
  audio file (.mp3 / .wav / ...)
        |
        v
+---------------------------+   filterbank_module.read_audio
| decode, mix down to mono  |   e.g. 44 100 samples per second
+---------------------------+
        |
        v
+---------------------------+   rhythm_detection.decimate_for_analysis
| decimate                  |   44.1 kHz -> 11.025 kHz (largest whole factor
+---------------------------+   that stays at or above 11 025 Hz)
        |
        |  one band at a time (rhythm_detection.analyse_signal):
        v
+---------------------------+   filterbank_module.bandpass_filter
| 6-band filterbank         |   1-200, 200-400, 400-800, 800-1600,
+---------------------------+   1600-3200, 3200-5000 Hz
        |                       (bands from rhythm_detection.get_scheirer_bands)
        v
+---------------------------+   envelope_module.get_envelope
| envelope (loudness curve) |   rectify + 0.2 s decaying half-Hann smoothing
+---------------------------+
        |                                   |
        | beat_tracking_module.             | beat_tracking_module.
        | downsample_envelope -> 1 kHz      | downsample_envelope -> 200 Hz
        v                                   v
+---------------------------+       +---------------------------+
| onsets (diff + rectify)   |       | onsets (diff + rectify)   |
| diff_rect_module.diff_rect|       | diff_rect_module.diff_rect|
+---------------------------+       +---------------------------+
        |                                   |  kept per band for
        v                                   |  beats and meter
+---------------------------+               |
| tempo score per band      |               |
| comb_filter_module.       |               |
|   onset_autocorrelation   |               |
|   resonator_energies      |               |
| 60-239.9 BPM, step 0.1    |               |
+---------------------------+               |
        |  (after all six bands)            |
        v                                   |
+---------------------------+               |
| combine bands, pick tempo |               |
| comb_filter_module.       |               |
|   combine_band_energies   |               |
|   find_fundamental_tempo  |               |
+---------------------------+               |
        |  tempo (BPM)                      |
        v                                   v
+-----------------------------------------------------+
| beat tracking                                       |
| beat_tracking_module.combine_band_onsets            |
| beat_tracking_module.track_beats  (200 Hz)          |
+-----------------------------------------------------+
        |  beat times (s)
        v
+-----------------------------------------------------+
| meter (beats per bar)                               |
| meter_module.estimate_meter                         |
+-----------------------------------------------------+
        |
        v
  rhythm_detection._analyse_file_default prints
  TEMPO: / BEATS: / METER: / PLOTDATA:  and writes a .npz (plot_data.py)
```

---

## 3. The stages, one by one

### 3.1 Reading the audio

- **File:** `filterbank_module.py`, function `read_audio`.
- **In:** a file name. **Out:** a NumPy array of numbers between -1 and 1, and
  the sample rate (for example 44 100).
- **Why:** everything after this works on plain numbers. Stereo is averaged
  into one channel (mono), because rhythm does not depend on left versus right.
- **Detail:** it tries `soundfile` first (WAV, FLAC, OGG and usually MP3) and
  falls back to `audioread` for anything else. No system `ffmpeg` is required.

### 3.2 Decimation: throwing away detail we do not need

- **File:** `rhythm_detection.py`, function `decimate_for_analysis`
  (constant `MIN_ANALYSIS_RATE = 11025`).
- **In:** the signal and its sample rate. **Out:** a shorter signal at a lower
  rate.
- **Why:** a CD-quality file has 44 100 numbers per second, enough to describe
  sounds up to about 22 kHz. The highest band analysed ends at 5 kHz, and to
  describe frequencies up to 5 kHz you need a little over 10 000 samples per
  second. So the signal is shrunk by the largest whole number that keeps at
  least 11 025 samples per second. This makes the filtering roughly four times
  cheaper in time and memory.
- **Example:** 44 100 Hz / 4 = 11 025 Hz; 48 000 Hz / 4 = 12 000 Hz. A file
  already at 16 000 Hz is left alone (factor 1).
- `resample_poly` filters before it shrinks, so high frequencies do not fold
  back in as noise, and it does not shift the signal in time.

### 3.3 The filterbank: six bands

- **Files:** `rhythm_detection.get_scheirer_bands` (the band edges) and
  `filterbank_module.bandpass_filter` (one filter).
- **In:** the decimated signal. **Out:** one filtered copy per band, same
  length and rate.
- **Why:** a kick drum lives mostly below 200 Hz; snares and hi-hats are much
  higher. Analysed together, a loud bass line can hide a steady hi-hat. Split
  apart, each band gets its own say. The edges are
  `1, 200, 400, 800, 1600, 3200, 5000` Hz, each band roughly an octave wide.
- **Detail:** each band is a 5th-order Butterworth band-pass filter, applied in
  "second-order sections" for numerical stability (see the comment in
  `butter_bandpass`). Bands are processed one at a time in
  `analyse_signal` so six full-length copies never sit in memory together.
  If the sample rate is too low for a band, `get_scheirer_bands` narrows or
  drops it instead of failing.

### 3.4 The envelope: how loud is this band right now?

- **File:** `envelope_module.py`, function `get_envelope`.
- **In:** one filtered band. **Out:** a smooth, never-negative curve of the
  same length.
- **Why:** the filtered band still vibrates hundreds of times a second, up and
  down around zero. Rhythm is about the *outline* of those vibrations, how loud
  the band is from moment to moment.
- **How:** first take the absolute value (turn every negative number positive:
  full-wave rectification), then smooth it with the falling half of a Hann
  window. `window_length` defaults to 0.4 s and half of it is used, so the
  smoothing spans 0.2 s. Using the *falling* half means a drum hit shows up as
  a fast rise and a slow decay, keeping the sharp attack the next step looks
  for.
- **Example:** a snare hit becomes a hump that shoots up at the hit and fades
  over about a fifth of a second.

### 3.5 Shrinking the envelope again: 1 kHz and 200 Hz

- **File:** `beat_tracking_module.py`, function `downsample_envelope`
  (constants `TEMPO_RATE = 1000` in `rhythm_detection.py`, `ENVELOPE_RATE = 200`
  in `beat_tracking_module.py`).
- **In:** an envelope at about 11 kHz. **Out:** the same envelope at 1 000
  samples per second (for the tempo) and at 200 samples per second (for beats
  and meter).
- **Why:** after smoothing, the envelope changes no faster than about 10 times
  a second, so thousands of samples per second are wasted work. 200 Hz is the
  rate Scheirer's paper uses after the envelope stage. The tempo stage uses
  1 kHz for finer timing.

### 3.6 Onsets: where do sounds start?

- **File:** `diff_rect_module.py`, function `diff_rect`.
- **In:** an envelope. **Out:** an "onset strength" signal, same length.
- **Why:** a sustained organ chord is loud but has no rhythm; what matters is
  when things *begin*. So take the difference between each sample and the one
  before (differentiation) and keep only the increases (half-wave
  rectification: negatives become 0).
- **Example:** envelope `[0, 0, 5, 4, 3, 8]` becomes `[0, 0, 5, 0, 0, 5]`: two
  onsets, at the two jumps.

### 3.7 Scoring every tempo (the swings)

- **File:** `comb_filter_module.py`, functions `onset_autocorrelation` and
  `resonator_energies`. Called from `rhythm_detection.analyse_signal`.
- **In:** one band's onsets at 1 kHz. **Out:** one score per candidate tempo,
  on the grid `TEMPO_RANGE` (60.0 to 239.9 BPM in 0.1 BPM steps, 1 800 values).
- **Why:** this is the swing test from section 1. Scheirer's resonator for a
  tempo with beat period `T` is

  ```
  y[t] = a * y[t - T] + (1 - a) * x[t]
  ```

  Each output is mostly "what came out one beat ago" plus a little of the new
  input. Onsets arriving every `T` keep landing on top of each other and the
  output grows; onsets at other spacings do not add up.
- **How it is computed:** running 1 800 resonators over the whole song would be
  slow. Instead the code first computes the **autocorrelation** of the onsets
  (`onset_autocorrelation`, lags up to 16 s): for every shift `m`, how well the
  onset signal lines up with itself moved by `m` samples. If drum hits come
  every 0.5 s, the autocorrelation peaks at 0.5 s, 1.0 s, 1.5 s, ... Then
  `resonator_energies` reads off, for each tempo, the autocorrelation at one,
  two, three, ... beat periods and takes a weighted average, with weights that
  shrink the further back you look. That is exactly what the resonator would
  measure, worked out on paper (the derivation is in the docstring).
- **Half-energy time 1.5 s:** sets how fast those weights shrink. The weight
  given to an onset falls to one half after 1.5 s, the same in seconds for
  every tempo. Example: at 120 BPM (T = 0.5 s) the feedback is
  `a = 0.5 ** (0.5 / 1.5) = 0.79`, so each earlier beat counts 79% as much as
  the one after it.
- **Two deliberate departures from the textbook formula** (both measured on the
  evaluation set, explained in the docstring): the tempo-independent term
  `R[0]` is dropped and the weights normalised, because it favoured slow tempos
  even for noise; and lags may fall between samples (linear interpolation), so
  the 0.1 BPM grid is real resolution rather than neighbouring tempos sharing
  the same whole-sample delay.
- **The older comb:** `analyze_tempo` and `create_comb_filter` implement the
  3-impulse comb of the MATLAB `timecomb.m` (it only looks at one and two beats
  back). They are kept for reference and tests; the default pipeline does not
  call them.

### 3.8 Combining the bands and picking the tempo

- **File:** `comb_filter_module.py`, functions `combine_band_energies` and
  `find_fundamental_tempo`.
- **In:** six score curves. **Out:** one combined curve and one tempo in BPM.
- **Why combine this way:** the bass band's raw scores are far larger than the
  treble's, so a plain sum would let the bass decide alone. Each curve is first
  standardised (subtract its own average, divide by its own spread), so each
  band votes in "how strongly do I prefer this tempo compared with my usual
  score". Flat or broken bands are skipped.
- **Why not just take the highest point:** a swing at *half* the true tempo is
  still pushed on every other beat, so it scores well too (an **octave
  error**). When that half-tempo lands on the very edge of the range (60 BPM
  for a true 120), it has no neighbour on one side, and a plain maximum would
  pick the edge. `find_fundamental_tempo` only accepts real peaks (points higher
  than both neighbours) and takes the highest of those; only if there is none
  does it fall back to the overall maximum.

### 3.9 Beat tracking: where exactly are the beats?

- **File:** `beat_tracking_module.py`, functions `combine_band_onsets`,
  `run_resonator` and `track_beats`.
- **In:** the six 200 Hz onset signals and the tempo. **Out:** a list of beat
  times in seconds.
- **How:**
  1. `combine_band_onsets` adds the six bands after scaling each to the same
     spread, for the same "equal vote" reason as above.
  2. `run_resonator` actually runs one swing, tuned to the detected tempo, over
     the whole combined signal. Its delay is a whole number of samples
     (`round(200 * 60 / bpm)`).
  3. Every 25 ms (`ANALYSIS_HOP`), `track_beats` looks at the last beat period
     of the resonator's output (its "delay line"). With no new input, that is
     what the resonator would replay over the next period, so the position of
     its peak is a **prediction of the next beat**.
  4. Consecutive predictions that agree within 10% of a period are grouped.
     Once enough agree (`min_agreement = 0.25` of the analyses in one period, so
     5 in a row at 120 BPM, never fewer than 3), a beat is placed at their
     average. Two beats less than half a period apart are treated as rival
     guesses and only the better-supported one is kept.
- **Half-energy time 4 s here, not 1.5 s** (`HALF_ENERGY_TIME`): with a short
  memory, strong off-beat accents (common in Latin music) pulled the tracker
  half a beat sideways. On the evaluation set the share of beat intervals within
  15% of the period rose from 82% to 94% with 4 s. The trade-off is slower
  adaptation if a live band drifts in tempo.
- **Example:** at 120 BPM a period is 100 samples at 200 Hz; the resonator's
  last 100 output samples have a bump 40 samples from now, so the next beat is
  predicted 0.2 s ahead. If the next several 25 ms checks keep pointing at the
  same moment, a beat is placed there.

### 3.10 Meter: how many beats in a bar?

- **File:** `meter_module.py`, functions `regularise_beats`, `beat_accents`,
  `grouping_f` and `estimate_meter`. This step is an addition of this project;
  Scheirer's paper stops at the beats.
- **In:** the per-band 200 Hz onsets, the beat times and the tempo. **Out:** a
  `MeterEstimate`: beats per bar (one of 2, 3, 4, 5, 6, 7, 9), a confidence
  between 0 and 1, the times of the bar starts (downbeats), and the score of
  every candidate. `None` when it cannot tell, for example with fewer than 36
  beats (4 x the largest candidate).
- **How:**
  1. `regularise_beats` fills in missed beats and drops extra ones, because the
     method counts beats and one gap would shift the count.
  2. `beat_accents` builds, for every beat, a six-number "accent profile": the
     strongest onset in each band within 60 ms of the beat. A kick drum on beat
     one shows in the low band, a snare on two and four in the middle bands.
  3. For each candidate bar length N, `grouping_f` labels the beats
     1, 2, ..., N, 1, 2, ..., N and asks whether beats with the same label sound
     alike while beats with different labels sound different. The score is an
     **ANOVA F statistic** (see glossary). It is computed in windows of 8 bars
     (overlapping by half), so one dropped beat spoils only its own window.
  4. The highest F wins. The bar start is the label with the strongest
     low-band (bass) accent.
- **Why 8 does not beat 4:** grouping by 8 explains no more of the pattern than
  grouping by 4 but spends more "degrees of freedom", and F penalises that.
- **Confidence:** how far the winner is ahead of the best candidate that is not
  a multiple or divisor of it (2 versus 4 is just notation; 3 versus 4 is a real
  choice). The GUI adds "unclear" below 0.3.
- **Limits:** audio cannot tell 2/4 from 4/4 (displayed as "2/4 or 4/4"), or
  3/4 from 6/8; uneven meters such as 7/8 as 3+2+2 break the even beat the
  tracker assumes; and a tempo found at half or double speed halves or doubles
  the bar.

### 3.11 Reporting

- **File:** `rhythm_detection.py`, function `_analyse_file_default`, with
  `plot_data.write_plot_data` and, unless `--no-png`, `plot_handler.py`.
- **Out:** lines on standard output, plus files in `results/`:
  - `TEMPO: 120.00 BPM /path/to/song.mp3`
  - `BEATS: 485 /path/to/results/song_beats.txt` (an Audacity label track,
    written by `beat_tracking_module.write_beat_labels`)
  - `METER: 4 4/4 0.75` (only when there is an estimate)
  - `GENRE: Rock music 0.64 | Pop music 0.31 | Blues 0.05` (only when the
    genre model is present; see 3.12)
  - `PLOTDATA: /path/to/results/song_plot.npz`
  - `SAVED: <png path>` for each PNG, when PNGs are drawn.

### 3.12 Genre: what kind of music is this?

- **File:** `genre_module.py`, function `estimate_genre`; the network itself is
  `models/panns_mobilenetv1.onnx`.
- **What it does:** this is the one stage that is not signal processing we can
  explain line by line. It asks a neural network trained by others (PANNs,
  on Google's AudioSet: two million YouTube clips, 527 kinds of sound, about 50
  of them genres) what it hears. The song is resampled to 32 kHz, three
  10-second windows (at 25%, 50% and 75%) are scored and averaged, and the
  three highest-scoring *genre* classes are kept.
- **Out:** the top genres with scores 0–1, plus a 1024-number "embedding", the
  network's internal summary of the sound, used by `genre_experiment.py`.
- **Example:** a rock track might give `Rock music 0.64, Pop music 0.31`. The
  scores are independent (a song can be rock *and* pop), so they need not add
  up to 1.
- **Why it is built like this:** the network was published for PyTorch, which
  is far too big to ship inside the app. It is converted once to ONNX (a
  compact format) by `tools/export_genre_model.py`, and run with onnxruntime
  (about 20 MB). If the file or onnxruntime is missing, nothing breaks: there is
  just no genre.
- **The experiment** (`genre_experiment.py`, thesis chapter 8): can rhythm
  alone tell a waltz from a tango? It feeds our tempo, beats-per-bar and beat
  steadiness, the network's embedding, and both, to two very simple classifiers
  (nearest neighbours, logistic regression) on the Ballroom dance set, scored by
  10-fold cross-validation.

---

## 4. How the GUI and the worker talk

The window and the analysis run as **two separate programs**. This keeps the
window responsive during a long analysis and lets it stop the analysis on
close.

```
GUI process (Tk)                          worker process
-----------------                         -----------------------------
GUI_functionality.run_detection_clicked
  -> code_execution.run_rhythm_detection  --spawns-->  rhythm_detection.py
       (always --no-png, plus --matlab                  (or, in the packaged app,
        for the MATLAB method)                           the app itself with
                                                         --run-detection)
  reader threads  <--- stdout / stderr lines, one at a time ---
  _drain_log_queue (every 50 ms, on the Tk thread)
     -> log panel
     -> TEMPO_LINE_RE / BEATS_LINE_RE / METER_LINE_RE / PLOTDATA_LINE_RE
     -> tempo panel rows; a Results tab per PLOTDATA: file
          plot_data.read_plot_data -> GUI/plot_view.TrackPlots
```

- **Starting the worker** (`GUI/code_execution.py`, `_worker_command`): from a
  source checkout it runs `python -u rhythm_detection.py --no-png [--matlab]
  file1 file2`. In the packaged (PyInstaller) app there is no
  `rhythm_detection.py` on disk, so the app runs *itself* with
  `--run-detection`; `GUI/rhythm_detector_gui.main` sees that flag and calls
  `rhythm_detection.main()` instead of opening a window. Output is unbuffered
  (`-u` / `PYTHONUNBUFFERED`) so lines arrive while the analysis runs, not all
  at the end.
- **Reading the results** (`GUI/GUI_functionality.py`): two background threads
  read the worker's stdout and stderr into a queue; `_drain_log_queue` empties
  it on the Tk thread and passes each line to `_maybe_show_tempo`,
  `_maybe_show_beats`, `_maybe_show_meter` and `_maybe_show_plot`, each of which
  matches one regular expression defined at the top of the file. `BEATS:` and
  `METER:` are attached to the most recent tempo row, which is safe because the
  worker always prints them straight after that track's `TEMPO:` line.
- **Why the lines look the way they do:** the BPM comes before the path so a
  path containing spaces is still captured whole, and the path is included so a
  file that fails (and prints nothing) cannot shift the results onto the wrong
  track. The `format_*_line` functions in `rhythm_detection.py` are the single
  definition of each format, and a test checks that the GUI's regex parses
  them.
- **Plots** (`GUI/plot_view.py`): each `PLOTDATA:` file becomes a tab with four
  views, **Tempo** (combined score, the chosen tempo and its x0.5 / x2 marked),
  **Beats** (waveform and onsets with beats, bar starts in bold, opening on 12 s
  from mid-track), **Bands** (the six per-band curves) and **Signal** (the
  waveform). The Beats view is disabled for the MATLAB method, which produces no
  beats. `draw_view` has no Tk dependency so tests and "Save All" can render
  off screen.
- **Colours** (`GUI/palette.py`): `palette_for` checks whether the window
  background is light or dark and returns a matching colour set (text
  contrast at least 4.5:1), used by both the log and the plots.

---

## 5. The two methods

The **Method** toggle in the GUI (or `--matlab` on the command line) chooses
between:

| | Scheirer 1998 (default) | Strict MATLAB reference |
| --- | --- | --- |
| Code | the modules above, via `rhythm_detection.analyse_signal` | `matlab_reference_module.detect_tempo` |
| Audio analysed | the whole track, at ~11 kHz | a 2.2 s excerpt from the middle, resampled to 8 192 Hz |
| Bands | Butterworth filters, 1-200 ... 3200-5000 Hz | "brick-wall" FFT bands, 0-200 ... 3200-4096 Hz |
| Smoothing | normal (linear) convolution | circular convolution (the end wraps into the start) |
| Tempo score | resonator, every multiple of the period, fractional lags | 3-impulse comb (one and two periods back), whole-sample periods |
| Combining bands | standardised, equal vote | raw sum (the bass band dominates) |
| Picking | strongest interior peak, 0.1 BPM grid | first strict maximum, refined in passes of 2, 0.5, 0.1, 0.01 BPM |
| Output | tempo, beats, meter | tempo only |

**Why the results differ.** The MATLAB reference hears only 2.2 seconds, which
at 120 BPM is under five beats, so a fill or a pause in that excerpt can throw
it off. Its raw band sum lets the bass decide, its comb looks only two beats
back, and its boundary-inclusive maximum can land on the edge of the range.
The reference is kept as a faithful port, quirks included (each listed in the
module docstring), so the two can be compared. On the 22-track evaluation set
the top-level README reports 27% (Accuracy1) for the reference against 68% for
the default. It produces no beats because the MATLAB code places them with
`phasealign.m`, which is not in the repository.

---

## 6. How evaluation works

- **File:** `evaluate.py`. Run from this folder:
  `python evaluate.py` (default), `--detector matlab`, or `--detector librosa`
  (an established tracker, for comparison; needs the optional `benchmark`
  extra). `--agreement` compares our beat *positions* with librosa's.
- **Ground truth:** `music_files/eval/ground_truth.csv` (columns `filename`,
  `bpm`), 22 tracks whose tempo is published by their source.
- **Accuracy1:** the estimate is within 4% of the true tempo (`TOLERANCE`).
  For 120 BPM, anything from 115.2 to 124.8 counts.
- **Accuracy2:** as Accuracy1, but an estimate at 2x, 3x, 1/2 or 1/3 of the true
  tempo (within 4% of that multiple) also counts. These are "metrical level"
  mistakes: the program tapped every other beat, or every half-beat, rather
  than getting the rhythm wrong.
- **Tempo error:** for tracks passing Accuracy2, the percentage distance from
  the truth at the matched multiple, a measure of precision on its own.
- **Beat F-measure** (`beat_f_measure`): only for tracks with a hand-tapped
  annotation in `music_files/eval/beats/<name>.txt`. An estimated beat is a hit
  if it is within 70 ms (`BEAT_WINDOW`) of an annotated beat, each annotation
  matching at most one estimate; the first 5 s are ignored. The F-measure
  combines "how many of my beats were right" (precision) and "how many real
  beats did I find" (recall).
- **Beat agreement** (`--agreement`, `level_matched_f`): the same F-measure
  with librosa's beats in place of hand-tapped ones. It says whether two
  different programs tap in the same places, not whether either is right. If
  one taps twice as fast (every half-beat), every other one of its beats is
  dropped first, so a speed disagreement is not mistaken for a position one.

---

## 7. How the app is built, tested and shipped

Everything above is about *what the code computes*. This section is about how
it gets from this folder onto someone else's computer, and how we know a change
did not break it. The thesis covers the same ground in sections 5.10 and 5.11.

### Three ways to run the same code

| Way | Who it is for | What you need |
| --- | --- | --- |
| The downloaded app (`RhythmDetector`) | anyone | nothing; unzip and double-click |
| `python run.py` (repository root) | developers | Python 3.10+ with Tk |
| `python rhythm_detection.py song.mp3` (this folder) | experiments | Python 3.10+ and `requirements.txt` |

`run.py` makes a private Python folder (`.venv`) for this project, installs the
libraries into it (again only when `requirements.txt` changes), checks that Tk
(the window toolkit) is there, and opens the window. If Tk is missing it prints
how to install it on your OS.

It is also **the one command for everything**, from any folder:

```
python3 run.py                     open the window
python3 run.py analyse song.mp3    analyse files (add --matlab for the MATLAB port)
python3 run.py evaluate            accuracy on the 22 tracks
python3 run.py test                run the tests
python3 run.py lint                run pylint
python3 run.py thesis              make the thesis PDF
python3 run.py all                 all of the above, then OK/FAILED for each
```

You never need to pick "the right Python": run.py always uses the project's.

### The downloaded app: one file, two jobs

The app is made with **PyInstaller** (settings: `rhythm_detector_gui.spec` at
the repository root). PyInstaller packs Python itself, every library, this
code and the two sample songs into one file. When you open it, it unpacks
itself into a temporary folder and starts the window.

Section 4 explained that the window starts the analysis as a separate program.
Inside the app there is no `rhythm_detection.py` file to start. So the app
starts *another copy of itself* with the flag `--run-detection`, and that copy
does the analysis instead of opening a window
(`GUI/code_execution.py: _worker_command`, `GUI/rhythm_detector_gui.py: main`).
From the window's point of view nothing changes: it still reads `TEMPO:` lines.

Two other questions have different answers inside the app, and `app_paths.py`
answers both in one place:

- **Where are the sample songs?** In the repository's `music_files/`, or,
  inside the app, in the temporary folder (with a `music_files/` folder next to
  the app as a fallback).
- **Where do results go?** The temporary folder is deleted when the app closes,
  so the app writes to a `RhythmDetector` folder in your home directory.

Some modules are only imported when first needed (the plotting ones).
PyInstaller finds modules by reading `import` lines, so it could miss those;
they are named by hand in `hiddenimports` in the spec. If one were missing, the
window would open fine and every analysis would fail. The normal tests cannot
see that; only running the finished app can (next section).

macOS and Windows warn about apps from an unknown publisher. We have no paid
signing certificate, so each download has a `README-FIRST.txt`
(`packaging/`) explaining how to open it the first time.

### The robots: GitHub Actions

Two files in `.github/workflows/` tell GitHub to rent fresh computers and run
checks on every change. A red cross next to a commit on GitHub means one of
them failed; click it to see which step and why.

**`ci.yml` (on every pull request and every change to `main`):**

- Runs all 106 tests in `tests/` on 10 computers in parallel: Linux and
  Windows with Python 3.10, 3.11, 3.12 and 3.13, and macOS with 3.10 and 3.13
  (Mac machines are scarce on GitHub, and the oldest and newest version catch
  most version problems). Each takes about a minute.
- Runs **pylint**, which reads the code without running it and complains about
  things like unused variables or imports in the wrong order. Its rules are in
  `pyproject.toml`. Any complaint fails the job, even if the printed score
  rounds to 10.00/10: always look at the messages, not the score.

| Test file | What it protects |
| --- | --- |
| `test_smoke.py` | the whole pipeline on fake signals of known tempo and on the sample songs |
| `test_gui_smoke.py` | the window: method toggle, reading worker lines, drawing every plot, colour contrast |
| `test_packaging.py` | file locations and process start-up, both from source and as the app |
| `test_meter.py` | time-signature estimation on fake drum patterns with 3, 4, 5, 7, 9 beats |
| `test_beats.py` | beat positions |
| `test_matlab_reference.py` | that the MATLAB port keeps the MATLAB code's quirks |
| `test_run.py` | that each `run.py` command picks the right action |
| `test_evaluate.py` | the accuracy formulas |

Run them yourself with `python -m pytest` from the repository root, and pylint
with `pylint $(git ls-files '*.py')`.

**`build-executables.yml` (on every change to `main`, and on version tags):**

1. One computer per OS, because PyInstaller can only build for the OS it runs on.
2. Install Python 3.12 and the libraries; check that Tk loads.
3. Build the app; on macOS, give it a free "ad-hoc" signature so Apple Silicon
   Macs agree to run it at all.
4. **Run the finished app** on a sample song three times (default method,
   `--matlab`, and the GUI's `--no-png`) and check the output contains
   `TEMPO:`, `BEATS:`, `METER:` and `PLOTDATA:` as expected. This is the only
   check that tests the app the way a user gets it.
5. Zip it with the sample songs and the README-FIRST (on macOS with `ditto`,
   because plain `zip` breaks the `.app` and its signature).
6. Upload the zip; it can be downloaded from the run's page on GitHub.

If the run was started by a version tag, a last job attaches the three zips to
a **GitHub Release**. To make one:

```
git switch main && git pull
git tag v0.3.0          # same number as "version" in pyproject.toml
git push origin v0.3.0
```

### The life of a change

```
branch -> pull request -> CI (10 x tests + pylint) -> merge into main
       -> CI again + build the 3 apps -> (tag vX.Y.Z) -> Release with 3 zips
```

Merge only when every check on the pull request is green. If `main` goes red
after a merge anyway, the failing step's log names the file and line.

---

## 8. Glossary

- **Sample rate:** how many numbers per second describe the sound (44 100 Hz on
  a CD). It can only describe frequencies up to half of itself.
- **Decimation:** lowering the sample rate by keeping one sample in N, after
  filtering out frequencies the lower rate could not represent.
- **Band-pass filter:** lets through only frequencies between two edges, like
  a graphic equaliser with every slider down except one range.
- **Filterbank:** several band-pass filters side by side that together cover
  the spectrum; here six, from 1 Hz to 5 kHz.
- **Envelope:** the smooth outline of a signal's loudness over time, ignoring
  the fast vibrations themselves.
- **Onset:** the start of a note or drum hit; here, a moment where the envelope
  rises.
- **Half-wave rectification:** keep the positive values, replace negatives with
  zero. (Full-wave rectification makes negatives positive instead.)
- **Autocorrelation:** compare a signal with a shifted copy of itself, for many
  shifts. It is large at shifts where the signal repeats, so it reveals the
  spacing of regular events.
- **Comb filter:** a filter that combines a signal with delayed copies of
  itself. Its response has evenly spaced peaks, like the teeth of a comb, so it
  responds strongly to events repeating at its delay.
- **Resonator:** a comb filter with feedback (`y[t] = a*y[t-T] + (1-a)*x[t]`):
  the swing. Inputs that arrive every `T` build up; others die away.
- **Half-energy time:** how long a resonator remembers: after this many seconds,
  the weight it gives to a past input has fallen to one half. 1.5 s for the
  tempo, 4 s for the beats.
- **BPM:** beats per minute. Period in seconds = 60 / BPM.
- **Octave error:** reporting half or double (sometimes a third or triple) the
  true tempo. Common because those tempos also line up with many beats.
- **Beat phase:** *where* the beats fall in time, as opposed to how far apart
  they are (the tempo).
- **Downbeat:** the first beat of a bar, usually the most strongly accented.
- **Meter / time signature:** how beats group into bars, written like 4/4 or
  3/4. The top number is beats per bar; the bottom (which note value is one
  beat) cannot be heard in audio, so the program only estimates the top.
- **ANOVA F statistic:** a number comparing how much groups differ from each
  other to how much items vary inside each group, adjusted for the number of
  groups. About 1 means the grouping explains nothing; larger means it does.
- **F-measure:** a single score combining precision (share of reported beats
  that are right) and recall (share of true beats that were found):
  2 x precision x recall / (precision + recall).

---

## 9. Where do I start reading?

1. `rhythm_detection.py`: `analyse_signal` is the whole pipeline in about fifty
   lines; read it first to see the order of the calls. Then `main` and
   `_analyse_file_default` for input and output.
2. `filterbank_module.py`, `envelope_module.py`, `diff_rect_module.py`: short,
   one idea each.
3. `comb_filter_module.py`: `onset_autocorrelation`, `resonator_energies`,
   `combine_band_energies`, `find_fundamental_tempo`, in that order. Skip
   `analyze_tempo` at first; it is the older comb.
4. `beat_tracking_module.py`: `run_resonator`, then `track_beats`.
5. `meter_module.py`: `estimate_meter`, then the helpers it calls.
6. `plot_data.py`: the file format between the worker and the window.
7. `GUI/code_execution.py`, then `GUI/GUI_functionality.py` (start at
   `run_detection_clicked` and `_drain_log_queue`), then `GUI/plot_view.py` and
   `GUI/palette.py`. `GUI/rhythm_detector_gui.py` is the entry point.
8. `evaluate.py`: how the numbers in the top-level README are produced.
9. `matlab_reference_module.py`, alongside `code/matlab_reference_codes/`, once
   the default pipeline makes sense.

Supporting files: `app_paths.py` (where sample tracks and results live, from
source or packaged), `plot_handler.py` (the PNG output of the command-line
tool) and `GUI/file_picker.py` (the track chooser). The tests in `tests/`
are short and readable, and often the quickest way to see what a function is
expected to do: `test_smoke.py` (pipeline), `test_beats.py`, `test_meter.py`,
`test_matlab_reference.py`, `test_evaluate.py`, `test_gui_smoke.py`,
`test_packaging.py` and `test_run.py`.
