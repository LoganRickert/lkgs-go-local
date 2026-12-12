import { Loader2 } from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Device, type Playlist } from "../api";
import { useStatus } from "../status";
import { SendMeter } from "../components/SendMeter";
import { watchJob } from "../watchJob";

type Probe = { ok?: boolean; ack?: number; val?: unknown; error?: string };

function asNumber(value: unknown): number | null {
  if (value == null || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function signalWords(rssi: number) {
  if (rssi >= -50) return "Excellent";
  if (rssi >= -60) return "Good";
  if (rssi >= -70) return "Fair";
  return "Weak";
}

type ActivityEvent = NonNullable<Device["activity"]>[number];

const playbackLabel: Record<string, string> = {
  play: "Play",
  pause: "Pause",
  next: "Next",
  previous: "Previous",
  seek: "Seek",
};

function activityWhen(value: string) {
  const parsed = Date.parse(value);
  if (Number.isNaN(parsed)) return "";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(parsed);
}

function activityLine(row: ActivityEvent): { title: string; detail: string } {
  const payload = row.payload || {};
  if (row.kind === "send") {
    const names = payload.names || [];
    const failed = payload.failed || [];
    const photos = names.filter((name) => name.startsWith("display_")).length;
    const playlist = names.some((name) => name === "server.deck" || name === "currentlyPlaying.json");
    let title = names.length === 1 ? "Sent a File" : `Sent ${names.length} Files`;
    if (photos && playlist) title = photos === 1 ? "Sent a Photo and the Playlist" : `Sent ${photos} Photos and the Playlist`;
    else if (photos) title = photos === 1 ? "Sent a Photo" : `Sent ${photos} Photos`;
    else if (playlist) title = "Sent the Playlist";
    if (failed.length) title = failed.length === names.length ? (failed.length === 1 ? "A File Was Rejected" : `${failed.length} Files Were Rejected`) : `${title}, ${failed.length} Rejected`;
    return { title, detail: failed.join(", ") };
  }
  if (row.kind === "playback") {
    const label = playbackLabel[payload.command || ""] || "Playback";
    return { title: payload.ok === false ? `${label} Failed` : label, detail: "" };
  }
  if (row.kind === "reboot") return { title: payload.ok === false ? "Reboot Failed" : "Rebooted", detail: "" };
  if (row.kind === "info") return { title: "Showed Info on the Device", detail: "" };
  if (row.kind === "diagnostics") return { title: "Refreshed Status", detail: "" };
  if (row.kind === "discovery") return { title: "Found the Device", detail: payload.ip || "" };
  if (row.kind === "error") return { title: "Error", detail: payload.error || "" };
  return { title: row.kind, detail: "" };
}

function statusFacts(diagnostics: Record<string, Probe>) {
  const probe = (key: string) => diagnostics[key];
  const rows: { label: string; value: string }[] = [];
  const index = probe("IDXG");
  const count = probe("PASG");
  const total = count?.ok ? asNumber(count.val) : null;
  const card = index?.ok && total != null && total > 0 ? (asNumber(index.val) ?? 0) + 1 : null;
  if (total === 0) rows.push({ label: "Now Playing", value: "Nothing Loaded" });
  else if (card != null && total != null) rows.push({ label: "Now Playing", value: `Card ${card} of ${total}` });
  else if (total != null) rows.push({ label: "Loaded", value: total === 1 ? "1 Card" : `${total} Cards` });

  const ready = probe("POKG");
  if (ready) rows.push({ label: "Player", value: ready.ok && asNumber(ready.val) === 1 ? "Ready" : "Not Ready" });

  const mode = probe("PSHG");
  if (mode?.ok) {
    const show = asNumber(mode.val) ?? 0;
    rows.push({ label: "Mode", value: show === 0 ? "Playback" : "Show" });
  }

  const address = probe("IPWG");
  if (address?.ok && address.val != null && String(address.val)) {
    rows.push({ label: "Wi-Fi Address", value: String(address.val) });
  }

  const signal = probe("RSWG");
  const rssi = signal?.ok ? asNumber(signal.val) : null;
  if (rssi != null) rows.push({ label: "Wi-Fi Signal", value: signalWords(rssi) });

  const environment = probe("SYSG");
  if (environment?.ok) {
    rows.push({ label: "Environment", value: asNumber(environment.val) === 0 ? "Standard" : "Staging" });
  }
  return rows;
}

export function DevicePage() {
  const params = useParams();
  const navigate = useNavigate();
  const id = Number(params.id);
  const [device, setDevice] = useState<Device | null>(null);
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [playlistId, setPlaylistId] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [sending, setSending] = useState<"" | "play" | "sync" | "pin" | "capture">("");
  const [sendWhere, setSendWhere] = useState<"" | "pin" | "playlist">("");
  const [sendProgress, setSendProgress] = useState<{ sent: number; total: number } | null>(null);
  const [phase, setPhase] = useState("");
  const [sendError, setSendError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const rebootDialog = useRef<HTMLDialogElement>(null);
  const deleteDialog = useRef<HTMLDialogElement>(null);
  const calibrationFile = useRef<HTMLInputElement>(null);
  const [calibrationName, setCalibrationName] = useState("");
  const [calibrationBusy, setCalibrationBusy] = useState(false);
  const alive = useRef(true);
  const cancelSend = useRef(false);
  const setStatus = useStatus();

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  function load() {
    api.device(id).then(setDevice).catch((error: Error) => setStatus(error.message));
  }

  useEffect(() => {
    load();
    api.playlists().then((rows) => {
      setPlaylists(rows);
      if (rows[0]) setPlaylistId(rows[0].id);
    }).catch(() => undefined);
  }, [id]);

  if (!device) {
    return <h1>Device</h1>;
  }

  const facts = statusFacts(device.diagnostics || {});

  return (
    <>
      <div className="spread">
        <h1>{device.label}</h1>
        <span className={device.online ? "pill ok" : "pill"}>{device.online ? "Online" : "Offline"}</span>
      </div>
      <div className="page-stack">
      <section className="panel" aria-labelledby="device-details">
        <h2 id="device-details">Details</h2>
        <dl className="facts">
          <div>
            <dt>IP Address</dt>
            <dd>{device.ip}</dd>
          </div>
          <div>
            <dt>Last Seen</dt>
            <dd>{device.last_seen || "Never"}</dd>
          </div>
          <div>
            <dt>Last Playlist</dt>
            <dd>{device.last_playlist_name || "None"}</dd>
          </div>
          {device.solo_photo_title && (
            <div>
              <dt>Showing</dt>
              <dd>{device.solo_photo_title}</dd>
            </div>
          )}
        </dl>
        <div className="fields">
          <label>
            Rotation
            <select
              value={device.orientation || "normal"}
              onChange={(event) => setOrientation(event.target.value === "upside_down" ? "upside_down" : "normal")}
            >
              <option value="normal">Normal</option>
              <option value="upside_down">Upside Down</option>
            </select>
          </label>
          <p className="muted">Upside Down turns photos when they are sent. Set a video's rotation in Framing.</p>
        </div>
      </section>
      <section className="panel" aria-labelledby="device-status" aria-busy={refreshing}>
        <div className="spread">
          <h2 id="device-status">Status</h2>
          <button type="button" className="secondary" onClick={refresh} disabled={refreshing} aria-busy={refreshing}>
            {refreshing && <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />}
            {refreshing ? "Refreshing" : "Refresh"}
          </button>
        </div>
        {facts.length === 0 ? (
          <p className="muted">No Status</p>
        ) : (
          <dl className="facts">
            {facts.map((fact) => (
              <div key={fact.label}>
                <dt>{fact.label}</dt>
                <dd>{fact.value}</dd>
              </div>
            ))}
          </dl>
        )}
        <h3 id="device-playback">Playback</h3>
        <div className="actions">
          <button
            type="button"
            title="Upload currentlyPlaying.json so the Go loads server.deck."
            onClick={() => void pin()}
            disabled={sending !== ""}
            aria-busy={sending === "pin"}
          >
            Sync currentlyPlaying
          </button>
          <button
            type="button"
            title="Upload a new server.deck that plays capture.jpg. The image and currentlyPlaying.json are not uploaded."
            onClick={() => void capture()}
            disabled={sending !== ""}
            aria-busy={sending === "capture"}
          >
            Sync Capture
          </button>
          <button type="button" className="secondary" onClick={() => send("play", "Playing")}>Play</button>
          <button type="button" className="secondary" onClick={() => send("pause", "Paused")}>Pause</button>
          <button type="button" className="secondary" onClick={() => send("next", "Next")}>Next</button>
          <button type="button" className="secondary" onClick={() => send("previous", "Previous")}>Previous</button>
          <button type="button" className="secondary" onClick={() => dialog.current?.showModal()}>Show Info on Device</button>
          <button type="button" className="secondary" onClick={() => rebootDialog.current?.showModal()}>Reboot</button>
        </div>
        {sendWhere === "pin" && (sending === "pin" || sending === "capture" || phase) && !sendError && (
          <div className="working-stack">
            <div className="working-row">
              <p className={sending ? "notice working" : "notice ok"} role="status">
                {sending && <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />}
                {phase}
              </p>
              {sending && (
                <button type="button" className="secondary" onClick={() => { cancelSend.current = true; setPhase("Cancelling"); setStatus("Cancelling"); }}>
                  Cancel
                </button>
              )}
            </div>
            {sendProgress && <SendMeter sent={sendProgress.sent} total={sendProgress.total} />}
          </div>
        )}
        {sendWhere === "pin" && sendError && <p className="notice bad" role="alert">{sendError}</p>}
        <h3 id="device-calibration">Calibration</h3>
        <p>{device.calibration_serial || "No Calibration"}</p>
        <div className="fields">
          <label>
            Calibration File
            <input
              ref={calibrationFile}
              type="file"
              accept="application/json,.json"
              disabled={calibrationBusy}
              onChange={(event: ChangeEvent<HTMLInputElement>) => setCalibrationName(event.target.files?.[0]?.name || "")}
            />
          </label>
          <div className="actions">
            <button type="button" onClick={() => void uploadCalibration()} disabled={calibrationBusy || calibrationName === ""} aria-busy={calibrationBusy}>
              Upload Calibration
            </button>
            <button type="button" className="secondary" onClick={() => void removeCalibration()} disabled={calibrationBusy || !device.calibration_serial}>
              Remove Calibration
            </button>
          </div>
        </div>
      </section>
      <section className="panel" aria-labelledby="device-playlist">
        <h2 id="device-playlist">Playlist</h2>
        <div className="fields">
          <label>
            Playlist
            <select value={playlistId} onChange={(event) => setPlaylistId(Number(event.target.value))}>
              {playlists.map((playlist) => (
                <option key={playlist.id} value={playlist.id}>{playlist.name}</option>
              ))}
            </select>
          </label>
          <div className="actions">
            <button type="button" onClick={() => publish(false)} disabled={sending !== ""}>Play Playlist</button>
            <button type="button" className="secondary" onClick={() => publish(true)} disabled={sending !== ""}>Sync Playlist</button>
          </div>
          {sendWhere === "playlist" && (sending || phase) && !sendError && (
            <div className="working-stack">
              <div className="working-row">
                <p className={sending ? "notice working" : "notice ok"} role="status">
                  {sending && <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />}
                  {phase}
                </p>
                {sending && (
                  <button type="button" className="secondary" onClick={() => { cancelSend.current = true; setPhase("Cancelling"); setStatus("Cancelling"); }}>
                    Cancel
                  </button>
                )}
              </div>
              {sendProgress && <SendMeter sent={sendProgress.sent} total={sendProgress.total} />}
            </div>
          )}
          {sendWhere === "playlist" && sendError && <p className="notice bad" role="alert">{sendError}</p>}
        </div>
      </section>
      <section className="panel" aria-labelledby="device-activity">
        <h2 id="device-activity">Activity</h2>
        {(device.activity || []).length === 0 && <p className="muted">No Activity</p>}
        <ul className="list">
          {(device.activity || []).map((row) => {
            const line = activityLine(row);
            return (
              <li key={row.id}>
                <div className="activity-line">
                  <span>{line.title}</span>
                  <time dateTime={row.created_at}>{activityWhen(row.created_at)}</time>
                </div>
                {line.detail && <p className="activity-detail">{line.detail}</p>}
              </li>
            );
          })}
        </ul>
      </section>
      <div className="actions delete-row">
        <button type="button" className="danger" onClick={() => deleteDialog.current?.showModal()} disabled={sending !== ""}>
          Delete Device
        </button>
      </div>
      </div>
      <dialog className="dialog" ref={dialog}>
        <h2>Show Info on Device</h2>
        <p>Playback stops. The Go shows Wi-Fi, MAC, IP, RSSI, firmware, disk usage, and boot environment.</p>
        <div className="row">
          <button
            type="button"
            onClick={() => {
              api.info(id).then(() => setStatus("Info is on the device")).catch((error: Error) => setStatus(error.message));
              dialog.current?.close();
            }}
          >
            Show Info on Device
          </button>
          <button type="button" className="secondary" onClick={() => dialog.current?.close()}>Cancel</button>
        </div>
      </dialog>
      <dialog className="dialog" ref={deleteDialog} aria-labelledby="delete-device">
        <h2 id="delete-device">Delete Device</h2>
        <p>This removes the device from this app. Photos and playlists stay. A later scan, or adding this address again, creates a new device with no history.</p>
        <div className="row">
          <button
            type="button"
            className="danger"
            onClick={() => {
              api.deleteDevice(id).then(() => navigate("/")).catch((error: Error) => {
                setStatus(error.message);
                deleteDialog.current?.close();
              });
            }}
          >
            Delete Device
          </button>
          <button type="button" className="secondary" onClick={() => deleteDialog.current?.close()}>Cancel</button>
        </div>
      </dialog>
      <dialog className="dialog" ref={rebootDialog}>
        <h2>Reboot</h2>
        <p>The Go restarts. Playback stops until it finishes booting.</p>
        <div className="row">
          <button
            type="button"
            onClick={() => {
              api.reboot(id).then(() => setStatus("Rebooting")).catch((error: Error) => setStatus(error.message));
              rebootDialog.current?.close();
            }}
          >
            Reboot
          </button>
          <button type="button" className="secondary" onClick={() => rebootDialog.current?.close()}>Cancel</button>
        </div>
      </dialog>
    </>
  );

  function setOrientation(orientation: "normal" | "upside_down") {
    if (!device) return;
    setDevice({ ...device, orientation });
    api.saveDevice(id, orientation)
      .then(setDevice)
      .catch((error: Error) => setStatus(error.message));
  }

  function refresh() {
    setRefreshing(true);
    setStatus("Refreshing");
    api.diagnostics(id)
      .then(setDevice)
      .then(() => setStatus("Status updated"))
      .catch((error: Error) => setStatus(error.message))
      .finally(() => setRefreshing(false));
  }

  function uploadCalibration() {
    const file = calibrationFile.current?.files?.[0];
    if (!file) return;
    setCalibrationBusy(true);
    api.uploadCalibration(id, file)
      .then((next) => {
        setDevice(next);
        setCalibrationName("");
        if (calibrationFile.current) calibrationFile.current.value = "";
        setStatus("Calibration uploaded");
      })
      .catch((error: Error) => setStatus(error.message))
      .finally(() => setCalibrationBusy(false));
  }

  function removeCalibration() {
    setCalibrationBusy(true);
    api.deleteCalibration(id)
      .then((next) => {
        setDevice(next);
        setStatus("Calibration removed");
      })
      .catch((error: Error) => setStatus(error.message))
      .finally(() => setCalibrationBusy(false));
  }

  function send(command: string, label: string) {
    api.playback(id, command).then(() => setStatus(label)).catch((error: Error) => setStatus(error.message));
  }

  async function pin() {
    setSending("pin");
    setSendWhere("pin");
    setSendError("");
    setPhase("Sending currentlyPlaying.json");
    setStatus("Sending currentlyPlaying.json");
    cancelSend.current = false;
    try {
      const job = await api.syncCurrentlyPlaying(id);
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

  async function capture() {
    setSending("capture");
    setSendWhere("pin");
    setSendError("");
    setPhase("Sending server.deck");
    setStatus("Sending server.deck");
    cancelSend.current = false;
    try {
      const job = await api.syncCapture(id);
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

  async function publish(sync: boolean) {
    setSending(sync ? "sync" : "play");
    setSendWhere("playlist");
    setSendError("");
    setPhase(sync ? "Syncing" : "Playing");
    setStatus(sync ? "Syncing" : "Playing");
    cancelSend.current = false;
    try {
      const job = await api.publish(playlistId, id, sync);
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
}
