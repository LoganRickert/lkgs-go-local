# Playlists

The player loads one deck. This server writes that deck to `/LKG/server.deck` and pins it with `/LKG/currentlyPlaying.json`.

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

`type` for a still image is `Graphic`. A video file would be `AudioVideo`. This server writes stills.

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

The upload page can add a batch to one playlist. New Playlist keeps the name on the page until the photos finish. The playlist is created then, and the photos that uploaded are added to it. A file that fails does not stop the rest of the batch, and it is not added.
