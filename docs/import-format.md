# Playlist File

Download Playlist saves `<playlist name>.json`. Download with Photos saves a zip of the same document, named `playlist.json` inside the archive, plus one folder per source image. Import accepts either file. A JSON file links photos that are already in the library and does not add new image files.

## playlist.json

```json
{
  "name": "Evening",
  "duration_ms": 10000,
  "transition": "HardCut",
  "transition_duration_ms": 0,
  "items": [
    {
      "source_sha256": "<sha256 of the original file>",
      "settings_hash": "<sha256 of framing, focus, adjustments, depth, output format, and enabled layers>",
      "title": "Window",
      "description": "",
      "tags": "home",
      "position": 0,
      "duration_ms": null,
      "transition": "Fade",
      "transition_duration_ms": 600,
      "fit_mode": "cover",
      "pan_x": 0,
      "pan_y": 0,
      "zoom": 1,
      "focus": 0.42,
      "brightness": 0,
      "contrast": 0,
      "saturation": 0,
      "warmth": 0,
      "tint": 0,
      "hue": 0,
      "depth_scale": 75,
      "unique_on_device": false,
      "output_format": null,
      "media_type": "photo",
      "layers": []
    }
  ]
}
```

`duration_ms` and `transition` on an item are optional overrides. Null means the playlist default.

`settings_hash` is the sha256 of the canonical settings JSON: the source hash, media type, framing, focus, adjustments, depth scale, output format, clip start, clip end, video rotation, enabled layers, and depth regions when any are set. Rounding is to 4 decimal places, except the clip times, which use 3. Keys are sorted, and separators have no extra space. A change to any of those fields is a different quilt.

`media_type` is `photo`, `video`, or `quilt`.

`layers` is an array. An empty array means the photo has no enabled layers. One layer looks like this:

```json
{
  "kind": "rect",
  "text": "",
  "color": "#ffffff",
  "opacity": 1,
  "x": 0.1,
  "y": 0.8,
  "w": 0.8,
  "h": 0.12,
  "font_size": 0.08,
  "font": "dejavu-sans",
  "bold": false,
  "italic": false,
  "align": "left",
  "valign": "top",
  "radius": 0.2,
  "rotation": 0,
  "depth": 0.5,
  "thickness": 0.1,
  "blend": false,
  "enabled": true,
  "order": 0
}
```

`kind` is `rect` or `text`. `x`, `y`, `w`, and `h` are fractions of the framed tile. `rotation` is degrees clockwise, from 0 to 360. `depth` is 0 (far) to 1 (near). `thickness` is 0 to 1 and extrudes a text or box toward the far plane. An omitted thickness is 0. The photo covers the layer where it is closer, and depth 1 keeps the layer in front. How those fields are drawn is in [quilts.md](quilts.md). An older file may include `sliced`. That value is ignored. `blend` is stored and is not used when drawing.

A download without photos is this document only. Importing it links items to photos already in the library when `source_sha256` and `settings_hash` both match. Items with no match are listed as missing and are not created.

## Photos

With photos, each item also has a folder named by `source_sha256`:

```text
photos/<source_sha256>/meta.json
photos/<source_sha256>/source.png
photos/<source_sha256>/portrait.jpg
photos/<source_sha256>/depth.png
photos/<source_sha256>/quilt.jpg
photos/<source_sha256>/quilt.jpg.json
```

The source extension follows the original file, including `.mp4` for a video. The quilt extension follows JPEG or PNG for a photo, and `.mp4` for a rendered video.

## Matching

On import, the source file is hashed.

- Same source hash and same settings hash: reuse the photo that is already in the library. The file is not stored twice.
- Same source hash and a different settings hash: create a second photo. The picture is shared in the sense of the same pixels, but focus, depth, framing, or layers differ, so it is a separate library item.
- No matching photo and no image bytes in the zip: skip that item and report it missing.
