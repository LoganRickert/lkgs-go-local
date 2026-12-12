import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Device, type Job, type Photo, type Playlist } from "../api";
import { useStatus } from "../status";

function statusClass(status: string) {
  if (status === "done") return "pill ok";
  if (status === "failed") return "pill bad";
  if (status === "queued" || status === "running") return "pill wait";
  return "pill";
}

function HomePlaylist({ playlist }: { playlist: Playlist }) {
  const covers = (playlist.covers || []).filter((cover) => cover.thumb_url);
  const shown = covers.slice(0, covers.length > 4 ? 3 : 4);
  const extra = covers.length - shown.length;
  const photos = playlist.count === 1 ? "1 Photo" : `${playlist.count} Photos`;
  return (
    <li>
      <Link to={`/playlists/${playlist.id}`}>
        <span className="home-covers" aria-hidden="true">
          {shown.length === 0 && <span className="home-cover empty" />}
          {shown.map((cover, index) => (
            <img key={`${cover.thumb_url}-${index}`} className="home-cover" src={cover.thumb_url || ""} alt="" />
          ))}
          {extra > 0 && <span className="home-cover more">+{extra}</span>}
        </span>
        <span className="device-copy">
          <span className="device-name" title={playlist.name}>{playlist.name}</span>
          <span className="muted">{photos}</span>
        </span>
      </Link>
    </li>
  );
}

const JOB_KIND: Record<string, string> = {
  depth: "Depth",
  quilt: "Quilt",
  video: "Video",
  display: "Display",
  sync: "Sync",
  publish: "Publish",
  pin: "Sync currentlyPlaying",
  capture: "Sync Capture",
};

function jobHeading(job: Job): string {
  const kind = JOB_KIND[job.kind] || job.kind;
  const subject = job.kind === "publish" ? job.playlist_name || job.photo_title : job.photo_title || job.playlist_name;
  return subject ? `${kind}: ${subject}` : kind;
}

function jobDetail(job: Job): string {
  const message = job.message && job.message !== "Queued" ? job.message : "";
  if (job.device_label && message) return `${job.device_label}. ${message}`;
  return job.device_label || message;
}

function statusLabel(status: string) {
  if (status === "done") return "Ready";
  if (status === "queued") return "Queued";
  if (status === "running") return "Running";
  if (status === "failed") return "Depth Failed";
  return status;
}

export function HomePage() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [cancelling, setCancelling] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [pausing, setPausing] = useState(false);
  const [ip, setIp] = useState("");
  const [scanning, setScanning] = useState(false);
  const setStatus = useStatus();

  function scan() {
    setScanning(true);
    setStatus("Scanning");
    api.scan()
      .then(setDevices)
      .then(() => setStatus("Scan finished"))
      .catch((error: Error) => setStatus(error.message))
      .finally(() => setScanning(false));
  }

  async function load() {
    const [nextDevices, nextPlaylists, nextPhotos, nextJobs, pause] = await Promise.all([
      api.devices(),
      api.playlists(),
      api.photos(new URLSearchParams({ sort: "newest", limit: "20" })),
      api.jobs(true),
      api.rendersPaused(),
    ]);
    setDevices(nextDevices);
    setPlaylists(nextPlaylists);
    setPhotos(nextPhotos.slice(0, 20));
    setJobs(nextJobs);
    setPaused(pause.paused);
  }

  async function togglePause() {
    setPausing(true);
    try {
      const next = await api.setRendersPaused(!paused);
      setPaused(next.paused);
      setStatus(next.paused ? "Renders paused" : "Renders resumed");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Pause failed");
    } finally {
      setPausing(false);
    }
  }

  async function cancel(job: Job) {
    setCancelling(job.id);
    setStatus("Cancelling");
    try {
      await api.cancelJob(job.id);
      setJobs((current) => current.filter((item) => item.id !== job.id));
      setStatus("Cancelled");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Cancel failed");
    } finally {
      setCancelling(null);
    }
  }

  useEffect(() => {
    load().catch((error: Error) => setStatus(error.message));
    const timer = window.setInterval(() => {
      load().catch(() => undefined);
    }, 15000);
    const jobsTimer = window.setInterval(() => {
      api.jobs(true).then(setJobs).catch(() => undefined);
      api.rendersPaused().then((pause) => setPaused(pause.paused)).catch(() => undefined);
    }, 3000);
    return () => {
      window.clearInterval(timer);
      window.clearInterval(jobsTimer);
    };
  }, [setStatus]);

  const latestPlaylists = [...playlists]
    .sort((left, right) => (Date.parse(right.created_at || "") || 0) - (Date.parse(left.created_at || "") || 0))
    .slice(0, 5);

  return (
    <>
      <h1>LKGS Local</h1>
      <div className="stack home">
        <div className="home-column">
        <section className="card" aria-labelledby="devices-heading" aria-busy={scanning}>
          <div className="spread">
            <h2 id="devices-heading">Devices</h2>
            <button type="button" className="secondary" onClick={scan} disabled={scanning} aria-busy={scanning}>
              {scanning && <Loader2 className="spin" size={16} strokeWidth={1.75} aria-hidden="true" />}
              {scanning ? "Scanning" : "Scan Now"}
            </button>
          </div>
          {devices.length === 0 ? (
            <p className="muted">{scanning ? "Scanning" : "No Devices"}</p>
          ) : (
            <ul className="device-list">
              {devices.map((device) => (
                <li key={device.id}>
                  <Link to={`/devices/${device.id}`}>
                    <span className={device.online ? "device-mark on" : "device-mark"} aria-hidden="true" />
                    <span className="device-copy">
                      <span className="device-name">{device.label}</span>
                      <span className="muted">{device.ip}</span>
                    </span>
                    <span className={device.online ? "pill ok" : "pill"}>{device.online ? "Online" : "Offline"}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <form
            className="device-add"
            onSubmit={(event) => {
              event.preventDefault();
              if (!ip.trim()) return;
              api.addDevice(ip.trim(), "").then(() => load()).then(() => setIp("")).catch((error: Error) => setStatus(error.message));
            }}
          >
            <label htmlFor="device-ip">IP Address</label>
            <input id="device-ip" value={ip} onChange={(event) => setIp(event.target.value)} inputMode="decimal" />
            <button type="submit" disabled={!ip.trim()}>Add Device</button>
          </form>
        </section>
        <section className="card" aria-labelledby="queue-heading">
          <h2 id="queue-heading">Queue</h2>
          <div className="queue-pause">
            <button
              type="button"
              className="secondary"
              title={paused ? "Let depth, quilts, and videos run again." : "Hold depth, quilts, and videos. Sends still run. This stays on after a restart."}
              aria-pressed={paused}
              onClick={() => void togglePause()}
              disabled={pausing}
              aria-busy={pausing}
            >
              {paused ? "Resume Renders" : "Pause Renders"}
            </button>
            {paused && <p className="muted">Depth, quilts, and videos stay queued. Sends still run.</p>}
          </div>
          {jobs.length === 0 ? (
            <p className="muted">No Jobs</p>
          ) : (
            <ul className="queue-list">
              {jobs.map((job) => {
                const heading = jobHeading(job);
                const detail = jobDetail(job);
                const running = job.status === "running";
                const state = running ? "Running" : "Queued";
                const title = job.photo_id ? (
                  <Link className="device-name" to={`/editor/${job.photo_id}`} title={heading}>{heading}</Link>
                ) : (
                  <span className="device-name" title={heading}>{heading}</span>
                );
                return (
                  <li key={job.id} className={running ? "running" : undefined}>
                    <div className="queue-main">
                      <span className="device-copy">{title}</span>
                      <span className={running ? "pill ok" : "pill wait"}>{state}</span>
                      <button
                        type="button"
                        className="secondary"
                        title="Stop this job."
                        onClick={() => cancel(job)}
                        disabled={cancelling === job.id}
                        aria-busy={cancelling === job.id}
                      >
                        Cancel
                      </button>
                    </div>
                    {detail && <p className="muted queue-note">{detail}</p>}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
        </div>
        <section className="card" aria-labelledby="playlists-heading">
          <div className="spread">
            <h2 id="playlists-heading">Playlists</h2>
            <Link className="card-link" to="/playlists">All Playlists</Link>
          </div>
          {latestPlaylists.length === 0 ? (
            <p className="muted">No Playlists</p>
          ) : (
            <ul className="home-playlists">
              {latestPlaylists.map((playlist) => (
                <HomePlaylist key={playlist.id} playlist={playlist} />
              ))}
            </ul>
          )}
        </section>
        <section className="card" aria-labelledby="uploads-heading">
          <h2 id="uploads-heading">Uploads</h2>
          {photos.length === 0 ? (
            <p className="muted">No Uploads</p>
          ) : (
            <ul className="upload-grid">
              {photos.map((photo) => {
                const title = photo.title || "Photo";
                const label = statusLabel(photo.depth_status);
                return (
                  <li key={photo.id}>
                    <Link to={`/editor/${photo.id}`} aria-label={`${title}, ${label}`}>
                      {photo.thumb_url ? (
                        <img src={photo.thumb_url} alt={title} />
                      ) : (
                        <span className="upload-fallback">{label}</span>
                      )}
                      {photo.depth_status === "done" ? (
                        <span className="sr-only">{label}</span>
                      ) : (
                        <span className={statusClass(photo.depth_status)}>{label}</span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </>
  );
}
