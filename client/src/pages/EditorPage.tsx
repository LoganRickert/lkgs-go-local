import { Box, Clapperboard, Download, Image as ImageIcon, Loader2, Maximize, Monitor, MoveHorizontal, RotateCcw, RotateCw, Save } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Layer, type Photo, type Playlist } from "../api";
import type { Grade } from "../grade";
import { isVr180 } from "../project";
import { DepthView } from "../components/DepthView";
import { SendMeter } from "../components/SendMeter";
import { GoCanvas } from "../components/GoCanvas";
import { LayerCard } from "../components/LayerCard";
import { SecondsInput, WholeNumberInput } from "../components/SecondsInput";
import { useStatus } from "../status";

const RENDER_KINDS = new Set(["depth", "quilt", "video"]);

function whenText(value: string | null | undefined): string {
  if (!value) return "Not yet";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not yet";
  return date.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
}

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

function defaultFrameSkip(fps: number): number {
  const rate = Math.min(60, Math.max(1, Math.round(fps)));
  return Math.min(240, Math.max(1, Math.floor((rate + 2) / 4)));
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
  const playlistDialog = useRef<HTMLDialogElement>(null);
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
  const [busy, setBusy] = useState<"" | "save" | "render" | "display" | "rotate" | "audio" | "depth">("");
  const [syncDisplay, setSyncDisplay] = useState(false);
  const [showVr, setShowVr] = useState(false);
  const [playlistQuery, setPlaylistQuery] = useState("");
  const [playlistDraft, setPlaylistDraft] = useState<number[]>([]);
  const [playlistSaving, setPlaylistSaving] = useState(false);
  const [playlistError, setPlaylistError] = useState("");
  const [sendOpen, setSendOpen] = useState(false);
  const [videoBytes, setVideoBytes] = useState<number | null>(null);
  const [videoFps, setVideoFps] = useState<number | null>(null);
  const [phase, setPhase] = useState("");
  const [sendProgress, setSendProgress] = useState<{ sent: number; total: number } | null>(null);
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
    api.settings().then((settings) => setVideoFps(settings.video_fps)).catch(() => undefined);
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
    const timer = window.setInterval(poll, 3000);
    return () => {
      cancel = true;
      window.clearInterval(timer);
    };
  }, [id, photo?.id, photo?.media_type, photo?.video_status]);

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

  useEffect(() => {
    if (photo?.media_type !== "video" || (photo.source_duration ?? 0) > 0) return;
    let cancel = false;
    let timer = 0;
    const load = (attempt: number) => {
      api.photo(id).then((fresh) => {
        if (cancel) return;
        if (fresh.source_duration > 0) {
          setPhoto((current) => (current && current.id === id ? { ...current, source_duration: fresh.source_duration } : current));
          return;
        }
        if (attempt < 4) timer = window.setTimeout(() => load(attempt + 1), 1000);
      }).catch(() => {
        if (!cancel && attempt < 4) timer = window.setTimeout(() => load(attempt + 1), 1000);
      });
    };
    load(0);
    return () => {
      cancel = true;
      window.clearTimeout(timer);
    };
  }, [id, photo?.media_type, photo?.source_duration]);

  const depthMax = 200;
  const uploadedQuilt = photo?.media_type === "quilt";
  const showVideoProgress = photo?.media_type === "video" && (photo.video_status === "rendering" || busy === "render");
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

  function openPlaylists() {
    setPlaylistQuery("");
    setPlaylistDraft([...(photo?.playlist_ids ?? [])]);
    setPlaylistError("");
    playlistDialog.current?.showModal();
  }

  async function savePlaylists(event: FormEvent) {
    event.preventDefault();
    if (!photo || playlistSaving) return;
    setPlaylistSaving(true);
    setPlaylistError("");
    saving.current = true;
    try {
      const saved = await api.savePhoto(id, { playlist_ids: playlistDraft });
      setPhoto((current) => (current ? { ...current, playlist_ids: saved.playlist_ids } : saved));
      playlistDialog.current?.close();
      setStatus("Playlists saved");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Playlists could not be saved";
      setPlaylistError(message);
    } finally {
      saving.current = false;
      setPlaylistSaving(false);
    }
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
      if (job.sent_bytes != null && job.total_bytes) {
        setSendProgress({ sent: job.sent_bytes, total: job.total_bytes });
      } else {
        setSendProgress(null);
      }
      if (job.status === "done") return "done";
      if (job.status === "failed" || job.error) throw new Error(job.error || "The job failed");
      const delay = job.total_bytes ? 1000 : 3000;
      await new Promise((resolve) => window.setTimeout(resolve, delay));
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
      if (busy !== "save" && busy !== "render") {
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

  async function onApplyAudio() {
    if (!photo) return;
    setBusy("audio");
    setError("");
    setPhase("Applying Audio");
    setStatus("Applying Audio");
    try {
      const saved = await api.applyAudio(id, photo.audio_gain_db ?? -25);
      setPhoto(saved);
      setStatus("Audio Applied");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Audio failed";
      setError(message);
      setStatus(message);
    } finally {
      setBusy("");
      setPhase("");
    }
  }

  async function saveVideo(render: boolean) {
    if (!body) return;
    setBusy(render ? "render" : "save");
    saving.current = true;
    cancelRequested.current = false;
    setError("");
    try {
      setPhase("Saving");
      setStatus("Saving");
      const saved = await api.savePhoto(id, body);
      setPhoto(saved);
      if (saved.depth_status === "queued" || saved.depth_status === "running") {
        const jobs = await api.jobs(true);
        const depth = jobs.filter((job) => job.photo_id === id && job.kind === "depth").at(-1);
        if (depth && (depth.status === "queued" || depth.status === "running")) {
          setPhase("Preparing the frame");
          setStatus("Preparing the frame");
          activeJob.current = depth.id;
          const frame = await waitForJob(depth.id, 30 * 60 * 1000);
          activeJob.current = null;
          if (frame === "cancelled") {
            setPhoto(await api.photo(id));
            setStatus("Cancelled");
            return;
          }
          setPhoto(await api.photo(id));
        }
      }
      if (!render) {
        setStatus("Saved");
        return;
      }
      setPhase("Rendering");
      setStatus("Rendering");
      const job = await api.render(id);
      activeJob.current = job.job_id;
      const outcome = await waitForJob(job.job_id, 6 * 60 * 60 * 1000);
      activeJob.current = null;
      setPhoto(await api.photo(id));
      setStatus(outcome === "cancelled" ? "Cancelled" : "Rendered");
    } catch (err) {
      const message = err instanceof Error ? err.message : render ? "Render failed" : "Save failed";
      setError(message);
      setStatus(message);
    } finally {
      saving.current = false;
      setBusy("");
      setPhase("");
    }
  }

  async function onRender() {
    await saveVideo(true);
  }

  async function onSave() {
    if (photo?.media_type === "video") {
      await saveVideo(false);
      return;
    }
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
      if (photo.media_type === "video" && body) {
        saving.current = true;
        try {
          setPhase("Saving");
          setStatus("Saving");
          const saved = await api.savePhoto(id, body);
          setPhoto(saved);
          if (!saved.has_quilt) {
            setError("Render the video before sending it");
            setStatus("Render the video before sending it");
            return;
          }
        } finally {
          saving.current = false;
        }
      }
      setPhase("Syncing");
      setStatus("Syncing");
      const job = await api.displayPhoto(id, deviceId, syncDisplay);
      activeJob.current = job.job_id;
      const outcome = await waitForJob(job.job_id, 360000);
      const shown = photo?.media_type === "video" ? "Video is on the device" : "Photo is on the device";
      setStatus(outcome === "cancelled" ? "Cancelled" : shown);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Sync failed";
      setError(message);
      setStatus(message);
    } finally {
      activeJob.current = null;
      setBusy("");
      setPhase("");
      setSendProgress(null);
    }
  }

  async function onDisplayFrame() {
    setBusy("display");
    setError("");
    cancelRequested.current = false;
    activeJob.current = null;
    try {
      if (!photo || photo.depth_status !== "done") {
        setError("Wait for the frame before sending it");
        setStatus("Wait for the frame before sending it");
        return;
      }
      if (body) {
        setPhase("Saving");
        setStatus("Saving");
        const saved = await api.savePhoto(id, body);
        setPhoto(saved);
        if (saved.depth_status !== "done") {
          setError("Wait for the frame before sending it");
          setStatus("Wait for the frame before sending it");
          return;
        }
      }
      setPhase("Syncing");
      setStatus("Syncing");
      const job = await api.displayPhoto(id, deviceId, syncDisplay, true);
      activeJob.current = job.job_id;
      const outcome = await waitForJob(job.job_id, 360000);
      setStatus(outcome === "cancelled" ? "Cancelled" : "Photo is on the device");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Sync failed";
      setError(message);
      setStatus(message);
    } finally {
      activeJob.current = null;
      setBusy("");
      setPhase("");
      setSendProgress(null);
    }
  }

  async function onStereo(pack: "" | "lr" | "tb", eye: "" | "lr" | "rl") {
    if (!photo) return;
    const next = {
      ...photo,
      stereo_pack: pack,
      stereo_eye: eye,
      depth_source: pack === "" && (photo.depth_source === "raft" || photo.depth_source === "defom") ? "" : photo.depth_source,
    } as Photo;
    setPhoto(next);
    setError("");
    setStatus(pack ? "Saving Side by Side" : "Clearing Side by Side");
    try {
      const saved = await api.savePhoto(id, payload(next));
      if (!saving.current) setPhoto(saved);
      setStatus(pack ? "Marked as Side by Side" : "Cleared Side by Side");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Save failed";
      setError(message);
      setStatus(message);
    }
  }

  async function onRecalculateDepth() {
    setBusy("depth");
    saving.current = true;
    setError("");
    setPhase("Recalculating Height Map");
    setStatus("Recalculating Height Map");
    try {
      if (body) await api.savePhoto(id, body);
      await api.retry(id);
      setPhoto(await api.photo(id));
    } catch (err) {
      const message = err instanceof Error ? err.message : "Height map failed";
      setError(message);
      setStatus(message);
    } finally {
      saving.current = false;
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
                depthEdge={photo.depth_edge || ""}
                stereoPack={photo.stereo_pack || ""}
                stereoEye={photo.stereo_eye || ""}
                viewRoll={photo.view_roll ?? 0}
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
                stereoPack={photo.stereo_pack || ""}
                stereoEye={photo.stereo_eye || ""}
                viewRoll={photo.view_roll ?? 0}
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
                  title={
                    photo.media_type === "video"
                      ? "Save these settings and the first frame height map."
                      : uploadedQuilt
                        ? "Save the library details. The quilt file stays as it was uploaded."
                        : "Save this photo and build the quilt."
                  }
                  onClick={onSave}
                  disabled={busy !== ""}
                  aria-busy={busy === "save"}
                >
                  <Save size={18} strokeWidth={1.75} aria-hidden="true" />
                  Save
                </button>
                {photo.media_type === "video" && (
                  <button
                    type="button"
                    title="Render the video that is sent to the device."
                    onClick={onRender}
                    disabled={busy !== ""}
                    aria-busy={busy === "render"}
                  >
                    <Clapperboard size={18} strokeWidth={1.75} aria-hidden="true" />
                    Render
                  </button>
                )}
                {photo.media_type === "video" && (renderPhase === "running" || (photo.video_status === "rendering" && renderPhase !== "queued") || !photo.has_quilt) ? (
                  <button
                    type="button"
                    className="secondary icon-button pin-end"
                    disabled
                    title={photo.has_quilt ? "Download is available when this render is waiting or finished." : "Render the video before downloading it."}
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
                    {photo.media_type === "video" && (
                      <button
                        type="button"
                        className="secondary"
                        title="Sync this frame to the device now."
                        onClick={() => void onDisplayFrame()}
                        disabled={busy !== "" || photo.depth_status !== "done"}
                        aria-busy={busy === "display"}
                      >
                        Sync Photo
                      </button>
                    )}
                    <button type="button" title={photo.media_type === "video" ? "Sync this video to the device now." : "Sync this photo to the device now."} onClick={onDisplay} disabled={busy !== ""} aria-busy={busy === "display"}>
                      {photo.media_type === "video" ? "Sync Video" : "Sync Photo"}
                    </button>
                    <label className="checks">
                      <input
                        type="checkbox"
                        title="Also send the playlist deck and the now playing file."
                        checked={syncDisplay}
                        onChange={(event) => setSyncDisplay(event.target.checked)}
                        disabled={busy !== ""}
                      />
                      Sync Playlist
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
              {(busy === "save" || busy === "render" || busy === "display" || busy === "rotate" || busy === "depth") && phase && (
                <div className="working-stack">
                  <div className="working-row">
                    <p className="notice working" role="status">
                      <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />
                      {phase}
                    </p>
                    {busy === "display" && (
                      <button type="button" className="secondary" title="Stop this send." onClick={onCancel}>
                        Cancel
                      </button>
                    )}
                    {busy === "render" && photo.media_type === "video" && (
                      <button type="button" className="secondary" title="Stop this video render." onClick={onCancelRender}>
                        Cancel Render
                      </button>
                    )}
                  </div>
                  {sendProgress && <SendMeter sent={sendProgress.sent} total={sendProgress.total} />}
                </div>
              )}
              {error && <p className="error" role="alert">{error}</p>}
              {photo.media_type === "video" && photo.video_status === "rendering" && busy !== "save" && busy !== "render" && (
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
              {photo.media_type === "video" && (
                <div className="spread output-times">
                  <p className="muted">Saved {whenText(photo.saved_at)}</p>
                  <p className="muted">Rendered {whenText(photo.rendered_at)}</p>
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
                {(image ? isVr180(image.naturalWidth, image.naturalHeight, photo.stereo_pack) : isVr180(photo.image_width, photo.image_height, photo.stereo_pack)) ? (
                  <button
                    type="button"
                    className="secondary"
                    title="Run the height map again for this frame."
                    onClick={onRecalculateDepth}
                    disabled={busy !== "" || (photo.depth_status !== "done" && photo.depth_status !== "failed")}
                    aria-busy={busy === "depth"}
                  >
                    Recalculate Height Map
                  </button>
                ) : (
                  <>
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
                  </>
                )}
              </div>
              {photo.media_type === "video" && (
                <>
                  <label>
                    Start (seconds)
                    <SecondsInput
                      value={photo.clip_start}
                      max={(photo.source_duration ?? 0) > 0 ? photo.source_duration : undefined}
                      onChange={(clip_start) => update({ clip_start })}
                    />
                  </label>
                  <label>
                    End (seconds)
                    <SecondsInput
                      value={photo.clip_end}
                      max={(photo.source_duration ?? 0) > 0 ? photo.source_duration : undefined}
                      onChange={(clip_end) => update({ clip_end })}
                    />
                  </label>
                  {photo.video_status === "failed" && <p className="notice bad">Video Failed</p>}
                </>
              )}
              {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") &&
                !(image && isVr180(image.naturalWidth, image.naturalHeight, photo.stereo_pack)) && (
                  <p className="muted">The frame shows the left eye. That eye is square for a side by side pair.</p>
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
              {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && (
                <label>
                  <span className="label-row"><span>Rotation</span><span className="muted">{Math.round(photo.view_roll ?? 0)}°</span></span>
                  <input type="range" min={-45} max={45} step={1} value={Math.min(45, Math.max(-45, photo.view_roll ?? 0))} onChange={(event) => update({ view_roll: Number(event.target.value) })} />
                </label>
              )}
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
              <label className="checks">
                <input
                  type="checkbox"
                  checked={photo.depth_edge === "black" || photo.depth_edge === "background"}
                  onChange={(event) => update({ depth_edge: event.target.checked ? "black" : "" })}
                />
                Discontinuous 3D Model
              </label>
              {(photo.depth_edge === "black" || photo.depth_edge === "background") && (
                <>
                  <label>
                    Gap
                    <select
                      value={photo.depth_edge}
                      onChange={(event) => update({ depth_edge: event.target.value === "background" ? "background" : "black" })}
                    >
                      <option value="black">Black</option>
                      <option value="background">Background</option>
                    </select>
                  </label>
                  <p className="muted">Black leaves the side of a depth drop empty. Background stretches the farther color forward.</p>
                </>
              )}
              {(photo.media_type === "video" || photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && (
                <>
                  <label>
                    Depth Method
                    <select
                      value={
                        (photo.stereo_pack === "lr" || photo.stereo_pack === "tb") &&
                        (photo.depth_source === "raft" || photo.depth_source === "defom")
                          ? photo.depth_source
                          : ""
                      }
                      onChange={(event) => update({ depth_source: event.target.value === "raft" || event.target.value === "defom" ? event.target.value : "" })}
                    >
                      <option value="">Depth Anything</option>
                      {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && <option value="raft">RAFT</option>}
                      {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && <option value="defom">DEFOM</option>}
                    </select>
                  </label>
                  {photo.media_type === "video" && (
                    <>
                      <label className="checks">
                        <input
                          type="checkbox"
                          checked={photo.depth_interpolate !== false}
                          onChange={(event) => update({ depth_interpolate: event.target.checked })}
                        />
                        Depth Interpolation
                      </label>
                      {photo.depth_interpolate !== false && (
                        <label>
                          Frame Skip
                          <WholeNumberInput
                            value={Math.min(240, Math.max(1, Math.round(photo.depth_stride ?? defaultFrameSkip(videoFps ?? 24))))}
                            min={1}
                            max={240}
                            onChange={(depth_stride) => update({ depth_stride })}
                          />
                          <span className="muted">
                            {videoFps == null
                              ? "Frames between height maps."
                              : `Frames between height maps. The default is ${defaultFrameSkip(videoFps)} at ${videoFps} fps.`}
                          </span>
                        </label>
                      )}
                    </>
                  )}
                  {photo.depth_url ? (
                    <a
                      className="button secondary"
                      href={`/api/photos/${id}/height`}
                      title={photo.media_type === "video" ? "Download the height map of the first frame." : "Download the height map."}
                    >
                      <Download size={18} strokeWidth={1.75} aria-hidden="true" />
                      Download Height Map
                    </a>
                  ) : (
                    <button type="button" className="secondary" disabled title="The height map is not ready.">
                      <Download size={18} strokeWidth={1.75} aria-hidden="true" />
                      Download Height Map
                    </button>
                  )}
                </>
              )}
              {photo.media_type === "video" && (
                <>
                  <button
                    type="button"
                    className="secondary"
                    disabled={!photo.has_quilt || photo.video_status === "rendering" || busy !== ""}
                    title="Rewrite the soundtrack on the saved video. The picture stays as it is."
                    onClick={() => void onApplyAudio()}
                  >
                    {busy === "audio" ? "Applying Audio" : "Apply Audio to Existing File"}
                  </button>
                  <label>
                    <span className="label-row">
                      <span>Volume</span>
                      <span className="muted">{Math.round(photo.audio_gain_db ?? -25)} dB</span>
                    </span>
                    <input
                      type="range"
                      min={-60}
                      max={10}
                      step={1}
                      value={Math.min(Math.max(Math.round(photo.audio_gain_db ?? -25), -60), 10)}
                      onChange={(event) => update({ audio_gain_db: Number(event.target.value) })}
                    />
                  </label>
                </>
              )}
              {photo.media_type !== "quilt" && (
                <>
                  <button
                    type="button"
                    className="secondary"
                    title="Mark this as side by side."
                    aria-expanded={showVr}
                    aria-controls="editor-vr"
                    onClick={() => setShowVr((open) => !open)}
                  >
                    Configure VR
                  </button>
                  {showVr && (
                    <div id="editor-vr" className="upload-extra">
                      <label className="checks">
                        <input
                          type="checkbox"
                          checked={photo.stereo_pack === "lr" || photo.stereo_pack === "tb"}
                          disabled={busy !== ""}
                          onChange={(event) => {
                            if (event.target.checked) {
                              void onStereo(photo.stereo_pack === "tb" ? "tb" : "lr", photo.stereo_eye === "rl" ? "rl" : "lr");
                              return;
                            }
                            void onStereo("", "");
                          }}
                        />
                        Side by Side
                      </label>
                      {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && (
                        <div className="upload-playlist">
                          <label>
                            Layout
                            <select
                              value={photo.stereo_pack}
                              disabled={busy !== ""}
                              onChange={(event) => void onStereo(event.target.value === "tb" ? "tb" : "lr", photo.stereo_eye === "rl" ? "rl" : "lr")}
                            >
                              <option value="lr">Left Right</option>
                              <option value="tb">Top Down</option>
                            </select>
                          </label>
                          <label>
                            Eye Order
                            <select
                              value={photo.stereo_eye === "rl" ? "rl" : "lr"}
                              disabled={busy !== ""}
                              onChange={(event) => void onStereo(photo.stereo_pack === "tb" ? "tb" : "lr", event.target.value === "rl" ? "rl" : "lr")}
                            >
                              <option value="lr">Left Eye, Right Eye</option>
                              <option value="rl">Right Eye, Left Eye</option>
                            </select>
                          </label>
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}
              <button
                type="button"
                className="secondary"
                title="Choose which playlists include this item."
                onClick={openPlaylists}
                disabled={busy !== ""}
              >
                Add to Playlists
              </button>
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
      <dialog className="dialog" ref={playlistDialog} aria-labelledby="edit-playlists">
        <form onSubmit={(event) => void savePlaylists(event)}>
          <h2 id="edit-playlists">Add to Playlists</h2>
          <label>
            Find a Playlist
            <input
              type="search"
              value={playlistQuery}
              onChange={(event) => setPlaylistQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") event.preventDefault();
              }}
            />
          </label>
          <p className="muted">{playlistDraft.length} selected</p>
          <div className="playlist-picker" role="group" aria-label="Playlists">
            {playlists
              .filter((item) => item.name.toLowerCase().includes(playlistQuery.trim().toLowerCase()))
              .slice()
              .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }))
              .map((playlist) => (
                <label className="checks" key={playlist.id}>
                  <input
                    type="checkbox"
                    checked={playlistDraft.includes(playlist.id)}
                    disabled={playlistSaving}
                    onChange={(event) => {
                      setPlaylistDraft((current) =>
                        event.target.checked ? [...current, playlist.id] : current.filter((item) => item !== playlist.id),
                      );
                    }}
                  />
                  {playlist.name}
                </label>
              ))}
          </div>
          {playlists.length === 0 && <p className="muted">No playlists yet.</p>}
          {playlists.length > 0 && !playlists.some((item) => item.name.toLowerCase().includes(playlistQuery.trim().toLowerCase())) && (
            <p className="muted">No matching playlists.</p>
          )}
          {playlistError && <p className="error">{playlistError}</p>}
          <div className="row playlist-actions">
            <button type="submit" title="Save playlist membership." disabled={playlistSaving}>
              {playlistSaving ? "Saving" : "Save"}
            </button>
            <button type="button" className="secondary" title="Close without changing playlists." onClick={() => playlistDialog.current?.close()} disabled={playlistSaving}>
              Cancel
            </button>
          </div>
        </form>
      </dialog>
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
    depth_edge: photo.depth_edge === "black" || photo.depth_edge === "background" ? photo.depth_edge : "",
    depth_source: photo.depth_source === "raft" || photo.depth_source === "defom" ? photo.depth_source : "",
    depth_interpolate: photo.depth_interpolate !== false,
    depth_stride: Math.min(240, Math.max(1, Math.round(photo.depth_stride ?? defaultFrameSkip(24)))),
    clip_start: photo.clip_start ?? 0,
    clip_end: photo.clip_end ?? 0,
    video_rotation: photo.video_rotation ?? 0,
    view_roll: photo.view_roll ?? 0,
    audio_gain_db: photo.audio_gain_db ?? -25,
    stereo_pack: photo.stereo_pack === "lr" || photo.stereo_pack === "tb" ? photo.stereo_pack : "",
    stereo_eye: photo.stereo_eye === "rl" ? "rl" : photo.stereo_pack === "lr" || photo.stereo_pack === "tb" ? "lr" : "",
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
