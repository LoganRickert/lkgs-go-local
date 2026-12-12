# LKGS Local

LKGS Local lets you show your own photos and videos on a Looking Glass Go without a cloud account. From a browser on your phone or computer, you can adjust the depth of a photo, render a clip, send it to the display, or put together a playlist.

It is designed to work with any stock Go running firmware v1.1.0.

In the official iPhone or Android app, make sure the Go has no synced playlists. You may need to delete all of your playlists so that none of them remain synced.

If you ever get yourself into a pickle (where it's not wanting to show the image and getting stuck), I've found that adding a playlist back in the official app and syncing the playlist in the app gets it back to a known state. Upload an image using this server while it's still synced to that playlist, then delete that synced playlist and reboot and it should be fixed.

![Home. Devices, playlists, and recent uploads.](screenshots/lkgs-home-page.jpg)

## Run it with Docker

On a Linux computer (`linux/amd64`) on the same network as your Go, pick a directory for your library and run the published image. Nothing else from this repository is required.

```bash
mkdir -p data
docker run --rm --name lkgs-local --network host \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" \
  ghcr.io/loganrickert/lkgs-go-local:main
```

Docker downloads the image the first time. Open [localhost:8000](http://localhost:8000) on that computer. From your phone, use the computer's LAN address instead. For example, if its address is `192.168.1.20`, open `http://192.168.1.20:8000`.

Press Ctrl+C to stop it. Your photos, playlists, settings, and downloaded models stay in `./data`. Run the same command next time.

The `main` tag follows the main branch. For a particular release, replace `main` with the version number. The Git tag `v1.2.3` produces the image tag `1.2.3`. The [deployment notes](docs/deployment.md) list the other tags.

That image is for photos. Video needs ffmpeg, which is a second image with the same library and the same port. Stop the photo container before starting it, because both use the name `lkgs-local`.

```bash
docker run --rm --name lkgs-local --network host \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" \
  ghcr.io/loganrickert/lkgs-go-local:main-ffmpeg
```

Depth estimation in those two images runs on the CPU. A third image, `main-ffmpeg-gpu`, runs depth and quilt weaving on the GPU and decodes video there. The file sent to the Go is still encoded with x264. It needs an NVIDIA driver and the NVIDIA container toolkit on the host. Stop the other container first. Both still use the name `lkgs-local`.

```bash
docker run --rm --name lkgs-local --network host --gpus all \
  --env NVIDIA_DRIVER_CAPABILITIES=compute,utility,video \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" \
  ghcr.io/loganrickert/lkgs-go-local:main-ffmpeg-gpu
```

## Advanced running with Docker

To build the image from a checkout instead of pulling it, clone [the repository](https://github.com/LoganRickert/lkgs-go-local) and run the start script:

```bash
git clone https://github.com/LoganRickert/lkgs-go-local
cd lkgs-go-local
./start-docker.sh
```

The script builds an image named `lkgs-local` and runs it in the foreground. Press Ctrl+C to stop it. The library stays in `./data`, which Git ignores. `./start-docker.sh ffmpeg` builds the image with ffmpeg instead. That is the one that can render video. `./start-docker.sh ffmpeg-gpu` builds `lkgs-local-ffmpeg-gpu` and passes the GPU through. Depth, quilt weaving, and video decode use the GPU. The file sent to the Go is encoded with x264.

## Show your first photo

1. On **Home**, look for your Go under **Devices**. If it isn't listed, choose **Scan Now**, or enter the Go's IP address and choose **Add Device**.
2. On **Upload**, drop a photo into the page, paste one, or choose a file. The server estimates depth and turns the photo into a *quilt*: 66 views of the same scene packed into one image. The first photo takes longer because the server downloads the depth model. After that, it reuses the copy in `data/models/`.
3. Open the photo from **Library**. Drag the preview to frame the shot. Use **Focus** to pick what sits at the surface of the glass, and **Depth** to change how far the foreground and background appear to stretch apart.
4. Choose **Save** and let the quilt finish rendering. Select your Go and choose **Sync Photo**. The screen may go dark briefly while the player loads the file.

![Upload. Drop photos, add them to a playlist, or upload a finished quilt.](screenshots/lkgs-uploads.jpg)

![Library. Search, tag, and sort the photos on this computer.](screenshots/lkgs-library.jpg)

If you already have a quilt, use **Upload Quilt** instead of the photo drop area. It accepts a JPEG or PNG and an optional JSON sidecar, and skips depth estimation.

If the picture is already woven for the panel, use **Upload Weaved File**. It accepts one or more JPEG or PNG files. The library keeps each upload as it is. Sync sends that picture with the picture size in the filename, such as `display_1440x2560.png` or `display_1440x2560.jpg`, and no `_qs` marker. A JPEG upload is sent as a JPEG.

### Videos

Drop an MP4, M4V, MKV, or MOV on **Upload**. Photos in the same drop go first. A dialog asks which part of the video to keep. The server stores that clip and estimates depth for the first frame, so the editor can show focus and depth before the rest of the clip is rendered. In the editor, changing **Start** moves the preview to that second. **Frame** counts from 0 using the video frame rate in **Settings**, and a number past **End** stops there. At 24 fps, an End of 60 seconds stops at frame 1440.

Choose **Save** to store the settings and the first frame height map. Choose **Render**, on the row under Save, to build the video that is sent to the Go. One video renders at a time. The status line shows the frame and how long is left. A second video waits. **Cancel Render** stops the one that is running or waiting. **Download Quilt** stays off while that render is running. If a new render is only waiting, download saves the last finished video as an MP4.

**Save**, **Sync Photo**, and **Display Photo** are the first row. **Render**, **Sync Video**, and **Display Video** are the next row. Sync Photo and Display Photo use the current frame. Sync Video sends the mp4. Display Video puts that video on the device. Pick the Go under those rows. **Video Size**, under the downloads, is the finished file. A playlist can mix photos and videos. See the [playlist notes](docs/playlists.md).

Video needs the ffmpeg image above. On the photo image, upload tells you that and still accepts the photos in the drop.

### Editing photos

The editor shows the crop you'll see on the Go, not the whole sheet of views. Switch to **3D View** to preview the depth. **Show Focus** highlights the parts of the shot at your chosen focus; the highlight won't appear on the display.

![Framing. Crop the photo, set focus and depth, and display it.](screenshots/lkgs-edit-framing.jpg)

![3D view. The same crop as a depth relief, with focus highlighted.](screenshots/lkgs-edit-edit-3D.jpg)

You can also adjust the color or add text and boxes. For example, to tuck a caption behind someone in the foreground, add a text layer and set its depth behind the person. Depth 1 keeps the layer in front of the photo. See the [editor guide](docs/editor.md) for the layer controls and the difference between displaying a photo and syncing a copy to the Go.

![A text layer, with rotation, opacity, and depth.](screenshots/lkgs-edit-edit-layers.jpg)

New photos start at a depth of 75. New videos start at 40. Change **Default Photo Depth** or **Default Video Depth** in **Settings** if you want a different starting point. It won't change photos or videos you've already edited. The default output is a 4k JPEG at quality 70; you can also choose a smaller quilt or save as PNG.

### Playlists

For a batch of new photos, pick a playlist under **Add Uploads To** before dropping the files. **New Playlist** lets you name one on the spot. The app creates it once at least one upload succeeds. Files upload individually, so a failed upload doesn't hold up the rest. The default limit is 512 MB per file.

![Playlists. Saved lists, with New Playlist and Import Playlist.](screenshots/lkgs-playlists.jpg)

For photos already in your library, open **Playlists**, choose **New Playlist**, then **Add Photos**. Drag the photos into the order you want. Pick your Go at the top of the playlist and choose **Play Playlist**. This sends only what's changed. Use **Sync Playlist** to resend the playlist. A file with a unique name that is already on the Go stays there. You can also play a playlist from the device page. **Play Playlist**, **Play Shuffle**, and **Sync Playlist** stay on the page until that send finishes. Refreshing the playlist keeps the status while the job is still running. The **Queue** on **Home** shows the same job.

To move a playlist to another computer, choose **Download with Photos**, then **Import Playlist** on the other computer. **Download Playlist** saves a smaller JSON file for when the matching photos are already in the destination library. See the [playlist file format](docs/import-format.md) for what each export includes.

A video in a playlist plays for the length of the rendered file. Photos and videos are named separately on the Go. The [playlist notes](docs/playlists.md) cover those names, the video storage limit, and what happens to an older video file left on the device.

### If the Go isn't showing your photos

- **It doesn't appear on Home:** The Go and the server need to be on the same LAN for discovery. The Docker commands above use host networking so discovery broadcasts can reach the Go. If broadcasts are blocked, add the Go by IP.
- **It's listed, but the photo never appears:** The Go downloads the quilt from the server. Under **Settings**, set **Advertise Address** to the *computer's* LAN address, not the Go's address or `localhost`, and choose **Save Settings**.
- **An old playlist comes back:** Check the official Looking Glass app for a cloud playlist still assigned to the Go. Remove that assignment if you want the local playlist to stay active.

Use the app on a trusted network. You can set a passphrase in **Settings**, but the Go's command port has no login, and the Go needs to download files from `/media/` without a password.

**Video Resolution**, **Video CRF**, **Video Frame Rate**, and **Video Storage** are on that page too. Resolution defaults to 2k, CRF to 23, and frame rate to 24. Video Storage defaults to 10 GB and cannot be set below 1 GB. It caps one uploaded video and the rendered videos in one playlist. Photo uploads stay at 512 MB.

![Settings. Resolution, the address the Go downloads from, and the passphrase.](screenshots/lkgs-settings.jpg)

## Development

For local development, use Python 3.11, Node.js 22, and pnpm 10. Start the FastAPI server from the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -e "server[dev]"
.venv/bin/uvicorn app.main:app --app-dir server --reload --port 8000
```

In a second terminal, start the React client:

```bash
cd client
pnpm install --frozen-lockfile
pnpm dev
```

Open [localhost:5173](http://localhost:5173). Vite reloads your UI changes and forwards `/api` and `/media` requests to port 8000. If you're also using Docker with this checkout, set `LKGS_DATA_DIR` to a separate directory for development so the two servers don't share a library.

You don't need the depth model to work on the UI or run the tests. Video rendering needs `ffmpeg` and `ffprobe` on `PATH`. `LKGS_FFMPEG` and `LKGS_FFPROBE` can name other binaries. Tests that encode a clip are skipped when ffmpeg is missing. To process new photos outside Docker, install the depth dependencies in the same virtual environment from the repository root:

```bash
./scripts/install-depth.sh
```

That installs the CPU build of PyTorch. On a machine with an NVIDIA GPU and driver 570 or newer, install the CUDA build instead:

```bash
./scripts/install-depth.sh gpu
```

UI pages live in [`client/src/pages`](client/src/pages). On the server, [`routers`](server/app/routers) defines the HTTP endpoints; [`services`](server/app/services) handles depth estimation, quilt rendering, video encoding, and transfers to the Go. If you're changing what appears on the display, start with the notes on [quilt layout](docs/quilts.md) and [playlist playback](docs/playlists.md). For networking changes, see [discovery and commands](docs/protocol.md) and [how the Go downloads a file](docs/getm.md).

Run these checks from the repository root:

```bash
.venv/bin/python -m pytest server/tests
(cd client && pnpm build)
```

The server tests use a temporary library and don't contact your Go. The client build checks TypeScript and writes the production site to `client/dist/`.

## License

[MIT License](LICENSE). Copyright 2026 Logan Rickert.
