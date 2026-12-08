import { useEffect, useRef, useState } from "react";
import { SecondsInput } from "./SecondsInput";

export type ClipChoice = {
  file: File;
  start: number;
  end: number;
  rotation: number;
  include: boolean;
};

type Props = {
  files: File[];
  fps: number;
  onDone: (choices: ClipChoice[]) => void;
};

const TURNS = [
  { degrees: 0, label: "No Turn" },
  { degrees: 90, label: "Turn Right" },
  { degrees: 180, label: "Turn Around" },
  { degrees: 270, label: "Turn Left" },
];

export function ClipDialog({ files, fps, onDone }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [index, setIndex] = useState(0);
  const [choices, setChoices] = useState<ClipChoice[]>([]);
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(0);
  const [rotation, setRotation] = useState(0);
  const [duration, setDuration] = useState(0);
  const [unplayable, setUnplayable] = useState(false);
  const [url, setUrl] = useState("");
  const drafts = useRef<ClipChoice[]>([]);
  drafts.current = choices;
  const file = files[index];
  const last = index === files.length - 1;

  useEffect(() => {
    if (files.length) dialog.current?.showModal();
  }, [files]);

  useEffect(() => {
    if (!file) return;
    const next = URL.createObjectURL(file);
    const saved = drafts.current[index];
    if (saved) {
      setStart(saved.start);
      setEnd(saved.end);
      setRotation(saved.rotation);
    } else {
      setStart(0);
      setEnd(0);
      setRotation(0);
    }
    setDuration(0);
    setUnplayable(false);
    setUrl("");
    const timer = window.setTimeout(() => setUrl(next), 0);
    return () => {
      window.clearTimeout(timer);
      URL.revokeObjectURL(next);
    };
  }, [file]);

  useEffect(() => {
    if (duration <= 0) return;
    setStart((current) => (current > duration ? duration : current));
    setEnd((current) => (current > duration ? duration : current));
  }, [duration]);

  function remember(include: boolean) {
    const clipEnd = end > start ? end : duration;
    const choice: ClipChoice = { file, start, end: clipEnd, rotation, include };
    const next = choices.slice(0, index);
    next[index] = choice;
    if (last) {
      dialog.current?.close();
      onDone(next);
      return;
    }
    setChoices(next);
    const following = next[index + 1];
    setIndex(index + 1);
    if (following) {
      setStart(following.start);
      setEnd(following.end);
      setRotation(following.rotation);
    }
  }

  if (!file) return null;
  const clipEnd = end > start ? end : duration;
  const seconds = Math.max(clipEnd - start, 0);
  const frames = duration ? Math.max(1, Math.round(seconds * fps)) : 0;

  return (
    <dialog className="dialog wide" ref={dialog} onCancel={(event) => event.preventDefault()}>
      <h2>Clip {index + 1} of {files.length}</h2>
      <p className="muted">{file.name}</p>
      <div className="clip-actions">
        <button type="button" className="secondary" onClick={() => remember(false)}>Don't Upload</button>
        <div className="actions">
          <button
            type="button"
            className="secondary"
            disabled={index === 0}
            onClick={() => {
              const clipEnd = end > start ? end : duration;
              const next = choices.slice(0, index);
              next[index] = { file, start, end: clipEnd, rotation, include: true };
              setChoices(next);
              const previous = next[index - 1];
              setIndex(index - 1);
              if (previous) {
                setStart(previous.start);
                setEnd(previous.end);
                setRotation(previous.rotation);
              }
            }}
          >
            Previous
          </button>
          <button type="button" onClick={() => remember(true)}>{last ? "Upload" : "Confirm"}</button>
        </div>
      </div>
      {unplayable ? (
        <p className="notice">This browser cannot play that file. Set the times and ffmpeg will clip it.</p>
      ) : url ? (
        <div className="clip-stage">
          <video
            key={url}
            src={url}
            controls
            playsInline
            preload="metadata"
            style={{ transform: `rotate(${rotation}deg)` }}
            onLoadedMetadata={(event) => {
              const length = event.currentTarget.duration;
              if (Number.isFinite(length)) {
                setDuration(length);
                setEnd((current) => (current > 0 ? current : length));
              }
            }}
            onError={() => setUnplayable(true)}
          />
        </div>
      ) : (
        <p className="muted">Reading the video.</p>
      )}
      <div className="fields">
        <label>
          Start (seconds)
          <SecondsInput value={start} max={duration > 0 ? duration : undefined} onChange={setStart} />
        </label>
        <label>
          End (seconds)
          <SecondsInput value={end} max={duration > 0 ? duration : undefined} onChange={setEnd} />
        </label>
        <div className="actions">
          {TURNS.map((turn) => (
            <button
              key={turn.degrees}
              type="button"
              className={rotation === turn.degrees ? "" : "secondary"}
              aria-pressed={rotation === turn.degrees}
              onClick={() => setRotation(turn.degrees)}
            >
              {turn.label}
            </button>
          ))}
        </div>
        <p className="muted">{seconds.toFixed(1)} seconds{frames ? `, about ${frames} frames` : ""}</p>
      </div>
    </dialog>
  );
}
