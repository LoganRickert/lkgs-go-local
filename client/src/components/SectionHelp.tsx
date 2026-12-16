import { ChevronsDown, ChevronsUp, X } from "lucide-react";
import { useEffect, useRef } from "react";

export type EditorSection = "output" | "keyframes" | "picture" | "details" | "adjustments" | "layers";

type HelpFlags = {
  video: boolean;
  quilt: boolean;
  weaved: boolean;
  stereo: boolean;
  vr180: boolean;
};

type HelpItem = { name: string; body: string };

export function PanelHeading({
  id,
  title,
  open,
  onToggle,
  onHelp,
}: {
  id: string;
  title: string;
  open: boolean;
  onToggle: () => void;
  onHelp: () => void;
}) {
  return (
    <div className="panel-head">
      <h2 id={id}>{title}</h2>
      <div className="panel-head-actions">
        <button type="button" className="panel-help" onClick={onHelp}>
          Help
          <span className="sr-only"> for {title}</span>
        </button>
        <button
          type="button"
          className="secondary icon-button panel-toggle"
          aria-expanded={open}
          aria-controls={id.replace(/-heading$/, "-section")}
          title={open ? `Collapse ${title}.` : `Expand ${title}.`}
          aria-label={open ? `Collapse ${title}` : `Expand ${title}`}
          onClick={onToggle}
        >
          {open ? <ChevronsDown size={18} strokeWidth={1.75} aria-hidden="true" /> : <ChevronsUp size={18} strokeWidth={1.75} aria-hidden="true" />}
        </button>
      </div>
    </div>
  );
}

export function EditorHelp({
  section,
  video,
  quilt,
  weaved,
  stereo,
  vr180,
  onClose,
}: HelpFlags & { section: EditorSection | null; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (section && !node.open) node.showModal();
    if (!section && node.open) node.close();
  }, [section]);
  const topic = section ? helpTopic(section, { video, quilt, weaved, stereo, vr180 }) : null;
  return (
    <dialog className="dialog help" ref={dialog} aria-labelledby="editor-help-title" onClose={onClose}>
      {topic && (
        <>
          <div className="panel-head">
            <h2 id="editor-help-title">{topic.title}</h2>
            <button type="button" className="secondary" onClick={() => dialog.current?.close()}>
              <X size={18} strokeWidth={1.75} aria-hidden="true" />
              Close
            </button>
          </div>
          <div className="help-copy">
            <p>{topic.intro}</p>
            {topic.items.map((item) => (
              <section key={item.name}>
                <h3>{item.name}</h3>
                <p>{item.body}</p>
              </section>
            ))}
          </div>
        </>
      )}
    </dialog>
  );
}

function helpTopic(section: EditorSection, flags: HelpFlags): { title: string; intro: string; items: HelpItem[] } {
  if (section === "output") return { title: "Output", intro: outputIntro(flags), items: outputItems(flags) };
  if (section === "keyframes") return { title: "Keyframes", intro: keyframeIntro(), items: keyframeItems() };
  if (section === "picture") return { title: "Picture", intro: pictureIntro(flags), items: [...pictureItems(flags), ...depthItems(flags)] };
  if (section === "details") return { title: "Details", intro: "These fields describe the item in the library and how it is named on the Go.", items: detailItems(flags) };
  if (section === "adjustments") {
    return {
      title: "Adjustments",
      intro: "Color is applied to the photo pixels before the crop. The order is hue, then saturation, then warmth and tint together, then contrast, then brightness. Black bars, layers, and the height map stay as they are. A side view that looks past the frame still sees the graded photo.",
      items: adjustmentItems(),
    };
  }
  return {
    title: "Layers",
    intro: "A layer is a box or text drawn on the framed tile, after the crop and before the views shift. A new layer starts at the focus, so it sits on the glass. Drag the preview to pan the photo when no layer is selected.",
    items: layerItems(),
  };
}

function outputIntro(flags: HelpFlags): string {
  if (flags.weaved) return "Save stores the library fields. The canvas shows the upload as it is. Sync sends that picture as display_ plus the picture width and height. A JPEG upload is sent as a JPEG, such as display_1440x2560.jpg.";
  if (flags.quilt) return "Save stores the library fields. The uploaded sheet stays as it is.";
  if (flags.video) return "Save stores the settings. Sync Photo and Display Photo use the current frame. Render builds the video. Sync Video sends that file. Display Video puts it on the device.";
  return "Save builds the quilt the Go shows. Sync sends that file. Display puts it on the device.";
}

function outputItems(flags: HelpFlags): HelpItem[] {
  const items: HelpItem[] = [
    {
      name: "Save",
      body: flags.weaved
        ? "Writes the title, description, tags, and the other library fields. The weaved file stays as it was uploaded."
        : flags.quilt
        ? "Writes the title, description, tags, and the other library fields. The quilt file and its sidecar stay as they were uploaded."
        : flags.video
          ? "Writes the settings and refreshes the height map of the first frame. The mp4 stays as it was. Render builds a new one. Save this item before a send. If it is already on the display, or already in the playlist that is playing, the send uploads only the new file."
          : "Writes the settings and builds the quilt. Save the photo before a send. If it is already on the display, or already in the playlist that is playing, the send uploads only the new file.",
    },
  ];
  if (flags.video) {
    items.push(
      {
        name: "Sync Photo",
        body: "Sends the current frame as one image. No sidecar, deck, or playlist file is uploaded. Use it to check focus without playing the clip. It stays off until depth for this frame is done. The name is display_qs11x6a0.56, or the unique name when Unique Name on Device is on.",
      },
      {
        name: "Display Photo",
        body: "Uploads a new server.deck. The deck has one card, the current frame. The image and currentlyPlaying.json are not uploaded.",
      },
      {
        name: "Render",
        body: "Builds the mp4 that is sent to the Go. The device selected in this section supplies the calibration baked into each frame when that file is valid. Otherwise the built-in sample calibration is used. Only one video renders at a time. Another video waits until it finishes. A photo can be prepared between frames, and the video then continues. A send uses a separate queue, so it does not wait for the render and does not pause it.",
      },
      {
        name: "Sync Video",
        body: "Sends this mp4. No deck or playlist file is uploaded. The name is display_video_qs11x6a0.56.mp4, or the unique name when Unique Name on Device is on. The button stays on Sending until the Go has taken every byte. The status shows the percent, about how long is left, and a bar fills as the file goes out. Refreshing the page keeps that bar while the Go is still downloading. A large video can take several minutes. The picture on the Go changes after that download, when the player restarts.",
      },
      {
        name: "Display Video",
        body: "Uploads a new server.deck. The deck has one card, this video. The video and currentlyPlaying.json are not uploaded.",
      },
    );
  } else {
    items.push(
      {
        name: "Sync",
        body: flags.weaved
          ? "Sends this image as it was uploaded. A JPEG upload is sent as a JPEG. No sidecar, deck, or playlist file is uploaded. The name is display_ plus the picture width and height, such as display_1440x2560.jpg. The status shows the percent, about how long is left, and a bar fills as the file goes out. Refreshing the page keeps that bar while the Go is still downloading."
          : "Sends this image. No sidecar, deck, or playlist file is uploaded. The name is display_qs11x6a0.56, or the unique name when Unique Name on Device is on. The status shows the percent, about how long is left, and a bar fills as the file goes out. Refreshing the page keeps that bar while the Go is still downloading.",
      },
      {
        name: "Display",
        body: flags.weaved
          ? "Uploads a new server.deck. The deck has one card, this weaved file. The image, sidecar, and currentlyPlaying.json are not uploaded."
          : "Uploads a new server.deck. The deck has one card, this photo. The photo and currentlyPlaying.json are not uploaded.",
      },
    );
  }
  items.push(
    {
      name: "Device",
      body: "The Go that receives this item. It sits under the icon rows.",
    },
    {
      name: "Download Original",
      body: "Saves the file you uploaded.",
    },
    {
      name: flags.weaved ? "Download File" : "Download Quilt",
      body: flags.weaved
        ? "Saves the weaved file."
        : flags.video
        ? "Saves the last finished mp4. It is off while this video is rendering. When a new render is only waiting, it still saves the last finished file. There is nothing to download until the first render finishes."
        : "Saves the quilt image. When the sidecar is the standard description this app writes, that file is left out. A sidecar you uploaded that differs from that description is packed with the image in a zip.",
    },
  );
  if (flags.video) {
    items.push(
      {
        name: "Video Size",
        body: "The size of the finished mp4, including the file a queued render will replace. Checking means the size is still being read. No video yet means nothing has been rendered.",
      },
      {
        name: "Cancel",
        body: "Stops the send that is in progress. It appears beside the status line while a file is going out.",
      },
      {
        name: "Cancel Render",
        body: "Stops a running or waiting render. It appears beside the status line. The line shows the frame and the time left, or that the video is waiting and its place in the render line.",
      },
      {
        name: "Saved and Rendered",
        body: "Saved and Rendered sit under the downloads. Saved is the last time the settings were stored. Rendered is the last time the mp4 was built. Saving a video leaves Rendered where it was.",
      },
    );
  }
  return items;
}

function keyframeIntro(): string {
  return "Keyframes are off until you turn them on. While they are off, Picture and Layers edit the whole video, and a render ignores any saved steps. Times are seconds from the start of the file. Start and End only choose which part is rendered. They do not move or delete keyframes.";
}

function keyframeItems(): HelpItem[] {
  return [
    { name: "Use Keyframes", body: "Turn this on to store X Position, Y Position, Zoom, Focus, VR rotation, Depth, Depth Ease, depth layer boxes, and layer fields on the step you are editing. The video keeps its current values as the defaults. A time with no saved step uses the previous step, or those defaults when nothing earlier exists. A number field blends from the value shown on one step to the next, including the default when that step did not change the field. Before the first saved step, the default holds. Adding or removing a depth layer is not a keyframe." },
    { name: "Interval (seconds)", body: "How far Left Frame and Right Frame move when no saved keyframe is closer. 1 is one second. Type a number, including a fraction such as 0.5, and leave the field to keep it. The smallest value is 0.1 seconds and the largest is 3600. Changing the interval does not delete steps you already saved. They stay at their times and still blend." },
    { name: "Frame", body: "The frame you are on, counted from 0 at the start of the file. It uses the video frame rate in Settings. At 12 fps, frame 24 is 2 seconds in. Type a number to open that frame. A number past End stops at End. At 24 fps, an End of 60 seconds stops at frame 1440." },
    { name: "Clear Keyframe", body: "A blue diamond sits at the right of X Position, Y Position, Zoom, Focus, Depth, Depth Ease, and Rotation, and at the right of a depth layer or layer control this step stores, when this step has its own value. Click it to remove that value. The control then follows the previous step, or the video default. Other values on the step stay. The picture file and Enabled are not steps, so they have no diamond." },
    { name: "Left Frame", body: "Under the preview, while keyframes are on. Moves back one interval, or to the previous saved keyframe when that is closer. It is off at Start." },
    { name: "Right Frame", body: "Under the preview, while keyframes are on. Moves forward one interval, or to the next saved keyframe when that is closer. It is off when that stop would pass End." },
    { name: "Apply a Current Setting to All Keyframes", body: "Opens the values on this step. Check the fields you want to copy. Select All in the header checks every field. When every field is already checked, that button becomes Clear All and clears them. Each section has its own Select All, which does the same for that section only. Apply Left updates saved keyframes before this one. Apply Right updates saved keyframes after this one. Apply All updates every saved keyframe. A field is copied only when that keyframe already stores it. This step is left as it is. No new keyframe is created. Cancel closes the list." },
    { name: "Reset Keyframe", body: "Asks first, then deletes the saved step at this time. You stay on this frame. The controls fall back to the previous step, or to the video defaults. The next edit creates a new step. Nothing is stored just by opening a frame. Cancel keeps the step." },
    { name: "Reset All Keyframes", body: "Asks first, then deletes every saved step and opens the frame at Start. The video goes back to its default framing and layers. Cancel keeps the saved steps." },
  ];
}

function pictureIntro(flags: HelpFlags): string {
  const eye = flags.stereo && !flags.vr180 ? " The frame shows the left eye. That eye is square for a side by side pair." : "";
  return `The preview is the framed photo, flat or as a depth relief. It is the crop, and the Go shows the quilt built from it. Drag the preview, when no layer and no depth layer is selected, to pan.${eye} Depth layers sit in this section. Full Frame covers the whole picture. An added box replaces Focus, Depth, and Depth Ease inside that box, and a later box wins where they overlap. Collapsing this section leaves Auto Focus and the Full Frame focus slider.`;
}

function pictureItems(flags: HelpFlags): HelpItem[] {
  const items: HelpItem[] = [
    {
      name: "Fit to Screen",
      body: "Under the preview. Sets Zoom to the value that fills the tile, and sets X Position and Y Position to 0.00. On a wide photo that zoom is above 1.00, so this is zoomed in from Fit to Width. The top and bottom meet the tile, and extra width is cropped. A photo that already fills the tile at Fit to Width stays at 1.00.",
    },
    {
      name: "Fit to Width",
      body: "Under the preview. Sets Zoom to 1.00, and sets X Position and Y Position to 0.00. The left and right edges of the photo meet the tile. Extra height is cropped. A shorter photo leaves black above and below. Those bars sit at the far plane.",
    },
    {
      name: "2D View",
      body: "Under the preview. Shows the flat framed photo. This is where you drag to pan, and where a selected layer or depth layer can be moved.",
    },
    {
      name: "3D View",
      body: "Under the preview. Shows the cropped photo as a depth relief. The relief is gentler than the shift on the Go. Depth Ease uses the same curve here as it does in the quilt. A layer is a flat plane at its depth, and thickness draws the side back from that plane. The relief covers it where the photo is closer. Depth 1 keeps the layer in front of the photo.",
    },
  ];
  if (flags.vr180) {
    items.push({
      name: "Recalculate Height Map",
      body: "Runs the height map again for this frame. On a VR180 picture this takes the place of Rotate Left and Rotate Right.",
    });
  } else {
    items.push({
      name: "Rotate Left and Rotate Right",
      body: flags.video
        ? "Turns the source 90 degrees that way, and depth runs again. A new rotation builds a new first frame when you save."
        : "Turns the source 90 degrees that way, and depth runs again.",
    });
  }
  if (flags.video) {
    items.push(
      {
        name: "Start (seconds)",
        body: "The first second of the clip. The preview moves to that frame. Saving stores the new start, and the rendered video uses it the next time you render.",
      },
      {
        name: "End (seconds)",
        body: "The last second of the clip. It is stored when you save, and the mp4 uses it the next time you render.",
      },
    );
  }
  items.push(
    {
      name: "X Position",
      body: "From -1.00 to 1.00. While black remains beside the photo, this slides the photo across the tile. 0.00 is centered, -1.00 pins it to the left, and 1.00 pins it to the right. After Zoom fills that direction, it moves the crop instead. Dragging the preview, when no layer and no depth layer is selected, sets this too.",
    },
    {
      name: "Y Position",
      body: "From -1.00 to 1.00. While black remains above or below the photo, this slides the photo across the tile. 0.00 is centered, -1.00 pins it to the top, and 1.00 pins it to the bottom. After Zoom fills that direction, it moves the crop instead. Dragging the preview, when no layer and no depth layer is selected, sets this too.",
    },
    {
      name: "Zoom",
      body: "1.00 is Fit to Width. Raising it enlarges the photo across the tile, so the black bars shrink. It does not magnify inside the photo's own shape. Fit to Screen is the zoom where the photo first fills the tile. Past that, the crop has the tile's shape.",
    },
  );
  if (flags.stereo) {
    items.push({
      name: "Rotation",
      body: "Rolls the view from -45 to 45 degrees. This is the view inside the frame. Rotate Left and Rotate Right turn the whole source by 90 degrees.",
    });
  }
  return items;
}

function depthItems(flags: HelpFlags): HelpItem[] {
  const depthStart = flags.video
    ? "A new video starts at Default Video Depth, which is 40 until you change it, and at Default Video Depth Ease, which is 0 until you change it."
    : "A new photo starts at Default Photo Depth in Settings, which is 75 until you change it, and at Default Photo Depth Ease, which is 0 until you change it.";
  return [
    {
      name: "Full Frame",
      body: "The required depth layer. It always covers the picture from the top left to the bottom right. Its Focus, Depth, and Depth Ease are the ones the quilt uses everywhere a later box does not cover.",
    },
    {
      name: "Auto Focus",
      body: "Sets focus from the subject in the upper middle of the depth map. The focus slider hides while this is on. Depth, Depth Ease, and Show Focus stay. On a video with keyframes, each step can turn it on or off, and it holds until the next step changes it. A photo uses it for the whole picture.",
    },
    {
      name: "Focus",
      body: "Where the height map sits on the glass. 0 is far and 1 is near. Pixels at this depth stay put. Pixels in front of it and behind it are what shift. On an added layer, this applies only inside the box. Hidden while Auto Focus is on.",
    },
    {
      name: "Show Focus",
      body: "Draws a band for each depth layer at that layer's focus. Full Frame covers the whole picture, and each added layer is clipped to its box. It is a guide on this page, and it does not cover layers behind it. Saving leaves it out, and it is never sent to the Go.",
    },
    {
      name: "Depth",
      body: `How strong the 3D is, from 0 to 200. It multiplies the distance from the focus. ${depthStart} On the 3D view, a depth of 200 moves the mesh about as far as a depth of 25 used to. The Go uses the full shift.`,
    },
    {
      name: "Depth Ease",
      body: "Off keeps a straight line, so the nearest ground shifts as hard as the subject. Raising it keeps that pop at the focus and eases the shift off in front and behind. 100% is the strongest ease. A new photo starts at Default Photo Depth Ease in Settings, and a new video starts at Default Video Depth Ease. Both start at 0, which is off, until you change them.",
    },
    {
      name: "Own Depth",
      body: "Estimates a separate height map from only that box, so people and objects outside it do not set near and far. It stays off until you turn it on. The preview updates when you turn it on, move the box, or change the frame. It is not a keyframe.",
    },
    {
      name: "Local Depth",
      body: "Stretches the height already measured inside the box to that box's own near and far. A deeper part of the frame no longer squeezes this one, and a change there does not move this one between frames. It does not run another depth estimate. It is not a keyframe.",
    },
    {
      name: "Add Depth Layer",
      body: "Adds a centered box with the same Focus, Depth, and Depth Ease as Full Frame, so the picture does not change until you edit it. Move selects it. Drag the box on the 2D preview, or use the corner handle to resize it.",
    },
    {
      name: "Collapse and Expand",
      body: "Collapse hides that layer's box, Depth, Depth Ease, Own Depth, and Local Depth, and leaves the Focus slider. Expand shows the rest. Layers already on the photo start collapsed. A layer you just add starts expanded. It stays on the picture either way.",
    },
    {
      name: "Up and Down",
      body: "Change which added layer wins where boxes overlap. Down puts a layer later, so it wins. Full Frame stays underneath.",
    },
    {
      name: "Remove",
      body: "Asks first, then deletes that added depth layer. Cancel keeps it. Full Frame cannot be removed.",
    },
  ];
}

function detailItems(flags: HelpFlags): HelpItem[] {
  const items: HelpItem[] = [
    { name: "Title", body: "The name in the library and in the heading of this page." },
    { name: "Description", body: "A longer note stored with the item. It is kept in the library and is not drawn on the quilt." },
    { name: "Tags", body: "Words for filtering the library. Separate them with commas." },
    {
      name: "Unique Name on Device",
      body: "When this is on, Sync, Display, Sync Photo, Display Photo, Sync Video, Display Video, Play Playlist, and Sync Playlist use this item's own filename. When it is off, they use the display_ names. A new photo or video starts from Default Unique Name on Device in Settings, which is off until you change it. Play uploads a file when the rendered quilt is newer than the last send. Saving a video leaves the mp4 where it was, so Play leaves that video on the Go. Sync Playlist leaves a unique file that is already on the Go where it is.",
    },
    {
      name: "Discontinuous 3D Model",
      body: "Splits the picture at a sudden jump in depth, so a near edge does not smear into the background. Off keeps one smooth surface.",
    },
    {
      name: "Gap",
      body: "Shown while Discontinuous 3D Model is on. Black leaves the side of a depth drop empty. Background stretches the farther color forward.",
    },
  ];
  if (flags.video || flags.stereo) {
    items.push({
      name: "Depth Model",
      body: "The model for this item. With no choice saved, a video uses Depth Model Videos and a photo uses Depth Model Photos. Pick another model to keep that choice. RAFT and DEFOM use the two eyes, and they are listed only for a side by side item. Choose the model, then Save. A new model runs depth again.",
    });
  }
  if (flags.video) {
    items.push(
      {
        name: "Depth Interpolation",
        body: "Off, which is how a new video starts, gives every frame its own height map. On skips frames and fills the ones between. Frame Skip stays hidden until this is on.",
      },
      {
        name: "Frame Skip",
        body: "How many frames pass between height maps, from 1 to 240. It starts at about a quarter of the frame rate, so 24 fps starts at 6 and 12 fps starts at 3. A video that already has interpolation on keeps its skip.",
      },
      {
        name: "Download Depth Map",
        body: "Saves the depth map of the first frame. The button stays off until that map is ready.",
      },
      {
        name: "Apply Audio to Existing File",
        body: "Writes Volume onto the saved video and leaves the picture alone. It stays off while the video is rendering, and until an mp4 exists. Save stores the volume. Render builds a new picture that includes it. This button changes the soundtrack of the file you already have.",
      },
      {
        name: "Volume",
        body: "The soundtrack level, from -60 dB to 10 dB. A new video starts at -25 dB.",
      },
    );
  } else if (flags.stereo) {
    items.push({
      name: "Download Depth Map",
      body: "Saves the depth map. The button stays off until that map is ready.",
    });
  }
  if (!flags.quilt && !flags.weaved) {
    items.push({
      name: "Configure VR",
      body: "Opens Side by Side. Layout is Left Right or Top Down. Eye Order chooses which eye comes first. A change here saves immediately, and depth runs again. Turning Side by Side off clears that layout.",
    });
  }
  items.push({
    name: "Add to Playlists",
    body: "Opens the playlist list. Save in that dialog updates which playlists include this item. Framing, depth, volume, and the rest of this page stay as they are.",
  });
  return items;
}

function adjustmentItems(): HelpItem[] {
  return [
    { name: "Brightness", body: "From -1 to 1. 0 leaves the photo as it is. This is the last color step." },
    { name: "Contrast", body: "From -1 to 1, around mid gray. 0 leaves contrast as it is." },
    { name: "Saturation", body: "From -1 to 1. 0 leaves the color strength as it is. It runs after hue and before warmth." },
    { name: "Warmth", body: "From -1 to 1. It shifts the picture toward amber or blue, together with Tint." },
    { name: "Tint", body: "From -1 to 1. It shifts the picture toward green or magenta, together with Warmth." },
    { name: "Hue", body: "From -180 to 180 degrees. 0 leaves the hues as they are. This is the first color step." },
    { name: "Reset", body: "Sets brightness, contrast, saturation, warmth, tint, and hue back to 0." },
  ];
}

function layerItems(): HelpItem[] {
  return [
    { name: "Add Box", body: "Adds a colored rectangle. It starts at the focus depth." },
    { name: "Add Text", body: "Adds a text layer. It starts at the focus depth. An empty text layer is not drawn." },
    {
      name: "Add Image",
      body: "Adds a JPEG or PNG. The box starts centered, in the shape of the picture, at the focus depth. Fit keeps the whole picture inside the box. Fill covers the box and crops what does not fit. Match Shape sets the box back to the picture's shape. Replace Image chooses a different file. A transparent PNG stays transparent. The picture can be up to 20 MB.",
    },
    {
      name: "Move",
      body: "Selects that layer so you can drag it on the 2D preview. Press it again to let go. Selecting a layer switches the preview to 2D. The handle at the bottom right resizes it, and the handles follow the rotation.",
    },
    {
      name: "Expand and Collapse",
      body: "Shows or hides that layer's controls. The layer stays on the photo either way. A layer starts expanded. Move still works while the controls are hidden.",
    },
    { name: "Text", body: "The words on a text layer." },
    { name: "Color", body: "The box fill, or the text color. An image uses its own pixels." },
    { name: "Font", body: "A font installed on the server. A new text layer uses DejaVu Sans." },
    { name: "Text Size", body: "A fraction of the tile height, from 0.02 to 0.4." },
    { name: "Left, Middle, and Right", body: "Where the text sits across its box." },
    { name: "Top, Middle, and Bottom", body: "Where the text sits from the top of the box to the bottom. Middle on both rows puts the text in the center of the box. A new text layer starts at the top." },
    { name: "Bold and Italic", body: "The style of the text." },
    {
      name: "X, Y, Width, and Height",
      body: "Fractions of the framed tile. X and Y start at the top left. Width and height stay at least 0.05.",
    },
    { name: "Corner Radius", body: "Boxes and images. 0 is square. 0.5 rounds the corner by half of the shorter side. On an image, it clips the picture." },
    { name: "Rotation", body: "Degrees clockwise around the center of the box, from 0 to 360." },
    { name: "Opacity", body: "From 0 to 1. 0 is clear and 1 is solid." },
    {
      name: "Depth",
      body: "0 is far and 1 is near. The layer is a flat plane at that depth. The photo covers it where the photo is closer. Depth 1 keeps the layer in front of the photo.",
    },
    {
      name: "Thickness",
      body: "Text and boxes, from 0 to 1. It extrudes the face back toward the photo. The center view shows the front. An outer view shows the side. A new text or box starts at 0.10. An image stays flat.",
    },
    { name: "Enabled", body: "A layer that is off is not drawn." },
    { name: "Remove Box, Remove Text, and Remove Image", body: "Deletes that layer from the photo." },
  ];
}
