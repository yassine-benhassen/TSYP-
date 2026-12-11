#!/usr/bin/env bash
# Raspberry Pi 4 setup (Raspberry Pi OS 64-bit: Bookworm or Trixie).
#   cd ~/tsyp-vts && bash scripts/install_pi.sh
#
# Why MediaPipe 0.10.18 + Python 3.12:
#   MediaPipe >= 1.0 is compiled with the ARM "AES" CPU extension. The Pi 4's
#   Cortex-A72 does not have it -> "Illegal instruction" crash. 0.10.18 is the
#   newest version with a real aarch64 build, and it only exists for Python
#   <= 3.12, so we create a Python 3.12 environment with `uv`. The camera is then
#   read through `rpicam-vid` (source "rpicam"), which works with any Python.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "$(uname -m)" != "aarch64" ]; then
  echo "This needs the 64-bit OS (uname -m = aarch64). MediaPipe has no 32-bit build." >&2
  exit 1
fi

sudo apt update
sudo apt install -y python3-venv rpicam-apps libgl1 curl unzip

# uv: installs Python 3.12 next to the system Python (system Python is not touched)
python3 -m venv .venv-tools
.venv-tools/bin/pip install -q uv
UV=.venv-tools/bin/uv
rm -rf .venv
$UV venv --python 3.12 .venv
$UV pip install --python .venv/bin/python --no-deps mediapipe==0.10.18
$UV pip install --python .venv/bin/python "numpy<2" "opencv-contrib-python<4.11" absl-py attrs \
    flatbuffers "protobuf>=4.25.3,<5" sounddevice matplotlib pyyaml pytest

mkdir -p models
for m in face_landmarker hand_landmarker; do
  [ -f "models/$m.task" ] || curl -fL -o "models/$m.task" \
    "https://storage.googleapis.com/mediapipe-models/$m/$m/float16/latest/$m.task"
done

.venv/bin/python -c "import mediapipe; print('mediapipe', mediapipe.__version__, 'OK')"
echo
echo "Camera test : rpicam-hello --list-cameras"
echo "Run         : bash scripts/run_pi.sh --recalibrate   (then open http://<pi-ip>:8080)"
echo "Upside-down image? set camera.rotate: 180 in config.yaml"
