# Your own tracks (not committed)

Everything in this folder except this README is ignored by git (see
`.gitignore`). Put commercial recordings here that you may analyse but must not
publish, e.g. Manos Hadjidakis or Tool. Both are under copyright: Hadjidakis
until about 2064 (life + 70 years), and his heir actively refuses licences.
Analysing your own copies for research is fine; uploading them is not.

To score them like the evaluation set, add a `ground_truth.csv` here with at
least `filename` and `bpm` (and optionally a `meter` column for your notes),
then run from `code/python_implementation/`:

    python evaluate.py ../../music_files/local/ground_truth.csv

The CSV contains no audio and is ignored too, so commit a copy under another
name if you want the numbers in the thesis repository.

Good test material for the time-signature estimate:

| Track type | Meter | What to expect |
|---|---|---|
| Zeibekiko (Hadjidakis) | 9/8, counted 2+2+2+3 | the uneven last beat breaks the even-beat tracker; it follows the eighth notes or loses the grouping |
| Hasapiko | 2/4 | "2/4 or 4/4" |
| Kalamatianos | 7/8, 3+2+2 | as zeibekiko |
| Waltz | 3/4 | 3 |
| Tool - Schism | changes between 5/8, 7/8, 6/8 and more | one global tempo cannot describe it; the Beats view shows where the tracker loses lock |

## Ballroom data set (for the genre experiment)

The genre chapter uses the Ballroom data set (Gouyon et al. 2004: 698 clips of
30 s, 8 dances) with the beat and bar annotations of Krebs et al. (2013). The
audio is for research use only, so it lives here and is never committed.

1. Download `data1.tar.gz` (1.45 GB) from the MTG server, in a browser if the
   command is refused: https://mtg.upf.edu/ismir2004/contest/tempoContest/data1.tar.gz
2. Check it: `md5 -q data1.tar.gz` (macOS) or `md5sum data1.tar.gz` should
   print `2872a3e52070bc342a4510a95e2fa0b8`.
3. Unpack it here so that `music_files/local/ballroom/BallroomData/<Dance>/*.wav`
   exists, and fetch the annotations next to it:

```
mkdir -p music_files/local/ballroom && cd music_files/local/ballroom
tar -xzf ~/Downloads/data1.tar.gz
git clone --depth 1 https://github.com/CPJKU/BallroomAnnotations.git annotations
```

Then, from `code/python_implementation/`: `python genre_experiment.py ballroom`
(about 10 minutes the first time; the numbers are cached in `results/`).
