import { useEffect, useId, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { t as tr } from "./i18n";
import type { Job } from "./types";

/** A source shares one chosen IMDb title across all of its encoding variants. */
export function MovieTitlePicker({ job }: { job: Job }) {
  const query = useQueryClient();
  const id = useId();
  const selection = job.title_selection;
  const selectedTitle = selection?.selected_title || job.title;
  const [title, setTitle] = useState(selectedTitle);
  const options = [
    ...new Set(
      (job.imdb_metadata?.title_options ?? [])
        .map((option) => option.title)
        .filter((option) => typeof option === "string" && option.trim()),
    ),
  ];
  useEffect(
    () => setTitle(selectedTitle),
    [job.id, selectedTitle, selection?.available],
  );
  const update = useMutation({
    mutationFn: (selected: string) =>
      api<Job>(`/jobs/${job.id}/title`, { title: selected }, "PATCH"),
    onSuccess: (updated) => {
      query.setQueryData(["job", job.id], updated);
      query.invalidateQueries({ queryKey: ["job"] });
      query.invalidateQueries({ queryKey: ["jobs"] });
      query.invalidateQueries({ queryKey: ["queue"] });
    },
    onError: () => query.invalidateQueries({ queryKey: ["job"] }),
  });
  if (options.length < 2) return null;
  const available = selection?.available === true;
  const disabled = !available || update.isPending;
  const retry = Boolean(selection?.error) && title === selectedTitle;
  const changed = title !== selectedTitle;
  const synchronize = selection?.needs_sync === true && !selection.pending;
  return (
    <form
      className="movie-title-picker"
      aria-label={tr("Movie title")}
      onSubmit={(event) => {
        event.preventDefault();
        if (
          !disabled &&
          (changed || retry || synchronize) &&
          options.includes(title)
        )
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
          {!options.includes(selectedTitle) && (
            <option disabled value={selectedTitle}>
              {selectedTitle}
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
          disabled={
            disabled ||
            (!changed && !retry && !synchronize) ||
            !options.includes(title)
          }
        >
          {update.isPending
            ? tr("Saving title…")
            : retry
              ? tr("Retry title update for all variants")
              : synchronize && !changed
                ? tr("Apply this title to all variants")
                : tr("Change title for all variants")}
        </button>
      </div>
      <p className="muted" id={`${id}-help`}>
        {available
          ? tr(
              "Updates this source and all its encoding variants ({count}). Final muxes, screenshots and release files are regenerated from existing encoded video. Video encoding continues without restarting.",
              { count: selection?.variant_count ?? 1 },
            )
          : tr(
              selection?.reason ||
                "Movie title changes are unavailable for this job.",
            )}
      </p>
      {synchronize && (
        <p role="status">
          {tr(
            "Other variants have different names. Apply this title to make them match.",
          )}
        </p>
      )}
      {selection?.pending && !selection.error && (
        <p role="status">
          {selection.awaiting_release_confirmation
            ? tr(
                "Release details need confirmation in Release before all files can be regenerated.",
              )
            : selection.phase === "applying"
              ? tr(
                  "Updating final muxes, screenshots and release files. You can choose another title; the latest selection will be used.",
                )
              : tr(
                  "Title saved for all variants. Waiting for active tasks and required confirmations before rebuilding final files. You can choose another title; the latest selection will be used.",
                )}
        </p>
      )}
      {selection?.error && (
        <div className="error" role="alert">
          <p>
            {tr(
              "Some final files could not be updated. Retry this title to finish regeneration.",
            )}
          </p>
          <p>{tr(selection.error)}</p>
        </div>
      )}
      {update.isSuccess && !selection?.pending && !selection?.error && (
        <p role="status">{tr("Movie title updated for all variants.")}</p>
      )}
      {update.error && update.error.message !== selection?.error && (
        <p className="error" role="alert">
          {tr(update.error.message)}
        </p>
      )}
    </form>
  );
}
