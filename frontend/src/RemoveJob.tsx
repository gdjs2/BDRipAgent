import { t as tr } from "./i18n";
import { useEffect, useId, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "./api";
import type { Job } from "./types";

export function RemoveJob({ job }: { job: Job }) {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const query = useQueryClient();
  const running = job.tasks.some((task) => task.status === "RUNNING");
  const remove = useMutation({
    mutationFn: () =>
      api(
        `/jobs/${job.id}?confirm=${encodeURIComponent(job.id)}`,
        undefined,
        "DELETE",
      ),
    onSuccess: () => {
      setOpen(false);
      query.invalidateQueries({ queryKey: ["jobs"] });
      query.invalidateQueries({ queryKey: ["queue"] });
      query.removeQueries({ queryKey: ["job", job.id] });
    },
  });
  useEffect(() => {
    if (open) dialog.current?.showModal();
    else dialog.current?.close();
  }, [open]);
  return (
    <>
      <button
        className="secondary remove-job"
        aria-label={tr("Remove {value1}", { value1: job.title })}
        onClick={() => {
          remove.reset();
          setOpen(true);
        }}
      >
        {tr("Remove")}
      </button>
      <dialog
        ref={dialog}
        className="remove-dialog"
        aria-labelledby={titleId}
        onCancel={(event) => {
          if (remove.isPending) event.preventDefault();
          else setOpen(false);
        }}
      >
        <h2 id={titleId}>
          {tr("Remove ")}
          {job.title}?
        </h2>
        <p>
          {job.analysis_profile} · {job.year}
        </p>
        <p>
          {tr(
            "This removes the job and deletes its generated videos, release files, tracks, screenshots and logs. The source video is kept. Shared files remain until the last job using that source is removed. Cleanup runs in the background.",
          )}
        </p>
        {running && (
          <p>
            {tr(
              "Cancel the running task and wait for it to stop before removing this job. ",
            )}
            <Link to={`/jobs/${job.id}`}>{tr("Open job →")}</Link>
          </p>
        )}
        {remove.error && (
          <p className="error" role="alert">
            {tr(remove.error.message)}
          </p>
        )}
        <div className="dialog-actions">
          <button
            autoFocus
            className="secondary"
            disabled={remove.isPending}
            onClick={() => setOpen(false)}
          >
            {tr("Keep job")}
          </button>
          <button
            disabled={running || remove.isPending}
            onClick={() => remove.mutate()}
          >
            {remove.isPending ? tr("Removing…") : tr("Remove job")}
          </button>
        </div>
      </dialog>
    </>
  );
}
