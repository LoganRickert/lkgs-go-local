# Playlists

The player loads one deck. This server writes that deck to `/LKG/server.deck`. Sync currentlyPlaying on the device page pins it with `/LKG/currentlyPlaying.json`. Sync Capture on the device page uploads a `server.deck` whose only card is `capture.jpg`. That send does not upload `capture.jpg` or `currentlyPlaying.json`. Play, Sync, and the editor buttons do not upload that pin.

## Toolkit

`currentlyPlaying.json`:

```json
{
  "model": "toolkit",
  "schema": "0.1",
  "playlists": [
    {"title": "Go Playlist", "path": "/LKG/server.deck"}
  ]
}
```

## Deck

`server.deck`:

```json
{
  "model": "deck",
  "schema": "0.5",
  "cards": [
    {
      "type": "Graphic",
      "path": "display_001_qs11x6a0.56.jpg",
      "duration_ms": 10000,
      "transition": "Fade",
      "transition_duration_ms": 800
    }
  ]
}
```

`duration_ms` is how long the card stays on screen before the blend starts. `transition_duration_ms` is how long the blend lasts. A photo path is the filename. A Go quilt keeps `_qs11x6a0.56` in that name, for example `display_001_qs11x6a0.56.jpg`, because the player weaves only when `_qs11x6` is in the filename. The first photo in the playlist is `display_001`. `currentlyPlaying.json` points at `/LKG/server.deck`.

Play Playlist, Play Shuffle, and Sync Playlist stay on the playlist page until that send finishes. The line shows which file is going out, and Cancel stops the job. Refreshing the page keeps that line while the job is still running. A long list can take longer than a few minutes. The Queue on Home shows the same job.

Play Shuffle sends like Play Playlist, but the deck order is shuffled. Items that share a tag are spaced apart, the way a music player spaces one artist, instead of drawing a new photo for every slot. A playlist with no repeated tag is split into consecutive parts and those parts are spaced the same way. The display numbers stay in playlist order. `display_001` is still the first photo in the playlist, even when the deck plays it later.

`type` for a still image is `Graphic`. A rendered video is `AudioVideo`, and its path is an mp4. A video card does not use the playlist hold. `duration_ms` is the length of the encoded file.

## Transitions

The player accepts five names. Anything else is rejected.

| Name | What it does |
| --- | --- |
| `HardCut` | Instant switch. The blend stays `0`. This is the default when `transition` is left out. |
| `Fade` | Ordinary fade |
| `LumaFade` | Fade driven by brightness |
| `GradientFade` | Fade across a gradient |
| `PageCurl` | Page turn |

`Fade`, `LumaFade`, `GradientFade`, and `PageCurl` need a non-zero `transition_duration_ms`, in milliseconds, or they finish immediately. `HardCut` keeps the blend at 0 even if another number was stored.

A playlist has a default hold and a default transition. Each card can override either one. An omitted card transition uses the playlist default.

## From the App

The upload page can add a batch to one playlist. New Playlist keeps the name on the page until the photos finish. The playlist is created then, and the photos that uploaded are added to it. A file that fails does not stop the rest of the batch, and it is not added. Videos in the same drop are uploaded after the photos.

## Videos

The Device section shows Playlist Size. That number is the quilt files this list would store on the Go. It loads on its own after the page, and again when a photo is added or removed. Reordering does not change it.

Photos and videos are counted separately. The first photo without a unique name is still `display_001_qs11x6a0.56.jpg`. The first video without a unique name is `display_video_01_qs11x6a0.56.mp4`, then `display_video_02`, and so on. Unique Name on Device uses that item's own filename in the deck instead of the next `display_` number. Play leaves that file alone when it is already on the Go and the rendered quilt is not newer. Saving a video does not render it, so Play does not upload that video again. Sync leaves that unique file in place when it is already on the Go. Sync Video, outside a playlist, uses `display_video_qs11x6a0.56.mp4`, or the unique filename when Unique Name on Device is on. The marker stays in the name. The video player does not weave from it. The file is already the panel picture described in [quilts.md](quilts.md).

Video Storage in Settings caps the rendered videos in one playlist. The default is 10 GB, and it cannot be set below 1 GB. The same cap applies to one source file at upload. Photo files are not part of that sum.

Nothing on the Go deletes a file. After the new deck is sent, a `display_video` mp4 that this server put on the device, and that is not in the new send, is replaced with a 1 second black video. Photo files are left alone. A unique video filename is left alone too, so showing a photo after that video does not replace it with black. Sync Video keeps its own file, so that send does not replace it with black. Those replacements go out after the deck, so the player switches to the new list first.
