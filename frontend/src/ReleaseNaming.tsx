import { t as tr } from "./i18n";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "./api";
import type { Job } from "./types";
import { AgentTranscript } from "./AgentTranscript";

export function ReleaseNaming({
  job,
  name,
  description,
  disabled,
  onApply,
}: {
  job: Job;
  name: string;
  description: string;
  disabled: boolean;
  onApply: (text: string) => void;
}) {
  const query = useQueryClient();
  const task = [...job.tasks]
    .filter((item) => item.type === "name_release")
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const busy = !!task && ["QUEUED", "RUNNING"].includes(task.status);
  const result = job.analysis.release_naming?.result;
  const proposed = result?.chinese_name;
  const generate = useMutation({
    mutationFn: () =>
      api<Job>(`/jobs/${job.id}/release/naming`, {
        ...(description.trim() ? { description } : {}),
      }),
    onSuccess: (updated) => query.setQueryData(["job", job.id], updated),
  });
  return (
    <div className="release-naming">
      <p className="muted">
        {tr(
          "The naming agent starts automatically after PT-Gen extracts movie information. Names use / without spaces or regional labels. Your changes stay editable. ",
        )}
        <Link to="/agent/prompts">{tr("Edit naming instructions")}</Link>.
      </p>
      {busy && (
        <p role="status">
          {task.status === "QUEUED"
            ? tr("Movie information and naming queued…")
            : task.progress_detail?.phase ||
              tr("Generating Chinese release name…")}
        </p>
      )}
      {task && ["FAILED", "CANCELLED"].includes(task.status) && (
        <p className="attention-text" role="status">
          {tr("Automatic naming")}{" "}
          {task.status === "FAILED" ? tr("failed") : tr("was cancelled")}.
          {task.error_message ? ` ${task.error_message}` : ""}{" "}
          {tr("You can retry or enter the name yourself.")}
        </p>
      )}
      {result?.needs_review && (
        <p className="attention-text" role="status">
          {tr(
            "The naming agent needs your review. Enter a name or check the movie information and try again.",
          )}
        </p>
      )}
      {result?.warnings.map((warning, index) => (
        <p className="attention-text" key={index}>
          {warning}
        </p>
      ))}
      {proposed && proposed !== name && (
        <div>
          <label>
            {tr("Suggested Chinese name")}
            <input readOnly value={proposed} />
          </label>
          <button
            type="button"
            className="secondary"
            disabled={disabled || busy}
            onClick={() => onApply(proposed)}
          >
            {tr("Use suggested Chinese name")}
          </button>
          <p className="muted">
            {tr("Your current name is kept until you choose this suggestion.")}
          </p>
        </div>
      )}
      {proposed && proposed === name && (
        <p className="muted" role="status">
          {tr(
            "Chinese name generated. Review it and save your release details.",
          )}
        </p>
      )}
      {result?.evidence.length ? (
        <details>
          <summary>{tr("Naming sources")}</summary>
          {result.evidence.map((item, index) => (
            <p key={index}>{item.source_excerpt}</p>
          ))}
        </details>
      ) : null}
      <button
        type="button"
        className="secondary"
        disabled={
          disabled ||
          busy ||
          generate.isPending ||
          (!description.trim() && !job.imdb_id)
        }
        onClick={() => generate.mutate()}
      >
        {task && ["FAILED", "CANCELLED"].includes(task.status)
          ? tr("Retry Chinese naming")
          : result
            ? tr("Regenerate Chinese name")
            : tr("Generate Chinese name")}
      </button>
      {generate.error && (
        <p className="error" role="alert">
          {tr(generate.error.message)}
        </p>
      )}
      <AgentTranscript job={job} naming />
    </div>
  );
}
