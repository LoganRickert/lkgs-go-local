import { Box, ChevronsDown, ChevronsUp, Clapperboard, Crop, Download, File, FileText, Film, Image as ImageIcon, Layers, Loader2, Maximize, Monitor, MoveHorizontal, RotateCcw, RotateCw, Save, SlidersHorizontal, Upload, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, DEPTH_MODELS, type DepthModel, type DepthRegion, type Layer, type Photo, type Playlist } from "../api";
import type { Grade } from "../grade";
import { stereoEye, subjectFocus, widthZoomFactor } from "../frame";
import { isVr180, vrScreenZoom } from "../project";
import { DepthLayerCard } from "../components/DepthLayerCard";
import { DepthView } from "../components/DepthView";
import { KeyframeApply } from "../components/KeyframeApply";
import { EditorHelp, PanelHeading, type EditorSection } from "../components/SectionHelp";
import { SendMeter } from "../components/SendMeter";
import { GoCanvas } from "../components/GoCanvas";
import { LayerCard } from "../components/LayerCard";
import { SecondsInput, WholeNumberInput } from "../components/SecondsInput";
import { applyChecked, clearFraming, clearLayer, clearRegion, dropKeyframe, fieldsFor, framingSet, keyframesForSave, layerKey, layerSet, nearestStop, overlayKeyframe, REGION_FIELDS, regionKey, regionSet, writeFraming, writeLayer, writeRegion } from "../keyframes";
import { placedImageBox } from "../layerDraw";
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
  valign: "top",
  radius: 0,
  rotation: 0,
  asset: "",
  fit: "contain",
  image_url: "",
  depth: 1,
  thickness: kind === "image" ? 0 : 0.1,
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
  const resetOneDialog = useRef<HTMLDialogElement>(null);
  const resetAllDialog = useRef<HTMLDialogElement>(null);
  const [photo, setPhoto] = useState<Photo | null>(null);
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [devices, setDevices] = useState<{ id: number; label: string }[]>([]);
  const [deviceId, setDeviceId] = useState(0);
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [depth, setDepth] = useState<HTMLImageElement | null>(null);
  const [ownBusy, setOwnBusy] = useState(false);
  const [show3d, setShow3d] = useState(false);
  const [help, setHelp] = useState<EditorSection | null>(null);
  const [viewTime, setViewTime] = useState<number | null>(null);
  const [applyOpen, setApplyOpen] = useState(false);
  const [intervalDraft, setIntervalDraft] = useState<string | null>(null);
  const [openDepthKeys, setOpenDepthKeys] = useState<ReadonlySet<string>>(() => new Set());
  const keyframePhoto = useRef(0);
  const portraitTime = useRef<number | null>(null);
  const [showFocus, setShowFocus] = useState(true);
  const [activeLayer, setActiveLayer] = useState<number | null>(null);
  const [activeDepth, setActiveDepth] = useState<number | null>(null);
  const [addingImage, setAddingImage] = useState(false);
  const imageFileRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "save" | "render" | "display" | "rotate" | "audio" | "depth">("");
  const [showVr, setShowVr] = useState(false);
  const [playlistQuery, setPlaylistQuery] = useState("");
  const [playlistDraft, setPlaylistDraft] = useState<number[]>([]);
  const [playlistSaving, setPlaylistSaving] = useState(false);
  const [playlistError, setPlaylistError] = useState("");
  const [sheet, setSheet] = useState<EditorSection | null>(null);
  const [sheetFull, setSheetFull] = useState(false);
  const [openSections, setOpenSections] = useState<Record<EditorSection, boolean>>({
    output: true,
    keyframes: false,
    picture: false,
    details: false,
    adjustments: false,
    layers: false,
  });
  const [videoBytes, setVideoBytes] = useState<number | null>(null);
  const [videoFps, setVideoFps] = useState<number | null>(null);
  const [modelDefaults, setModelDefaults] = useState<{ photo: DepthModel; video: DepthModel }>({ photo: "small", video: "small" });
  const [phase, setPhase] = useState("");
  const [sendProgress, setSendProgress] = useState<{ sent: number; total: number } | null>(null);
  const [resumeSend, setResumeSend] = useState<{ jobId: number; message: string; sent: number; total: number } | null>(null);
  const [localSend, setLocalSend] = useState(false);
  const [renderMessage, setRenderMessage] = useState("");
  const [renderJobId, setRenderJobId] = useState<number | null>(null);
  const [renderPhase, setRenderPhase] = useState("");
  const activeJob = useRef<number | null>(null);
  const cancelRequested = useRef(false);
  const saving = useRef(false);
  const resumeCancelling = useRef(false);
  const setStatus = useStatus();

  useEffect(() => {
    if (!photo || photo.media_type !== "video") {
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
  }, [photo?.media_type, photo?.has_quilt, photo?.video_status, id]);

  useEffect(() => {
    api.photo(id).then(setPhoto).catch((err: Error) => setError(err.message));
    api.settings().then((settings) => {
      setVideoFps(settings.video_fps);
      setModelDefaults({ photo: settings.depth_model, video: settings.video_depth_model || settings.depth_model });
    }).catch(() => undefined);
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
    if (busy === "display" || localSend) {
      setResumeSend(null);
      return;
    }
    let cancel = false;
    const look = () => {
      api.jobs(true).then(async (jobs) => {
        if (cancel) return;
        const match = jobs.find((job) => job.photo_id === id && (job.kind === "display" || job.kind === "sync") && (job.status === "queued" || job.status === "running"));
        if (!match) {
          resumeCancelling.current = false;
          setResumeSend(null);
          return;
        }
        const job = await api.job(match.id);
        if (cancel) return;
        if (job.status !== "queued" && job.status !== "running") {
          resumeCancelling.current = false;
          setResumeSend(null);
          return;
        }
        setResumeSend({
          jobId: job.id,
          message: resumeCancelling.current ? "Cancelling" : (job.message || "Sending"),
          sent: job.sent_bytes ?? 0,
          total: job.total_bytes ?? 0,
        });
      }).catch(() => undefined);
    };
    look();
    const timer = window.setInterval(look, 1000);
    return () => {
      cancel = true;
      window.clearInterval(timer);
    };
  }, [id, busy, localSend]);

  useEffect(() => {
    if (!photo || photo.media_type !== "video") return;
    if (keyframePhoto.current === photo.id) return;
    keyframePhoto.current = photo.id;
    portraitTime.current = Math.max(0, photo.clip_start || 0);
    setViewTime(null);
  }, [photo]);

  const keyOn = photo?.media_type === "video" && photo.keyframes_enabled === true;
  const keyInterval = Math.min(3600, Math.max(0.1, photo?.keyframe_interval || 1));
  const fps = Math.max(1, videoFps ?? 24);
  const clipStart = Math.max(0, photo?.clip_start ?? 0);
  const stepTime = Math.max(0, viewTime ?? clipStart);
  const frameIndex = Math.max(0, Math.round(stepTime * fps));
  const sourceDuration = Math.max(0, photo?.source_duration ?? 0);
  const clipEndField = photo?.clip_end ?? 0;
  const clipEnd = clipEndField > clipStart
    ? (sourceDuration > 0 ? Math.min(clipEndField, sourceDuration) : clipEndField)
    : (sourceDuration > clipStart ? sourceDuration : clipStart);
  const frameCap = Math.max(0, Math.floor(clipEnd * fps + 1e-6));
  const keyTimes = photo?.keyframes?.map((row) => row.time) ?? [];
  const previousStop = nearestStop(stepTime, -1, keyInterval, keyTimes, clipStart, clipEnd);
  const nextStop = nearestStop(stepTime, 1, keyInterval, keyTimes, clipStart, clipEnd);
  const shown = useMemo(() => (photo && keyOn ? overlayKeyframe(photo, stepTime) : photo), [photo, keyOn, stepTime]);
  const viewFocus = useMemo(() => {
    if (!shown?.auto_focus || !depth) return shown?.focus ?? photo?.focus ?? 0.5;
    return subjectFocus(depth, shown.fit_mode, shown.pan_x, shown.pan_y, shown.zoom, photo?.stereo_pack || "", photo?.stereo_eye || "");
  }, [shown, depth, photo?.focus, photo?.stereo_pack, photo?.stereo_eye]);
  const ownDepthKey = useMemo(() => {
    if (!shown) return "";
    const rows = (shown.depth_regions ?? []).filter((region) => region.own_depth || region.local_depth);
    if (!rows.length) return "";
    const boxes = rows
      .map((region) =>
        [
          region.x,
          region.y,
          region.w,
          region.h,
          region.own_depth ? 1 : 0,
          region.local_depth ? 1 : 0,
        ]
          .map((value) => Number(value).toFixed(4))
          .join(","),
      )
      .join(";");
    return [
      shown.id,
      shown.media_type === "video" ? stepTime.toFixed(4) : "",
      shown.fit_mode,
      Number(shown.pan_x).toFixed(4),
      Number(shown.pan_y).toFixed(4),
      Number(shown.zoom).toFixed(4),
      Number(shown.view_roll ?? 0).toFixed(2),
      boxes,
    ].join("|");
  }, [shown, keyOn, stepTime]);

  function openFrame(frame: number) {
    const next = Math.min(Math.max(0, Math.round(frame)), frameCap);
    setViewTime(next / fps);
  }

  useEffect(() => {
    if (!photo?.portrait_url || keyOn || photo.media_type === "video") return;
    let cancel = false;
    loadImage(photo.portrait_url).then((img) => {
      if (!cancel) setImage(img);
    }).catch(() => undefined);
    if (!ownDepthKey && photo.depth_url) {
      loadImage(photo.depth_url).then((img) => {
        if (!cancel) setDepth(img);
      }).catch(() => undefined);
    }
    return () => {
      cancel = true;
    };
  }, [photo?.portrait_url, photo?.depth_url, keyOn, ownDepthKey]);

  useEffect(() => {
    if (!photo || photo.media_type !== "video") return;
    let cancel = false;
    const origin = portraitTime.current;
    const atSavedStart = !keyOn && origin !== null && Math.abs(stepTime - origin) < 0.0005;
    if (atSavedStart) {
      if (photo.portrait_url) {
        loadImage(photo.portrait_url).then((img) => {
          if (!cancel) setImage(img);
        }).catch(() => undefined);
      }
      if (!ownDepthKey && photo.depth_url) {
        loadImage(photo.depth_url).then((img) => {
          if (!cancel) setDepth(img);
        }).catch(() => undefined);
      }
      return () => {
        cancel = true;
      };
    }
    const imageUrl = `/api/photos/${photo.id}/keyframe-still?time=${encodeURIComponent(stepTime)}&part=image`;
    const depthUrl = `/api/photos/${photo.id}/keyframe-still?time=${encodeURIComponent(stepTime)}&part=depth`;
    if (!ownDepthKey) setDepth(null);
    loadImage(imageUrl)
      .then((img) => {
        if (cancel) return null;
        setImage(img);
        if (ownDepthKey) return null;
        return loadImage(depthUrl);
      })
      .then((img) => {
        if (!cancel && img) setDepth(img);
      })
      .catch(() => undefined);
    return () => {
      cancel = true;
    };
  }, [photo?.id, photo?.portrait_url, photo?.depth_url, keyOn, stepTime, ownDepthKey]);

  useEffect(() => {
    if (!ownDepthKey || !shown) {
      setOwnBusy(false);
      return;
    }
    let cancel = false;
    const rows = (shown.depth_regions ?? [])
      .filter((region) => region.own_depth || region.local_depth)
      .map((region) => ({
        x: region.x,
        y: region.y,
        w: region.w,
        h: region.h,
        own_depth: Boolean(region.own_depth),
        local_depth: Boolean(region.local_depth),
      }));
    if (rows.some((region) => region.own_depth)) setOwnBusy(true);
    const timer = window.setTimeout(() => {
      api
        .ownDepth(shown.id, {
          time: shown.media_type === "video" ? stepTime : null,
          fit_mode: shown.fit_mode,
          pan_x: shown.pan_x,
          pan_y: shown.pan_y,
          zoom: shown.zoom,
          view_roll: shown.view_roll ?? 0,
          regions: rows,
        })
        .then(blobImage)
        .then((img) => {
          if (!cancel) setDepth(img);
        })
        .catch((err: Error) => {
          if (!cancel) setError(err.message || "Depth failed");
        })
        .finally(() => {
          if (!cancel) setOwnBusy(false);
        });
    }, 400);
    return () => {
      cancel = true;
      window.clearTimeout(timer);
    };
  }, [ownDepthKey]);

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
  const framingVr = Boolean(image && photo && isVr180(image.naturalWidth, image.naturalHeight, photo.stereo_pack || ""));
  const eye = image ? stereoEye(image.naturalWidth, image.naturalHeight, photo?.stereo_pack || "", photo?.stereo_eye || "") : null;
  const framingFactor = !image
    ? 1
    : framingVr
      ? vrScreenZoom()
      : widthZoomFactor(eye?.w ?? image.naturalWidth, eye?.h ?? image.naturalHeight);
  const zoomNow = (shown?.zoom ?? photo?.zoom ?? 1) * (photo?.fit_mode === "cover" ? framingFactor : 1);
  const screenZoom = Math.max(framingFactor, 1);
  const uploadedQuilt = photo?.media_type === "quilt";
  const uploadedWeaved = photo?.media_type === "weaved";
  const finishedUpload = uploadedQuilt || uploadedWeaved;
  const showVideoProgress = photo?.media_type === "video" && (photo.video_status === "rendering" || busy === "render");
  const waiting = photo && !finishedUpload && photo.depth_status !== "done" && (photo.depth_status === "failed" || !showVideoProgress);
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

  const frame = shown ?? photo;

  function setAutoFocus(on: boolean) {
    if (!photo) return;
    if (photo.media_type === "video" && photo.keyframes_enabled) {
      setPhoto({ ...photo, keyframes: writeFraming(photo.keyframes ?? [], stepTime, { auto_focus: on }) });
      return;
    }
    update({ auto_focus: on });
  }

  function editFraming(patch: Partial<Pick<Photo, "zoom" | "focus" | "pan_x" | "pan_y" | "view_roll" | "depth_scale" | "depth_ease">>) {
    if (!photo) return;
    if (photo.media_type === "video" && photo.keyframes_enabled) {
      const numeric: Record<string, number> = {};
      for (const [name, value] of Object.entries(patch)) {
        if (typeof value === "number") numeric[name] = value;
      }
      setPhoto({ ...photo, keyframes: writeFraming(photo.keyframes ?? [], stepTime, numeric) });
      return;
    }
    update(patch);
  }

  function setZoom(nextZoom: number, center = false) {
    if (!photo) return;
    const factor = photo.fit_mode === "cover" ? framingFactor : 1;
    const scaled = Math.abs(factor - 1) < 1e-6
      ? photo
      : {
          ...photo,
          zoom: photo.zoom * factor,
          keyframes: (photo.keyframes ?? []).map((row) => {
            if (!Object.prototype.hasOwnProperty.call(row.framing, "zoom")) return row;
            const value = Number(row.framing.zoom);
            if (!Number.isFinite(value)) return row;
            return { ...row, framing: { ...row.framing, zoom: value * factor } };
          }),
        };
    const zoom = Math.min(Math.max(nextZoom, 0.05), Math.max(4, screenZoom * 4, nextZoom));
    const base = { ...scaled, fit_mode: "width" as const };
    const fields: Record<string, number> = { zoom };
    if (center) {
      fields.pan_x = 0;
      fields.pan_y = 0;
    }
    if (base.media_type === "video" && base.keyframes_enabled) {
      setPhoto({ ...base, keyframes: writeFraming(base.keyframes ?? [], stepTime, fields) });
      return;
    }
    setPhoto({ ...base, ...fields });
  }

  function onApplyKeyframe(direction: "left" | "right" | "all", checked: Set<string>) {
    if (!photo) return;
    const framing: Record<string, number | string | boolean> = {};
    const layers: Record<string, Record<string, number | string | boolean>> = {};
    const regions: Record<string, Record<string, number>> = {};
    for (const id of checked) {
      if (id.startsWith("framing:")) {
        const name = id.slice("framing:".length) as keyof Photo;
        const value = frame[name];
        if (typeof value === "number" || typeof value === "string" || typeof value === "boolean") framing[name] = value;
        continue;
      }
      const regionMatch = /^region:(.+):([^:]+)$/.exec(id);
      if (regionMatch) {
        const key = regionMatch[1];
        const name = regionMatch[2];
        const index = (photo.depth_regions ?? []).findIndex((region, item) => regionKey(region, item) === key);
        const source = frame.depth_regions?.[index];
        const value = source?.[name as keyof DepthRegion];
        if (typeof value === "number") regions[key] = { ...(regions[key] ?? {}), [name]: value };
        continue;
      }
      const match = /^layer:(.+):([^:]+)$/.exec(id);
      if (!match) continue;
      const key = match[1];
      const name = match[2];
      const index = photo.layers.findIndex((layer, item) => layerKey(layer, item) === key);
      const source = frame.layers[index];
      if (!source) continue;
      const value = source[name as keyof Layer];
      if (typeof value === "number" || typeof value === "string" || typeof value === "boolean") {
        layers[key] = { ...(layers[key] ?? {}), [name]: value };
      }
    }
    setPhoto({ ...photo, keyframes: applyChecked(photo.keyframes ?? [], stepTime, { framing, layers, regions }, direction) });
    setApplyOpen(false);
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

  async function onCancelResume() {
    if (!resumeSend) return;
    const jobId = resumeSend.jobId;
    resumeCancelling.current = true;
    setResumeSend({ ...resumeSend, message: "Cancelling" });
    setStatus("Cancelling");
    try {
      await api.cancelJob(jobId);
      setResumeSend(null);
      setStatus("Cancelled");
      setPhase("");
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
    if (saved.media_type === "quilt" || saved.media_type === "weaved") return "done";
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
      const job = await api.render(id, deviceId);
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
    cancelRequested.current = false;
    try {
      const outcome = await saveAndRender();
      if (outcome === "cancelled") {
        setPhoto(await api.photo(id));
        setStatus("Cancelled");
        return;
      }
      setLocalSend(true);
      setResumeSend(null);
      const pushed = await api.pushPhoto(id);
      if (pushed.job_ids.length) {
        setPhase("Sending");
        setStatus("Sending");
        let cancelled = false;
        for (const jobId of pushed.job_ids) {
          activeJob.current = jobId;
          const outcome = await waitForJob(jobId, 360000);
          if (outcome === "cancelled") {
            cancelled = true;
            break;
          }
        }
        if (cancelled) setStatus("Cancelled");
        else {
          const count = pushed.job_ids.length;
          setStatus(count === 1 ? "Sent to 1 Device" : `Sent to ${count} Devices`);
        }
      } else {
        setStatus("Saved");
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Save failed";
      setError(message);
      setStatus(message);
    } finally {
      saving.current = false;
      activeJob.current = null;
      setLocalSend(false);
      setBusy("");
      setPhase("");
      setSendProgress(null);
    }
  }

  async function onDisplay(playlist = false) {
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
      const job = await api.displayPhoto(id, deviceId, playlist);
      activeJob.current = job.job_id;
      const outcome = await waitForJob(job.job_id, 360000);
      const shown = playlist
        ? "Playlist is on the device"
        : photo?.media_type === "video"
          ? "Video is on the device"
          : "Photo is on the device";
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

  async function onDisplayFrame(playlist = false) {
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
      const job = await api.displayPhoto(id, deviceId, playlist, true);
      activeJob.current = job.job_id;
      const outcome = await waitForJob(job.job_id, 360000);
      setStatus(outcome === "cancelled" ? "Cancelled" : playlist ? "Playlist is on the device" : "Photo is on the device");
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

  const sections: { id: EditorSection; label: string; icon: typeof Monitor }[] = [
    { id: "output", label: "Output", icon: Monitor },
    ...(photo.media_type === "video" && !finishedUpload ? [{ id: "keyframes" as const, label: "Keyframes", icon: Film }] : []),
    ...(!finishedUpload ? [{ id: "picture" as const, label: "Picture", icon: Crop }] : []),
    { id: "details", label: "Details", icon: FileText },
    ...(!finishedUpload ? [{ id: "adjustments" as const, label: "Adjustments", icon: SlidersHorizontal }, { id: "layers" as const, label: "Layers", icon: Layers }] : []),
  ];

  function pickSheet(next: EditorSection) {
    if (sheet === next) {
      setSheet(null);
      setSheetFull(false);
      return;
    }
    setSheet(next);
  }

  return (
    <>
      <h1 className="sr-only">Edit Photo</h1>
      <div className="editor">
        {finishedUpload ? (
          <div className="editor-stage">
            <div className="stage">
              <img
                className="quilt-tile"
                src={uploadedWeaved ? (photo.portrait_url || `/api/photos/${id}/original`) : `/api/photos/${id}/tile`}
                alt={photo.title || (uploadedWeaved ? "Weaved preview" : "Quilt preview")}
              />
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
                panX={frame.pan_x}
                panY={frame.pan_y}
                zoom={frame.zoom}
                focus={viewFocus}
                showFocus={showFocus}
                depthScale={frame.depth_scale}
                depthEase={frame.depth_ease ?? 0}
                depthEdge={photo.depth_edge || ""}
                stereoPack={photo.stereo_pack || ""}
                stereoEye={photo.stereo_eye || ""}
                viewRoll={frame.view_roll ?? 0}
                grade={photoGrade(photo)}
                layers={frame.layers}
                depthRegions={frame.depth_regions ?? []}
              />
            ) : (
              <GoCanvas
                image={image}
                depth={depth}
                fitMode={photo.fit_mode}
                panX={frame.pan_x}
                panY={frame.pan_y}
                zoom={frame.zoom}
                focus={viewFocus}
                showFocus={showFocus}
                grade={photoGrade(photo)}
                stereoPack={photo.stereo_pack || ""}
                stereoEye={photo.stereo_eye || ""}
                viewRoll={frame.view_roll ?? 0}
                layers={frame.layers}
                activeLayer={activeLayer}
                depthRegions={frame.depth_regions ?? []}
                activeDepth={activeDepth}
                onLayerChange={updateLayer}
                onDepthChange={updateDepth}
                onPan={(pan_x, pan_y) => editFraming({ pan_x, pan_y })}
              />
            )}
          </div>
          <div className="segment">
            <button type="button" className="secondary" title="Set Zoom so the photo fills the tile, and center X and Y." aria-pressed={Math.abs(zoomNow - screenZoom) < 0.02} onClick={() => setZoom(screenZoom, true)}>
              <Maximize size={18} strokeWidth={1.75} aria-hidden="true" />
              <span className="tip">Fit to Screen</span>
            </button>
            <button type="button" className="secondary" title="Set Zoom to 1 and center X and Y. The photo fits the width of the tile." aria-pressed={Math.abs(zoomNow - 1) < 0.02} onClick={() => setZoom(1, true)}>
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
          {keyOn && (
            <div className="frame-step">
              <button
                type="button"
                className="secondary"
                title="Move back one interval, or to the previous keyframe if that is closer."
                disabled={previousStop === null}
                onClick={() => {
                  if (previousStop !== null) setViewTime(previousStop);
                }}
              >
                Left Frame
              </button>
              <button
                type="button"
                className="secondary"
                title="Move forward one interval, or to the next keyframe if that is closer."
                disabled={nextStop === null}
                onClick={() => {
                  if (nextStop !== null) setViewTime(nextStop);
                }}
              >
                Right Frame
              </button>
            </div>
          )}
        </div>
        )}
        <div className={`editor-tools${sheet ? " tray-open" : ""}${sheet && sheetFull ? " tray-full" : ""}`}>
          <div className="editor-sheet" id="editor-sheet">
            <div className="editor-sheet-bar">
              <button
                type="button"
                className="secondary"
                title={sheetFull ? "Return this tray to a short height." : "Make this tray fill the screen above the section bar."}
                onClick={() => setSheetFull((full) => !full)}
              >
                {sheetFull ? <ChevronsDown size={18} strokeWidth={1.75} aria-hidden="true" /> : <ChevronsUp size={18} strokeWidth={1.75} aria-hidden="true" />}
                {sheetFull ? "Collapse" : "Expand"}
              </button>
              <button
                type="button"
                className="secondary"
                title="Hide this tray."
                onClick={() => {
                  setSheet(null);
                  setSheetFull(false);
                }}
              >
                <X size={18} strokeWidth={1.75} aria-hidden="true" />
                Close
              </button>
            </div>
            <div className="page-stack" data-sheet={sheet ?? ""}>
          <section id="output-section" className={openSections.output ? "panel" : "panel collapsed"} data-section="output" aria-labelledby="output-heading">
            <PanelHeading id="output-heading" title="Output" open={openSections.output} onToggle={() => setOpenSections((current) => ({ ...current, output: !current.output }))} onHelp={() => setHelp("output")} />
            <div className="output-block">
              {photo.depth_status === "failed" && (
                <div className="working-row">
                  <p className="notice bad" role="alert">
                    Depth Failed{photo.queue_position ? `, ${photo.queue_position} in line` : ""}
                  </p>
                  <button type="button" className="secondary" title="Run depth estimation again." onClick={() => api.retry(id).then(() => api.photo(id).then(setPhoto))}>
                    Retry Depth
                  </button>
                </div>
              )}
              {(busy === "save" || busy === "render" || busy === "display" || busy === "rotate" || busy === "depth") && phase && (
                <div className="working-stack">
                  <div className="working-row">
                    <p className="notice working" role="status">
                      <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />
                      {phase}
                    </p>
                    {(busy === "display" || (localSend && phase !== "Saving")) && (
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
              {busy !== "display" && !localSend && resumeSend && (
                <div className="working-stack">
                  <div className="working-row">
                    <p className="notice working" role="status">
                      <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />
                      {resumeSend.message}
                    </p>
                    <button type="button" className="secondary" title="Stop this send." onClick={() => void onCancelResume()}>
                      Cancel
                    </button>
                  </div>
                  {resumeSend.total > 0 && <SendMeter sent={resumeSend.sent} total={resumeSend.total} />}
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
              <div className="output-bar" role="group" aria-label="Save and Send">
                <button
                  type="button"
                  title={
                    photo.media_type === "video"
                      ? "Save these settings and the first frame height map."
                      : uploadedWeaved
                        ? "Save the library details. The weaved file stays as it was uploaded."
                      : uploadedQuilt
                        ? "Save the library details. The quilt file stays as it was uploaded."
                        : "Save this photo and build the quilt."
                  }
                  onClick={onSave}
                  disabled={busy !== ""}
                  aria-busy={busy === "save"}
                >
                  {busy === "save" ? <Loader2 className="spin" size={20} strokeWidth={1.75} aria-hidden="true" /> : <Save size={20} strokeWidth={1.75} aria-hidden="true" />}
                  Save
                </button>
                {photo.media_type === "video" ? (
                  <>
                    <button
                      type="button"
                      title="Sync this frame to the device now."
                      onClick={() => void onDisplayFrame()}
                      disabled={busy !== "" || resumeSend !== null || devices.length === 0 || photo.depth_status !== "done"}
                      aria-busy={busy === "display" || resumeSend !== null}
                    >
                      <ImageIcon size={20} strokeWidth={1.75} aria-hidden="true" />
                      Sync Photo
                    </button>
                    <button
                      type="button"
                      title="Upload a new deck that plays this frame. The image and currentlyPlaying.json are not uploaded."
                      onClick={() => void onDisplayFrame(true)}
                      disabled={busy !== "" || resumeSend !== null || devices.length === 0 || photo.depth_status !== "done"}
                      aria-busy={busy === "display" || resumeSend !== null}
                    >
                      <Monitor size={20} strokeWidth={1.75} aria-hidden="true" />
                      Display Photo
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      title="Sync this photo to the device now."
                      onClick={() => void onDisplay()}
                      disabled={busy !== "" || resumeSend !== null || devices.length === 0}
                      aria-busy={busy === "display" || resumeSend !== null}
                    >
                      <Upload size={20} strokeWidth={1.75} aria-hidden="true" />
                      Sync
                    </button>
                    <button
                      type="button"
                      title="Upload a new deck that plays this photo. The photo and currentlyPlaying.json are not uploaded."
                      onClick={() => void onDisplay(true)}
                      disabled={busy !== "" || resumeSend !== null || devices.length === 0}
                      aria-busy={busy === "display" || resumeSend !== null}
                    >
                      <Monitor size={20} strokeWidth={1.75} aria-hidden="true" />
                      Display
                    </button>
                  </>
                )}
              </div>
              {photo.media_type === "video" && (
                <div className="output-bar" role="group" aria-label="Render and Video">
                  <button
                    type="button"
                    title="Render the video for the selected device. A valid calibration on that device is baked into the frames."
                    onClick={onRender}
                    disabled={busy !== ""}
                    aria-busy={busy === "render"}
                  >
                    {busy === "render" ? <Loader2 className="spin" size={20} strokeWidth={1.75} aria-hidden="true" /> : <Clapperboard size={20} strokeWidth={1.75} aria-hidden="true" />}
                    Render
                  </button>
                  <button
                    type="button"
                    title="Sync this video to the device now."
                    onClick={() => void onDisplay()}
                    disabled={busy !== "" || resumeSend !== null || devices.length === 0}
                    aria-busy={busy === "display" || resumeSend !== null}
                  >
                    <Upload size={20} strokeWidth={1.75} aria-hidden="true" />
                    Sync Video
                  </button>
                  <button
                    type="button"
                    title="Upload a new deck that plays this video. The video and currentlyPlaying.json are not uploaded."
                    onClick={() => void onDisplay(true)}
                    disabled={busy !== "" || resumeSend !== null || devices.length === 0}
                    aria-busy={busy === "display" || resumeSend !== null}
                  >
                    <Monitor size={20} strokeWidth={1.75} aria-hidden="true" />
                    Display Video
                  </button>
                </div>
              )}
              <label>
                Device
                <select title="Device that receives this photo." value={deviceId} onChange={(event) => setDeviceId(Number(event.target.value))} disabled={busy !== "" || devices.length === 0}>
                  {devices.map((device) => (
                    <option key={device.id} value={device.id}>{device.label}</option>
                  ))}
                </select>
              </label>
              <div className="output-bar two" role="group" aria-label="Downloads">
                <a className="button" href={`/api/photos/${id}/original`} title="Download the original file.">
                  <File size={20} strokeWidth={1.75} aria-hidden="true" />
                  Download Original
                </a>
                {photo.media_type === "video" && (renderPhase === "running" || (photo.video_status === "rendering" && renderPhase !== "queued") || !photo.has_quilt) ? (
                  <button
                    type="button"
                    disabled
                    title={photo.has_quilt ? "Download is available when this render is waiting or finished." : "Render the video before downloading it."}
                  >
                    <Download size={20} strokeWidth={1.75} aria-hidden="true" />
                    Download Quilt
                  </button>
                ) : !photo.has_quilt ? (
                  <button type="button" disabled title="Save the photo before downloading the quilt.">
                    <Download size={20} strokeWidth={1.75} aria-hidden="true" />
                    Download Quilt
                  </button>
                ) : (
                  <a
                    className="button"
                    href={`/api/photos/${id}/quilt`}
                    title={
                      photo.media_type === "video"
                        ? "Download the last finished video."
                        : uploadedWeaved
                          ? "Download the weaved file."
                          : "Download the quilt image. A custom sidecar is included in a zip."
                    }
                  >
                    <Download size={20} strokeWidth={1.75} aria-hidden="true" />
                    {uploadedWeaved ? "Download File" : "Download Quilt"}
                  </a>
                )}
              </div>
              <div className="output-meta">
                <p className="label-row">
                  <span>Saved</span>
                  <span className="muted">{whenText(photo.saved_at)}</span>
                </p>
                {photo.media_type === "video" && (
                  <p className="label-row">
                    <span>Rendered</span>
                    <span className="muted">{whenText(photo.rendered_at)}</span>
                  </p>
                )}
                {photo.media_type === "video" && (
                  <p className="label-row">
                    <span>Video Size</span>
                    <span className="muted">{videoBytes === null ? "Checking" : videoBytes > 0 ? fileSize(videoBytes) : "No video yet"}</span>
                  </p>
                )}
              </div>
            </div>
          </section>
          {waiting && photo.depth_status !== "failed" && (
            <p data-section="output" className="notice">
              {photo.media_type === "video" ? "Preparing Video" : "Preparing Photo"}
              {photo.queue_position ? `, ${photo.queue_position} in line` : ""}
            </p>
          )}
          {photo.duplicate_of && <p className="panel muted" data-section="output">Matches photo {photo.duplicate_of}</p>}
          {photo.media_type === "video" && !finishedUpload && (
            <section id="keyframes-section" className={openSections.keyframes ? "panel" : "panel collapsed"} data-section="keyframes" aria-labelledby="keyframes-heading">
              <PanelHeading id="keyframes-heading" title="Keyframes" open={openSections.keyframes} onToggle={() => setOpenSections((current) => ({ ...current, keyframes: !current.keyframes }))} onHelp={() => setHelp("keyframes")} />
              <div className="fields">
                <label className="checks">
                  <input
                    type="checkbox"
                    checked={photo.keyframes_enabled === true}
                    onChange={(event) => update({ keyframes_enabled: event.target.checked })}
                  />
                  Use Keyframes
                </label>
                {photo.keyframes_enabled === true && (
                  <>
                    <label>
                      Interval (seconds)
                      <input
                        type="text"
                        inputMode="decimal"
                        value={intervalDraft ?? String(keyInterval)}
                        title="Seconds between frame steps. The value is kept when you leave the field."
                        onFocus={(event) => {
                          setIntervalDraft(event.target.value);
                          event.target.select();
                        }}
                        onChange={(event) => setIntervalDraft(event.target.value)}
                        onBlur={(event) => {
                          const text = event.target.value.trim();
                          const next = Number(text);
                          if (text !== "" && Number.isFinite(next)) update({ keyframe_interval: Math.min(3600, Math.max(0.1, next)) });
                          setIntervalDraft(null);
                        }}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") event.currentTarget.blur();
                        }}
                      />
                    </label>
                    <label>
                      Frame
                      <input
                        type="number"
                        min={0}
                        max={frameCap}
                        step={1}
                        value={frameIndex}
                        title="Frame number from the start of the file. A number past End stops at End."
                        onChange={(event) => {
                          const next = Math.round(Number(event.target.value));
                          if (!Number.isFinite(next)) return;
                          openFrame(next);
                        }}
                      />
                    </label>
                    <button
                      type="button"
                      className="secondary"
                      title="Copy checked values onto saved keyframes that already store them. This does not create a keyframe."
                      onClick={() => setApplyOpen(true)}
                    >
                      Apply a Current Setting to All Keyframes
                    </button>
                    <div className="actions keyframe-resets">
                      <button
                        type="button"
                        className="secondary"
                        title="Ask before deleting the saved keyframe at this time."
                        onClick={() => resetOneDialog.current?.showModal()}
                      >
                        Reset Keyframe
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        title="Ask before deleting every saved keyframe and returning to Start."
                        onClick={() => resetAllDialog.current?.showModal()}
                      >
                        Reset All Keyframes
                      </button>
                    </div>
                  </>
                )}
              </div>
            </section>
          )}
          {!finishedUpload && <section id="picture-section" className={openSections.picture ? "panel" : "panel collapsed"} data-section="picture" aria-labelledby="picture-heading">
            <PanelHeading id="picture-heading" title="Picture" open={openSections.picture} onToggle={() => setOpenSections((current) => ({ ...current, picture: !current.picture }))} onHelp={() => setHelp("picture")} />
            <div className="page-stack panel-keep">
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
                      onChange={(clip_start) => {
                        const start = Math.max(0, clip_start);
                        update({ clip_start: start });
                        setViewTime(start);
                      }}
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
              <KeyedField label="X Position" readout={signedPosition(frame.pan_x)} keyed={keyOn && framingSet(photo.keyframes ?? [], stepTime, "pan_x")} onClear={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "pan_x") })}>
                <input type="range" min={-1} max={1} step={0.01} value={Math.min(1, Math.max(-1, frame.pan_x))} onChange={(event) => editFraming({ pan_x: Number(event.target.value) })} />
              </KeyedField>
              <KeyedField label="Y Position" readout={signedPosition(frame.pan_y)} keyed={keyOn && framingSet(photo.keyframes ?? [], stepTime, "pan_y")} onClear={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "pan_y") })}>
                <input type="range" min={-1} max={1} step={0.01} value={Math.min(1, Math.max(-1, frame.pan_y))} onChange={(event) => editFraming({ pan_y: Number(event.target.value) })} />
              </KeyedField>
              <KeyedField label="Zoom" readout={zoomNow.toFixed(2)} keyed={keyOn && framingSet(photo.keyframes ?? [], stepTime, "zoom")} onClear={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "zoom") })}>
                <input
                  type="range"
                  min={zoomNow < 1 ? zoomNow : 1}
                  max={Math.max(4, screenZoom * 4, zoomNow)}
                  step={0.01}
                  value={zoomNow}
                  onChange={(event) => setZoom(Number(event.target.value))}
                />
              </KeyedField>
              {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && (
                <KeyedField label="Rotation" readout={`${Math.round(frame.view_roll ?? 0)}°`} keyed={keyOn && framingSet(photo.keyframes ?? [], stepTime, "view_roll")} onClear={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "view_roll") })}>
                  <input type="range" min={-45} max={45} step={1} value={Math.min(45, Math.max(-45, frame.view_roll ?? 0))} onChange={(event) => editFraming({ view_roll: Number(event.target.value) })} />
                </KeyedField>
              )}
            </div>
              <div className="card layer-card keep-open">
                <div className="layer-title">
                  <h3>Full Frame</h3>
                </div>
                <div className="fields">
                  <div className={["keyed-field", "pin-focus", keyOn && framingSet(photo.keyframes ?? [], stepTime, "auto_focus") ? "on" : ""].filter(Boolean).join(" ")}>
                    <button
                      type="button"
                      className="secondary"
                      aria-pressed={frame.auto_focus === true}
                      title="Set focus from the subject in the depth map. The focus slider stays hidden while this is on."
                      onClick={() => setAutoFocus(frame.auto_focus !== true)}
                    >
                      Auto Focus
                    </button>
                    {keyOn && framingSet(photo.keyframes ?? [], stepTime, "auto_focus") && (
                      <button
                        type="button"
                        className="key-diamond"
                        title="Clear the Auto Focus value on this keyframe."
                        aria-label="Clear Auto Focus Keyframe"
                        onClick={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "auto_focus") })}
                      >
                        <span aria-hidden="true" />
                      </button>
                    )}
                  </div>
                  {frame.auto_focus !== true && (
                    <KeyedField className="pin-focus" label="Focus" readout={frame.focus.toFixed(2)} keyed={keyOn && framingSet(photo.keyframes ?? [], stepTime, "focus")} onClear={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "focus") })}>
                      <input type="range" min={0} max={1} step={0.01} value={frame.focus} onChange={(event) => editFraming({ focus: Number(event.target.value) })} />
                    </KeyedField>
                  )}
                  <label className="checks">
                    <input type="checkbox" checked={showFocus} onChange={(event) => setShowFocus(event.target.checked)} />
                    Show Focus
                  </label>
                  <KeyedField label="Depth" readout={Math.min(frame.depth_scale, depthMax).toFixed(1)} keyed={keyOn && framingSet(photo.keyframes ?? [], stepTime, "depth_scale")} onClear={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "depth_scale") })}>
                    <input type="range" min={0} max={depthMax} step={0.1} value={Math.min(frame.depth_scale, depthMax)} onChange={(event) => editFraming({ depth_scale: Number(event.target.value) })} />
                  </KeyedField>
                  <KeyedField label="Depth Ease" readout={(frame.depth_ease ?? 0) <= 0 ? "Off" : `${Math.round((frame.depth_ease ?? 0) * 100)}%`} keyed={keyOn && framingSet(photo.keyframes ?? [], stepTime, "depth_ease")} onClear={() => update({ keyframes: clearFraming(photo.keyframes ?? [], stepTime, "depth_ease") })}>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.01}
                      value={Math.min(1, Math.max(0, frame.depth_ease ?? 0))}
                      onChange={(event) => editFraming({ depth_ease: Number(event.target.value) })}
                    />
                  </KeyedField>
                </div>
              </div>
              {(frame.depth_regions ?? []).map((region, index) => (
                <DepthLayerCard
                  key={region.id ?? region.localKey ?? index}
                  region={region}
                  index={index}
                  count={(frame.depth_regions ?? []).length}
                  active={activeDepth === index}
                  depthMax={depthMax}
                  onChange={(patch) => updateDepth(index, patch)}
                  fieldSet={keyOn ? (name) => regionSet(photo.keyframes ?? [], stepTime, regionKey(photo.depth_regions[index] ?? region, index), name) : undefined}
                  onClearField={keyOn ? (name) => update({ keyframes: clearRegion(photo.keyframes ?? [], stepTime, regionKey(photo.depth_regions[index] ?? region, index), name) }) : undefined}
                  onActive={() => {
                    if (activeDepth === index) {
                      setActiveDepth(null);
                      return;
                    }
                    setActiveDepth(index);
                    setActiveLayer(null);
                    setShow3d(false);
                  }}
                  onMove={(direction) => moveDepth(index, direction)}
                  onRemove={() => removeDepth(index)}
                  generating={ownBusy}
                  startsOpen={Boolean(region.localKey && openDepthKeys.has(region.localKey))}
                />
              ))}
              <button type="button" className="secondary" title="Add a box that uses its own focus, depth, and depth ease." onClick={addDepth}>
                Add Depth Layer
              </button>
            </div>
          </section>}
          <section id="details-section" className={openSections.details ? "panel" : "panel collapsed"} data-section="details" aria-labelledby="details-heading">
            <PanelHeading id="details-heading" title="Details" open={openSections.details} onToggle={() => setOpenSections((current) => ({ ...current, details: !current.details }))} onHelp={() => setHelp("details")} />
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
                    Depth Model
                    <select
                      value={selectedDepthModel(photo, modelDefaults)}
                      onChange={(event) => update(depthModelPatch(photo, modelDefaults, event.target.value))}
                    >
                      {DEPTH_MODELS.map((model) => (
                        <option key={model.value} value={model.value}>{model.label}</option>
                      ))}
                      {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && <option value="raft">RAFT</option>}
                      {(photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && <option value="defom">DEFOM</option>}
                    </select>
                  </label>
                  {photo.media_type === "video" && (
                    <>
                      <label className="checks">
                        <input
                          type="checkbox"
                          checked={photo.depth_interpolate === true}
                          onChange={(event) => update({ depth_interpolate: event.target.checked })}
                        />
                        Depth Interpolation
                      </label>
                      {photo.depth_interpolate === true && (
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
                      title={photo.media_type === "video" ? "Download the depth map of the first frame." : "Download the depth map."}
                    >
                      <Download size={18} strokeWidth={1.75} aria-hidden="true" />
                      Download Depth Map
                    </a>
                  ) : (
                    <button type="button" className="secondary" disabled title="The depth map is not ready.">
                      <Download size={18} strokeWidth={1.75} aria-hidden="true" />
                      Download Depth Map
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
              {photo.media_type !== "quilt" && photo.media_type !== "weaved" && (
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
              <div className="danger-zone">
                <button type="button" className="danger" title="Remove this photo from the library." onClick={() => deleteDialog.current?.showModal()} disabled={busy !== ""}>
                  Delete Photo
                </button>
              </div>
            </div>
          </section>
          {!finishedUpload && <section id="adjustments-section" className={openSections.adjustments ? "panel" : "panel collapsed"} data-section="adjustments" aria-labelledby="adjustments-heading">
            <PanelHeading id="adjustments-heading" title="Adjustments" open={openSections.adjustments} onToggle={() => setOpenSections((current) => ({ ...current, adjustments: !current.adjustments }))} onHelp={() => setHelp("adjustments")} />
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
          {!finishedUpload && <section id="layers-section" className={openSections.layers ? "panel" : "panel collapsed"} data-section="layers" aria-labelledby="layers-heading">
            <PanelHeading id="layers-heading" title="Layers" open={openSections.layers} onToggle={() => setOpenSections((current) => ({ ...current, layers: !current.layers }))} onHelp={() => setHelp("layers")} />
            <div className="page-stack">
              {frame.layers.map((layer, index) => (
                <LayerCard
                  key={layer.id ?? layer.localKey ?? index}
                  layer={readyLayer(layer)}
                  active={activeLayer === index}
                  onChange={(patch) => updateLayer(index, patch)}
                  fieldSet={keyOn ? (name) => layerSet(photo.keyframes ?? [], stepTime, layerKey(photo.layers[index] ?? layer, index), name) : undefined}
                  onClearField={keyOn ? (name) => update({ keyframes: clearLayer(photo.keyframes ?? [], stepTime, layerKey(photo.layers[index] ?? layer, index), name) }) : undefined}
                  onActive={() => {
                    if (activeLayer === index) {
                      setActiveLayer(null);
                      return;
                    }
                    setActiveLayer(index);
                    setActiveDepth(null);
                    setShow3d(false);
                  }}
                  onReplace={(file) => replaceImage(index, file)}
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
                <input
                  ref={imageFileRef}
                  className="sr-only"
                  type="file"
                  accept="image/jpeg,image/png,.jpg,.jpeg,.png"
                  aria-label="Image File"
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) void addImage(file);
                  }}
                />
                <button type="button" className="secondary" title="Add a JPEG or PNG layer. The box starts in the image shape." disabled={addingImage} onClick={() => imageFileRef.current?.click()}>
                  {addingImage ? "Adding Image" : "Add Image"}
                </button>
              </div>
            </div>
          </section>}
            </div>
          </div>
          <div className="editor-dock" role="toolbar" aria-label="Editor Sections">
            {sections.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  title={`Show ${item.label}.`}
                  aria-pressed={sheet === item.id}
                  aria-controls="editor-sheet"
                  onClick={() => pickSheet(item.id)}
                >
                  <Icon size={18} strokeWidth={1.75} aria-hidden="true" />
                  {item.label}
                </button>
              );
            })}
          </div>
        </div>
      </div>
      <KeyframeApply open={applyOpen} photo={photo} frame={frame} onApply={onApplyKeyframe} onClose={() => setApplyOpen(false)} />
      <EditorHelp
        section={help}
        video={photo.media_type === "video"}
        quilt={uploadedQuilt}
        weaved={uploadedWeaved}
        stereo={photo.stereo_pack === "lr" || photo.stereo_pack === "tb"}
        vr180={image ? isVr180(image.naturalWidth, image.naturalHeight, photo.stereo_pack) : isVr180(photo.image_width, photo.image_height, photo.stereo_pack)}
        onClose={() => setHelp(null)}
      />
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
      <dialog className="dialog" ref={resetOneDialog} aria-labelledby="reset-keyframe">
        <h2 id="reset-keyframe">Reset Keyframe</h2>
        <p>Are you sure? This deletes the saved step at this time. You stay on this frame. The controls fall back to the previous step, or to the video defaults.</p>
        <div className="row">
          <button
            type="button"
            title="Delete the saved keyframe at this time."
            onClick={() => {
              update({ keyframes: dropKeyframe(photo.keyframes ?? [], stepTime) });
              resetOneDialog.current?.close();
            }}
          >
            Reset Keyframe
          </button>
          <button type="button" className="secondary" title="Keep this keyframe." onClick={() => resetOneDialog.current?.close()}>
            Cancel
          </button>
        </div>
      </dialog>
      <dialog className="dialog" ref={resetAllDialog} aria-labelledby="reset-all-keyframes">
        <h2 id="reset-all-keyframes">Reset All Keyframes</h2>
        <p>Are you sure? This deletes every saved step and opens the frame at Start.</p>
        <div className="row">
          <button
            type="button"
            title="Delete every saved keyframe and open the keyframe at Start."
            onClick={() => {
              update({ keyframes: [] });
              setViewTime(clipStart);
              resetAllDialog.current?.close();
            }}
          >
            Reset All Keyframes
          </button>
          <button type="button" className="secondary" title="Keep the saved keyframes." onClick={() => resetAllDialog.current?.close()}>
            Cancel
          </button>
        </div>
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

  function updateDepth(index: number, patch: Partial<DepthRegion>) {
    if (!photo) return;
    const base = photo.depth_regions?.[index];
    if (!base) return;
    const keyOnNow = photo.media_type === "video" && photo.keyframes_enabled;
    if (!keyOnNow) {
      update({
        depth_regions: (photo.depth_regions ?? []).map((region, item) => (item === index ? { ...region, ...patch } : region)),
      });
      return;
    }
    const allowed = new Set(REGION_FIELDS.map((field) => field.name));
    const keyed: Record<string, number> = {};
    const stored: Partial<DepthRegion> = {};
    for (const [name, value] of Object.entries(patch)) {
      if (typeof value === "number" && allowed.has(name)) {
        keyed[name] = value;
        continue;
      }
      Object.assign(stored, { [name]: value });
    }
    const depth_regions = Object.keys(stored).length
      ? (photo.depth_regions ?? []).map((region, item) => (item === index ? { ...region, ...stored } : region))
      : photo.depth_regions;
    const keyframes = Object.keys(keyed).length
      ? writeRegion(photo.keyframes ?? [], stepTime, regionKey(base, index), keyed)
      : photo.keyframes;
    setPhoto({ ...photo, depth_regions, keyframes });
  }

  function addDepth() {
    if (!photo) return;
    const localKey = `depth-${Date.now()}`;
    const region: DepthRegion = {
      x: 0.25,
      y: 0.25,
      w: 0.5,
      h: 0.5,
      focus: photo.focus,
      depth_scale: photo.depth_scale,
      depth_ease: photo.depth_ease ?? 0,
      localKey,
    };
    const depth_regions = [...(photo.depth_regions ?? []), region];
    const keyframes = (photo.keyframes ?? []).map((row) => {
      const copied: Record<string, number> = {};
      if (typeof row.framing.focus === "number") copied.focus = row.framing.focus;
      if (typeof row.framing.depth_scale === "number") copied.depth_scale = row.framing.depth_scale;
      if (typeof row.framing.depth_ease === "number") copied.depth_ease = row.framing.depth_ease;
      if (!Object.keys(copied).length) return row;
      return { ...row, regions: { ...(row.regions ?? {}), [localKey]: copied } };
    });
    update({ depth_regions, keyframes });
    setOpenDepthKeys((current) => new Set(current).add(localKey));
    setActiveDepth(depth_regions.length - 1);
    setActiveLayer(null);
    setShow3d(false);
  }

  function removeDepth(index: number) {
    if (!photo) return;
    const key = regionKey(photo.depth_regions[index], index);
    const depth_regions = photo.depth_regions.filter((_, item) => item !== index);
    const keyframes = (photo.keyframes ?? []).flatMap((row) => {
      if (!row.regions?.[key]) return [row];
      const regions = { ...row.regions };
      delete regions[key];
      if (!Object.keys(row.framing).length && !Object.keys(row.layers).length && !Object.keys(regions).length) return [];
      return [{ ...row, regions }];
    });
    update({ depth_regions, keyframes });
    setActiveDepth((current) => {
      if (current === null) return null;
      if (current === index) return null;
      return current > index ? current - 1 : current;
    });
  }

  function moveDepth(index: number, direction: -1 | 1) {
    if (!photo) return;
    const next = index + direction;
    const regions = [...(photo.depth_regions ?? [])];
    if (next < 0 || next >= regions.length) return;
    const [row] = regions.splice(index, 1);
    regions.splice(next, 0, row);
    update({ depth_regions: regions });
    setActiveDepth((current) => (current === index ? next : current === next ? index : current));
  }

  function updateLayer(index: number, patch: Partial<Layer>) {
    if (!photo) return;
    const base = photo.layers[index];
    if (!base) return;
    if (!(photo.media_type === "video" && photo.keyframes_enabled)) {
      update({ layers: photo.layers.map((layer, item) => (item === index ? { ...readyLayer(layer), ...patch } : readyLayer(layer))) });
      return;
    }
    const allowed = new Set(fieldsFor(base.kind).map((field) => field.name));
    const keyed: Record<string, number | string | boolean> = {};
    const rest: Partial<Layer> = {};
    for (const [name, value] of Object.entries(patch)) {
      if (value === undefined) continue;
      if (allowed.has(name) && (typeof value === "number" || typeof value === "string" || typeof value === "boolean")) keyed[name] = value;
      else Object.assign(rest, { [name]: value });
    }
    const layers = Object.keys(rest).length
      ? photo.layers.map((layer, item) => (item === index ? { ...readyLayer(layer), ...rest } : readyLayer(layer)))
      : photo.layers;
    const keyframes = Object.keys(keyed).length
      ? writeLayer(photo.keyframes ?? [], stepTime, layerKey(base, index), keyed)
      : photo.keyframes ?? [];
    setPhoto({ ...photo, layers, keyframes });
  }

  async function addImage(file: File) {
    if (!photo) return;
    if (!chosenImage(file)) {
      setError("Choose a JPEG or PNG.");
      setStatus("Choose a JPEG or PNG.");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      setError("An image layer must be 20 MB or smaller.");
      setStatus("An image layer must be 20 MB or smaller.");
      return;
    }
    setAddingImage(true);
    setError("");
    try {
      const uploaded = await api.uploadLayerImage(id, file);
      const box = placedImageBox(uploaded.width, uploaded.height);
      const local = URL.createObjectURL(file);
      const layers = [
        ...photo.layers.map(readyLayer),
        { ...emptyLayer("image"), ...box, asset: uploaded.asset, image_url: local, depth: photo.focus, localKey: `new-${Date.now()}` },
      ];
      update({ layers });
      setActiveLayer(layers.length - 1);
      setShow3d(false);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Choose a JPEG or PNG.";
      setError(message);
      setStatus(message);
    } finally {
      setAddingImage(false);
    }
  }

  async function replaceImage(index: number, file: File) {
    if (!chosenImage(file)) {
      setError("Choose a JPEG or PNG.");
      setStatus("Choose a JPEG or PNG.");
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      setError("An image layer must be 20 MB or smaller.");
      setStatus("An image layer must be 20 MB or smaller.");
      return;
    }
    setError("");
    try {
      const uploaded = await api.uploadLayerImage(id, file);
      updateLayer(index, { asset: uploaded.asset, image_url: URL.createObjectURL(file) });
    } catch (err) {
      const message = err instanceof Error ? err.message : "Choose a JPEG or PNG.";
      setError(message);
      setStatus(message);
      throw err;
    }
  }

  function addLayer(kind: Layer["kind"]) {
    if (!photo) return;
    const layers = [...photo.layers.map(readyLayer), { ...emptyLayer(kind), depth: photo.focus, localKey: `new-${Date.now()}` }];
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
    valign: layer.valign ?? "top",
    radius: layer.radius ?? 0,
    rotation: layer.rotation ?? 0,
    asset: layer.asset ?? "",
    fit: layer.fit === "cover" ? "cover" : "contain",
    image_url: layer.image_url ?? "",
    sliced: layer.sliced ?? false,
    thickness: layer.kind === "image" ? 0 : Math.min(1, Math.max(0, layer.thickness ?? 0)),
  };
}

function selectedDepthModel(photo: Photo, defaults: { photo: DepthModel; video: DepthModel }): string {
  if ((photo.stereo_pack === "lr" || photo.stereo_pack === "tb") && (photo.depth_source === "raft" || photo.depth_source === "defom")) {
    return photo.depth_source;
  }
  if (DEPTH_MODELS.some((model) => model.value === photo.depth_model)) return photo.depth_model;
  return photo.media_type === "video" ? defaults.video : defaults.photo;
}

function depthModelPatch(photo: Photo, defaults: { photo: DepthModel; video: DepthModel }, value: string): Partial<Photo> {
  if (value === "raft" || value === "defom") return { depth_source: value };
  const fallback = photo.media_type === "video" ? defaults.video : defaults.photo;
  return {
    depth_source: "",
    depth_model: value === fallback ? "" : (value as DepthModel),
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
    auto_focus: photo.auto_focus === true,
    brightness: photo.brightness ?? 0,
    contrast: photo.contrast ?? 0,
    saturation: photo.saturation ?? 0,
    warmth: photo.warmth ?? 0,
    tint: photo.tint ?? 0,
    hue: photo.hue ?? 0,
    depth_scale: photo.depth_scale,
    depth_ease: Math.min(1, Math.max(0, photo.depth_ease ?? 0)),
    depth_edge: photo.depth_edge === "black" || photo.depth_edge === "background" ? photo.depth_edge : "",
    depth_source: photo.depth_source === "raft" || photo.depth_source === "defom" ? photo.depth_source : "",
    depth_model: DEPTH_MODELS.some((model) => model.value === photo.depth_model) ? photo.depth_model : "",
    depth_interpolate: photo.depth_interpolate === true,
    depth_stride: Math.min(240, Math.max(1, Math.round(photo.depth_stride ?? defaultFrameSkip(24)))),
    clip_start: photo.clip_start ?? 0,
    clip_end: photo.clip_end ?? 0,
    video_rotation: photo.video_rotation ?? 0,
    view_roll: photo.view_roll ?? 0,
    keyframes_enabled: photo.keyframes_enabled === true,
    keyframe_interval: photo.keyframe_interval > 0 ? photo.keyframe_interval : 1,
    keyframes: keyframesForSave(photo),
    audio_gain_db: photo.audio_gain_db ?? -25,
    stereo_pack: photo.stereo_pack === "lr" || photo.stereo_pack === "tb" ? photo.stereo_pack : "",
    stereo_eye: photo.stereo_eye === "rl" ? "rl" : photo.stereo_pack === "lr" || photo.stereo_pack === "tb" ? "lr" : "",
    layers: photo.layers.map(({ localKey: _localKey, image_url: _imageUrl, ...layer }) => layer),
    depth_regions: (photo.depth_regions ?? []).map(({ localKey: _localKey, sort_order: _order, ...region }) => region),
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

function chosenImage(file: File): boolean {
  const name = file.name.toLowerCase();
  return file.type === "image/jpeg" || file.type === "image/png" || name.endsWith(".jpg") || name.endsWith(".jpeg") || name.endsWith(".png");
}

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

function signedPosition(value: number): string {
  const hundredths = Math.round(Math.min(1, Math.max(-1, value || 0)) * 100) / 100;
  const text = Math.abs(hundredths).toFixed(2);
  if (hundredths > 0) return `+${text}`;
  if (hundredths < 0) return `-${text}`;
  return "0.00";
}

function KeyedField({
  label,
  readout,
  keyed,
  onClear,
  className,
  children,
}: {
  label: string;
  readout: string;
  keyed: boolean;
  onClear: () => void;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={[keyed ? "keyed-field on" : "keyed-field", className].filter(Boolean).join(" ")}>
      <label>
        <span className="label-row">
          <span>{label}</span>
          <span className="muted">{readout}</span>
        </span>
        {children}
      </label>
      {keyed && (
        <button
          type="button"
          className="key-diamond"
          title={`Clear the ${label} value on this keyframe.`}
          aria-label={`Clear ${label} Keyframe`}
          onClick={onClear}
        >
          <span aria-hidden="true" />
        </button>
      )}
    </div>
  );
}

function blobImage(blob: Blob) {
  return new Promise<HTMLImageElement>((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Depth image failed"));
    };
    img.src = url;
  });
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
