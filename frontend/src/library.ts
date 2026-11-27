import type { Job } from "./types";
import { failedTasks } from "./job-status.ts";

export type LibraryFilter = "all" | "input" | "active" | "complete" | "failed";

export function needsInput(job: Job): boolean {
  return (
    job.state.startsWith("WAITING") ||
    Boolean(
      job.tracks_editable &&
      job.track_analysis_complete &&
      (!job.track_selection || job.subtitle_discovery?.review_required),
    )
  );
}

export function filterLibrary(
  jobs: Job[],
  text: string,
  filter: LibraryFilter,
): Job[] {
  const words = text.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  return jobs.filter((job) => {
    const searchable =
      `${job.title} ${job.year ?? ""} ${job.source_path} ${job.analysis_profile}`.toLocaleLowerCase();
    return (
      words.every((word) => searchable.includes(word)) &&
      (filter === "all" ||
        (filter === "input" && needsInput(job)) ||
        (filter === "active" && job.state !== "COMPLETE") ||
        (filter === "complete" && job.state === "COMPLETE") ||
        (filter === "failed" && failedTasks(job).length > 0))
    );
  });
}

export function groupLibrary(jobs: Job[]): Job[][] {
  const groups = new Map<string, Job[]>();
  for (const job of jobs) {
    const key =
      job.source_size !== undefined && job.source_mtime_ns !== undefined
        ? JSON.stringify([
            job.source_path,
            job.source_size,
            job.source_mtime_ns,
          ])
        : job.id;
    groups.set(key, [...(groups.get(key) ?? []), job]);
  }
  return [...groups.values()];
}
