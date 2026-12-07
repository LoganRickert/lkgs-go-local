import { Aperture, FileImage, FileJson, FolderOpen, Image as ImageIcon, ImageDown, ImagePlus, Layers, ListMusic, Loader2, Smartphone, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, AuthError, type Photo, type Playlist } from "../api";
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
  const [sidecarName, setSidecarName] = useState("");
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [playlistChoice, setPlaylistChoice] = useState("");
  const [pendingName, setPendingName] = useState("");
  const [draftName, setDraftName] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    api.playlists().then(setPlaylists).catch((reason: Error) => setStatus(reason.message));
  }, [setStatus]);

  async function send(files: File[]) {
    if (!files.length || sending.current) return;
    sending.current = true;
    if (inputRef.current) inputRef.current.value = "";
    setBusy(true);
    setError("");
    const totalBytes = files.reduce((sum, file) => sum + Math.max(file.size, 1), 0);
    let finishedBytes = 0;
    setProgress({ done: 0, total: files.length, fraction: 0 });
    setStatus(`Uploading 1 of ${files.length}`);
    const photos: Photo[] = [];
    const failed: string[] = [];
    try {
      for (let index = 0; index < files.length; index += 1) {
        const file = files[index];
        setStatus(`Uploading ${index + 1} of ${files.length}`);
        try {
          const photo = await api.uploadPhoto(file, (loaded) => {
            const current = Math.min(Math.max(loaded, 0), Math.max(file.size, 1));
            setProgress({
              done: index,
              total: files.length,
              fraction: Math.min(1, (finishedBytes + current) / totalBytes),
            });
          });
          photos.push(photo);
        } catch (reason) {
          if (reason instanceof AuthError) throw reason;
          const message = reason instanceof Error ? reason.message : "Upload failed";
          failed.push(file.name ? `${file.name}: ${message}` : message);
        }
        finishedBytes += Math.max(file.size, 1);
        setProgress({ done: index + 1, total: files.length, fraction: Math.min(1, finishedBytes / totalBytes) });
      }
      if (!photos.length) throw new Error(failed[0] || "No photo was uploaded");
      const ids = photos.map((photo) => photo.id);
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
      if (failed.length) setStatus(`${photos.length} uploaded, ${failed.length} failed`);
      navigate(`/editor/${photos[0].id}`);
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "Upload failed";
      setError(failed.length ? failed.join(" ") : message);
      setStatus(message);
      sending.current = false;
      setBusy(false);
      setProgress(null);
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
      <section className="panel" aria-labelledby="upload-playlist">
        <h2 id="upload-playlist" className="with-icon"><ListMusic size={18} strokeWidth={1.75} aria-hidden="true" /> Playlist</h2>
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
          {progress ? `Uploading ${Math.min(progress.done + 1, progress.total)} of ${progress.total}` : over ? "Release to Upload" : "Drop Photos Here"}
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
        </ul>
        <button
          type="button"
          disabled={busy}
          onClick={() => inputRef.current?.click()}
        >
          <FolderOpen size={18} strokeWidth={1.75} aria-hidden="true" />
          Choose Photos
        </button>
        <input
          ref={inputRef}
          id="photo-files"
          className="photo-file"
          type="file"
          accept="image/*,.heic,.heif,.hif,.avif,.jpg,.jpeg,.png,.webp,.gif,.tif,.tiff,.bmp"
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
      </div>
    </>
  );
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
