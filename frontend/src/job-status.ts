import type { Job, Task } from "./types";
import { t } from "./i18n.ts";

export function latestAttempts(tasks: Task[]): Task[] {
  const byType = new Map<string, Task>();
  for (const task of [...tasks].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  )) {
    if (!byType.has(task.type)) byType.set(task.type, task);
  }
  return [...byType.values()];
}

export function failedTasks(job: Job): Task[] {
  return latestAttempts(job.tasks).filter((task) => task.status === "FAILED");
}

export function automaticLogTask(job: Job, tab: string): Task | undefined {
  const types: Record<string, string[]> = {
    tracks: ["review_tracks", "analyze", "review_uploaded_audio"],
    crf: ["crf_analysis"],
    encode: ["encode", "validate", "measure_quality", "prepare_tracks", "mux"],
    screenshots: [
      "index_screenshot_frames",
      "capture_screenshot",
      "sync_screenshots",
      "generate_candidates",
      "select_screenshots",
      "render_screenshots",
    ],
    release: ["generate_release", "name_release"],
    artifacts: ["archive_artifacts"],
  };
  const sorted = [...job.tasks].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  );
  const relevantTypes =
    tab === "video"
      ? [...types.crf, ...types.encode]
      : types[tab === "review" ? "screenshots" : tab];
  const relevant = sorted.filter((task) => relevantTypes?.includes(task.type));
  return (
    relevant[0] ?? sorted.find((task) => task.status === "RUNNING") ?? sorted[0]
  );
}

export function taskPage(type: string): string {
  if (type === "archive_artifacts") return "artifacts";
  if (
    [
      "analyze",
      "review_tracks",
      "discover_subtitles",
      "review_uploaded_subtitle",
      "review_uploaded_audio",
    ].includes(type)
  )
    return "tracks";
  if (type === "crf_analysis") return "crf";
  if (
    [
      "index_screenshot_frames",
      "capture_screenshot",
      "sync_screenshots",
      "generate_candidates",
      "select_screenshots",
      "render_screenshots",
    ].includes(type)
  )
    return "screenshots";
  if (["generate_release", "name_release"].includes(type)) return "release";
  return "encode";
}

const stageTasks: Record<string, [string, string]> = {
  ANALYZING_SOURCE: ["analyze", "Source analysis"],
  ANALYZING_TRACKS: ["review_tracks", "Track analysis"],
  RUNNING_CRF_ANALYSIS: ["crf_analysis", "CRF analysis"],
  ENCODING: ["encode", "Encoding"],
  VALIDATING_ENCODE: ["validate", "Encode validation"],
  PREPARING_TRACKS: ["prepare_tracks", "Track preparation"],
  REMUXING: ["mux", "Remuxing"],
  SCREENSHOT_CANDIDATE_GENERATION: [
    "generate_candidates",
    "Screenshot sampling",
  ],
  SCREENSHOT_AGENT_SELECTION: ["select_screenshots", "Screenshot review"],
  SCREENSHOT_RENDERING: ["render_screenshots", "Screenshot rendering"],
  GENERATING_RELEASE: ["generate_release", "Release generation"],
};

type JobStatus = {
  label: string;
  tone: "queued" | "running" | "needs-input" | "succeeded" | "neutral";
  detail?: string;
};

/** A pipeline stage describes the next operation, not whether a worker has started it. */
export function jobStatus(job: Job, queuePaused = false): JobStatus {
  const latest = latestAttempts(job.tasks);
  const completed = (type: string) =>
    latest.some((t) => t.type === type && t.status === "SUCCEEDED");
  if (job.state.startsWith("WAITING")) {
    return {
      label: t(job.state.toLowerCase().replaceAll("_", " ")),
      tone: "needs-input",
      detail:
        job.state === "WAITING_FOR_ENCODE_SELECTION" &&
        completed("crf_analysis")
          ? t("CRF analysis complete · Choose encode settings to continue")
          : undefined,
    };
  }
  if (job.state === "COMPLETE")
    return { label: t("Complete"), tone: "succeeded" };
  const stage = stageTasks[job.state];
  if (!stage)
    return {
      label: t(job.state.toLowerCase().replaceAll("_", " ")),
      tone: "neutral",
    };
  const [type, nameKey] = stage;
  const name = t(nameKey);
  // Track review runs independently; it must not hide a queued pipeline task.
  const task = latest.find((t) => t.type === type);
  if (!task)
    return {
      label: t("{stage} pending", { stage: name }),
      tone: "neutral",
      detail: t("Waiting for task status"),
    };
  if (task.status === "QUEUED") {
    if (task.held)
      return {
        label: t("{stage} on hold", { stage: name }),
        tone: "needs-input",
        detail: t("Release this task in the queue to continue"),
      };
    if (queuePaused)
      return {
        label: t("{stage} queued", { stage: name }),
        tone: "needs-input",
        detail: t("Queue paused · Resume the queue to start waiting tasks"),
      };
    if (type === "generate_release")
      return {
        label: t("{stage} queued", { stage: name }),
        tone: "queued",
        detail: t(
          "Waiting for a release-generation slot · One release at a time",
        ),
      };
    const pool =
      type === "encode"
        ? "an encoding"
        : type === "crf_analysis"
          ? "a CRF analysis"
          : "an other-task";
    return {
      label: t("{stage} queued", { stage: name }),
      tone: "queued",
      detail: `${type === "encode" && completed("crf_analysis") ? t("CRF analysis complete · ") : ""}${t("Waiting for {pool} slot", { pool: t(pool) })}`,
    };
  }
  if (task.status === "RUNNING") {
    if (task.cancel_requested)
      return {
        label: t("{stage} stopping", { stage: name }),
        tone: "running",
        detail: t("Cancellation requested"),
      };
    if (task.paused_at && task.pause_requested && task.resume_requested_at)
      return {
        label: t("{stage} waiting for slot", { stage: name }),
        tone: "queued",
        detail: t("Waiting for an encoding slot"),
      };
    if (task.paused_at)
      return {
        label: t(task.pause_requested ? "{stage} paused" : "{stage} resuming", {
          stage: name,
        }),
        tone: task.pause_requested ? "needs-input" : "running",
      };
    if (task.pause_requested)
      return { label: t("{stage} pausing", { stage: name }), tone: "running" };
    if (type === "crf_analysis" && task.progress_detail?.state === "complete") {
      return { label: t("Saving CRF results"), tone: "running" };
    }
    return { label: t("{stage} running", { stage: name }), tone: "running" };
  }
  if (task.status === "SUCCEEDED")
    return {
      label: t("{stage} complete", { stage: name }),
      tone: "succeeded",
      detail: t("Preparing the next stage"),
    };
  return {
    label: t("{stage} {status}", {
      stage: name,
      status: t(task.status.toLowerCase()),
    }),
    tone: "needs-input",
    detail: t("Review this task to continue"),
  };
}
