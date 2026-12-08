import { api } from "./api";

export async function watchJob(
  jobId: number,
  onMessage: (message: string) => void,
  options: { cancelled: () => boolean; alive: () => boolean; onProgress?: (sent: number, total: number) => void },
): Promise<"done" | "cancelled" | "stopped"> {
  const started = Date.now();
  let cancelSent = false;
  while (Date.now() - started < 360000) {
    if (!options.alive()) return "stopped";
    if (options.cancelled() && !cancelSent) {
      cancelSent = true;
      await api.cancelJob(jobId);
    }
    const job = await api.job(jobId);
    if (!options.alive()) return "stopped";
    if (job.message) onMessage(job.message);
    if (options.onProgress) {
      options.onProgress(job.sent_bytes ?? 0, job.total_bytes ?? 0);
    }
    if (job.status === "cancelled") return "cancelled";
    if (job.status === "done") return "done";
    if (job.status === "failed" || job.error) throw new Error(job.error || "The send failed");
    await new Promise((resolve) => window.setTimeout(resolve, 700));
  }
  throw new Error("The send is still running");
}
