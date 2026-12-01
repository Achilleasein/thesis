# Hand-tapped beat annotations

`evaluate.py` scores beat positions (F-measure, ±70 ms) for every evaluation
track that has a file here named after the track: `hot_swing.txt` for
`hot_swing.mp3`. Tracks without one are scored on tempo only.

## Tapping a track in Audacity

1. Open the MP3 in Audacity, then **Tracks ▸ Add New ▸ Label Track**.
2. Start playback, and at every beat choose **Edit ▸ Labels ▸ Add Label at
   Playback Position**. Its keyboard shortcut is shown next to the menu item;
   use the shortcut, because clicking a menu is far too slow to keep time.
   Don't type a label name; press Enter or just keep going.
3. Tap the beat level given in `ground_truth.csv`. For example, Arroz Con Pollo
   is listed at 200 BPM, so tap 200 per minute, not 100.
4. **File ▸ Export ▸ Export Labels…** and save as `<track name>.txt` in this
   folder. The format (`start<TAB>end<TAB>label`) is the same as the
   `<name>_beats.txt` files the detector writes.

Tips:

- Practise once, then record a second pass. Taps from the first few seconds,
  before you lock in, don't matter: the evaluation skips the first 5 s.
- Fix stray taps afterwards by dragging or deleting labels while zoomed in.
  Aligning each label to the visible onset is fine and makes the data better.
- People tap a few tens of milliseconds late on average. The 70 ms window
  absorbs that, but it's another reason to tidy labels against the waveform.
- 5–6 tracks of different feel make a useful start: e.g. overcast (straight
  disco), george_street_shuffle (swing), bossa_antigua (syncopated),
  teddy_bear_waltz (6/8), heroic_age (orchestral), griphop (hip-hop).
