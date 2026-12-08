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

1. Image and video files that are missing or whose settings changed.
2. `server.deck`
3. `currentlyPlaying.json`
4. A 1 second black video for each leftover `display_video` mp4 this server left on the device and that is not in the new send. Photo files are not replaced.

Sync Photo, Play Playlist, and Sync Playlist do not upload a quilt sidecar. The quilt image stores the leftmost view in the bottom-left tile, which is what the player uses when `invertViews` stays false. The filename still ends in `_qs11x6a0.56`. Sync Photo publishes the quilt as `display_qs11x6a0.56.jpg` (or `.png` with the same marker). On a video, Sync Photo publishes that same still from the current frame. Sync Video publishes `display_video_qs11x6a0.56.mp4`. That name is not `slot_001`, so a sidecar left beside the old slot file does not apply. The deck card path is the file name. A photo card is Graphic. A video card is AudioVideo. A solo display uses HardCut and a blend of 0. Saving a photo that is on the display, or in the playlist already playing, sends only that new file. It does not send `server.deck` or `currentlyPlaying.json`. Sync Display also sends `server.deck` and `currentlyPlaying.json`. Play Playlist names photos `display_001_qs11x6a0.56.jpg`, then `display_002`, and so on in playlist order. Videos in that list are named `display_video_01_qs11x6a0.56.mp4`, then `display_video_02`, on their own count. It uploads a file only when that item changed since the last successful send. It uploads `server.deck` when the order, hold time, or transitions changed. It uploads `currentlyPlaying.json` only when the Go is not already showing that playlist. Sync Playlist uploads the files, the deck, and `currentlyPlaying.json` again. After those, a leftover `display_video` mp4 from an earlier send by this server is replaced with a 1 second black video. An older `slot_` name on the photo is not used.

Nothing deletes a file already on the Go. `slot_001_qs11x6a0.56.jpg` and its `.json` can stay there. They are not the file Sync Photo writes.

Sync Photo and Sync Video do not send a sidecar. Play Playlist and Sync Playlist do not send one either. A request to `/api/photos/{id}/sync` still sends that photo's own filename, from Unique Name on Device or from the next free `slot_` name, plus the matching `.json` sidecar when one exists. The editor does not call that request.

`currentlyPlaying.json` points at `/LKG/server.deck`. That pin stops the player from adding every other file in `/LKG` to the show. After this file is saved, the Go stops the display service and starts it again. The panel goes dark for that restart. It is not another download.

If a cloud playlist is still assigned to the Go, the device can write its own `currentlyPlaying.json` back over yours. Remove that assignment in the official app before relying on a local deck.
