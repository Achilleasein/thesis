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
