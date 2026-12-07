# GETM Downloads

The Go does not play a URL by itself. `GETM` tells it to download one file and save it under `/LKG` using the URL's basename.

```json
{"cmd":"GETMhttp://10.0.0.20:8000/media/display_qs11x6a0.56.jpg","rid":7}
```

The four letters `GETM` and the URL are one command string. There is no separate argument.

## URL Rules

- `http` or `https` only.
- The path must end in a single filename, such as `slot_001_qs11x6a0.56.jpg` or `slot_001_qs11x6a0.56.jpg.json`. The `_qs11x6` marker is what makes the player weave the file.
- No query string and no fragment. The device keeps those characters in the saved name.
- The computer that serves the file must be reachable from the Go. That address is the advertise address, which is often not `127.0.0.1` and not a Docker bridge address.

## Timing

`GETM` returns `ack` 0 before the download finishes. Wait until the Go actually requests the URL. When the file has been saved, the player restarts. The panel goes dark and shows a loading screen. That restart is the sign the file landed.

Wait at least 15 seconds after each download, and longer if the command port is still down. Then send the next URL. Sending the deck before the image exists leaves that card out of the show.

A failed download does not delete the previous file with the same name. A later successful `GETM` of the same basename replaces the finished file.

## There Is No Delete

Nothing in this protocol removes a file from `/LKG`. Reusing a name (`slot_001_qs11x6a0.56.jpg`) overwrites that slot. A unique name such as a UUID stays on the device until something else is downloaded onto the same name. Sync Photo uses that name so a later sync overwrites one file. Those names also fill the device, because nothing deletes them.

## Publish Order

1. Image files that are missing or whose settings changed.
2. `server.deck`
3. `currentlyPlaying.json`

Display Photo, Play Playlist, and Sync Playlist do not upload a quilt sidecar. The quilt image stores the leftmost view in the bottom-left tile, which is what the player uses when `invertViews` stays false. The filename still ends in `_qs11x6a0.56`. Display Photo publishes the quilt as `display_qs11x6a0.56.jpg` (or `.png` with the same marker). That name is not `slot_001`, so a sidecar left beside the old slot file does not apply. The deck card path is the image name, one Graphic card, HardCut, and a blend of 0. Saving a photo that is on the display, or in the playlist already playing, sends only that new image. It does not send `server.deck` or `currentlyPlaying.json`. Sync Display also sends `server.deck` and `currentlyPlaying.json`. Play Playlist names the images `display_001_qs11x6a0.56.jpg`, then `display_002`, and so on in playlist order. It uploads an image only when that photo changed since the last successful send. It uploads `server.deck` when the order, hold time, or transitions changed. It uploads `currentlyPlaying.json` only when the Go is not already showing that playlist. Sync Playlist uploads the images, the deck, and `currentlyPlaying.json` again. An older `slot_` name on the photo is not used.

Nothing deletes a file already on the Go. `slot_001_qs11x6a0.56.jpg` and its `.json` can stay there. They are not the file Display Photo writes.

Sync Photo sends that photo's own filename, from Unique Name on Device or from the next free `slot_` name, and it sends the matching `.json` sidecar when one exists. It does not send `server.deck` or `currentlyPlaying.json`. Display Photo, Play Playlist, and Sync Playlist do not send a sidecar.

`currentlyPlaying.json` points at `/LKG/server.deck`. That pin stops the player from adding every other file in `/LKG` to the show. After this file is saved, the Go stops the display service and starts it again. The panel goes dark for that restart. It is not another download.

If a cloud playlist is still assigned to the Go, the device can write its own `currentlyPlaying.json` back over yours. Remove that assignment in the official app before relying on a local deck.
