#!/usr/bin/env bash
# Create models/panns_mobilenetv1.onnx (the genre network) from the published
# PANNs weights. Run from the repository root:
#
#     bash tools/export_genre_model.sh
#
# Uses a throwaway virtual environment in /tmp, so PyTorch never enters the
# project's .venv. Takes a few minutes the first time (PyTorch is ~130 MB).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${TMPDIR:-/tmp}/rhythm-detector-genre-export"
mkdir -p "$WORK"

if [ ! -x "$WORK/venv/bin/python" ]; then
  python3 -m venv "$WORK/venv"
fi
# --no-cache-dir: a pip cache written by another pip version only produces
# "Cache entry deserialization failed" warnings here.
"$WORK/venv/bin/python" -m pip install --quiet --no-cache-dir --upgrade pip
"$WORK/venv/bin/python" -m pip install --quiet --no-cache-dir torch torchlibrosa onnx onnxruntime numpy certifi

# -I: isolated mode, so nothing in the current folder is imported by accident.
"$WORK/venv/bin/python" -I "$REPO/tools/export_genre_model.py" "$WORK" "$REPO/models/panns_mobilenetv1.onnx"
