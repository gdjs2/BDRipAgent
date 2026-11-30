import { t as tr, locale } from "./i18n";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { taskProgress } from "./task-progress";
import type { Job } from "./types";

export function VideoQuality({ job }: { job: Job }) {
  const query = useQueryClient();
  const quality = job.quality;
  const task = quality?.task;
  const result = quality?.result;
  const action = useMutation({
    mutationFn: (cancel: boolean) =>
      api(cancel ? `/tasks/${task!.id}/cancel` : `/jobs/${job.id}/quality`, {}),
    onSuccess: () => {
      query.invalidateQueries({ queryKey: ["job", job.id] });
      query.invalidateQueries({ queryKey: ["queue"] });
    },
  });
  if (!quality?.available && !task && !result) return null;
  const busy = task && ["QUEUED", "RUNNING"].includes(task.status);
  const progress = task ? taskProgress(task) : null;
  const score = (value: number | "inf") =>
    value === "inf" ? "∞" : value.toFixed(2);
  const report = job.artifacts.find(
    (a) => a.artifact_type === "VIDEO_QUALITY" && a.task_id === task?.id,
  );
  return (
    <section className="video-quality" aria-label={tr("Video quality metrics")}>
      <div className="quality-heading">
        <h2>{tr("Video quality")}</h2>
        <span className="muted">{tr("VMAF + XPSNR")}</span>
      </div>
      <p className="muted">
        {tr(
          "Full-video comparison against the original source, using the same crop and matching frames. Higher scores mean closer visual fidelity.",
        )}
      </p>
      {busy && (
        <div className="quality-progress" role="status">
          <p>
            {task.status === "QUEUED"
              ? task.held
                ? tr("Quality measurement on hold")
                : tr(
                    "Quality measurement queued · Waiting for an other-task slot",
                  )
              : String(task.progress_detail.phase ?? "Measuring video quality")}
          </p>
          {task.status === "RUNNING" && (
            <>
              <progress
                aria-label={tr("Quality measurement progress")}
                max={100}
                value={progress?.indeterminate ? undefined : progress?.percent}
              />
              <span>{progress?.label}</span>
            </>
          )}
          {typeof task.progress_detail.measured_frames === "number" && (
            <small>
              {task.progress_detail.measured_frames.toLocaleString(locale())} /{" "}
              {Number(task.progress_detail.total_frames).toLocaleString(
                locale(),
              )}{" "}
              {tr("frames")}
            </small>
          )}
          <button
            className="secondary"
            disabled={action.isPending || task.cancel_requested}
            onClick={() => action.mutate(true)}
          >
            {task.cancel_requested ? tr("Stopping…") : tr("Cancel measurement")}
          </button>
        </div>
      )}
      {task && ["FAILED", "CANCELLED"].includes(task.status) && (
        <p className="error">
          {task.error_message || tr("Quality measurement cancelled.")}{" "}
          {tr("Your encode is retained.")}
        </p>
      )}
      {!result && !busy && quality.available && (
        <button
          disabled={action.isPending}
          onClick={() => action.mutate(false)}
        >
          {action.isPending
            ? tr("Queuing…")
            : task
              ? tr("Retry quality measurement")
              : tr("Measure quality")}
        </button>
      )}
      {action.error && (
        <p className="error" role="alert">
          {tr(action.error.message)}
        </p>
      )}
      {result && (
        <>
          <div className="quality-grid">
            <div className="quality-score">
              <h3>
                VMAF <small>{tr("mean · 0–100")}</small>
              </h3>
              <strong>{score(result.vmaf.mean)}</strong>
              <dl>
                <div>
                  <dt>{tr("5th percentile")}</dt>
                  <dd>{score(result.vmaf.p5)}</dd>
                </div>
                <div>
                  <dt>{tr("Lowest frame")}</dt>
                  <dd>{score(result.vmaf.minimum)}</dd>
                </div>
              </dl>
            </div>
            <div className="quality-score">
              <h3>
                XPSNR <small>{tr("minimum channel average")}</small>
              </h3>
              <strong>
                {score(result.xpsnr.minimum)} <small>dB</small>
              </strong>
              <dl>
                {Object.entries(result.xpsnr.channels).map(
                  ([channel, value]) => (
                    <div key={channel}>
                      <dt>{channel.toUpperCase()}</dt>
                      <dd>{score(value)} dB</dd>
                    </div>
                  ),
                )}
              </dl>
            </div>
          </div>
          <p className="muted">
            {result.frames.toLocaleString(locale())} {tr("frames · ")}
            {result.width} × {result.height} · {result.pixel_format} ·{" "}
            {result.model}
          </p>
          {result.warning && <p className="attention-text">{result.warning}</p>}
          <details>
            <summary>{tr("Measurement details")}</summary>
            <p>
              {tr(
                "All validated frames are compared, with no frame subsampling or resizing. The source is cropped to the encoded picture. Frame correspondence is checked before scoring. XPSNR reports the lowest of the Y, U and V averages; ∞ means no measured difference.",
              )}
            </p>
            <p>{result.ffmpeg}</p>
            {report && (
              <a href={`/api/artifacts/${report.id}`} download>
                {tr("Download quality report")}
              </a>
            )}
          </details>
        </>
      )}
    </section>
  );
}
