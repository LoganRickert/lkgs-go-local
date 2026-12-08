# Photo Editor

The editor is one photo. The preview is the framed photo, either flat or as a depth relief. It is not the quilt. Show Focus draws a band on that preview and is not saved. Saving writes a new quilt from the settings below. How that quilt is packed is in [quilts.md](quilts.md).

An uploaded quilt is already a finished sheet. Its editor shows the middle tile of that sheet, or the whole file when the pixels do not divide into the quilt grid, plus Output and Details. There is no framing, focus, depth, color, or layers, and Save does not build another quilt from that sheet.

## Framing

Fit to Screen and Fit to Width are described with the tile in [quilts.md](quilts.md). Size is 1 to 4. Drag the preview, when no layer is selected, to pan the crop.

## Focus and Depth

Focus is where the depth map sits on the glass, from 0 (far) to 1 (near). Depth is the scale in [quilts.md](quilts.md). The slider runs from 0 to 200. A new photo starts at Default Photo Depth from Settings, which is 75 until you change it. A new video starts at Default Video Depth, which is 40 until you change it. A layer is sharp when its depth matches the focus.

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

## Video

A video uses the same focus, depth, color, and layers as a photo. Those controls apply to every frame. Start and End are the clip, in seconds. Rotation is 0, 90, 180, or 270 degrees.

The first frame is ready before the clip is rendered, so you can frame it. Save stores the settings and refreshes that first frame height map. Render, to the right of Save, builds the video that is sent to the Go. Changing the start or the rotation builds a new first frame when you save. Focus, depth, and the end time stay as you saved them until you render.

Frame Skip is how many frames pass between height maps. A new video uses a quarter of the frame rate, so 12 fps starts at 3 and 24 fps starts at 6. A video that already has a skip keeps it.

Only one video renders at a time. Another video waits until it finishes. A photo can be prepared between frames, and the video then continues. Sending to a device uses a separate queue, so a display or a sync does not wait for the render and does not pause it. The line under Output shows the frame and the time left, or that the video is waiting and its place in the render line. Refresh keeps that line. It does not add a second banner above Framing. Cancel Render stops a running or waiting render.

Download Video is off while that video is rendering. When a new render is only waiting, Download Video saves the last finished file. The file is an mp4. A photo with a custom sidecar still downloads as a zip. How the frames are packed for the Go is in [quilts.md](quilts.md).

## Details

Title, description, and tags are library fields. A video also has Volume at the bottom of this section. It shifts the soundtrack from -60 dB to 10 dB, and a new video starts at -25 dB. Apply Audio to Existing File writes that volume onto the saved video and leaves the picture alone. Save does not render the clip. Render does. Configure VR is under that slider for a video, and in this section for a photo. It marks the item Side by Side, Left Right or Top Down, and which eye comes first. Depth runs again. Add to Playlists is below Configure VR. It opens the list of playlists. Save in that dialog updates membership only, and leaves framing, depth, volume, and the rest of the editor as they are. Sync Photo and Sync Video use a unique filename when Unique Name on Device is on. Otherwise they use the `display_` names in [getm.md](getm.md). Playlists keep those `display_` names.

## Output

Save and Send show an icon and a label. A video also has Render to the right of Save. It builds the mp4. Download is an icon: Download Quilt for a photo, Download Video for a video. The bottom of this section shows when the video was last saved, on the left, and last rendered, on the right. Send opens the device list and the buttons below. A video also shows Video Size under those buttons. It is the finished mp4, including the one a queued render will replace. Each button has a title that says what it does.

Pick a device, then:

| Control | What it sends |
| --- | --- |
| Sync Photo | One image, and the deck that plays it. No sidecar. The name is `display_qs11x6a0.56`, or the unique name when Unique Name on Device is on. On a video this is the current frame, so focus can be checked without playing the clip. |
| Sync Video | One mp4, and the deck that plays it. The name is `display_video_qs11x6a0.56.mp4`, or the unique name when Unique Name on Device is on. |
| Sync Playlist | The same file, and it sends the deck and `currentlyPlaying.json` again. |

Sync Video stays on Sending until the Go has taken every byte. The status shows the percent, and a bar fills as the file goes out. A large video can take several minutes. The screen changes after that download, when the player restarts.

Save the photo or video before sending it. The quilt has to exist. Saving an item that is already on the display, or already in the playlist that is playing, uploads only the new file.

Download Quilt saves the image. When the sidecar is the standard description this app writes, that file is left out. A sidecar you uploaded that differs from that description is packed with the image in a zip. Download Video saves the mp4 and does not pack it in a zip.
