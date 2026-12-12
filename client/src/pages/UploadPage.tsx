import { Aperture, Blend, FileImage, FileJson, FolderOpen, Image as ImageIcon, ImageDown, ImagePlus, Layers, ListMusic, Loader2, Smartphone, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, AuthError, type Photo, type Playlist } from "../api";
import { ClipDialog, type ClipChoice } from "../components/ClipDialog";
import { useStatus } from "../status";

export function UploadPage() {
  const navigate = useNavigate();
  const setStatus = useStatus();
  const inputRef = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);
  const sending = useRef(false);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number; fraction: number } | null>(null);
  const [error, setError] = useState("");
  const [quiltName, setQuiltName] = useState("");
  const [weavedFiles, setWeavedFiles] = useState<File[]>([]);
  const [sidecarName, setSidecarName] = useState("");
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [playlistChoice, setPlaylistChoice] = useState("");
  const [showPlaylist, setShowPlaylist] = useState(false);
  const [showVr, setShowVr] = useState(false);
  const [importSbs, setImportSbs] = useState(false);
  const [stereoPack, setStereoPack] = useState<"lr" | "tb">("lr");
  const [stereoEye, setStereoEye] = useState<"lr" | "rl">("lr");
  const [pendingName, setPendingName] = useState("");
  const [draftName, setDraftName] = useState("");
  const [clips, setClips] = useState<File[]>([]);
  const [fps, setFps] = useState(24);
  const [videoEnabled, setVideoEnabled] = useState(false);
  const [phone, setPhone] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const pendingPhotos = useRef<File[]>([]);

  useEffect(() => {
    api.playlists().then(setPlaylists).catch((reason: Error) => setStatus(reason.message));
    api.settings().then((settings) => setFps(settings.video_fps)).catch(() => undefined);
    api.session().then((state) => setVideoEnabled(state.video_enabled)).catch(() => undefined);
    setPhone(phonePhotoPicker());
  }, [setStatus]);

  async function uploadAll(photos: File[], videos: ClipChoice[]) {
    const chosen = videos.filter((clip) => clip.include);
    const total = photos.length + chosen.length;
    if (!total) {
      setError("Nothing to upload");
      setStatus("Nothing to upload");
      return;
    }
    sending.current = true;
    setBusy(true);
    setError("");
    setProgress({ done: 0, total, fraction: 0 });
    setStatus(`Uploading 1 of ${total}`);
    const uploaded: Photo[] = [];
    const failed: string[] = [];
    let finished = 0;
    const step = async (label: string, task: () => Promise<Photo>) => {
      setStatus(`Uploading ${finished + 1} of ${total}`);
      try {
        uploaded.push(await task());
      } catch (reason) {
        if (reason instanceof AuthError) throw reason;
        const message = reason instanceof Error ? reason.message : "Upload failed";
        failed.push(label ? `${label}: ${message}` : message);
      }
      finished += 1;
      setProgress({ done: finished, total, fraction: finished / total });
    };
    try {
      for (const file of photos) {
        const stereo = importSbs ? { pack: stereoPack, eye: stereoEye } : undefined;
        await step(file.name, () => api.uploadPhoto(file, stereo, (loaded) => {
          const current = Math.min(Math.max(loaded, 0), Math.max(file.size, 1));
          setProgress({
            done: finished,
            total,
            fraction: (finished + current / Math.max(file.size, 1)) / total,
          });
        }));
      }
      for (const clip of chosen) {
        await step(clip.file.name, () => api.uploadVideo(clip.file, {
          start: clip.start,
          end: clip.end,
          rotation: clip.rotation,
          stereo_pack: importSbs ? stereoPack : "",
          stereo_eye: importSbs ? stereoEye : "",
        }, (loaded, size) => {
          setProgress({
            done: finished,
            total,
            fraction: (finished + loaded / Math.max(size, 1)) / total,
          });
        }));
      }
      if (!uploaded.length) throw new Error(failed[0] || "No file was uploaded");
      const ids = uploaded.map((photo) => photo.id);
      let playlistId = playlistChoice === "new" ? 0 : Number(playlistChoice);
      if (playlistChoice === "new") {
        const title = pendingName.trim();
        if (!title) throw new Error("Name the playlist first");
        const created = await api.createPlaylist({
          name: title,
          transition: "HardCut",
          transition_duration_ms: 0,
          duration_ms: 10000,
        });
        playlistId = created.id;
      }
      if (playlistId) await api.addPlaylistPhotos(playlistId, ids);
      if (failed.length) setStatus(`${uploaded.length} uploaded, ${failed.length} failed`);
      navigate(`/editor/${uploaded[0].id}`);
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Upload failed";
      setError(failed.length ? failed.join(" ") : message);
      setStatus(message);
      sending.current = false;
      setBusy(false);
      setProgress(null);
    }
  }

  async function uploadWeaves(files: File[]) {
    if (!files.length || sending.current) return;
    sending.current = true;
    setBusy(true);
    setError("");
    setStatus(`Uploading 1 of ${files.length}`);
    const uploaded: Photo[] = [];
    const failed: string[] = [];
    try {
      for (let index = 0; index < files.length; index += 1) {
        const file = files[index];
        setStatus(`Uploading ${index + 1} of ${files.length}`);
        try {
          uploaded.push(await api.uploadWeaved(file));
        } catch (reason) {
          if (reason instanceof AuthError) throw reason;
          const message = reason instanceof Error ? reason.message : "Upload failed";
          failed.push(`${file.name}: ${message}`);
        }
      }
      if (!uploaded.length) throw new Error(failed[0] || "No file was uploaded");
      if (failed.length) setStatus(`${uploaded.length} uploaded, ${failed.length} failed`);
      navigate(`/editor/${uploaded[0].id}`);
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Upload failed";
      setError(failed.length ? failed.join(" ") : message);
      setStatus(message);
      sending.current = false;
      setBusy(false);
    }
  }

  async function send(files: File[]) {
    if (!files.length || sending.current) return;
    if (inputRef.current) inputRef.current.value = "";
    const photos = files.filter((file) => !isVideo(file));
    const videos = files.filter(isVideo);
    if (!videos.length) {
      await uploadAll(photos, []);
      return;
    }
    pendingPhotos.current = photos;
    setClips(videos);
    try {
      const state = await api.session();
      if (!state.video_enabled) {
        setClips([]);
        setError("Video needs ffmpeg. Photos in this drop can still upload.");
        if (photos.length) await uploadAll(photos, []);
      }
    } catch (reason) {
      setClips([]);
      const message = reason instanceof Error ? reason.message : "Upload failed";
      setError(message);
    }
  }

  const sendRef = useRef(send);
  sendRef.current = send;

  useEffect(() => {
    function onPaste(event: ClipboardEvent) {
      const target = event.target;
      if (target instanceof HTMLTextAreaElement || (target instanceof HTMLElement && target.isContentEditable)) return;
      if (target instanceof HTMLInputElement && target.type !== "file") return;
      const files = clipboardImages(event.clipboardData);
      if (!files.length) return;
      event.preventDefault();
      sendRef.current(files);
    }
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, []);

  return (
    <>
      <h1>Upload</h1>
      <div className="page-stack">
      <section className="panel" aria-labelledby="upload-options">
        <h2 id="upload-options">Import</h2>
        <div className="actions">
          <button
            type="button"
            className="secondary"
            aria-expanded={showPlaylist}
            aria-controls="upload-playlist"
            disabled={busy}
            onClick={() => setShowPlaylist((open) => !open)}
          >
            <ListMusic size={18} strokeWidth={1.75} aria-hidden="true" />
            Add to Playlist
          </button>
          <button
            type="button"
            className="secondary"
            aria-expanded={showVr}
            aria-controls="upload-vr"
            disabled={busy}
            onClick={() => setShowVr((open) => !open)}
          >
            Configure VR
          </button>
        </div>
        {showPlaylist && (
          <div id="upload-playlist" className="upload-extra">
            <div className="upload-playlist">
              <label>
                Add Uploads To
                <select value={playlistChoice} disabled={busy} onChange={(event) => setPlaylistChoice(event.target.value)}>
                  <option value="">None</option>
                  {pendingName && <option value="new">{pendingName}</option>}
                  {playlists.map((playlist) => (
                    <option key={playlist.id} value={playlist.id}>{playlist.name}</option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => {
                  setDraftName(pendingName);
                  dialog.current?.showModal();
                }}
              >
                New Playlist
              </button>
            </div>
            {playlistChoice === "new" && <p className="muted">This playlist is created when the photos upload.</p>}
          </div>
        )}
        {showVr && (
          <div id="upload-vr" className="upload-extra">
            <label className="checks">
              <input
                type="checkbox"
                checked={importSbs}
                disabled={busy}
                onChange={(event) => setImportSbs(event.target.checked)}
              />
              Import as SBS
            </label>
            {importSbs && (
              <div className="upload-playlist">
                <label>
                  Layout
                  <select value={stereoPack} disabled={busy} onChange={(event) => setStereoPack(event.target.value === "tb" ? "tb" : "lr")}>
                    <option value="lr">Left Right</option>
                    <option value="tb">Top Down</option>
                  </select>
                </label>
                <label>
                  Eye Order
                  <select value={stereoEye} disabled={busy} onChange={(event) => setStereoEye(event.target.value === "rl" ? "rl" : "lr")}>
                    <option value="lr">Left Eye, Right Eye</option>
                    <option value="rl">Right Eye, Left Eye</option>
                  </select>
                </label>
              </div>
            )}
          </div>
        )}
      </section>
      <section
        className={`panel photo-drop${over ? " over" : ""}${busy ? " busy" : ""}`}
        aria-labelledby="upload-photos"
        onClick={(event) => {
          if (busy || (event.target as HTMLElement).closest("button")) return;
          inputRef.current?.click();
        }}
        onDragEnter={(event) => {
          event.preventDefault();
          dragDepth.current += 1;
          setOver(true);
        }}
        onDragOver={(event) => {
          event.preventDefault();
          event.dataTransfer.dropEffect = "copy";
        }}
        onDragLeave={(event) => {
          event.preventDefault();
          dragDepth.current = Math.max(0, dragDepth.current - 1);
          if (dragDepth.current === 0) setOver(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          dragDepth.current = 0;
          setOver(false);
          send(Array.from(event.dataTransfer.files));
        }}
      >
        <span className="photo-mark" aria-hidden="true">
          {busy ? <Loader2 className="spin" size={28} strokeWidth={1.75} /> : over ? <ImageDown size={28} strokeWidth={1.75} /> : <ImagePlus size={28} strokeWidth={1.75} />}
        </span>
        <h2 id="upload-photos">
          {progress ? `Uploading ${Math.min(progress.done + 1, progress.total)} of ${progress.total}` : over ? "Release to Upload" : "Drop Photos or Videos Here"}
        </h2>
        {progress && (
          <div className="upload-progress">
            <div
              className="upload-progress-track"
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(progress.fraction * 100)}
              aria-label={`Uploading ${Math.min(progress.done + 1, progress.total)} of ${progress.total}`}
            >
              <div className="upload-progress-fill" style={{ width: `${Math.round(progress.fraction * 100)}%` }} />
            </div>
            <p className="muted">{progress.done} of {progress.total}</p>
          </div>
        )}
        <ul className="photo-kinds">
          <li><FileImage size={14} strokeWidth={1.75} aria-hidden="true" /> JPEG</li>
          <li><ImageIcon size={14} strokeWidth={1.75} aria-hidden="true" /> PNG</li>
          <li><Smartphone size={14} strokeWidth={1.75} aria-hidden="true" /> HEIC</li>
          <li><Aperture size={14} strokeWidth={1.75} aria-hidden="true" /> AVIF</li>
          <li><FileImage size={14} strokeWidth={1.75} aria-hidden="true" /> MP4</li>
          <li><FileImage size={14} strokeWidth={1.75} aria-hidden="true" /> MKV</li>
          <li><Smartphone size={14} strokeWidth={1.75} aria-hidden="true" /> MOV</li>
        </ul>
        <button
          type="button"
          disabled={busy}
          onClick={() => inputRef.current?.click()}
        >
          <FolderOpen size={18} strokeWidth={1.75} aria-hidden="true" />
          Choose Files
        </button>
        {videoEnabled && phone && (
          <p className="muted picker-hint">
            If adding a video is slow, open the photo picker options and set Format to Current.
          </p>
        )}
        <input
          ref={inputRef}
          id="photo-files"
          className="photo-file"
          type="file"
          accept="image/*,video/*,.heic,.heif,.hif,.avif,.jpg,.jpeg,.png,.webp,.gif,.tif,.tiff,.bmp,.mp4,.m4v,.mkv,.mov"
          multiple
          disabled={busy}
          tabIndex={-1}
          aria-labelledby="upload-photos"
          onChange={(event) => send(Array.from(event.target.files || []))}
        />
        {error && <p className="notice bad" role="alert">{error}</p>}
      </section>
      <dialog className="dialog" ref={dialog}>
        <form
          className="fields"
          onSubmit={(event) => {
            event.preventDefault();
            const title = draftName.trim();
            if (!title) return;
            setPendingName(title);
            setPlaylistChoice("new");
            dialog.current?.close();
          }}
        >
          <h2>New Playlist</h2>
          <label>
            Name
            <input value={draftName} onChange={(event) => setDraftName(event.target.value)} autoFocus />
          </label>
          <div className="actions">
            <button type="submit" disabled={!draftName.trim()}>Save</button>
            <button type="button" className="secondary" onClick={() => dialog.current?.close()}>Cancel</button>
          </div>
        </form>
      </dialog>
      {clips.length > 0 && (
        <ClipDialog
          files={clips}
          fps={fps}
          onDone={(choices) => {
            setClips([]);
            void uploadAll(pendingPhotos.current, choices);
          }}
        />
      )}
      <section className="panel" aria-labelledby="upload-quilt">
      <form
        className="fields"
        onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const image = (form.elements.namedItem("quilt") as HTMLInputElement).files?.[0];
          const sidecar = (form.elements.namedItem("sidecar") as HTMLInputElement).files?.[0] || null;
          if (!image) return;
          api.uploadQuilt(image, sidecar).then((photo) => {
            navigate(`/editor/${photo.id}`);
          }).catch((reason: Error) => setStatus(reason.message));
        }}
      >
        <h2 id="upload-quilt" className="with-icon"><Layers size={18} strokeWidth={1.75} aria-hidden="true" /> Quilt</h2>
        <label className="file-pick">
          <span className="file-pick-icon" aria-hidden="true"><ImageIcon size={18} strokeWidth={1.75} /></span>
          <span className="file-pick-copy">
            <span>Quilt Image</span>
            <span className="muted">{quiltName || "JPEG or PNG"}</span>
          </span>
          <input name="quilt" type="file" accept="image/jpeg,image/png" className="photo-file" onChange={(event) => setQuiltName(event.target.files?.[0]?.name || "")} />
          <span className="button secondary">Choose File</span>
        </label>
        <label className="file-pick">
          <span className="file-pick-icon" aria-hidden="true"><FileJson size={18} strokeWidth={1.75} /></span>
          <span className="file-pick-copy">
            <span>Sidecar (Optional)</span>
            <span className="muted">{sidecarName || "JSON"}</span>
          </span>
          <input name="sidecar" type="file" accept="application/json,.json" className="photo-file" onChange={(event) => setSidecarName(event.target.files?.[0]?.name || "")} />
          <span className="button secondary">Choose File</span>
        </label>
        <button type="submit" className="secondary" disabled={!quiltName}><Upload size={18} strokeWidth={1.75} aria-hidden="true" /> Upload Quilt</button>
      </form>
      </section>
      <section className="panel" aria-labelledby="upload-weaved">
      <form
        className="fields"
        onSubmit={(event) => {
          event.preventDefault();
          void uploadWeaves(weavedFiles);
        }}
      >
        <h2 id="upload-weaved" className="with-icon"><Blend size={18} strokeWidth={1.75} aria-hidden="true" /> Weaved</h2>
        <label className="file-pick">
          <span className="file-pick-icon" aria-hidden="true"><ImageIcon size={18} strokeWidth={1.75} /></span>
          <span className="file-pick-copy">
            <span>Weaved Images</span>
            <span className="muted">{weavedFiles.length === 0 ? "JPEG or PNG" : weavedFiles.length === 1 ? weavedFiles[0].name : `${weavedFiles.length} files`}</span>
          </span>
          <input
            name="weaved"
            type="file"
            accept="image/jpeg,image/png"
            className="photo-file"
            multiple
            disabled={busy}
            onChange={(event) => setWeavedFiles(Array.from(event.target.files || []))}
          />
          <span className="button secondary">Choose Files</span>
        </label>
        <button type="submit" className="secondary" disabled={!weavedFiles.length || busy}>
          <Upload size={18} strokeWidth={1.75} aria-hidden="true" />
          {weavedFiles.length > 1 ? "Upload Weaved Files" : "Upload Weaved File"}
        </button>
      </form>
      </section>
      </div>
    </>
  );
}

function phonePhotoPicker(): boolean {
  const ua = navigator.userAgent;
  if (/iPhone|iPad|iPod/.test(ua)) return true;
  return navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
}

function isVideo(file: File): boolean {
  const extension = file.name.split(".").pop()?.toLowerCase() || "";
  return ["mp4", "m4v", "mkv", "mov"].includes(extension) || file.type.startsWith("video/");
}

function clipboardImages(data: DataTransfer | null): File[] {
  if (!data) return [];
  const found: File[] = [];
  for (const item of data.items) {
    if (item.kind !== "file" || !item.type.startsWith("image/")) continue;
    const file = item.getAsFile();
    if (file) found.push(namedPaste(file));
  }
  if (found.length > 0) return found;
  for (const file of data.files) {
    if (file.type.startsWith("image/")) found.push(namedPaste(file));
  }
  return found;
}

function namedPaste(file: File): File {
  if (file.name) return file;
  const subtype = file.type.slice("image/".length).split("+")[0] || "png";
  const extension = subtype === "jpeg" ? "jpg" : subtype;
  return new File([file], `pasted.${extension}`, { type: file.type, lastModified: file.lastModified });
}
