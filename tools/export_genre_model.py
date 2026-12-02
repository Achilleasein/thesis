"""Build models/panns_mobilenetv1.onnx, the genre network the app ships with.

In plain words: the genre recogniser is a neural network that someone else
trained (PANNs, Kong et al. 2020) on Google's AudioSet. It was published for
PyTorch, which is far too big to ship inside the app. This script converts it,
once, to ONNX: a compact file that the small onnxruntime library can run. You
only need it to (re)create that file; the app and the tests never run it.

Run it through tools/export_genre_model.sh, which creates a throwaway Python
environment with PyTorch so that nothing heavy enters the project. It:

1. downloads the model definition (models.py, pytorch_utils.py; MIT licence)
   at a pinned commit, and the trained weights (CC BY 4.0) from Zenodo;
2. checks the weights against Zenodo's published MD5;
3. loads them as tensors only (never unpickling arbitrary objects);
4. exports to ONNX with a variable-length input, and checks that onnxruntime
   gives the same answers as PyTorch on a random input.

Usage:  python export_genre_model.py <work_dir> <output.onnx>
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

PANNS_COMMIT = "d2f4b8c18eab44737fcc0de1248ae21eb43f6aa4"
CODE_URL = f"https://raw.githubusercontent.com/qiuqiangkong/audioset_tagging_cnn/{PANNS_COMMIT}/pytorch/"
WEIGHTS_URL = "https://zenodo.org/records/3987831/files/MobileNetV1_mAP%3D0.389.pth?download=1"
WEIGHTS_MD5 = "a419303e1c88aa1b9d2ac3811563d371"
SAMPLE_RATE = 32000


def fetch(url: str, target: Path) -> Path:
    """Download once; reuse the file on later runs."""
    if not target.is_file():
        print(f"downloading {url}")
        urllib.request.urlretrieve(url, target)  # noqa: S310 (fixed https URLs)
    return target


def main() -> int:
    """Download, verify, export and check."""
    work, output = Path(sys.argv[1]), Path(sys.argv[2])
    downloads = work / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    for name in ("models.py", "pytorch_utils.py"):
        fetch(CODE_URL + name, downloads / name)
    weights = fetch(WEIGHTS_URL, downloads / "MobileNetV1.pth")
    digest = hashlib.md5(weights.read_bytes()).hexdigest()  # noqa: S324 (integrity, not security)
    if digest != WEIGHTS_MD5:
        print(f"weights checksum mismatch: {digest} != {WEIGHTS_MD5}; delete {weights} and retry")
        return 1

    # Heavy imports only now, inside the throwaway environment.
    import numpy as np  # pylint: disable=import-outside-toplevel
    import onnxruntime as ort  # pylint: disable=import-outside-toplevel,import-error
    import torch  # pylint: disable=import-outside-toplevel,import-error

    sys.path.insert(0, str(downloads))
    from models import MobileNetV1  # pylint: disable=import-outside-toplevel,import-error,no-name-in-module

    model = MobileNetV1(sample_rate=SAMPLE_RATE, window_size=1024, hop_size=320, mel_bins=64,
                        fmin=50, fmax=14000, classes_num=527)
    checkpoint = torch.load(weights, map_location="cpu", weights_only=True)
    model.load_state_dict(checkpoint["model"])
    model.eval()

    class Wrapped(torch.nn.Module):  # pylint: disable=too-few-public-methods
        """Return plain tensors (scores, embedding) instead of a dict."""

        def __init__(self, inner):
            super().__init__()
            self.inner = inner

        def forward(self, waveform):  # pylint: disable=missing-function-docstring
            result = self.inner(waveform, None)
            return result["clipwise_output"], result["embedding"]

    wrapped = Wrapped(model)
    x = torch.randn(2, SAMPLE_RATE * 10) * 0.1
    with torch.no_grad():
        reference = wrapped(x)[0].numpy()
    output.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(wrapped, (x,), str(output), input_names=["waveform"],
                      output_names=["clipwise", "embedding"],
                      dynamic_axes={"waveform": {0: "batch", 1: "samples"},
                                    "clipwise": {0: "batch"}, "embedding": {0: "batch"}},
                      opset_version=17, dynamo=False)

    session = ort.InferenceSession(str(output), providers=["CPUExecutionProvider"])
    diff = float(np.abs(session.run(None, {"waveform": x.numpy()})[0] - reference).max())
    short = session.run(None, {"waveform": np.zeros((1, SAMPLE_RATE * 3), np.float32)})[0]
    print(f"wrote {output} ({output.stat().st_size / 1e6:.1f} MB); "
          f"max difference to PyTorch {diff:.2e}; 3 s input -> {short.shape}")
    return 0 if diff < 1e-4 else 1


if __name__ == "__main__":
    sys.exit(main())
