import type { Job } from "./types.ts";

export function workspacePage(page: string) {
  return (
    (
      {
        crf: "video",
        encode: "video",
        screenshots: "review",
        artifacts: "files",
      } as Record<string, string>
    )[page] ?? page
  );
}

export function videoHasStarted(job: Job) {
  return (
    [
      "ENCODING",
      "VALIDATING_ENCODE",
      "PREPARING_TRACKS",
      "REMUXING",
      "SCREENSHOT_CANDIDATE_GENERATION",
      "SCREENSHOT_AGENT_SELECTION",
      "WAITING_FOR_SCREENSHOT_SELECTION",
      "SCREENSHOT_RENDERING",
      "WAITING_FOR_RELEASE_DETAILS",
      "GENERATING_RELEASE",
      "COMPLETE",
    ].includes(job.state) ||
    job.tasks.some((task) =>
      ["encode", "validate", "mux"].includes(task.type),
    ) ||
    job.validation.valid !== undefined
  );
}

// A short, stable metric vocabulary; diagnostic payloads belong in Activity.
export const progressMetrics = new Set([
  "pass_eta_seconds",
  "fps",
  "encoding_fps",
  "average_fps",
  "elapsed_seconds",
  "remaining_seconds",
  "eta_seconds",
  "speed",
  "bitrate_kbps",
  "encoded_frames",
  "total_frames",
  "completed",
  "total",
  "uploaded",
  "total_images",
  "completed_pieces",
  "total_pieces",
]);
