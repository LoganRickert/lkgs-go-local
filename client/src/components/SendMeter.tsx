export function SendMeter({ sent, total }: { sent: number; total: number }) {
  if (total <= 0) return null;
  const percent = Math.min(100, Math.round((sent / total) * 100));
  return (
    <div className="upload-progress send-progress">
      <div
        className="upload-progress-track"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-label={`Sent ${percent}%`}
      >
        <div className="upload-progress-fill" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}
