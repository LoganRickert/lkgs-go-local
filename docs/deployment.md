# Running LKGS Local

The container is the server. Uvicorn serves the API, the installed web app, and the files the Go downloads. There is no nginx process in the image, and the app does not depend on a reverse proxy.

## Docker

```text
./start-docker.sh
```

That builds `lkgs-local` and runs it with host networking. The process inside the image is uid 10001. The start script passes your user id instead, so `./data` stays writable by you. If that id has no login name in the image, the container sets one before the server starts, because Torch looks up a name when it opens its cache. The SQLite database, the library, the publish folder, and downloaded depth models stay in that directory. Git ignores it.

`./start-docker.sh ffmpeg` builds the ffmpeg image instead and runs that. The photo image has no ffmpeg, so video upload is refused. Both commands use the container name `lkgs-local`. Stop one before starting the other.

`./start-docker.sh ffmpeg-gpu` builds `lkgs-local-ffmpeg-gpu`. Depth Anything, RAFT, and quilt weaving run on the GPU, and video is decoded there. The file sent to the Go is encoded with x264. The host needs an NVIDIA driver and the NVIDIA container toolkit. The published tag is `main-ffmpeg-gpu`.

Open `http://<this-computer>:8000`.

`--network host` matters for discovery. The server sends one UDP broadcast to port 8059. Docker bridge networking often drops broadcasts, so the device list stays empty. You can still add a device by its IP. The server then opens TCP port 9001 on that address only.

## Published Image

Pushes to `main` and version tags publish `ghcr.io/<owner>/lkgs-go-local` for `linux/amd64`. Pull requests build the image and do not push it.

- `main` tracks the default branch. `main-ffmpeg` is that build with ffmpeg. `main-ffmpeg-gpu` is the ffmpeg build with CUDA.
- `sha-<commit>` is that exact build. `sha-<commit>-ffmpeg` is the ffmpeg image. `sha-<commit>-ffmpeg-gpu` is the GPU image.
- A tag `v1.2.3` also publishes `1.2.3`, `1.2`, `1`, and `latest`, and the same names with `-ffmpeg` and `-ffmpeg-gpu`.
- A pre-release tag such as `v1.2.3-rc.1` publishes `1.2.3-rc.1` and does not move `latest`. The ffmpeg image is `1.2.3-rc.1-ffmpeg`. The GPU image is `1.2.3-rc.1-ffmpeg-gpu`.

## Advertise Address

`GETM` gives the Go a URL on this computer. Set **Advertise Address** in Settings to the LAN address the Go can route to. If it is blank, the server uses the address it would use to reach that Go. `127.0.0.1` will not work: the Go cannot download from the server's loopback.

## Upload Limit

Each photo is one request. A drop of many photos is that many requests, and the limit applies to each file. The default is 512 MB. The smallest allowed limit is 1 MB. Over the limit, that request returns HTTP 413 and the app continues with the remaining files. Uvicorn does not apply a 1 MB body cap. You do not set `client_max_body_size` for this server.

A video is a different limit, Video Storage. The default is 10 GB and the smallest value is 1 GB. It caps one source file and the sum of rendered videos in one playlist. The file is uploaded in chunks of about 8 MB. One chunk cannot be larger than 16 MB. Accepted types are MP4, M4V, MKV, and MOV. Photos in the same drop are uploaded first.

## Settings

Photo resolution is 4k, 3k, 2k, or 1k. The default is 4k. Format is JPEG or PNG. JPEG quality is 1 to 100, and the default is 70. Depth Model Photos and Depth Model Videos are each Depth Anything V2 Small, Base, or Large, or GoDepthV2 or GoDepthV2m. A video or side by side item can pick a different model in the editor. With no choice saved, it uses the matching default. GoDepthV2 and GoDepthV2m need `LKGS_GODEPTH_DIR` pointing at a GoDepthV2 checkout that contains `src/godepthv2` and `weights/godepth-v2.pt` or `weights/godepth-v2m.pt`. Default Photo Depth is the depth scale a photo receives when its depth map is ready. Default Video Depth is the same for a video's first frame. Each runs from 0 to 200. Photos start at 75 and videos start at 40. Default Photo Depth Ease and Default Video Depth Ease are the Depth Ease a new item starts with, from 0 to 1. Both start at 0, which leaves the depth linear. Items that already have a depth stay as they are. Default Unique Name on Device starts off. A new photo or video uses that choice. Items already in the library stay as they are. Discovery runs every 300 seconds by default, and the interval cannot be shorter than 30 seconds. Advertise Address, the upload limit, and the passphrase are on the same page.

Video Resolution uses the same 4k, 3k, 2k, and 1k quilt sizes, and it defaults to 2k. That size is the sheet each frame is built from. The file sent to the Go is the woven 1440 by 2304 picture in [quilts.md](quilts.md). Video CRF runs from 0 to 51 and defaults to 23. Video Frame Rate runs from 1 to 60 and defaults to 24. Video Storage is described above.

## Depth Models

The first depth job downloads Depth Anything V2 into `/data/models`. The default image and the ffmpeg image run Depth Anything V2 Small on CPU. The `main-ffmpeg-gpu` image runs it on the GPU when the container is started with `--gpus all`. Base and Large are in Depth Model Photos and Depth Model Videos. GoDepthV2 and GoDepthV2m are in those same menus. They load `weights/godepth-v2.pt` or `weights/godepth-v2m.pt` from `LKGS_GODEPTH_DIR` and do not download a model. A missing checkout or checkpoint fails that depth job. Depth, quilt, and video renders share one worker, so a batch of photos waits in that line. Sending to a device is a second worker. A display, a sync, or a playlist publish does not wait for a render, and a render does not wait for a send. Changing the model takes effect on the next render. When the depth map is ready, that same job renders the first quilt with the defaults: fit to screen, the estimated focus, and Default Photo Depth. A video's first frame uses Default Video Depth instead. Saving the photo later replaces that quilt.

The home page lists both queues. Pause Renders, under the Queue heading, holds depth, quilt, and video jobs. They stay queued, including after a restart, until Resume Renders. A render that already started keeps going until it finishes or the server stops. Sends keep running. Cancel stops a job that is still waiting. A running video or send stops too. A depth or quilt that has already started finishes that step.

A video's first frame is that same depth job. Save is what renders the rest of the clip. Only one video render runs at a time. A second video waits. A photo can run between frames, and the video then continues ahead of any video that was queued later. A send keeps going on the device worker while that render continues. `ffmpeg` and `ffprobe` come from `PATH`. `LKGS_FFMPEG` and `LKGS_FFPROBE` can point at other binaries.

## Local Development

```text
python3 -m venv .venv
.venv/bin/pip install -e "server[dev]"
.venv/bin/uvicorn app.main:app --app-dir server --reload --port 8000

cd client
pnpm install
pnpm dev
```

`./scripts/install-depth.sh` installs CPU depth estimation outside Docker. `./scripts/install-depth.sh gpu` installs the CUDA build instead. Without either, depth jobs fail and the rest of the app still runs.

## Passphrase

A passphrase is off by default. When it is set, the API requires it. The `/media/<filename>` URLs stay open because the Go cannot send a passphrase. Keep the server on a trusted network, the same way the Go's own command port is open.
