import { Box, Download, Image as ImageIcon, Loader2, Maximize, Monitor, MoveHorizontal, RotateCcw, RotateCw, Save } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Layer, type Photo, type Playlist } from "../api";
import type { Grade } from "../grade";
import { DepthView } from "../components/DepthView";
import { GoCanvas } from "../components/GoCanvas";
import { LayerCard } from "../components/LayerCard";
import { useStatus } from "../status";

const RENDER_KINDS = new Set(["depth", "quilt", "video"]);

function videoWaitText(
  job: { id: number; message: string },
  jobs: { id: number; status: string; kind: string }[],
): string {
  const frame = job.message.startsWith("Frame ") ? job.message.split(",")[0] : "";
  const place = jobs.filter(
    (item) => item.status === "queued" && RENDER_KINDS.has(item.kind) && item.id <= job.id,
  ).length;
  const line = place > 0 ? `${place} in line` : "";
  if (frame && line) return `Waiting. ${frame}, ${line}`;
  if (frame) return `Waiting. ${frame}`;
  if (line) return `Waiting, ${line}`;
  return "Waiting to Render";
}

function fileSize(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${bytes} B`;
}

const emptyLayer = (kind: Layer["kind"]): Layer => ({
  kind,
  text: kind === "text" ? "Label" : "",
  color: kind === "text" ? "#ffffff" : "#000000",
  opacity: 1,
  x: 0.15,
  y: 0.15,
  w: kind === "text" ? 0.7 : 0.4,
  h: kind === "text" ? 0.28 : 0.25,
  font_size: 0.06,
  font: "dejavu-sans",
  bold: false,
  italic: false,
  align: "left",
  radius: 0,
  rotation: 0,
  depth: 1,
  blend: false,
  sliced: false,
  enabled: true,
});

export function EditorPage() {
  const params = useParams();
  const navigate = useNavigate();
  const id = Number(params.id);
  const deleteDialog = useRef<HTMLDialogElement>(null);
  const [photo, setPhoto] = useState<Photo | null>(null);
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [devices, setDevices] = useState<{ id: number; label: string }[]>([]);
  const [deviceId, setDeviceId] = useState(0);
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [depth, setDepth] = useState<HTMLImageElement | null>(null);
  const [show3d, setShow3d] = useState(false);
  const [showFocus, setShowFocus] = useState(true);
  const [activeLayer, setActiveLayer] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "save" | "display" | "sync" | "rotate">("");
  const [syncDisplay, setSyncDisplay] = useState(false);
  const [sendOpen, setSendOpen] = useState(false);
  const [videoBytes, setVideoBytes] = useState<number | null>(null);
  const [phase, setPhase] = useState("");
  const [renderMessage, setRenderMessage] = useState("");
  const [renderJobId, setRenderJobId] = useState<number | null>(null);
  const [renderPhase, setRenderPhase] = useState("");
  const activeJob = useRef<number | null>(null);
  const cancelRequested = useRef(false);
  const saving = useRef(false);
  const setStatus = useStatus();

  useEffect(() => {
    if (!sendOpen || !photo || photo.media_type !== "video") {
      setVideoBytes(null);
      return;
    }
    if (!photo.has_quilt) {
      setVideoBytes(0);
      return;
    }
    let alive = true;
    // A one-byte read reports the finished file, including the one a new render will replace.
    fetch(`/api/photos/${id}/quilt`, { headers: { Range: "bytes=0-0" } })
      .then(async (response) => {
        const total = Number((response.headers.get("content-range") || "").split("/").pop());
        const length = response.status === 206 && Number.isFinite(total) && total > 0
          ? total
          : Number(response.headers.get("content-length") || 0);
        await (response.status === 206 ? response.arrayBuffer() : response.body?.cancel());
        if (alive) setVideoBytes(response.ok && length > 0 ? length : 0);
      })
      .catch(() => {
        if (alive) setVideoBytes(0);
      });
    return () => {
      alive = false;
    };
  }, [sendOpen, photo?.media_type, photo?.has_quilt, photo?.video_status, id]);

  useEffect(() => {
    api.photo(id).then(setPhoto).catch((err: Error) => setError(err.message));
    api.playlists().then(setPlaylists).catch(() => undefined);
    api.devices().then((rows) => {
      setDevices(rows);
      if (rows[0]) setDeviceId(rows[0].id);
    }).catch(() => undefined);
  }, [id]);

  useEffect(() => {
    if (!photo || photo.depth_status === "done" || photo.depth_status === "failed") return;
    const timer = window.setInterval(() => {
      api.photo(id).then((fresh) => {
        if (!saving.current) setPhoto(fresh);
      }).catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [photo?.depth_status, id]);

  useEffect(() => {
    if (!photo || photo.media_type !== "video" || photo.video_status !== "rendering") {
      setRenderMessage("");
      setRenderJobId(null);
      setRenderPhase("");
      return;
    }
    let cancel = false;
    const poll = () => {
      api.jobs(true).then(async (jobs) => {
        if (cancel) return;
        const match = jobs.filter((job) => job.photo_id === id && job.kind === "video").at(-1);
        if (!match) {
          setRenderJobId(null);
          setRenderPhase("");
          const fresh = await api.photo(id);
          if (!cancel && !saving.current) setPhoto(fresh);
          return;
        }
        setRenderJobId(match.id);
        setRenderPhase(match.status);
        if (match.status === "queued") {
          setRenderMessage(videoWaitText(match, jobs));
          return;
        }
        if (match.message) {
          setRenderMessage(match.message);
          return;
        }
        const fresh = await api.photo(id);
        if (!cancel && !saving.current) setPhoto(fresh);
      }).catch(() => undefined);
    };
    poll();
    const timer = window.setInterval(poll, 700);
    return () => {
      cancel = true;
      window.clearInterval(timer);
    };
  }, [photo?.media_type, photo?.video_status, id]);

  useEffect(() => {
    if (!photo?.portrait_url) return;
    let cancel = false;
    loadImage(photo.portrait_url).then((img) => {
      if (!cancel) setImage(img);
    }).catch(() => undefined);
    if (photo.depth_url) {
      loadImage(photo.depth_url).then((img) => {
        if (!cancel) setDepth(img);
      }).catch(() => undefined);
    }
    return () => {
      cancel = true;
    };
  }, [photo?.portrait_url, photo?.depth_url]);

  const depthMax = 200;
  const uploadedQuilt = photo?.media_type === "quilt";
  const showVideoProgress = photo?.media_type === "video" && (photo.video_status === "rendering" || busy === "save");
  const waiting = photo && !uploadedQuilt && photo.depth_status !== "done" && (photo.depth_status === "failed" || !showVideoProgress);
  const body = useMemo(() => photo && payload(photo), [photo]);

  if (!photo) {
    return (
      <>
        <h1>Edit Photo</h1>
        <p className="error">{error}</p>
      </>
    );
  }

  function update(patch: Partial<Photo>) {
    setPhoto({ ...photo!, ...patch });
  }

  async function waitForJob(jobId: number, timeoutMs: number) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      if (cancelRequested.current) {
        cancelRequested.current = false;
        await api.cancelJob(jobId);
      }
      const job = await api.job(jobId);
      if (job.status === "cancelled") return "cancelled";
      if (job.kind === "video" && job.status === "queued") {
        const jobs = await api.jobs(true);
        const text = videoWaitText(job, jobs);
        setPhase(text);
        setStatus(text);
      } else if (job.message) {
        setPhase(job.message);
        setStatus(job.message);
      }
      if (job.status === "done") return "done";
      if (job.status === "failed" || job.error) throw new Error(job.error || "The job failed");
      await new Promise((resolve) => window.setTimeout(resolve, 700));
    }
    throw new Error("The job is still running");
  }

  async function onCancelRender() {
    cancelRequested.current = true;
    setError("");
    let jobId = renderJobId ?? activeJob.current;
    if (!jobId) {
      const jobs = await api.jobs(true);
      jobId = jobs.filter((job) => job.photo_id === id && job.kind === "video").at(-1)?.id ?? null;
    }
    if (!jobId) return;
    setPhase("Cancelling");
    setStatus("Cancelling");
    try {
      await api.cancelJob(jobId);
      if (busy !== "save") {
        setPhoto(await api.photo(id));
        setRenderMessage("");
        setRenderJobId(null);
        setStatus("Cancelled");
        setPhase("");
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Cancel failed";
      setError(message);
      setStatus(message);
    }
  }

  async function onCancel() {
    cancelRequested.current = true;
    setPhase("Cancelling");
    setStatus("Cancelling");
    const jobId = activeJob.current;
    if (jobId) {
      try {
        await api.cancelJob(jobId);
      } catch (err) {
        const message = err instanceof Error ? err.message : "Cancel failed";
        setError(message);
        setStatus(message);
      }
    }
  }

  async function saveAndRender() {
    if (!body) return;
    setPhase("Saving");
    setStatus("Saving");
    setError("");
    const saved = await api.savePhoto(id, body);
    setPhoto(saved);
    if (saved.media_type === "quilt") return "done";
    setPhase("Rendering");
    setStatus("Rendering");
    const job = await api.render(id);
    activeJob.current = saved.media_type === "video" ? job.job_id : null;
    const limit = saved.media_type === "video" ? 6 * 60 * 60 * 1000 : 180000;
    const outcome = await waitForJob(job.job_id, limit);
    activeJob.current = null;
    if (outcome === "cancelled") return "cancelled";
    setPhoto(await api.photo(id));
    return "done";
  }

  async function onSave() {
    setBusy("save");
    saving.current = true;
    try {
      const outcome = await saveAndRender();
      if (outcome === "cancelled") {
        setPhoto(await api.photo(id));
        setStatus("Cancelled");
        return;
      }
      const pushed = await api.pushPhoto(id);
      if (pushed.job_ids.length) {
        setPhase("Sending");
        setStatus("Sending");
        for (const jobId of pushed.job_ids) {
          await waitForJob(jobId, 360000);
        }
        const count = pushed.job_ids.length;
        setStatus(count === 1 ? "Sent to 1 Device" : `Sent to ${count} Devices`);
      } else {
        setStatus("Saved");
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Save failed";
      setError(message);
      setStatus(message);
    } finally {
      saving.current = false;
      setBusy("");
      setPhase("");
    }
  }

  async function onDisplay() {
    setBusy("display");
    setError("");
    cancelRequested.current = false;
    activeJob.current = null;
    try {
      if (!photo?.has_quilt) {
        setError("Save the photo before sending it");
        return;
      }
      setPhase("Displaying");
      setStatus("Displaying");
      const job = await api.displayPhoto(id, deviceId, syncDisplay);
      activeJob.current = job.job_id;
      const outcome = await waitForJob(job.job_id, 360000);
      setStatus(outcome === "cancelled" ? "Cancelled" : "Photo is on the device");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Display failed";
      setError(message);
      setStatus(message);
    } finally {
      activeJob.current = null;
      setBusy("");
      setPhase("");
    }
  }

  async function onRotate(direction: "cw" | "ccw") {
    setBusy("rotate");
    setError("");
    setPhase(direction === "cw" ? "Rotating Right" : "Rotating Left");
    setStatus(direction === "cw" ? "Rotating Right" : "Rotating Left");
    try {
      if (body) await api.savePhoto(id, body);
      const saved = await api.rotatePhoto(id, direction);
      setImage(null);
      setDepth(null);
      setShow3d(false);
      setPhoto(saved);
      setStatus(direction === "cw" ? "Rotated Right" : "Rotated Left");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Rotate failed";
      setError(message);
      setStatus(message);
    } finally {
      setBusy("");
      setPhase("");
    }
  }

  async function onSync() {
    setBusy("sync");
    setError("");
    cancelRequested.current = false;
    activeJob.current = null;
    try {
      if (!photo?.has_quilt) {
        setError("Save the photo before sending it");
        return;
      }
      setPhase("Syncing");
      setStatus("Syncing");
      const job = await api.syncPhoto(id, deviceId);
      activeJob.current = job.job_id;
      const outcome = await waitForJob(job.job_id, 360000);
      setStatus(outcome === "cancelled" ? "Cancelled" : "Photo synced");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Sync failed";
      setError(message);
      setStatus(message);
    } finally {
      activeJob.current = null;
      setBusy("");
      setPhase("");
    }
  }

  return (
    <>
      <div className="editor">
        {uploadedQuilt ? (
          <div className="editor-stage">
            <div className="stage">
              <img className="quilt-tile" src={`/api/photos/${id}/tile`} alt={photo.title || "Quilt preview"} />
            </div>
          </div>
        ) : (
        <div className="editor-stage">
          <div className="stage">
            {show3d ? (
              <DepthView
                image={image}
                depth={depth}
                fitMode={photo.fit_mode}
                panX={photo.pan_x}
                panY={photo.pan_y}
                zoom={photo.zoom}
                focus={photo.focus}
                showFocus={showFocus}
                depthScale={photo.depth_scale}
                grade={photoGrade(photo)}
                layers={photo.layers}
              />
            ) : (
              <GoCanvas
                image={image}
                depth={depth}
                fitMode={photo.fit_mode}
                panX={photo.pan_x}
                panY={photo.pan_y}
                zoom={photo.zoom}
                focus={photo.focus}
                showFocus={showFocus}
                grade={photoGrade(photo)}
                layers={photo.layers}
                activeLayer={activeLayer}
                onLayerChange={updateLayer}
                onPan={(pan_x, pan_y) => update({ pan_x, pan_y })}
              />
            )}
          </div>
          <div className="segment">
            <button type="button" className="secondary" title="Fit the photo to the height of the tile." aria-pressed={photo.fit_mode === "cover"} onClick={() => update({ fit_mode: "cover" })}>
              <Maximize size={18} strokeWidth={1.75} aria-hidden="true" />
              <span className="tip">Fit to Screen</span>
            </button>
            <button type="button" className="secondary" title="Fit the photo to the width of the tile." aria-pressed={photo.fit_mode === "width"} onClick={() => update({ fit_mode: "width" })}>
              <MoveHorizontal size={18} strokeWidth={1.75} aria-hidden="true" />
              <span className="tip">Fit to Width</span>
            </button>
            <button type="button" className="secondary" title="Show the flat preview." aria-pressed={!show3d} onClick={() => setShow3d(false)}>
              <ImageIcon size={18} strokeWidth={1.75} aria-hidden="true" />
              <span className="tip">2D View</span>
            </button>
            <button type="button" className="secondary" title="Show the photo as a depth relief." aria-pressed={show3d} onClick={() => setShow3d(true)}>
              <Box size={18} strokeWidth={1.75} aria-hidden="true" />
              <span className="tip">3D View</span>
            </button>
          </div>
        </div>
        )}
        <div className="page-stack">
          <h1 className="editor-heading">{photo.title || "Edit Photo"}</h1>
          <section className="panel" aria-labelledby="output-heading">
            <h2 id="output-heading">Output</h2>
            <div className="page-stack">
              <div className="actions">
                <button
                  type="button"
                  title={uploadedQuilt ? "Save the library details. The quilt file stays as it was uploaded." : "Save this photo and build the quilt."}
                  onClick={onSave}
                  disabled={busy !== ""}
                  aria-busy={busy === "save"}
                >
                  <Save size={18} strokeWidth={1.75} aria-hidden="true" />
                  Save
                </button>
                {photo.media_type === "video" && (renderPhase === "running" || (photo.video_status === "rendering" && renderPhase !== "queued") || !photo.has_quilt) ? (
                  <button
                    type="button"
                    className="secondary icon-button pin-end"
                    disabled
                    title={photo.has_quilt ? "Download is available when this render is waiting or finished." : "Save the video before downloading it."}
                    aria-label="Download Video"
                  >
                    <Download size={18} strokeWidth={1.75} aria-hidden="true" />
                  </button>
                ) : (
                  <a
                    className="button secondary icon-button pin-end"
                    href={`/api/photos/${id}/quilt`}
                    title={photo.media_type === "video" ? "Download the last finished video." : "Download the quilt image. A custom sidecar is included in a zip."}
                    aria-label={photo.media_type === "video" ? "Download Video" : "Download Quilt"}
                  >
                    <Download size={18} strokeWidth={1.75} aria-hidden="true" />
                  </a>
                )}
                {devices.length > 0 && (
                  <button
                    type="button"
                    className="secondary"
                    title={sendOpen ? "Hide the device send controls." : "Show the device send controls."}
                    aria-expanded={sendOpen}
                    aria-controls="output-send"
                    onClick={() => setSendOpen((open) => !open)}
                  >
                    <Monitor size={18} strokeWidth={1.75} aria-hidden="true" />
                    Send
                  </button>
                )}
              </div>
              {sendOpen && devices.length > 0 && (
                <div className="fields" id="output-send">
                  <label>
                    Device
                    <select title="Device that receives this photo." value={deviceId} onChange={(event) => setDeviceId(Number(event.target.value))} disabled={busy !== ""}>
                      {devices.map((device) => (
                        <option key={device.id} value={device.id}>{device.label}</option>
                      ))}
                    </select>
                  </label>
                  <div className="actions">
                    <button type="button" className="secondary" title={photo.media_type === "video" ? "Send this video's file to the device. This does not change what is playing." : "Send this photo's file to the device. This does not change what is playing."} onClick={onSync} disabled={busy !== ""} aria-busy={busy === "sync"}>
                      {photo.media_type === "video" ? "Sync Video" : "Sync Photo"}
                    </button>
                    <button type="button" title={photo.media_type === "video" ? "Show this video on the device now." : "Show this photo on the device now."} onClick={onDisplay} disabled={busy !== ""} aria-busy={busy === "display"}>
                      {photo.media_type === "video" ? "Display Video" : "Display Photo"}
                    </button>
                    <label className="checks">
                      <input
                        type="checkbox"
                        title="Also send the playlist deck and the now playing file."
                        checked={syncDisplay}
                        onChange={(event) => setSyncDisplay(event.target.checked)}
                        disabled={busy !== ""}
                      />
                      Sync Display
                    </label>
                  </div>
                  {photo.media_type === "video" && (
                    <p className="label-row">
                      <span>Video Size</span>
                      <span className="muted">{videoBytes === null ? "Checking" : videoBytes > 0 ? fileSize(videoBytes) : "No video yet"}</span>
                    </p>
                  )}
                </div>
              )}
              {(busy === "save" || busy === "display" || busy === "sync" || busy === "rotate") && phase && (
                <div className="working-row">
                  <p className="notice working" role="status">
                    <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />
                    {phase}
                  </p>
                  {(busy === "display" || busy === "sync") && (
                    <button type="button" className="secondary" title="Stop this send." onClick={onCancel}>
                      Cancel
                    </button>
                  )}
                  {busy === "save" && photo.media_type === "video" && (
                    <button type="button" className="secondary" title="Stop this video render." onClick={onCancelRender}>
                      Cancel Render
                    </button>
                  )}
                </div>
              )}
              {error && <p className="error" role="alert">{error}</p>}
              {photo.media_type === "video" && photo.video_status === "rendering" && busy !== "save" && (
                <div className="working-row">
                  <p className="notice working" role="status">
                    <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />
                    {renderMessage || "Rendering Video"}
                  </p>
                  <button type="button" className="secondary" title="Stop this video render." onClick={onCancelRender}>
                    Cancel Render
                  </button>
                </div>
              )}
            </div>
          </section>
          {waiting && (
            <p className={photo.depth_status === "failed" ? "notice bad" : "notice"}>
              {photo.depth_status === "failed" ? "Depth Failed" : photo.media_type === "video" ? "Preparing Video" : "Preparing Photo"}
              {photo.queue_position ? `, ${photo.queue_position} in line` : ""}
            </p>
          )}
          {photo.depth_status === "failed" && (
            <div>
              <button type="button" title="Run depth estimation again." onClick={() => api.retry(id).then(() => api.photo(id).then(setPhoto))}>
                Retry Depth
              </button>
            </div>
          )}
          {photo.duplicate_of && <p className="panel muted">Matches photo {photo.duplicate_of}</p>}
          {!uploadedQuilt && <section className="panel" aria-labelledby="framing-heading">
            <h2 id="framing-heading">Framing</h2>
            <div className="fields">
              <div className="actions">
                <button
                  type="button"
                  className="secondary"
                  title="Turn the photo left. Depth runs again."
                  onClick={() => onRotate("ccw")}
                  disabled={busy !== ""}
                  aria-busy={busy === "rotate"}
                >
                  <RotateCcw size={18} strokeWidth={1.75} aria-hidden="true" />
                  Rotate Left
                </button>
                <button
                  type="button"
                  className="secondary"
                  title="Turn the photo right. Depth runs again."
                  onClick={() => onRotate("cw")}
                  disabled={busy !== ""}
                  aria-busy={busy === "rotate"}
                >
                  <RotateCw size={18} strokeWidth={1.75} aria-hidden="true" />
                  Rotate Right
                </button>
              </div>
              {photo.media_type === "video" && (
                <>
                  <label>
                    Start (seconds)
                    <input type="number" min={0} step={0.1} value={photo.clip_start} onChange={(event) => update({ clip_start: Number(event.target.value) })} />
                  </label>
                  <label>
                    End (seconds)
                    <input type="number" min={0} step={0.1} value={photo.clip_end} onChange={(event) => update({ clip_end: Number(event.target.value) })} />
                  </label>
                  <p className="muted">Rotation {photo.video_rotation}°.</p>
                  {photo.video_status === "failed" && <p className="notice bad">Video Failed</p>}
                </>
              )}
              <label>
                <span className="label-row"><span>Size</span><span className="muted">{Math.max(photo.zoom, 1).toFixed(2)}</span></span>
                <input type="range" min={1} max={4} step={0.05} value={Math.max(photo.zoom, 1)} onChange={(event) => update({ zoom: Number(event.target.value) })} />
              </label>
              <label>
                <span className="label-row"><span>Focus</span><span className="muted">{photo.focus.toFixed(2)}</span></span>
                <input type="range" min={0} max={1} step={0.01} value={photo.focus} onChange={(event) => update({ focus: Number(event.target.value) })} />
              </label>
              <label className="checks">
                <input type="checkbox" checked={showFocus} onChange={(event) => setShowFocus(event.target.checked)} />
                Show Focus
              </label>
              <label>
                <span className="label-row"><span>Depth</span><span className="muted">{Math.min(photo.depth_scale, depthMax).toFixed(1)}</span></span>
                <input type="range" min={0} max={depthMax} step={0.1} value={Math.min(photo.depth_scale, depthMax)} onChange={(event) => update({ depth_scale: Number(event.target.value) })} />
              </label>
            </div>
          </section>}
          <section className="panel" aria-labelledby="details-heading">
            <h2 id="details-heading">Details</h2>
            <div className="fields">
              <label>
                Title
                <input value={photo.title} onChange={(event) => update({ title: event.target.value })} />
              </label>
              <label>
                Description
                <textarea value={photo.description} onChange={(event) => update({ description: event.target.value })} />
              </label>
              <label>
                Tags
                <input value={photo.tags.join(", ")} onChange={(event) => update({ tags: event.target.value.split(",").map((tag) => tag.trim()).filter(Boolean) })} />
              </label>
              <label className="checks">
                <input type="checkbox" checked={photo.unique_on_device} onChange={(event) => update({ unique_on_device: event.target.checked })} />
                Unique Name on Device
              </label>
              {photo.unique_on_device && <p className="muted">Unique files stay on the Go. The device cannot delete them.</p>}
              <fieldset>
                <legend>Playlists</legend>
                {playlists.map((playlist) => (
                  <label className="checks" key={playlist.id}>
                    <input
                      type="checkbox"
                      checked={photo.playlist_ids.includes(playlist.id)}
                      onChange={(event) => {
                        const next = event.target.checked
                          ? [...photo.playlist_ids, playlist.id]
                          : photo.playlist_ids.filter((item) => item !== playlist.id);
                        update({ playlist_ids: next });
                      }}
                    />
                    {playlist.name}
                  </label>
                ))}
              </fieldset>
              {photo.media_type === "video" && (
                <label>
                  <span className="label-row">
                    <span>Volume</span>
                    <span className="muted">{Math.round(photo.audio_gain_db ?? -5)} dB</span>
                  </span>
                  <input
                    type="range"
                    min={-60}
                    max={10}
                    step={1}
                    value={Math.min(Math.max(Math.round(photo.audio_gain_db ?? -5), -60), 10)}
                    onChange={(event) => update({ audio_gain_db: Number(event.target.value) })}
                  />
                </label>
              )}
            </div>
          </section>
          {!uploadedQuilt && <section className="panel" aria-labelledby="adjustments-heading">
            <h2 id="adjustments-heading">Adjustments</h2>
            <div className="fields">
              {adjustmentFields.map((field) => (
                <label key={field.key}>
                  <span className="label-row">
                    <span>{field.label}</span>
                    <span className="muted">{field.format(photo[field.key] ?? 0)}</span>
                  </span>
                  <input
                    type="range"
                    min={field.min}
                    max={field.max}
                    step={field.step}
                    value={photo[field.key] ?? 0}
                    onChange={(event) => update({ [field.key]: Number(event.target.value) })}
                  />
                </label>
              ))}
              <button
                type="button"
                className="secondary"
                title="Clear the color adjustments."
                onClick={() => update({ brightness: 0, contrast: 0, saturation: 0, warmth: 0, tint: 0, hue: 0 })}
              >
                Reset
              </button>
            </div>
          </section>}
          {!uploadedQuilt && <section className="panel" aria-labelledby="layers-heading">
            <h2 id="layers-heading">Layers</h2>
            <div className="page-stack">
              {photo.layers.map((layer, index) => (
                <LayerCard
                  key={index}
                  layer={readyLayer(layer)}
                  active={activeLayer === index}
                  onChange={(patch) => updateLayer(index, patch)}
                  onActive={() => {
                    if (activeLayer === index) {
                      setActiveLayer(null);
                      return;
                    }
                    setActiveLayer(index);
                    setShow3d(false);
                  }}
                  onRemove={() => {
                    update({ layers: photo.layers.filter((_, item) => item !== index) });
                    setActiveLayer((current) => {
                      if (current === null) return null;
                      if (current === index) return null;
                      return current > index ? current - 1 : current;
                    });
                  }}
                />
              ))}
              <div className="actions">
                <button type="button" className="secondary" title="Add a colored box layer." onClick={() => addLayer("rect")}>Add Box</button>
                <button type="button" className="secondary" title="Add a text layer." onClick={() => addLayer("text")}>Add Text</button>
              </div>
            </div>
          </section>}
        </div>
      </div>
      <div className="actions delete-row">
        <button type="button" className="danger" title="Remove this photo from the library." onClick={() => deleteDialog.current?.showModal()} disabled={busy !== ""}>
          Delete Photo
        </button>
      </div>
      <dialog className="dialog" ref={deleteDialog} aria-labelledby="delete-photo">
        <h2 id="delete-photo">Delete Photo</h2>
        <p>This removes the photo, the original file, and the quilt from the library.</p>
        <div className="row">
          <button
            type="button"
            className="danger"
            title="Delete this photo, the original file, and the quilt."
            onClick={() => {
              api.deletePhoto(id).then(() => navigate("/library")).catch((err: Error) => {
                setError(err.message);
                setStatus(err.message);
                deleteDialog.current?.close();
              });
            }}
          >
            Delete Photo
          </button>
          <button type="button" className="secondary" title="Keep this photo." onClick={() => deleteDialog.current?.close()}>Cancel</button>
        </div>
      </dialog>
    </>
  );

  function updateLayer(index: number, patch: Partial<Layer>) {
    update({ layers: photo!.layers.map((layer, item) => (item === index ? { ...readyLayer(layer), ...patch } : readyLayer(layer))) });
  }

  function addLayer(kind: Layer["kind"]) {
    const layers = [...photo!.layers.map(readyLayer), { ...emptyLayer(kind), depth: photo!.focus }];
    update({ layers });
    setActiveLayer(layers.length - 1);
    setShow3d(false);
  }
}

function readyLayer(layer: Layer): Layer {
  return {
    ...layer,
    font: layer.font || "dejavu-sans",
    bold: layer.bold ?? false,
    italic: layer.italic ?? false,
    align: layer.align ?? "left",
    radius: layer.radius ?? 0,
    rotation: layer.rotation ?? 0,
    sliced: layer.sliced ?? false,
  };
}

function payload(photo: Photo) {
  return {
    title: photo.title,
    description: photo.description,
    tags: photo.tags,
    unique_on_device: photo.unique_on_device,
    fit_mode: photo.fit_mode,
    pan_x: photo.pan_x,
    pan_y: photo.pan_y,
    zoom: photo.zoom,
    focus: photo.focus,
    brightness: photo.brightness ?? 0,
    contrast: photo.contrast ?? 0,
    saturation: photo.saturation ?? 0,
    warmth: photo.warmth ?? 0,
    tint: photo.tint ?? 0,
    hue: photo.hue ?? 0,
    depth_scale: photo.depth_scale,
    clip_start: photo.clip_start ?? 0,
    clip_end: photo.clip_end ?? 0,
    video_rotation: photo.video_rotation ?? 0,
    audio_gain_db: photo.audio_gain_db ?? -5,
    layers: photo.layers,
    playlist_ids: photo.playlist_ids,
  };
}

const adjustmentFields: {
  key: "brightness" | "contrast" | "saturation" | "warmth" | "tint" | "hue";
  label: string;
  min: number;
  max: number;
  step: number;
  format: (value: number) => string;
}[] = [
  { key: "brightness", label: "Brightness", min: -1, max: 1, step: 0.01, format: (value) => value.toFixed(2) },
  { key: "contrast", label: "Contrast", min: -1, max: 1, step: 0.01, format: (value) => value.toFixed(2) },
  { key: "saturation", label: "Saturation", min: -1, max: 1, step: 0.01, format: (value) => value.toFixed(2) },
  { key: "warmth", label: "Warmth", min: -1, max: 1, step: 0.01, format: (value) => value.toFixed(2) },
  { key: "tint", label: "Tint", min: -1, max: 1, step: 0.01, format: (value) => value.toFixed(2) },
  { key: "hue", label: "Hue", min: -180, max: 180, step: 1, format: (value) => `${Math.round(value)}°` },
];

function photoGrade(photo: Photo): Grade {
  return {
    brightness: photo.brightness ?? 0,
    contrast: photo.contrast ?? 0,
    saturation: photo.saturation ?? 0,
    warmth: photo.warmth ?? 0,
    tint: photo.tint ?? 0,
    hue: photo.hue ?? 0,
  };
}

function loadImage(url: string) {
  return fetch(url, { credentials: "include" })
    .then((response) => response.blob())
    .then(
      (blob) =>
        new Promise<HTMLImageElement>((resolve, reject) => {
          const img = new Image();
          img.onload = () => resolve(img);
          img.onerror = () => reject(new Error("Image failed"));
          img.src = URL.createObjectURL(blob);
        }),
    );
}
