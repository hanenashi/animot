# Animot

Animot is a tiny desktop tool that converts MP4 videos into animated WebP using ffmpeg.
No uploads. No websites. No “please wait while we monetize your impatience”.

## Features
- GUI (Tkinter): pick input/output, tweak quality/FPS/max size
- ffmpeg + libwebp conversion
- Cancel button (terminates ffmpeg)
- Optional hardware-accelerated *decode* (off/auto/cuda)
- Saves settings to animot_settings.json

## Requirements
- Python 3.8+
- ffmpeg installed OR put ffmpeg.exe next to animot.py

## Run (GUI)
python animot.py

## Run (CLI)
python animot.py input.mp4 output.webp --quality 80 --fps 24 --max-size 800

Useful flags:
--quality   0..100 (higher = better quality, bigger file)
--fps       1..60  (lower = smaller file)
--max-size  max width/height (px)
--loop      0 = infinite loop
--compression 0..6 (higher = smaller but slower)
--hwaccel   off|auto|cuda (decode only)
--ffmpeg    path to ffmpeg executable

## NVIDIA / CUDA note
Animot outputs animated WebP via libwebp, which is a CPU encoder.
HW acceleration can help decoding (and sometimes filtering) but the final WebP encode stays CPU.

## License
MIT (recommended). See LICENSE.

## Changelog
See CHANGELOG.md
