# Genre model

`panns_mobilenetv1.onnx` is the neural network behind the app's genre
estimate (`code/python_implementation/genre_module.py`).

- **What it is:** PANNs MobileNetV1, an audio tagging network trained on
  Google's AudioSet (about 2 million 10-second YouTube clips, 527 sound
  classes, about 50 of which are music genres). Kong, Q., Cao, Y., Iqbal, T.,
  Wang, Y., Wang, W., & Plumbley, M. D. (2020). PANNs: Large-scale pretrained
  audio neural networks for audio pattern recognition. *IEEE/ACM Transactions
  on Audio, Speech, and Language Processing*, 28, 2880–2894.
- **Licences:** the model code is MIT
  ([qiuqiangkong/audioset_tagging_cnn](https://github.com/qiuqiangkong/audioset_tagging_cnn));
  the trained weights are CC BY 4.0 ([Zenodo record 3987831](https://zenodo.org/records/3987831)).
  Both allow redistribution with attribution, which this file provides.
- **Input:** mono audio at 32 kHz, any length (the app uses three 10 s windows).
  **Outputs:** `clipwise`, 527 scores in 0–1 (one per AudioSet class; several
  can be high at once), and `embedding`, 1024 numbers summarising the sound,
  used by the genre experiment.

## Re-creating the file

The file is converted from the published PyTorch weights, once:

```
bash tools/export_genre_model.sh
```

This builds a throwaway environment with PyTorch in `/tmp`, downloads the model
code at a pinned commit and the weights (checked against Zenodo's MD5), loads
them as tensors only, exports to ONNX and checks the ONNX output against
PyTorch. See `tools/export_genre_model.py`.

Without the file, the app works as before and simply shows no genre.
