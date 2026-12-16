export class AuthError extends Error {
  constructor() {
    super("Passphrase required");
  }
}

export type Layer = {
  id?: number;
  kind: "rect" | "text" | "image";
  text: string;
  color: string;
  opacity: number;
  x: number;
  y: number;
  w: number;
  h: number;
  font_size: number;
  font: string;
  bold: boolean;
  italic: boolean;
  align: "left" | "center" | "right";
  valign: "top" | "middle" | "bottom";
  radius: number;
  rotation: number;
  asset: string;
  fit: "contain" | "cover" | "";
  image_url: string;
  depth: number;
  thickness: number;
  blend: boolean;
  sliced: boolean;
  enabled: boolean;
  localKey?: string;
};

export type DepthRegion = {
  id?: number;
  x: number;
  y: number;
  w: number;
  h: number;
  focus: number;
  depth_scale: number;
  depth_ease: number;
  own_depth?: boolean;
  local_depth?: boolean;
  sort_order?: number;
  localKey?: string;
};

export type Keyframe = {
  time: number;
  framing: Record<string, number | string | boolean>;
  layers: Record<string, Record<string, number | string | boolean>>;
  regions?: Record<string, Record<string, number>>;
};

export type Photo = {
  id: number;
  title: string;
  description: string;
  tags: string[];
  media_type: string;
  source_sha256: string;
  settings_hash: string;
  unique_on_device: boolean;
  device_basename: string | null;
  fit_mode: "cover" | "width";
  pan_x: number;
  pan_y: number;
  zoom: number;
  focus: number;
  auto_focus: boolean;
  brightness: number;
  contrast: number;
  saturation: number;
  warmth: number;
  tint: number;
  hue: number;
  depth_scale: number;
  depth_ease: number;
  depth_edge: "" | "black" | "background";
  stereo_pack: "" | "lr" | "tb";
  stereo_eye: "" | "lr" | "rl";
  depth_source: "" | "raft" | "defom";
  depth_model: "" | DepthModel;
  depth_interpolate: boolean;
  depth_stride: number;
  suggested_depth_scale: number;
  output_format: string | null;
  image_width: number;
  image_height: number;
  depth_status: string;
  clip_start: number;
  clip_end: number;
  source_duration: number;
  video_rotation: number;
  view_roll: number;
  keyframes_enabled: boolean;
  keyframe_interval: number;
  keyframes: Keyframe[];
  audio_gain_db: number;
  video_frame: number;
  video_status: string;
  saved_at: string | null;
  rendered_at: string | null;
  has_quilt: boolean;
  queue_position: number | null;
  created_at: string;
  portrait_url: string | null;
  depth_url: string | null;
  thumb_url: string | null;
  layers: Layer[];
  depth_regions: DepthRegion[];
  playlist_ids: number[];
  duplicate_of: number | null;
};

export type Device = {
  id: number;
  serial: string | null;
  ip: string;
  label: string;
  manual: boolean;
  online: boolean;
  first_seen: string | null;
  last_seen: string | null;
  last_offline_at: string | null;
  last_playlist_id: number | null;
  last_playlist_name: string | null;
  orientation: "normal" | "upside_down";
  solo_photo_title: string | null;
  last_diagnostics_at: string | null;
  calibration_serial: string | null;
  diagnostics: Record<string, { ok?: boolean; ack?: number; val?: unknown; error?: string }> | null;
  activity?: {
    id: number;
    kind: string;
    created_at: string;
    payload: {
      names?: string[];
      failed?: string[];
      command?: string;
      ok?: boolean;
      error?: string;
      ip?: string;
    };
  }[];
};

export type PlaylistItem = {
  id: number;
  photo_id: number;
  position: number;
  duration_ms: number | null;
  transition: string | null;
  transition_duration_ms: number | null;
  photo: Photo | null;
};

export type PlaylistCover = {
  title: string;
  thumb_url: string | null;
};

export type Playlist = {
  id: number;
  name: string;
  duration_ms: number;
  transition: string;
  transition_duration_ms: number;
  count: number;
  created_at?: string;
  covers?: PlaylistCover[];
  items?: PlaylistItem[];
};

export type Job = {
  id: number;
  kind: string;
  status: string;
  photo_id: number | null;
  playlist_id: number | null;
  device_id: number | null;
  photo_title?: string;
  playlist_name?: string;
  device_label?: string;
  message: string;
  error: string;
  sent_bytes?: number | null;
  total_bytes?: number | null;
};

export type DepthModel = "small" | "base" | "large" | "godepth_v2" | "godepth_v2m";

export const DEPTH_MODELS: { value: DepthModel; label: string }[] = [
  { value: "small", label: "Depth Anything V2 Small" },
  { value: "base", label: "Depth Anything V2 Base" },
  { value: "large", label: "Depth Anything V2 Large" },
  { value: "godepth_v2", label: "GoDepthV2" },
  { value: "godepth_v2m", label: "GoDepthV2m" },
];

export type Settings = {
  output_preset: "4k" | "3k" | "2k" | "1k";
  image_format: "jpg" | "png";
  jpeg_quality: number;
  discovery_interval_seconds: number;
  advertise_host: string;
  upload_max_bytes: number;
  depth_model: DepthModel;
  video_depth_model: DepthModel;
  default_depth: number;
  default_video_depth: number;
  default_depth_ease: number;
  default_video_depth_ease: number;
  default_unique_on_device: boolean;
  video_preset: "4k" | "3k" | "2k" | "1k";
  video_crf: number;
  video_fps: number;
  video_storage_bytes: number;
  passphrase_enabled: boolean;
};

function responseDetail(raw: string, fallback: string): string {
  try {
    const body = JSON.parse(raw) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail) return body.detail;
  } catch {
    /* keep the status text */
  }
  return fallback || "Request failed";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...init, headers, credentials: "include" });
  if (response.status === 401) {
    throw new AuthError();
  }
  if (!response.ok) {
    throw new Error(responseDetail(await response.text(), response.statusText));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  const type = response.headers.get("content-type") || "";
  if (type.includes("application/json")) {
    return response.json() as Promise<T>;
  }
  return response as unknown as T;
}

let activeJobsAt = 0;
let activeJobsToken = 0;
let activeJobsCache: Job[] | null = null;
let activeJobsPending: Promise<Job[]> | null = null;

export const api = {
  session: () => request<{ passphrase_enabled: boolean; video_enabled: boolean }>("/api/session"),
  login: (passphrase: string) =>
    request<{ ok: boolean }>("/api/session", { method: "POST", body: JSON.stringify({ passphrase }) }),
  devices: () => request<Device[]>("/api/devices"),
  scan: () => request<Device[]>("/api/devices/scan", { method: "POST" }),
  addDevice: (ip: string, label: string) =>
    request<Device>("/api/devices", { method: "POST", body: JSON.stringify({ ip, label: label || null }) }),
  device: (id: number) => request<Device>(`/api/devices/${id}`),
  saveDevice: (id: number, orientation: "normal" | "upside_down") =>
    request<Device>(`/api/devices/${id}`, { method: "PATCH", body: JSON.stringify({ orientation }) }),
  diagnostics: (id: number) => request<Device>(`/api/devices/${id}/diagnostics`, { method: "POST" }),
  info: (id: number) => request<{ ok: boolean }>(`/api/devices/${id}/info`, { method: "POST", body: JSON.stringify({ confirm: true }) }),
  reboot: (id: number) => request<{ ok: boolean }>(`/api/devices/${id}/reboot`, { method: "POST", body: JSON.stringify({ confirm: true }) }),
  playback: (id: number, command: string, index = 0) =>
    request(`/api/devices/${id}/playback`, { method: "POST", body: JSON.stringify({ command, index }) }),
  syncCurrentlyPlaying: (id: number) =>
    request<{ job_id: number }>(`/api/devices/${id}/currently-playing`, { method: "POST" }),
  syncCapture: (id: number) =>
    request<{ job_id: number }>(`/api/devices/${id}/capture`, { method: "POST" }),
  deleteDevice: (id: number) => request<{ ok: boolean }>(`/api/devices/${id}`, { method: "DELETE" }),
  uploadCalibration: (id: number, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return request<Device>(`/api/devices/${id}/calibration`, { method: "POST", body: data });
  },
  deleteCalibration: (id: number) => request<Device>(`/api/devices/${id}/calibration`, { method: "DELETE" }),
  photos: (params: URLSearchParams) => request<Photo[]>(`/api/photos?${params.toString()}`),
  photoPage: async (params: URLSearchParams) => {
    const response = await fetch(`/api/photos?${params.toString()}`, { credentials: "include" });
    if (response.status === 401) throw new AuthError();
    if (!response.ok) throw new Error(responseDetail(await response.text(), response.statusText));
    const photos = (await response.json()) as Photo[];
    const total = Number(response.headers.get("X-Total-Count") || photos.length);
    return { photos, total };
  },
  photo: (id: number) => request<Photo>(`/api/photos/${id}`),
  savePhoto: (id: number, body: unknown) => request<Photo>(`/api/photos/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  ownDepth: async (id: number, body: unknown) => {
    const response = await fetch(`/api/photos/${id}/own-depth`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (response.status === 401) throw new AuthError();
    if (!response.ok) throw new Error(responseDetail(await response.text(), response.statusText));
    return response.blob();
  },
  uploadLayerImage: (id: number, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return request<{ asset: string; width: number; height: number; image_url: string }>(`/api/photos/${id}/layer-images`, {
      method: "POST",
      body: data,
    });
  },
  deletePhoto: (id: number) => request<{ ok: boolean }>(`/api/photos/${id}`, { method: "DELETE" }),
  uploadPhoto: (file: File, stereo?: { pack: "" | "lr" | "tb"; eye: "" | "lr" | "rl" }, onProgress?: (loaded: number, total: number) => void) =>
    new Promise<Photo>((resolve, reject) => {
      const data = new FormData();
      data.append("files", file);
      if (stereo?.pack) {
        data.append("stereo_pack", stereo.pack);
        data.append("stereo_eye", stereo.eye);
      }
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/photos");
      xhr.withCredentials = true;
      xhr.upload.onprogress = (event) => {
        const total = event.lengthComputable ? event.total : file.size;
        onProgress?.(event.loaded, total || file.size || 1);
      };
      xhr.onload = () => {
        if (xhr.status === 401) {
          reject(new AuthError());
          return;
        }
        if (xhr.status < 200 || xhr.status >= 300) {
          reject(new Error(responseDetail(xhr.responseText, xhr.statusText)));
          return;
        }
        try {
          const rows = JSON.parse(xhr.responseText) as Photo[];
          if (!rows[0]) reject(new Error("No photo was uploaded"));
          else resolve(rows[0]);
        } catch {
          reject(new Error("Upload failed"));
        }
      };
      xhr.onerror = () => reject(new Error("Upload failed"));
      xhr.send(data);
    }),
  uploadQuilt: (image: File, sidecar: File | null) => {
    const data = new FormData();
    data.append("image", image);
    if (sidecar) data.append("sidecar", sidecar);
    return request<Photo>("/api/photos/quilt", { method: "POST", body: data });
  },
  uploadWeaved: (image: File) => {
    const data = new FormData();
    data.append("image", image);
    return request<Photo>("/api/photos/weaved", { method: "POST", body: data });
  },
  uploadVideo: async (
    file: File,
    clip: { start: number; end: number; rotation: number; stereo_pack?: "" | "lr" | "tb"; stereo_eye?: "" | "lr" | "rl" },
    onProgress?: (loaded: number, total: number) => void,
  ) => {
    const started = await request<{ id: string; size: number }>("/api/uploads", {
      method: "POST",
      body: JSON.stringify({ filename: file.name, size: file.size }),
    });
    const chunkSize = 8 * 1024 * 1024;
    let offset = 0;
    for (let index = 0; offset < file.size; index += 1) {
      const slice = file.slice(offset, offset + chunkSize);
      const response = await fetch(`/api/uploads/${started.id}/chunks/${index}`, {
        method: "PUT",
        body: slice,
        credentials: "include",
      });
      if (response.status === 401) throw new AuthError();
      if (!response.ok) throw new Error(responseDetail(await response.text(), response.statusText));
      offset += slice.size;
      onProgress?.(Math.min(offset, file.size), file.size || 1);
    }
    return request<Photo>(`/api/uploads/${started.id}/complete`, {
      method: "POST",
      body: JSON.stringify(clip),
    });
  },
  rotatePhoto: (id: number, direction: "cw" | "ccw") =>
    request<Photo>(`/api/photos/${id}/rotate`, { method: "POST", body: JSON.stringify({ direction }) }),
  render: (id: number, deviceId = 0) =>
    request<{ job_id: number }>(`/api/photos/${id}/render`, {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId }),
    }),
  applyAudio: (id: number, gain: number) =>
    request<Photo>(`/api/photos/${id}/audio`, { method: "POST", body: JSON.stringify({ audio_gain_db: gain }) }),
  retry: (id: number) => request<{ job_id: number }>(`/api/photos/${id}/retry`, { method: "POST" }),
  syncPhoto: (id: number, deviceId: number) =>
    request<{ job_id: number }>(`/api/photos/${id}/sync`, { method: "POST", body: JSON.stringify({ device_id: deviceId }) }),
  displayPhoto: (id: number, deviceId: number, syncDisplay = false, asPhoto = false) =>
    request<{ job_id: number }>(`/api/photos/${id}/display`, {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId, sync_display: syncDisplay, as_photo: asPhoto, deck_only: syncDisplay }),
    }),
  pushPhoto: (id: number) => request<{ job_ids: number[] }>(`/api/photos/${id}/push`, { method: "POST" }),
  job: (id: number) => request<Job>(`/api/jobs/${id}`, { cache: "no-store" }),
  rendersPaused: () => request<{ paused: boolean }>("/api/jobs/pause", { cache: "no-store" }),
  setRendersPaused: (paused: boolean) =>
    request<{ paused: boolean }>("/api/jobs/pause", {
      method: "PUT",
      body: JSON.stringify({ paused }),
      cache: "no-store",
    }),
  cancelJob: (id: number) => {
    activeJobsToken += 1;
    activeJobsCache = null;
    activeJobsAt = 0;
    return request<{ id: number; status: string; error: string; message: string }>(`/api/jobs/${id}/cancel`, {
      method: "POST",
      cache: "no-store",
    });
  },
  playlists: () => request<Playlist[]>("/api/playlists"),
  playlist: (id: number) => request<Playlist>(`/api/playlists/${id}`),
  playlistSize: (id: number) =>
    request<{ bytes: number; photos: number; videos: number; missing: number }>(`/api/playlists/${id}/size`),
  createPlaylist: (body: unknown) => request<Playlist>("/api/playlists", { method: "POST", body: JSON.stringify(body) }),
  savePlaylist: (id: number, body: unknown) =>
    request<Playlist>(`/api/playlists/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deletePlaylist: (id: number) => request<{ ok: boolean }>(`/api/playlists/${id}`, { method: "DELETE" }),
  setItems: (id: number, items: unknown[]) =>
    request<Playlist>(`/api/playlists/${id}/items`, { method: "PUT", body: JSON.stringify({ items }) }),
  addPlaylistPhotos: (id: number, photoIds: number[]) =>
    request<Playlist>(`/api/playlists/${id}/photos`, { method: "POST", body: JSON.stringify({ photo_ids: photoIds }) }),
  publish: (id: number, deviceId: number, sync: boolean, shuffle = false) =>
    request<{ job_id: number }>(`/api/playlists/${id}/publish`, {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId, sync, shuffle }),
    }),
  importPlaylist: (file: File) => {
    const data = new FormData();
    data.append("file", file);
    return request<{ playlist_id: number; linked: number; created: number; missing: string[] }>("/api/playlists/import", {
      method: "POST",
      body: data,
    });
  },
  jobs: (active = false) => {
    if (!active) return request<Job[]>(`/api/jobs?active=false`, { cache: "no-store" });
    const now = Date.now();
    if (activeJobsPending) return activeJobsPending;
    if (activeJobsCache && now - activeJobsAt < 3000) return Promise.resolve(activeJobsCache);
    const token = activeJobsToken;
    activeJobsAt = now;
    activeJobsPending = request<Job[]>(`/api/jobs?active=true`, { cache: "no-store" })
      .then((jobs) => {
        if (token === activeJobsToken) activeJobsCache = jobs;
        return jobs;
      })
      .catch((error: unknown) => {
        if (token === activeJobsToken) activeJobsAt = 0;
        throw error;
      })
      .finally(() => {
        activeJobsPending = null;
      });
    return activeJobsPending;
  },
  settings: () => request<Settings>("/api/settings"),
  saveSettings: (body: unknown) => request<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(body) }),
};

export const TRANSITIONS = ["HardCut", "Fade", "LumaFade", "GradientFade", "PageCurl"] as const;
