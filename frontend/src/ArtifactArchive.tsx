import { t as tr } from "./i18n";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, size } from "./api";
import type { Job } from "./types";
import { Link } from "react-router-dom";
import { useSystemSettings } from "./SystemSettings";

export function ArtifactArchive({ job }: { job: Job }) {
  const query = useQueryClient();
  const result = job.analysis.release_result;
  const settings = useSystemSettings(Boolean(result?.bundle_path));
  const archive =
    result &&
    job.artifacts.find(
      (file) =>
        file.artifact_type === "RELEASE_ARCHIVE" &&
        !file.info?.backup &&
        result.artifacts.some(
          (item) => item.path === file.path && item.kind === "RELEASE_ARCHIVE",
        ),
    );
  const task = [...job.tasks]
    .filter((item) => item.type === "archive_artifacts")
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const retry = useMutation({
    mutationFn: () => api(`/tasks/${task!.id}/retry`, {}),
    onSuccess: () =>
      Promise.all([
        query.invalidateQueries({ queryKey: ["job", job.id] }),
        query.invalidateQueries({ queryKey: ["queue"] }),
      ]),
  });
  if (!result?.bundle_path) return null;
  return (
    <section className="artifact-archive">
      <h2>{tr("Download artifact directory")}</h2>
      <p>
        {tr(
          "One ZIP download containing the complete release folder: video, NFO, MD5, torrent, BBCode and encoder notes. ZIP generation is optional; videos are stored without recompression.",
        )}
      </p>
      {archive ? (
        <a className="button" href={`/api/artifacts/${archive.id}`} download>
          {tr("Download artifact directory (ZIP · ")}
          {size(archive.size)})
        </a>
      ) : settings.error ? (
        <p className="error" role="alert">
          {tr(settings.error.message)}
        </p>
      ) : !settings.data ? (
        <p role="status">{tr("Loading ZIP settings…")}</p>
      ) : !settings.data.generate_artifact_archives ? (
        <p>
          {tr("Artifact ZIP generation is off. Enable it in")}{" "}
          <Link to="/system">{tr("System settings")}</Link>{" "}
          {tr(
            "to prepare ZIP downloads. Individual artifact files are available below.",
          )}
        </p>
      ) : task && ["FAILED", "CANCELLED"].includes(task.status) ? (
        <>
          <p className="error" role="alert">
            {task.error_message || tr("Archive preparation stopped.")}
          </p>
          <button
            className="secondary"
            disabled={retry.isPending}
            onClick={() => retry.mutate()}
          >
            {tr("Retry archive preparation")}
          </button>
        </>
      ) : (
        <div role="status">
          <p>
            {task?.status === "RUNNING"
              ? task.progress_detail.phase || tr("Preparing ZIP download…")
              : tr(
                  "ZIP preparation is queued automatically. The download will appear here when ready.",
                )}
          </p>
          {task?.status === "RUNNING" && (
            <>
              <progress
                max={100}
                value={task.progress}
                aria-label={tr("Artifact archive progress")}
              />
              {typeof task.progress_detail.completed_bytes === "number" &&
                typeof task.progress_detail.total_bytes === "number" && (
                  <small>
                    {size(task.progress_detail.completed_bytes)} /{" "}
                    {size(task.progress_detail.total_bytes)}
                  </small>
                )}
            </>
          )}
        </div>
      )}
      {retry.error && (
        <p className="error" role="alert">
          {tr(retry.error.message)}
        </p>
      )}
    </section>
  );
}
