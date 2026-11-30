import { t as tr, locale } from "./i18n";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { Task } from "./types";
import { taskProgress } from "./task-progress";

export function CRFProgress({ task }: { task: Task }) {
  const detail = task.progress_detail;
  const running = task.status === "RUNNING";
  const queued = task.status === "QUEUED";
  const succeeded = task.status === "SUCCEEDED";
  const number = (key: string) => {
    const value = detail[key];
    return typeof value === "number" && Number.isFinite(value) ? value : 0;
  };
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running, task.id]);
  const started = Date.parse(task.started_at ?? "");
  const finished = Date.parse(task.finished_at ?? "");
  const elapsed = Math.max(
    0,
    Math.floor(
      Number.isFinite(started) && (running || Number.isFinite(finished))
        ? ((running ? now : finished) - started) / 1000
        : number("elapsed_seconds"),
    ),
  );
  const elapsedLabel = [
    Math.floor(elapsed / 3600),
    Math.floor(elapsed / 60) % 60,
    elapsed % 60,
  ]
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
  const total = number("total");
  const completed = number("completed");
  const progress = taskProgress(task);
  const indeterminate =
    progress.indeterminate || (running && (!total || detail.flushing === true));
  const encoding = running && detail.stage === "encoding" && completed < total;
  const percent = progress.percent;
  const message = queued
    ? task.held
      ? "On hold in the queue"
      : "Waiting for a CRF analysis slot"
    : succeeded
      ? "Analysis complete"
      : task.status === "FAILED"
        ? "Analysis failed"
        : task.status === "CANCELLED"
          ? "Analysis cancelled"
          : task.cancel_requested
            ? "Stopping the active analysis…"
            : detail.state === "complete"
              ? "Saving analysis results…"
              : typeof detail.message === "string"
                ? detail.message
                : "Starting CRF Studio…";
  return (
    <div className="crf-progress">
      <div className="crf-progress-heading">
        <span role="status">{tr(message)}</span>
        <strong>
          {indeterminate
            ? tr("Working…")
            : queued
              ? tr("Queued")
              : `${percent.toFixed(1)}%`}
        </strong>
      </div>
      <progress
        aria-label={tr("CRF analysis progress")}
        value={indeterminate ? undefined : percent}
        max={100}
      />
      <div className="crf-progress-summary">
        <span>
          {total > 0
            ? tr("{value1} / {value2} encodes complete", {
                value1: completed,
                value2: total,
              })
            : queued
              ? tr(
                  "Analysis will start automatically when released and a slot is available.",
                )
              : running
                ? tr("Preparing the sample plan and encoder settings.")
                : ""}
        </span>
        <small>
          {tr("Attempt ")}
          {task.attempt}
        </small>
      </div>
      {queued ? (
        <p>
          <Link to="/queue">{tr("Manage queue →")}</Link>
        </p>
      ) : (
        <div className="metrics crf-progress-metrics">
          {encoding && (
            <>
              <div>
                <small>{tr("Current encode")}</small>
                <strong>
                  {detail.codec} {tr("· CRF ")}
                  {detail.crf}
                </strong>
              </div>
              <div>
                <small>{tr("Sample")}</small>
                <strong>
                  {number("sample_index")} / {number("samples_per_endpoint")}
                </strong>
              </div>
            </>
          )}
          <div>
            <small>{tr("Elapsed time")}</small>
            <strong>{elapsedLabel}</strong>
          </div>
          {encoding && (
            <div>
              <small>{tr("Frames submitted")}</small>
              <strong>{number("frames").toLocaleString(locale())}</strong>
            </div>
          )}
        </div>
      )}
      {encoding && (
        <div className="crf-sample-progress">
          <div className="crf-progress-summary">
            <span>
              {detail.flushing
                ? tr("Flushing encoder — finishing the current sample")
                : tr("Current sample")}
            </span>
            <span>
              {detail.flushing
                ? tr("Finishing…")
                : tr("{value1}% submitted", {
                    value1: Math.floor(number("sample_fraction") * 100),
                  })}
            </span>
          </div>
          <progress
            aria-label={tr("Current sample progress")}
            value={
              detail.flushing ? undefined : number("sample_fraction") * 100
            }
            max={100}
          />
        </div>
      )}
    </div>
  );
}
