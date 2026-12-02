import { useEffect, useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { t as tr } from "./i18n";
import type { Job } from "./types";

/** Title changes affect final release naming and leave the active encode alone. */
export function MovieTitlePicker({ job }: { job: Job }) {
  const query = useQueryClient();
  const id = useId();
  const [title, setTitle] = useState(job.title);
  const options = [
    ...new Set(
      (job.imdb_metadata?.title_options ?? [])
        .map((option) => option.title)
        .filter((option) => option.trim()),
    ),
  ];
  useEffect(
    () => setTitle(job.title),
    [job.id, job.title, job.title_selection?.available],
  );
  const update = useMutation({
    mutationFn: (selected: string) =>
      api<Job>(`/jobs/${job.id}/title`, { title: selected }, "PATCH"),
    onSuccess: (updated) => {
      query.setQueryData(["job", job.id], updated);
      query.invalidateQueries({ queryKey: ["jobs"] });
      query.invalidateQueries({ queryKey: ["queue"] });
    },
    onError: () => query.invalidateQueries({ queryKey: ["job", job.id] }),
  });
  if (options.length < 2) return null;
  const available = job.title_selection?.available === true;
  const disabled = !available || update.isPending;
  return (
    <form
      className="movie-title-picker"
      aria-label={tr("Movie title")}
      onSubmit={(event) => {
        event.preventDefault();
        if (!disabled && title !== job.title && options.includes(title))
          update.mutate(title);
      }}
    >
      <label htmlFor={id}>{tr("IMDb title")}</label>
      <div className="movie-title-controls">
        <select
          id={id}
          value={title}
          disabled={disabled}
          aria-describedby={`${id}-help`}
          onChange={(event) => {
            setTitle(event.target.value);
            update.reset();
          }}
        >
          {!options.includes(job.title) && (
            <option disabled value={job.title}>
              {job.title}
            </option>
          )}
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
        <button
          className="secondary"
          disabled={disabled || title === job.title || !options.includes(title)}
        >
          {update.isPending ? tr("Saving title…") : tr("Change title")}
        </button>
      </div>
      <p className="muted" id={`${id}-help`}>
        {available
          ? tr(
              "Choose an IMDb name for this encode and its final release. Encoding continues without restarting.",
            )
          : tr(
              job.title_selection?.reason ||
                "Movie title changes are unavailable for this job.",
            )}
      </p>
      {update.isSuccess && (
        <p role="status">{tr("Movie title updated. Encoding continues.")}</p>
      )}
      {update.error && (
        <p className="error" role="alert">
          {tr(update.error.message)}
        </p>
      )}
    </form>
  );
}
