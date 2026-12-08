# Quilts

A Looking Glass Go photo is a quilt: many views of one scene packed into a single image, plus a JSON sidecar the player reads.

## Default Go Layout

The quilt is always 11 by 6. Resolution chooses the canvas size: 4k, 3k, 2k, or 1k. 4k is the native square below.

| Field | Value |
| --- | --- |
| Columns (`viewX`) | 11 |
| Rows (`viewY`) | 6 |
| Views | 66 |
| Tile | 372 by 682 |
| Canvas | 4092 by 4092 |
| Aspect | 0.5625 (width / height) |

The rendered file stores that sequence in the order `invertViews` false reads. View 0, the leftmost view, is the bottom-left tile. The last view is the top-right tile. No sidecar is sent, so the player keeps `invertViews` false and uses this order. Spare pixels on the canvas stay black.

Fit to Screen scales the photo so its top and bottom meet the tile, and keeps the photo's aspect ratio. Extra width is cropped. A photo narrower than the tile leaves black at the sides. Fit to Width scales it so the left and right edges meet the tile. Extra height is cropped. A shorter photo leaves black above and below. Those bars are depth 0, the far plane at the back of the device. Neither mode stretches the photo.

3k is 3102 by 3102. 2k is 2046 by 2046. 1k is 1056 by 1056. Each one keeps 11 columns, 6 rows, and the same tile shape.

Size is a zoom from 1 to 4. 1 is the fit crop above. A larger size uses a smaller source rectangle, so the photo is cropped tighter. The saved value is never below 1. Dragging the preview pans that crop. Pan runs from -1 to 1 on each axis.

## Sidecar

The player weaves the sheet only when the filename contains `_qs11x6`. `viewX` and `viewY` in the sidecar do not do that. A file named `slot_001.png` is shown as the raw tile sheet.

`qs11x6` is the 11 by 6 layout. `a0.56` is the view aspect. Sync Photo publishes `display_qs11x6a0.56.jpg` (or `.png` with the same marker) and does not upload a sidecar. Unique Name on Device uses that item's unique filename, with the same marker, instead of `display_`. The deck card path is that image name. Play Playlist and Sync Playlist name the images `display_001_qs11x6a0.56.jpg`, `display_002_qs11x6a0.56.jpg`, and so on, in playlist order. Play sends an image only when that photo changed since the last successful send. It sends `server.deck` when the order, hold time, or transitions changed. It sends `currentlyPlaying.json` only when the Go is not already showing that playlist. Sync sends the images, the deck, and `currentlyPlaying.json` again. They do not upload a quilt sidecar, and they do not reuse an older `slot_` name.

```json
{
  "movie": false,
  "mediaType": "quilt",
  "depthiness": 1.0,
  "depthInversion": false,
  "chromaDepth": false,
  "depthPosition": "right",
  "focus": 0.0,
  "viewOrderReversed": false,
  "zoom": 1.0,
  "position_x": 0.0,
  "position_y": 0.0,
  "quilt_settings": {
    "viewX": 11,
    "viewY": 6,
    "viewTotal": 66,
    "aspect": 0.5625,
    "invertViews": false
  }
}
```

The fields the player uses to slice the image are under `quilt_settings`: `viewX`, `viewY`, `viewTotal`, `aspect`, and `invertViews`.

A quilt uploaded without a sidecar is stored with this standard Go description. If the filename already contains a marker such as `_qs11x6a0.56`, that layout is used instead. A 3840 by 2160 image is stored as a 12 by 3 sheet. Saving that quilt later changes its library details and leaves the sheet and sidecar as they were uploaded. The editor preview is the middle tile when the sheet divides evenly into that grid. An odd column or row count uses the center tile. An even count uses the tile just above and to the left of the center. A file that does not divide into the grid is shown whole.

## Focus and Depth Scale

For a still photo, depth is estimated once. The stored map is 0 at the far end and 1 at the near end. Focus is where that map sits on the glass, also from 0 (far) to 1 (near).

Depth scale is a multiplier, the same idea as the video pipeline:

```text
shaped = (depth - focus) * depth_scale
```

It does not stop at 1. A scale around 2 to 4 is a normal amount of depth on video, where disparity is already in pixels. A normalized still-photo map often needs a larger scale to put about 2 pixels of shift between neighboring views. A new photo starts at Default Photo Depth in Settings, which is 75 until you change it. A new video starts at Default Video Depth, which is 40 until you change it. The slider runs up to 200. The 3D preview relief is gentler than the quilt shift. A depth of 200 moves that mesh about as far as a depth of 25 used to.

Each view is a horizontal shift of `shaped` from the left eye to the right eye. Near pixels cover far pixels. A side view can move the picture by about the depth scale, in pixels. When the original photo still has pixels to the left or right of the framed crop, those pixels and their depth are sampled too, so the side view can bring them in instead of cutting the edge off. The straight-on view stays the framed photo. The browser preview does not show this quilt. It shows the cropped photo with the depth map as a relief. The editor controls are in [editor.md](editor.md).

## Adjustments

A still photo can be graded before it is framed. The steps, in order, are hue, saturation, warmth and tint together, contrast, then brightness. Hue is degrees from -180 to 180. The others run from -1 to 1, and 0 leaves that step unchanged. Contrast is applied around mid gray.

The grade changes photo pixels only. Black bars, layers, and the depth map are not graded. The quilt grades the full source image before the crop, so a side view that samples past the frame still sees graded pixels.

## Layers

A layer is a box or text drawn on the framed tile, after the crop and before the views are shifted. Coordinates are fractions of that tile, with the origin at the top left. A higher depth paints in front. Depth uses the same 0 (far) to 1 (near) scale as focus. A new layer starts at the photo's focus, so it sits on the glass.

Rotation is degrees clockwise around the center of the box, from 0 to 360. Opacity is 0 to 1. A box corner radius is 0 to 0.5, as a fraction of the shorter side. Text uses a font installed on the server, with bold, italic, and left, center, or right alignment. Text size is a fraction of the tile height. The default font is DejaVu Sans.

Sliced In removes layer pixels where the original photo depth is strictly closer than the layer. The photo, including its depth, stays. Equal depth keeps the layer. The comparison uses the photo's depth, not a layer drawn earlier.

A disabled layer is not drawn and is not part of the settings hash. The stored `blend` flag is kept for older files and does not change how the layer is drawn.

## Output

The default file is a JPEG at quality 70. PNG is available when the quilt should stay lossless. The choice is global, and one photo can override it.

## Video

A still quilt is a sheet of views. The player weaves it when the filename contains `_qs11x6`. An mp4 is not woven that way. The stock player draws each frame as it is, so a sheet of tiles would show up as a grid.

Each rendered frame is already a lenticular picture of the panel: 1440 pixels wide and 2304 pixels tall, H.264, `yuv420p`. The width matches the panel so the color columns line up. The player stretches the height to 2560. A frame 2560 pixels tall does not start on this Go. The filename can still contain `_qs11x6`. The video player ignores that marker. The file is x264, Main profile, with no B-frames and a keyframe every second. If the Go drops a frame, it can start clean on the next second.

The sheet used to build a frame follows Video Resolution in Settings. The default is 2k, the same canvas sizes as a still. Each frame is graded, framed, and layered from that frame's depth, then woven. Focus and depth scale are the values saved on the video. The encoder uses Video Frame Rate and Video CRF. The defaults are 24 frames per second and CRF 23.

The soundtrack from the uploaded clip is trimmed to the same start and end, shifted by the video's Volume, and saved as 48 kHz AAC. The Go plays 44.1 kHz too fast, which buzzes and drifts. A laptop resamples that rate, so the file can sound right there and wrong on the Go. A new video starts at -25 dB. A clip with no audio stays silent. The deck card type is `AudioVideo`. The hold time is the length of the encoded file, not the trim you typed, because the encoder can stop a frame early. Holding the card past the file flashes black before the loop. Names and leftover files are in [playlists.md](playlists.md).
