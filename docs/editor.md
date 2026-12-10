# Photo Editor

The editor is one photo. The preview is the framed photo, either flat or as a depth relief. It is not the quilt. Show Focus draws a band on that preview and is not saved. Saving writes a new quilt from the settings below. How that quilt is packed is in [quilts.md](quilts.md).

An uploaded quilt is already a finished sheet. Its editor shows the middle tile of that sheet, or the whole file when the pixels do not divide into the quilt grid, plus Output and Details. There is no framing, focus, depth, color, or layers, and Save does not build another quilt from that sheet.

## Keyframes

Videos have a Keyframes section above Framing. It is off until Use Keyframes is checked. While it is off, X Position, Y Position, Zoom, Focus, VR rotation, Depth, Depth Ease, and the layer fields apply to every frame, and a render ignores any saved steps.

The interval is seconds, and it starts at 1. Keyframe 4 at that interval is the frame at 4 seconds in the file. At an interval of 30, keyframe 1 is 30 seconds into the file. The number can sit before Start or after End. Start and End only choose the rendered snippet. They do not move or delete keyframes, so a 10 second snippet can later use steps from the rest of a long video.

Left Frame and Right Frame sit under the preview while keyframes are on. Left Frame is off at Start. Right Frame is off when the next step would pass End. Opening a step that has no saved keyframe shows the previous step, or the video defaults when nothing is earlier. Nothing is stored until you change a keyframed control. A blue diamond at the right of X Position, Y Position, Zoom, Focus, Depth, Depth Ease, or Rotation, or at the right of a layer control this step stores, means this step has its own value. Click it to clear that value. Other values on the step stay. The picture file and Enabled have no diamond. Reset Keyframe asks, then deletes the saved step at that time. Reset All Keyframes asks, then deletes every saved step and opens the keyframe at Start. The picture and height map for a step are built the first time you open it.

Number fields blend from the value on one saved step to the next. A step that did not change a field still counts, so the blend starts from the default, or the earlier value, shown there. Before the first saved step, the default holds. Text, font, horizontal alignment, vertical alignment, bold, italic, and color hold the earlier value until the next step sets them. Apply a Current Setting to All Keyframes copies the checked values onto saved steps. Select All checks every field, and it clears them when every field is already checked. Each section has the same control for its own fields. Apply Left stays before this step, Apply Right stays after it, and Apply All covers every saved step. This step is left as it is, and steps you never edited are not created.

## Framing

Fit to Width sets Zoom to 1.00. Fit to Screen sets Zoom to the value that fills the tile, which is above 1.00 when the photo is wider than the tile. Either button also sets X Position and Y Position to 0.00. Both are described with the tile in [quilts.md](quilts.md). X Position and Y Position run from -1 to 1. While the photo does not fill the tile, they slide it through the black space. 0.00 is centered. After Zoom fills an axis, that position moves the crop. Drag the preview, when no layer is selected, to move the same placement.

## Focus and Depth

Focus is where the depth map sits on the glass, from 0 (far) to 1 (near). Depth is the scale in [quilts.md](quilts.md). The slider runs from 0 to 200. Depth Ease sits under it. Off leaves the depth linear. Turning it up keeps the pop at the focus and eases the shift off in front and behind. A new photo starts at Default Photo Depth from Settings, which is 75 until you change it, and at Default Photo Depth Ease, which is 0 until you change it. A new video starts at Default Video Depth, which is 40 until you change it, and at Default Video Depth Ease, which is 0 until you change it. A text or box stays sharp at any depth. Thickness extrudes that face toward the far plane, and an outer view shows the side. The photo covers the layer where the photo is closer. Depth 1 keeps the layer in front.

## Adjustments

Brightness, contrast, saturation, warmth, and tint each run from -1 to 1. Hue runs from -180 to 180 degrees. Zero leaves that control unchanged. The grade order and what it does not touch are in [quilts.md](quilts.md).

## Layers

Add Box, Add Text, or Add Image. A new layer starts at the photo's focus. An image is a JPEG or PNG up to 20 MB. Its box starts centered and in the shape of the picture. Fit keeps the whole picture inside the box. Fill covers the box and crops the extra. Match Shape sets the box back to the picture's shape. Replace Image chooses a different file. A transparent PNG stays transparent.

| Field | Range |
| --- | --- |
| X, Y, Width, Height | Fractions of the framed tile. Width and height stay at least 0.05. |
| Rotation | 0 to 360 degrees, clockwise around the box center |
| Opacity | 0 to 1 |
| Depth | 0 (far) to 1 (near). A flat plane at that depth. The photo covers it where the photo is closer. Depth 1 keeps it in front. |
| Thickness | Text and boxes, 0 to 1. The side shown in an outer view. A new text or box starts at 0.10. |
| Corner Radius | Boxes and images. 0 to 0.5 of the shorter side. On an image, it clips the picture. |
| Enabled | A disabled layer is not drawn. |

Text also has the string, the color, a font installed on the server, text size as a fraction of the tile height, bold, italic, left, center, or right alignment, and top, middle, or bottom alignment. A new text layer starts at the top. The default font is DejaVu Sans.

Move selects a layer so it can be dragged. The handle at the bottom right resizes it. Those handles follow the rotation. Collapse hides that layer's controls, and Expand shows them again. The layer stays on the photo either way, and it starts expanded.

## Video

A video uses the same focus, depth, color, and layers as a photo. With keyframes off, those controls apply to every frame. With keyframes on, X Position, Y Position, Zoom, Focus, VR rotation, Depth, Depth Ease, and the listed layer fields follow the steps in the Keyframes section. Start and End are the clip, in seconds. Rotation is 0, 90, 180, or 270 degrees, and that turn is not a keyframe. VR rotation is the Rotation slider, and it can be a keyframe.

The first frame is ready before the clip is rendered, so you can frame it. Save stores the settings and refreshes that first frame height map. Render, to the right of Save, builds the video that is sent to the Go. Changing the start or the rotation builds a new first frame when you save. Focus, depth, and the end time stay as you saved them until you render.

Depth Interpolation is off for a new video, so each frame gets its own height map. Turn it on to skip frames. Frame Skip is how many frames pass between height maps. The skip starts at a quarter of the frame rate, so 12 fps starts at 3 and 24 fps starts at 6. A video that already has interpolation on keeps that setting and its skip.

Only one video renders at a time. Another video waits until it finishes. A photo can be prepared between frames, and the video then continues. Sending to a device uses a separate queue, so a display or a sync does not wait for the render and does not pause it. The line under Output shows the frame and the time left, or that the video is waiting and its place in the render line. Refresh keeps that line. It does not add a second banner above Framing. Cancel Render stops a running or waiting render.

Download Video is off while that video is rendering. When a new render is only waiting, Download Video saves the last finished file. The file is an mp4. A photo with a custom sidecar still downloads as a zip. How the frames are packed for the Go is in [quilts.md](quilts.md).

## Details

Title, description, and tags are library fields. A video also has Volume at the bottom of this section. It shifts the soundtrack from -60 dB to 10 dB, and a new video starts at -25 dB. Apply Audio to Existing File writes that volume onto the saved video and leaves the picture alone. Save does not render the clip. Render does. Configure VR is under that slider for a video, and in this section for a photo. It marks the item Side by Side, Left Right or Top Down, and which eye comes first. Depth runs again. Add to Playlists is below Configure VR. It opens the list of playlists. Save in that dialog updates membership only, and leaves framing, depth, volume, and the rest of the editor as they are. Sync Photo, Sync Video, Play Playlist, and Sync Playlist use a unique filename when Unique Name on Device is on. Otherwise they use the `display_` names in [getm.md](getm.md). Play uploads a file only when that rendered quilt is newer than the last send. Saving a video does not render it, so Play leaves that video on the Go and does not render it. Sync Photo and Sync Video upload their file again. Sync Playlist uploads the display_ files again and leaves a unique file that is already on the Go where it is. None of these buttons upload `currentlyPlaying.json`. That file goes out from Sync currentlyPlaying on the device page.

## Output

Save and Send show an icon and a label. A video also has Render to the right of Save. It builds the mp4. Download is an icon: Download Quilt for a photo, Download Video for a video. The bottom of this section shows when the video was last saved, on the left, and last rendered, on the right. Send opens the device list and the buttons below. A video also shows Video Size under those buttons. It is the finished mp4, including the one a queued render will replace. Each button has a title that says what it does.

Pick a device, then:

| Control | What it sends |
| --- | --- |
| Sync Photo | One image. No sidecar, no deck, and no playlist file. The name is `display_qs11x6a0.56`, or the unique name when Unique Name on Device is on. On a video this is the current frame, so focus can be checked without playing the clip. |
| Sync Video | One mp4. No deck and no playlist file. The name is `display_video_qs11x6a0.56.mp4`, or the unique name when Unique Name on Device is on. |
| Sync Playlist | A new `server.deck` only. The deck has one card for this photo. The photo file and `currentlyPlaying.json` are not uploaded. A video shows Sync Playlist Photo and Sync Playlist Video instead. |
| Sync Playlist Photo | A new `server.deck` only. The deck has one card for this frame. The image and `currentlyPlaying.json` are not uploaded. |
| Sync Playlist Video | A new `server.deck` only. The deck has one card for this video. The video and `currentlyPlaying.json` are not uploaded. |

Sync Video stays on Sending until the Go has taken every byte. The status shows the percent, about how long is left, and a bar fills as the file goes out. Refreshing the editor keeps that bar while the download is still running. A large video can take several minutes. The screen changes after that download, when the player restarts.

Save the photo or video before sending it. The quilt has to exist. Saving an item that is already on the display, or already in the playlist that is playing, uploads only the new file.

Download Quilt saves the image. When the sidecar is the standard description this app writes, that file is left out. A sidecar you uploaded that differs from that description is packed with the image in a zip. Download Video saves the mp4 and does not pack it in a zip.
