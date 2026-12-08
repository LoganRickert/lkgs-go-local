# LKGS Local server

Python package for the self-hosted Looking Glass Go app. Run instructions and the device protocol live in the repository `docs/` directory. Photos run in the default image. Video rendering needs ffmpeg and ffprobe, which the `ffmpeg` image includes. `ffmpeg-gpu` is that image with CUDA depth, GPU quilt weaving, and GPU video decode. The file sent to the Go is encoded with x264. See `docs/deployment.md`.
