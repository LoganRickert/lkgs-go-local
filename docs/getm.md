# GETM Downloads

The Go does not play a URL by itself. `GETM` tells it to download one file and save it under `/LKG` using the URL's basename.

```json
{"cmd":"GETMhttp://10.0.0.20:8000/media/display_qs11x6a0.56.jpg","rid":7}
```

The four letters `GETM` and the URL are one command string. There is no separate argument.

## URL Rules

- `http` or `https` only.
- The path must end in a single filename, such as `slot_001_qs11x6a0.56.jpg`, `display_video_01_qs11x6a0.56.mp4`, or a `.json` sidecar. For a still image, the `_qs11x6` marker is what makes the player weave the file. An mp4 is played as its own pixels.
- No query string and no fragment. The device keeps those characters in the saved name.
- The computer that serves the file must be reachable from the Go. That address is the advertise address, which is often not `127.0.0.1` and not a Docker bridge address.

## Timing

`GETM` returns `ack` 0 before the download finishes. Wait until the Go actually requests the URL. When the file has been saved, the player restarts. The panel goes dark and shows a loading screen. That restart is the sign the file landed.

Wait at least 15 seconds after each download, and longer if the command port is still down. Then send the next URL. Sending the deck before the image exists leaves that card out of the show.

A failed download does not delete the previous file with the same name. A later successful `GETM` of the same basename replaces the finished file.

## There Is No Delete

Nothing in this protocol removes a file from `/LKG`. Reusing a name (`slot_001_qs11x6a0.56.jpg`) overwrites that slot. A unique name such as a UUID stays on the device until something else is downloaded onto the same name. Those names also fill the device, because nothing deletes them.

## Publish Order

1. Image and video files that are missing, or whose rendered quilt is newer than the last send. Saving a video does not replace that quilt.
2. `server.deck`
3. A 1 second black video for each leftover `display_video` mp4 this server left on the device and that is not in the new send. Photo files are not replaced. A unique video filename is not replaced either.

`currentlyPlaying.json` is not part of that order. Sync currentlyPlaying on the device page uploads that file by itself. Sync Capture uploads a `server.deck` that points at `capture.jpg`. It does not upload `capture.jpg` or `currentlyPlaying.json`.

Sync Photo, Play Playlist, and Sync Playlist do not upload a quilt sidecar. The quilt image stores the leftmost view in the bottom-left tile, which is what the player uses when `invertViews` stays false. The filename still ends in `_qs11x6a0.56`. When Unique Name on Device is off, Sync Photo publishes the quilt as `display_qs11x6a0.56.jpg` (or `.png` with the same marker). On a video, Sync Photo publishes that same still from the current frame. Sync Video publishes `display_video_qs11x6a0.56.mp4`. When Unique Name on Device is on, both send that item's unique filename instead. The name still ends in `_qs11x6a0.56`, and the next send of that item reuses it. The still uses `.jpg` and the video uses `.mp4` on the same unique stem. That name is not `slot_001`, so a sidecar left beside the old slot file does not apply. The deck card path is the file name. A photo card is Graphic. A video card is AudioVideo. A solo display uses HardCut and a blend of 0. Saving a photo that is on the display, or in the playlist already playing, sends only that new file. It does not send `server.deck` or `currentlyPlaying.json`. Sync Playlist on the editor sends `server.deck` and does not send `currentlyPlaying.json`. Play Playlist names photos `display_001_qs11x6a0.56.jpg`, then `display_002`, and so on in playlist order. Videos in that list are named `display_video_01_qs11x6a0.56.mp4`, then `display_video_02`, on their own count. It uploads a file only when that rendered quilt is newer than the last successful send. Saving a video does not render it, so Play does not upload that video again. It uploads `server.deck` when the order, hold time, or transitions changed. Sync Playlist uploads the display_ files and the deck again. A unique filename that is already on the Go stays there. Neither uploads `currentlyPlaying.json`. Sync currentlyPlaying on the device page uploads that file alone. After those, a leftover `display_video` mp4 from an earlier send by this server is replaced with a 1 second black video. An older `slot_` name on the photo is not used.

The editor keeps the send open until this server has streamed every byte of the file. Until then it shows the percent sent and about how long is left. Refreshing the editor keeps that bar while the download is still running. Ack 0 on GETM only means the Go accepted the command.

Nothing deletes a file already on the Go. `slot_001_qs11x6a0.56.jpg` and its `.json` can stay there. They are not the file Sync Photo writes.

Sync Photo and Sync Video do not send a sidecar. When Unique Name on Device is on, they send the unique filename. Play Playlist and Sync Playlist do not send a sidecar either. An item with Unique Name on Device uses that filename in the deck. Play skips the upload when that rendered file is already on the Go. Saving a video does not count as a new render. Sync uploads the display_ files again. A unique filename that is already on the Go stays there. Items without a unique name keep the `display_` names. A request to `/api/photos/{id}/sync` still sends that photo's own filename, from Unique Name on Device or from the next free `slot_` name, plus the matching `.json` sidecar when one exists. The editor does not call that request.

`currentlyPlaying.json` points at `/LKG/server.deck`. That pin stops the player from adding every other file in `/LKG` to the show. After this file is saved, the Go stops the display service and starts it again. The panel goes dark for that restart. It is not another download.

If a cloud playlist is still assigned to the Go, the device can write its own `currentlyPlaying.json` back over yours. Remove that assignment in the official app before relying on a local deck.
