# Running LKGS Local

The container is the server. Uvicorn serves the API, the installed web app, and the files the Go downloads. There is no nginx process in the image, and the app does not depend on a reverse proxy.

## Docker

```text
./start-docker.sh
```

That builds `lkgs-local` and runs it with host networking. The process inside the image is uid 10001. The start script passes your user id instead, so `./data` stays writable by you. The SQLite database, the library, the publish folder, and downloaded depth models stay in that directory. Git ignores it.

Open `http://<this-computer>:8000`.

`--network host` matters for discovery. The server sends one UDP broadcast to port 8059. Docker bridge networking often drops broadcasts, so the device list stays empty. You can still add a device by its IP. The server then opens TCP port 9001 on that address only.

## Published Image

Pushes to `main` and version tags publish `ghcr.io/<owner>/lkgs-go-local` for `linux/amd64`. Pull requests build the image and do not push it.

- `main` tracks the default branch.
- `sha-<commit>` is that exact build.
- A tag `v1.2.3` also publishes `1.2.3`, `1.2`, `1`, and `latest`.
- A pre-release tag such as `v1.2.3-rc.1` publishes `1.2.3-rc.1` and does not move `latest`.

## Advertise Address

`GETM` gives the Go a URL on this computer. Set **Advertise Address** in Settings to the LAN address the Go can route to. If it is blank, the server uses the address it would use to reach that Go. `127.0.0.1` will not work: the Go cannot download from the server's loopback.

## Upload Limit

Each photo is one request. A drop of many photos is that many requests, and the limit applies to each file. The default is 512 MB. The smallest allowed limit is 1 MB. Over the limit, that request returns HTTP 413 and the app continues with the remaining files. Uvicorn does not apply a 1 MB body cap. You do not set `client_max_body_size` for this server.

## Settings

Resolution is 4k, 3k, 2k, or 1k. The default is 4k. Format is JPEG or PNG. JPEG quality is 1 to 100, and the default is 70. The depth model is Small, Base, or Large. Default Depth is the depth scale a photo receives when its depth map is ready. It runs from 0 to 200, and it starts at 75. Photos that already have a depth stay as they are. Discovery runs every 300 seconds by default, and the interval cannot be shorter than 30 seconds. Advertise Address, the upload limit, and the passphrase are on the same page.

## Depth Models

The first depth job downloads Depth Anything V2 into `/data/models`. The default is the Small model on CPU. Base and Large are in Settings. One worker runs one job at a time, so a batch of uploads waits in line. Changing the model takes effect on the next job. When the depth map is ready, that same job renders the first quilt with the defaults: fit to screen, the estimated focus, and Default Depth. Saving the photo later replaces that quilt.

## Local Development

```text
python3 -m venv .venv
.venv/bin/pip install -e "server[dev]"
.venv/bin/uvicorn app.main:app --app-dir server --reload --port 8000

cd client
pnpm install
pnpm dev
```

Install `server[depth]` when you want real depth estimation outside Docker. Without it, depth jobs fail and the rest of the app still runs.

## Passphrase

A passphrase is off by default. When it is set, the API requires it. The `/media/<filename>` URLs stay open because the Go cannot send a passphrase. Keep the server on a trusted network, the same way the Go's own command port is open.
