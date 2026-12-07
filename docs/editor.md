# Photo Editor

The editor is one photo. The preview is the framed photo, either flat or as a depth relief. It is not the quilt. Show Focus draws a band on that preview and is not saved. Saving writes a new quilt from the settings below. How that quilt is packed is in [quilts.md](quilts.md).

An uploaded quilt is already a finished sheet. Its editor shows the middle tile of that sheet, or the whole file when the pixels do not divide into the quilt grid, plus Output and Details. There is no framing, focus, depth, color, or layers, and Save does not build another quilt from that sheet.

## Framing

Fit to Screen and Fit to Width are described with the tile in [quilts.md](quilts.md). Size is 1 to 4. Drag the preview, when no layer is selected, to pan the crop.

## Focus and Depth

Focus is where the depth map sits on the glass, from 0 (far) to 1 (near). Depth is the scale in [quilts.md](quilts.md). The slider runs from 0 to 200. A new photo starts at Default Depth from Settings, which is 75 until you change it. A layer is sharp when its depth matches the focus.

## Adjustments

Brightness, contrast, saturation, warmth, and tint each run from -1 to 1. Hue runs from -180 to 180 degrees. Zero leaves that control unchanged. The grade order and what it does not touch are in [quilts.md](quilts.md).

## Layers

Add Box or Add Text. A new layer starts at the photo's focus.

| Field | Range |
| --- | --- |
| X, Y, Width, Height | Fractions of the framed tile. Width and height stay at least 0.05. |
| Rotation | 0 to 360 degrees, clockwise around the box center |
| Opacity | 0 to 1 |
| Depth | 0 (far) to 1 (near). A higher depth paints in front. |
| Corner Radius | Boxes only. 0 to 0.5 of the shorter side. |
| Sliced In | Drops layer pixels where the photo is closer. Off by default. |
| Enabled | A disabled layer is not drawn. |

Text also has the string, the color, a font installed on the server, text size as a fraction of the tile height, bold, italic, and left, center, or right alignment. The default font is DejaVu Sans.

Move selects a layer so it can be dragged. The handle at the bottom right resizes it. Those handles follow the rotation.

## Details

Title, description, and tags are library fields. Unique Name on Device makes Sync Photo use its own filename, so a later sync overwrites that file instead of a shared `slot_` name. Display Photo and playlists still use the `display_` names in [getm.md](getm.md). Playlist checkboxes add or remove the photo. They do not publish by themselves.

## Output

Save and Send show an icon and a label. Download Quilt is an icon. Send opens the device list, Display Photo, Sync Photo, and Sync Display. Each button has a title that says what it does.

Pick a device, then:

| Control | What it sends |
| --- | --- |
| Display Photo | One image named `display_qs11x6a0.56`, and the deck that plays it. No sidecar. |
| Sync Display | The same image, and it sends the deck and `currentlyPlaying.json` again. |
| Sync Photo | That photo's own filename, plus its sidecar when one exists. No deck. |

Save the photo before sending it. The quilt has to exist. Saving a photo that is already on the display, or already in the playlist that is playing, uploads only the new image.

Download Quilt saves the image. When the sidecar is the standard description this app writes, that file is left out. A sidecar you uploaded that differs from that description is packed with the image in a zip.
