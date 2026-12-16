import { useEffect, useRef, useState } from "react";
import { api, DEPTH_MODELS, type Settings } from "../api";
import { useStatus } from "../status";

type Note = { kind: "ok" | "bad" | "working"; text: string };

export function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [passphrase, setPassphrase] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  const [fading, setFading] = useState(false);
  const setStatus = useStatus();
  const noteId = useRef(0);
  const fadeTimer = useRef<number | null>(null);

  useEffect(() => {
    api.settings().then(setSettings).catch((error: Error) => setStatus(error.message));
  }, [setStatus]);

  useEffect(() => {
    return () => {
      if (fadeTimer.current) window.clearTimeout(fadeTimer.current);
    };
  }, []);

  if (!settings) return <h1>Settings</h1>;

  function show(next: Note) {
    const id = ++noteId.current;
    if (fadeTimer.current) {
      window.clearTimeout(fadeTimer.current);
      fadeTimer.current = null;
    }
    setFading(false);
    setNote(next);
    setStatus(next.text);
    if (next.kind !== "ok") return;
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    fadeTimer.current = window.setTimeout(() => {
      if (noteId.current !== id) return;
      if (reduceMotion) {
        setNote(null);
        return;
      }
      setFading(true);
      fadeTimer.current = window.setTimeout(() => {
        if (noteId.current !== id) return;
        setNote(null);
        setFading(false);
      }, 400);
    }, 5000);
  }

  return (
    <>
      <h1>Settings</h1>
      <form className="panel fields"
        onSubmit={(event) => {
          event.preventDefault();
          setBusy(true);
          show({ kind: "working", text: "Saving" });
          api.saveSettings({
            ...settings,
            passphrase: passphrase || undefined,
          }).then((saved) => {
            setSettings(saved);
            setPassphrase("");
            show({ kind: "ok", text: "Saved" });
          }).catch((error: Error) => {
            show({ kind: "bad", text: error.message });
          }).finally(() => setBusy(false));
        }}
      >
        <div className="row">
          <button type="submit" disabled={busy}>Save Settings</button>
          {settings.passphrase_enabled && (
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                show({ kind: "working", text: "Saving" });
                api.saveSettings({ clear_passphrase: true }).then((saved) => {
                  setSettings(saved);
                  show({ kind: "ok", text: "Passphrase Cleared" });
                }).catch((error: Error) => {
                  show({ kind: "bad", text: error.message });
                }).finally(() => setBusy(false));
              }}
            >
              Clear Passphrase
            </button>
          )}
        </div>
        {note && (
          <p className={`${note.kind === "bad" ? "notice bad" : note.kind === "ok" ? "notice ok" : "notice working"}${fading ? " fading" : ""}`} role={note.kind === "bad" ? "alert" : "status"}>
            {note.text}
          </p>
        )}
        <label>
          Photo Resolution
          <select value={settings.output_preset} onChange={(event) => setSettings({ ...settings, output_preset: event.target.value as Settings["output_preset"] })}>
            <option value="4k">4k</option>
            <option value="3k">3k</option>
            <option value="2k">2k</option>
            <option value="1k">1k</option>
          </select>
        </label>
        <label>
          Video Resolution
          <select value={settings.video_preset} onChange={(event) => setSettings({ ...settings, video_preset: event.target.value as Settings["video_preset"] })}>
            <option value="4k">4k</option>
            <option value="3k">3k</option>
            <option value="2k">2k</option>
            <option value="1k">1k</option>
          </select>
        </label>
        <label>
          Video CRF
          <input type="number" min={0} max={51} value={settings.video_crf} onChange={(event) => setSettings({ ...settings, video_crf: Number(event.target.value) })} />
        </label>
        <label>
          Video Frame Rate
          <input type="number" min={1} max={60} value={settings.video_fps} onChange={(event) => setSettings({ ...settings, video_fps: Number(event.target.value) })} />
        </label>
        <label>
          Video Storage (GB)
          <input
            type="number"
            min={1}
            value={Math.max(1, Math.round(settings.video_storage_bytes / (1024 * 1024 * 1024)))}
            onChange={(event) => setSettings({ ...settings, video_storage_bytes: Number(event.target.value) * 1024 * 1024 * 1024 })}
          />
        </label>
        <label>
          Format
          <select value={settings.image_format} onChange={(event) => setSettings({ ...settings, image_format: event.target.value as Settings["image_format"] })}>
            <option value="jpg">JPEG</option>
            <option value="png">PNG</option>
          </select>
        </label>
        <label>
          JPEG Quality
          <input type="number" min={1} max={100} value={settings.jpeg_quality} onChange={(event) => setSettings({ ...settings, jpeg_quality: Number(event.target.value) })} />
        </label>
        <label>
          Depth Model Photos
          <select value={settings.depth_model} onChange={(event) => setSettings({ ...settings, depth_model: event.target.value as Settings["depth_model"] })}>
            {DEPTH_MODELS.map((model) => (
              <option key={model.value} value={model.value}>{model.label}</option>
            ))}
          </select>
        </label>
        <label>
          Depth Model Videos
          <select value={settings.video_depth_model || settings.depth_model} onChange={(event) => setSettings({ ...settings, video_depth_model: event.target.value as Settings["video_depth_model"] })}>
            {DEPTH_MODELS.map((model) => (
              <option key={model.value} value={model.value}>{model.label}</option>
            ))}
          </select>
        </label>
        <label>
          Default Photo Depth
          <input
            type="number"
            min={0}
            max={200}
            step={0.1}
            value={settings.default_depth ?? 75}
            onChange={(event) => setSettings({ ...settings, default_depth: Number(event.target.value) })}
          />
        </label>
        <label>
          Default Video Depth
          <input
            type="number"
            min={0}
            max={200}
            step={0.1}
            value={settings.default_video_depth ?? 40}
            onChange={(event) => setSettings({ ...settings, default_video_depth: Number(event.target.value) })}
          />
        </label>
        <label>
          Default Photo Depth Ease
          <input
            type="number"
            min={0}
            max={1}
            step={0.01}
            value={settings.default_depth_ease ?? 0}
            onChange={(event) => setSettings({ ...settings, default_depth_ease: Number(event.target.value) })}
          />
        </label>
        <label>
          Default Video Depth Ease
          <input
            type="number"
            min={0}
            max={1}
            step={0.01}
            value={settings.default_video_depth_ease ?? 0}
            onChange={(event) => setSettings({ ...settings, default_video_depth_ease: Number(event.target.value) })}
          />
        </label>
        <label className="checks">
          <input
            type="checkbox"
            checked={settings.default_unique_on_device}
            onChange={(event) => setSettings({ ...settings, default_unique_on_device: event.target.checked })}
          />
          Default Unique Name on Device
        </label>
        <label>
          Discovery Interval
          <input type="number" min={30} value={settings.discovery_interval_seconds} onChange={(event) => setSettings({ ...settings, discovery_interval_seconds: Number(event.target.value) })} />
        </label>
        <label>
          Advertise Address
          <input value={settings.advertise_host} onChange={(event) => setSettings({ ...settings, advertise_host: event.target.value })} />
        </label>
        <label>
          Upload Limit
          <input type="number" min={1000000} value={settings.upload_max_bytes} onChange={(event) => setSettings({ ...settings, upload_max_bytes: Number(event.target.value) })} />
        </label>
        <label>
          Passphrase
          <input type="password" value={passphrase} onChange={(event) => setPassphrase(event.target.value)} autoComplete="new-password" />
        </label>
      </form>
    </>
  );
}
