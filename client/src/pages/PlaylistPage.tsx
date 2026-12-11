import { closestCenter, DndContext, KeyboardSensor, PointerSensor, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, Loader2 } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { flushSync } from "react-dom";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type Photo, type Playlist, type PlaylistItem } from "../api";
import { useStatus } from "../status";
import { SendMeter } from "../components/SendMeter";
import { watchJob } from "../watchJob";

type PlaybackDraft = {
  name: string;
};

type PlaylistSize = {
  bytes: number;
  photos: number;
  videos: number;
  missing: number;
};

function fileSize(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${bytes} B`;
}

function sizeText(size: PlaylistSize): string {
  const amount = fileSize(size.bytes);
  if (size.missing <= 0) return amount;
  const pending = size.missing === 1 ? "1 item is not rendered" : `${size.missing} items are not rendered`;
  return `${amount}. ${pending}.`;
}

function samePhotos(left: PlaylistItem[], right: PlaylistItem[]): boolean {
  if (left.length !== right.length) return false;
  const a = left.map((item) => item.photo_id).sort((x, y) => x - y);
  const b = right.map((item) => item.photo_id).sort((x, y) => x - y);
  return a.every((photoId, index) => photoId === b[index]);
}

export function PlaylistPage() {
  const params = useParams();
  const navigate = useNavigate();
  const id = Number(params.id);
  const deleteDialog = useRef<HTMLDialogElement>(null);
  const [playlist, setPlaylist] = useState<Playlist | null>(null);
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [picked, setPicked] = useState<number[]>([]);
  const [loadingPhotos, setLoadingPhotos] = useState(false);
  const [draft, setDraft] = useState<PlaybackDraft | null>(null);
  const [error, setError] = useState("");
  const [devices, setDevices] = useState<{ id: number; label: string }[]>([]);
  const [deviceId, setDeviceId] = useState(0);
  const [sending, setSending] = useState<"" | "play" | "sync" | "shuffle">("");
  const [phase, setPhase] = useState("");
  const [sendProgress, setSendProgress] = useState<{ sent: number; total: number } | null>(null);
  const [sendError, setSendError] = useState("");
  const [storage, setStorage] = useState<PlaylistSize | null>(null);
  const [storageState, setStorageState] = useState<"checking" | "ready" | "failed">("checking");
  const playbackDialog = useRef<HTMLDialogElement>(null);
  const photosDialog = useRef<HTMLDialogElement>(null);
  const alive = useRef(true);
  const sizeToken = useRef(0);
  const cancelSend = useRef(false);
  const resumeCancelling = useRef(false);
  const [resume, setResume] = useState<{ jobId: number; message: string; sent: number; total: number } | null>(null);
  const setStatus = useStatus();

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  function load() {
    api.playlist(id).then(setPlaylist).catch((reason: Error) => setStatus(reason.message));
  }

  function loadSize() {
    const token = ++sizeToken.current;
    setStorageState("checking");
    api.playlistSize(id).then((size) => {
      if (token !== sizeToken.current) return;
      setStorage(size);
      setStorageState("ready");
    }).catch(() => {
      if (token !== sizeToken.current) return;
      setStorageState("failed");
    });
  }

  useEffect(() => {
    if (sending) return;
    let cancel = false;
    const look = () => {
      api.jobs(true).then(async (jobs) => {
        if (cancel) return;
        const match = jobs.find((job) => job.playlist_id === id && job.kind === "publish" && (job.status === "queued" || job.status === "running"));
        if (!match) {
          resumeCancelling.current = false;
          setResume(null);
          return;
        }
        const job = await api.job(match.id);
        if (cancel) return;
        if (job.status === "failed" || job.error) {
          resumeCancelling.current = false;
          setResume(null);
          setSendError(job.error || "The send failed");
          return;
        }
        if (job.status !== "queued" && job.status !== "running") {
          resumeCancelling.current = false;
          setResume(null);
          return;
        }
        setResume({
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
  }, [id, sending]);

  useEffect(() => {
    load();
    loadSize();
    api.devices().then((rows) => {
      setDevices(rows);
      if (rows[0]) setDeviceId(rows[0].id);
    }).catch(() => undefined);
  }, [id]);

  if (!playlist) return <h1>Playlist</h1>;
  const items = playlist.items || [];
  const included = new Set(items.map((item) => item.photo_id));
  const available = photos.filter((photo) => !included.has(photo.id));

  function show(dialog: HTMLDialogElement | null) {
    if (dialog && !dialog.open) dialog.showModal();
  }

  function openPlayback() {
    flushSync(() => {
      setError("");
      setDraft({ name: playlist!.name });
    });
    show(playbackDialog.current);
  }

  function savePlayback(event: FormEvent) {
    event.preventDefault();
    if (!draft || !draft.name.trim()) return;
    api.savePlaylist(id, { name: draft.name.trim() }).then((saved) => {
      setPlaylist(saved);
      playbackDialog.current?.close();
      setStatus("Playback saved");
    }).catch((reason: Error) => {
      setError(reason.message);
      setStatus(reason.message);
    });
  }

  function openPhotos() {
    flushSync(() => {
      setError("");
      setPicked([]);
      setLoadingPhotos(true);
    });
    show(photosDialog.current);
    api.photos(new URLSearchParams()).then(setPhotos).catch((reason: Error) => {
      setError(reason.message);
      setStatus(reason.message);
    }).finally(() => setLoadingPhotos(false));
  }

  function addPhotos() {
    if (picked.length === 0) return;
    api.addPlaylistPhotos(id, picked).then((next) => {
      setPlaylist(next);
      setPicked([]);
      photosDialog.current?.close();
      setStatus("Photos added");
      loadSize();
    }).catch((reason: Error) => {
      setError(reason.message);
      setStatus(reason.message);
    });
  }

  function saveItems(next: PlaylistItem[]) {
    const membershipChanged = !samePhotos(items, next);
    setPlaylist({ ...playlist!, items: next, count: next.length });
    api.setItems(
      id,
      next.map((item) => ({
        photo_id: item.photo_id,
        duration_ms: item.duration_ms,
        transition: item.transition,
        transition_duration_ms: item.transition_duration_ms,
      })),
    ).then((saved) => {
      setPlaylist(saved);
      if (membershipChanged) loadSize();
    }).catch((reason: Error) => setStatus(reason.message));
  }

  async function publishPlaylist(mode: "play" | "sync" | "shuffle") {
    const phase = mode === "sync" ? "Syncing" : mode === "shuffle" ? "Shuffling" : "Playing";
    setSending(mode);
    setSendError("");
    setPhase(phase);
    setStatus(phase);
    cancelSend.current = false;
    try {
      const job = await api.publish(id, deviceId, mode === "sync", mode === "shuffle");
      const outcome = await watchJob(job.job_id, (message) => {
        setPhase(message);
        setStatus(message);
      }, {
        cancelled: () => cancelSend.current,
        alive: () => alive.current,
        onProgress: (sent, total) => setSendProgress(total > 0 ? { sent, total } : null),
      });
      if (outcome === "cancelled") {
        setPhase("Cancelled");
        setStatus("Cancelled");
      }
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : "The send failed";
      setSendError(message);
      setPhase("");
      setStatus(message);
    } finally {
      if (alive.current) {
        setSending("");
        setSendProgress(null);
      }
    }
  }

  return (
    <div className="page-stack">
      <div className="playlist-head">
        <h1>{playlist.name}</h1>
        <button type="button" className="secondary" onClick={openPlayback}>Edit Playback</button>
      </div>
      {devices.length > 0 && (
        <section className="panel" aria-labelledby="playlist-device">
          <h2 id="playlist-device">Device</h2>
          <div className="fields">
            <label>
              Device
              <select value={deviceId} onChange={(event) => setDeviceId(Number(event.target.value))}>
                {devices.map((device) => <option key={device.id} value={device.id}>{device.label}</option>)}
              </select>
            </label>
            <p className="label-row">
              <span id="playlist-size-label">Playlist Size</span>
              <span className="muted" role="status" aria-labelledby="playlist-size-label">
                {storageState === "failed" && !storage ? "Unavailable" : storage ? sizeText(storage) : "Checking"}
              </span>
            </p>
            <div className="actions">
              <button type="button" onClick={() => publishPlaylist("play")} disabled={sending !== "" || resume !== null}>Play Playlist</button>
              <button type="button" onClick={() => publishPlaylist("shuffle")} disabled={sending !== "" || resume !== null}>Play Shuffle</button>
              <button type="button" className="secondary" onClick={() => publishPlaylist("sync")} disabled={sending !== "" || resume !== null}>Sync Playlist</button>
            </div>
            {(sending || phase || resume) && !sendError && (
              <div className="working-stack">
                <div className="working-row">
                  <p className={sending || resume ? "notice working" : "notice ok"} role="status">
                    {(sending || resume) && <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />}
                    {sending ? phase : resume ? resume.message : phase}
                  </p>
                  {(sending || resume) && (
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => {
                        if (sending) {
                          cancelSend.current = true;
                          setPhase("Cancelling");
                          setStatus("Cancelling");
                          return;
                        }
                        if (!resume) return;
                        resumeCancelling.current = true;
                        setResume({ ...resume, message: "Cancelling" });
                        setStatus("Cancelling");
                        api.cancelJob(resume.jobId).catch((err: Error) => {
                          resumeCancelling.current = false;
                          setSendError(err.message);
                          setStatus(err.message);
                        });
                      }}
                    >
                      Cancel
                    </button>
                  )}
                </div>
                {(sendProgress || (resume && resume.total > 0)) && (
                  <SendMeter
                    sent={sendProgress?.sent ?? resume?.sent ?? 0}
                    total={sendProgress?.total ?? resume?.total ?? 0}
                  />
                )}
              </div>
            )}
            {sendError && <p className="notice bad" role="alert">{sendError}</p>}
          </div>
        </section>
      )}
      <section className="panel" aria-labelledby="playlist-photos">
        <h2 id="playlist-photos">Photos</h2>
        <PlaylistOrder items={items} onChange={saveItems} />
        <div className="actions">
          <button type="button" onClick={openPhotos}>Add Photos</button>
          <a className="button secondary" href={`/api/playlists/${id}/export?include_photos=false`}>Download Playlist</a>
          <a className="button secondary" href={`/api/playlists/${id}/export?include_photos=true`}>Download with Photos</a>
        </div>
      </section>
      <div className="actions delete-row">
        <button type="button" className="danger" onClick={() => deleteDialog.current?.showModal()} disabled={sending !== "" || resume !== null}>
          Delete Playlist
        </button>
      </div>
      <dialog className="dialog" ref={deleteDialog} aria-labelledby="delete-playlist">
        <h2 id="delete-playlist">Delete Playlist</h2>
        <p>This removes the playlist. The photos stay in the library.</p>
        <div className="row">
          <button
            type="button"
            className="danger"
            onClick={() => {
              api.deletePlaylist(id).then(() => navigate("/playlists")).catch((err: Error) => {
                setError(err.message);
                setStatus(err.message);
                deleteDialog.current?.close();
              });
            }}
          >
            Delete Playlist
          </button>
          <button type="button" className="secondary" onClick={() => deleteDialog.current?.close()}>Cancel</button>
        </div>
      </dialog>
      <dialog className="dialog" ref={playbackDialog} aria-labelledby="edit-playback">
        <form className="fields" onSubmit={savePlayback}>
          <h2 id="edit-playback">Edit Playback</h2>
          {error && <p className="notice bad" role="alert">{error}</p>}
          <label>
            Name
            <input value={draft?.name || ""} onChange={(event) => setDraft((current) => current && { ...current, name: event.target.value })} />
          </label>
          <div className="actions">
            <button type="submit" disabled={!draft?.name.trim()}>Save Playback</button>
            <button type="button" className="secondary" onClick={() => playbackDialog.current?.close()}>Cancel</button>
          </div>
        </form>
      </dialog>
      <dialog className="dialog wide" ref={photosDialog} aria-labelledby="add-photos">
        <h2 id="add-photos">Add Photos</h2>
        {error && <p className="notice bad" role="alert">{error}</p>}
        {loadingPhotos && <p className="notice working" role="status">Loading</p>}
        {!loadingPhotos && available.length === 0 && <p className="muted">No Photos</p>}
        <div className="picker">
          {available.map((photo) => {
            const title = photo.title || "Photo";
            return (
              <label key={photo.id} className={picked.includes(photo.id) ? "picked" : undefined}>
                <input
                  type="checkbox"
                  checked={picked.includes(photo.id)}
                  onChange={(event) => {
                    setPicked(event.target.checked ? [...picked, photo.id] : picked.filter((item) => item !== photo.id));
                  }}
                />
                {photo.thumb_url && <img src={photo.thumb_url} alt={title} />}
                <span>{title}</span>
              </label>
            );
          })}
        </div>
        <div className="actions">
          <button type="button" disabled={picked.length === 0} onClick={addPhotos}>Add Selected</button>
          <button type="button" className="secondary" onClick={() => photosDialog.current?.close()}>Cancel</button>
        </div>
      </dialog>
    </div>
  );
}

function PlaylistOrder({ items, onChange }: { items: PlaylistItem[]; onChange: (next: PlaylistItem[]) => void }) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  function onDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const oldIndex = items.findIndex((item) => String(item.id) === String(active.id));
    const newIndex = items.findIndex((item) => String(item.id) === String(over.id));
    if (oldIndex < 0 || newIndex < 0) return;
    onChange(arrayMove(items, oldIndex, newIndex));
  }

  if (items.length === 0) return <p className="muted">No Photos</p>;

  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <SortableContext items={items.map((item) => item.id)} strategy={verticalListSortingStrategy}>
        <ul className="playlist-photos">
          {items.map((item) => (
            <PlaylistPhoto key={item.id} item={item} onDelete={() => onChange(items.filter((row) => row.id !== item.id))} />
          ))}
        </ul>
      </SortableContext>
    </DndContext>
  );
}

function PlaylistPhoto({ item, onDelete }: { item: PlaylistItem; onDelete: () => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.id });
  const title = item.photo?.title || "Photo";
  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
  };
  return (
    <li ref={setNodeRef} style={style} className={isDragging ? "playlist-photo dragging" : "playlist-photo"}>
      <button type="button" className="drag-handle" aria-label={`Reorder ${title}`} {...attributes} {...listeners}>
        <GripVertical size={18} strokeWidth={1.75} aria-hidden="true" />
      </button>
      <Link className="playlist-thumb-link" to={`/editor/${item.photo_id}`} aria-label={`Edit ${title}`}>
        {item.photo?.thumb_url ? (
          <img src={item.photo.thumb_url} alt="" />
        ) : (
          <span className="playlist-thumb" />
        )}
      </Link>
      <p title={title}>{title}</p>
      <button type="button" className="secondary" aria-label={`Delete ${title}`} onClick={onDelete}>Delete</button>
    </li>
  );
}
