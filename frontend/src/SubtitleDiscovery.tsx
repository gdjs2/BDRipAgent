import { t as tr } from "./i18n";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { SubtitleReviewGuidance } from "./SubtitleReviewGuidance";
import type { DiscoveredSubtitle, Job } from "./types";

function language(code: string) {
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}
function SourceLink({
  url,
  children,
}: {
  url: string;
  children: React.ReactNode;
}) {
  return /^https?:\/\//i.test(url) ? (
    <a href={url} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ) : (
    <span>{children}</span>
  );
}
export function SubtitleProvenance({ value }: { value: DiscoveredSubtitle }) {
  const a = value.alignment;
  const warnings = [...value.quality.warnings, ...value.review.issues];
  return (
    <div className="subtitle-provenance">
      <h4>
        {value.origin === "upload"
          ? tr("Reviewed uploaded subtitle")
          : tr("Agent-found subtitle")}
      </h4>
      <p>
        {value.origin === "upload" ? (
          tr("Uploaded file · ")
        ) : (
          <>
            {value.source_url && (
              <>
                <SourceLink url={value.source_url}>
                  {tr("Source page")}
                </SourceLink>
                {" · "}
              </>
            )}
            {value.download_url && (
              <>
                <SourceLink url={value.download_url}>
                  {tr("Downloaded file")}
                </SourceLink>
                {" · "}
              </>
            )}
          </>
        )}
        {value.source_filename}
      </p>
      <p>
        <strong>{tr("Why this subtitle:")}</strong> {value.selection_reason}
      </p>
      {value.release && (
        <p>
          <strong>{tr("Release:")}</strong> {value.release}
        </p>
      )}
      {!!value.critical_errors?.length && (
        <div className="needs-input" role="status">
          <strong>{tr("PGS generated with critical subtitle issues")}</strong>
          <p>
            {tr(
              "Supported repairs were applied. Uncertain dialogue was retained and is listed below.",
            )}
          </p>
          <ul>
            {value.critical_errors.map((issue, index) => (
              <li key={index}>{issue}</li>
            ))}
          </ul>
        </div>
      )}
      {value.cleanup && (
        <details>
          <summary>
            {tr("Single-language cleanup · ")}
            {value.cleanup.reviewed_cues} {tr("cues reviewed · ")}
            {value.cleanup.edited_cues} {tr("edits")}
          </summary>
          <p>
            {value.cleanup.retained_cues} {tr("cues retained in")}{" "}
            {value.cleanup.language}
            {tr(
              ". Cleaned locally to SRT before Subtitle Edit PGS conversion.",
            )}
          </p>
          {value.cleanup.reviews.map((review, index) => (
            <div key={index}>
              <p>{review.explanation}</p>
              {review.edits.map((edit) => (
                <div key={edit.cue_id}>
                  <strong>
                    {tr("Cue ")}
                    {edit.cue_id}: {edit.action}
                  </strong>
                  <p>{edit.reason}</p>
                  <pre>{edit.original_text}</pre>
                  <pre>{edit.replacement_text ?? tr("Removed")}</pre>
                </div>
              ))}
            </div>
          ))}
        </details>
      )}
      <div className="subtitle-alignment-stats">
        <span>
          <small>{tr("Timing scale")}</small>
          <strong>× {a.scale.toFixed(6)}</strong>
        </span>
        <span>
          <small>{tr("Displacement")}</small>
          <strong>
            {a.offset_seconds >= 0 ? "+" : ""}
            {a.offset_seconds.toFixed(3)} s
          </strong>
        </span>
        <span>
          <small>{tr("Largest anchor error")}</small>
          <strong>
            {(a.max_error_seconds * 1000).toFixed(0)} {tr("ms")}
          </strong>
        </span>
        <span>
          <small>{tr("Source reference")}</small>
          <strong>
            {tr("Track #")}
            {a.reference_track_id} · {a.anchor_count} {tr("matches")}
          </strong>
        </span>
      </div>
      <p className="muted">
        {value.converter} · {value.quality.cues} {tr("cues ·")}{" "}
        {value.crop_checked ? tr("Sup2sup crop checked") : tr("Crop pending")}
        {tr(
          ". Alignment is checked against matched source dialogue throughout the movie.",
        )}
      </p>
      {warnings.length > 0 && (
        <details className="needs-input">
          <summary>
            {tr("Quality notes (")}
            {warnings.length})
          </summary>
          <ul>
            {warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </details>
      )}
      <details>
        <summary>{tr("Matched dialogue and alignment reasoning")}</summary>
        <p>{value.review.explanation}</p>
        <ul>
          {a.anchors.map((anchor) => (
            <li key={anchor.candidate_id}>
              {tr("Cue ")}
              {anchor.candidate_id} {tr("→ source ")}
              {anchor.reference_id}: {anchor.explanation}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

export function SubtitleDiscoveryPanel({ job }: { job: Job }) {
  const query = useQueryClient();
  const state = job.subtitle_discovery;
  const found = job.tracks.filter((track) =>
    ["upload", "discovery"].includes(track.info.origin ?? ""),
  );
  const remove = useMutation({
    mutationFn: (id: number) =>
      api<Job>(`/jobs/${job.id}/subtitles/${id}`, undefined, "DELETE"),
    onSuccess: (updated) => {
      query.setQueryData(["job", job.id], updated);
      query.invalidateQueries({ queryKey: ["job"] });
    },
  });
  const [originals, setOriginals] = useState(
    job.original_languages?.map((item) => item.code).join(", ") ??
      state?.policy.original_languages.join(", ") ??
      "",
  );
  const active = state?.active_task;
  const latest = [...job.tasks]
    .filter((task) => task.type === "discover_subtitles")
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const reviewTaskId =
    latest && ["FAILED", "CANCELLED"].includes(latest.status)
      ? latest.id
      : (state?.report?.task_id ?? latest?.id);
  const refresh = () => query.invalidateQueries({ queryKey: ["job", job.id] });
  const search = useMutation({
    mutationFn: (alternativeLanguage?: string) =>
      api<Job>(`/jobs/${job.id}/subtitles/discover`, {
        enabled: state?.policy.enabled ?? false,
        original_languages: originals.split(/[,\s]+/).filter(Boolean),
        target_languages: alternativeLanguage ? [alternativeLanguage] : [],
        search_mode: alternativeLanguage ? "alternatives" : "missing",
      }),
    onSuccess: refresh,
  });
  const cancel = useMutation({
    mutationFn: () => api(`/tasks/${active!.id}/cancel`, {}),
    onSuccess: refresh,
  });
  if (!state || (!state.allowed && !state.report && !active && !found.length))
    return null;
  const report = state.report;
  return (
    <section className="subtitle-discovery-panel">
      <div className="section-heading">
        <div>
          <h3>{tr("Find missing subtitles")}</h3>
          <p className="muted">
            {tr(
              "Original language · English · Simplified Chinese · Traditional Chinese",
            )}
          </p>
        </div>
        {active ? (
          <span className="badge running">
            {active.status === "QUEUED"
              ? active.type === "review_uploaded_subtitle"
                ? tr("Upload review queued")
                : tr("Search queued")
              : active.type === "review_uploaded_subtitle"
                ? tr("Reviewing uploaded subtitle")
                : tr("Searching & aligning")}
          </span>
        ) : report?.needs_review || state.review_required ? (
          <span className="badge needs-input">{tr("Needs review")}</span>
        ) : report?.status === "complete" ? (
          <span className="badge succeeded">{tr("Search complete")}</span>
        ) : null}
      </div>
      <p>
        {tr(
          "Find single-language SRT/ASS online, clean the text, and align it to the existing source subtitles before preparing PGS locally. New tracks stay unselected until you choose them.",
        )}
      </p>
      <p className="muted">
        {tr("Missing:")}{" "}
        {state.missing.length
          ? state.missing.map(language).join(", ")
          : tr("none of the known target languages")}
        .
        {state.original_language_unknown &&
          tr(" The movie’s original language still needs verification.")}
      </p>
      {state.review_required && !active && (
        <p className="callout needs-input">
          {tr(
            "Added tracks have changed. Review the available tracks and confirm your track choices again before remuxing, even if you keep them unselected.",
          )}
        </p>
      )}
      <div className="subtitle-discovery-actions">
        <label>
          {tr("Original language codes (optional)")}
          <input
            aria-label={tr("Subtitle search original languages")}
            value={originals}
            disabled={!!active}
            onChange={(event) => setOriginals(event.target.value)}
            placeholder={tr("Agent verifies if blank; e.g. ko")}
          />
        </label>
        <button
          type="button"
          className="secondary"
          disabled={!state.allowed || !!active || search.isPending}
          onClick={() => search.mutate(undefined)}
        >
          {search.isPending
            ? tr("Queuing…")
            : report
              ? tr("Search again")
              : tr("Find missing subtitles")}
        </button>
        {active && (
          <button
            type="button"
            className="secondary danger"
            disabled={cancel.isPending}
            onClick={() => cancel.mutate()}
          >
            {active?.type === "review_uploaded_subtitle"
              ? tr("Cancel review")
              : tr("Cancel search")}
          </button>
        )}
      </div>
      <div className="subtitle-alternatives">
        <h4>{tr("Need a better subtitle?")}</h4>
        <p className="muted">
          {tr(
            "Search a language even when a track already exists. Existing tracks stay available until you choose a replacement.",
          )}
        </p>
        <div className="screenshot-actions">
          {Array.from(
            new Set([
              ...originals.split(/[,\s]+/).filter(Boolean),
              ...job.tracks
                .filter(
                  (track) =>
                    track.kind === "subtitles" && track.info.language !== "und",
                )
                .map((track) => track.info.language)
                .filter(Boolean),
              "en",
              "zh-Hans",
              "zh-Hant",
            ]),
          ).map((code) => (
            <button
              type="button"
              className="secondary"
              key={code}
              disabled={!state.allowed || !!active || search.isPending}
              onClick={() => search.mutate(code)}
            >
              {tr("Find alternative · ")}
              {language(code)}
            </button>
          ))}
        </div>
      </div>
      {active && (
        <p role="status">
          {active.detail?.phase ??
            tr("Waiting for the subtitle discovery worker")}
          {tr(". Video processing can continue.")}
        </p>
      )}
      {(search.error ||
        cancel.error ||
        (!active && latest?.status === "FAILED" && latest.error_message)) && (
        <p className="error" role="alert">
          {String(search.error ?? cancel.error ?? latest?.error_message)}
        </p>
      )}
      {reviewTaskId && (
        <SubtitleReviewGuidance
          key={reviewTaskId}
          taskId={reviewTaskId}
          disabled={!!active || !state.allowed}
          canContinue={
            !active &&
            ((!!report?.needs_review &&
              (!!report?.missing?.length ||
                !!report?.candidates.some(
                  (candidate) => candidate.status === "needs_review",
                ))) ||
              latest?.status === "FAILED" ||
              latest?.status === "CANCELLED")
          }
        />
      )}
      {found.length > 0 && (
        <div className="discovered-track-list">
          <h4>{tr("Added subtitle tracks")}</h4>
          <p className="muted">
            {tr(
              "Removal applies to all encodes of this source. Existing videos keep their tracks until remuxed; retained subtitle files are preserved.",
            )}
          </p>
          {found.map((track) => (
            <div className="subtitle-search-result" key={track.track_id}>
              <p>
                <strong>
                  #{track.track_id} · {language(track.info.language)}
                </strong>
                {" · "}
                {track.info.origin === "upload"
                  ? tr("Uploaded")
                  : tr("Agent-found")}
                {" · "}
                {track.info.original_filename ?? track.info.name}
              </p>
              <button
                type="button"
                className="secondary danger"
                aria-label={tr("Remove {value1} track #{value2}", {
                  value1:
                    track.info.origin === "upload" ? "uploaded" : "agent-found",
                  value2: track.track_id,
                })}
                disabled={
                  !state.removal?.allowed || remove.isPending || !!active
                }
                onClick={() => remove.mutate(track.track_id)}
              >
                {tr("Remove subtitle track")}
              </button>
            </div>
          ))}
          {!state.removal?.allowed && state.removal?.reason && (
            <p role="status">{state.removal.reason}</p>
          )}
        </div>
      )}
      {remove.error && (
        <p role="alert" className="error">
          {tr(remove.error.message)}
        </p>
      )}
      {remove.isSuccess && (
        <p role="status">
          {tr(
            "Subtitle track removed from this source. Remux existing videos to update their tracks.",
          )}
        </p>
      )}
      {report && (
        <details open={!!report.needs_review}>
          <summary>
            {tr("Search report · ")}
            {report.added_tracks.length} {tr("subtitle tracks added")}
            {report.reused ? tr(" · reused for this source") : ""}
          </summary>
          <p>{report.summary}</p>
          {report.original_languages.length > 0 && (
            <p>
              {tr("Original languages:")}{" "}
              {report.original_languages.map(language).join(", ")}.{" "}
              {report.original_language_sources.map((url, index) => (
                <SourceLink key={url} url={url}>
                  {tr("Source ")}
                  {index + 1}{" "}
                </SourceLink>
              ))}
            </p>
          )}
          {report.candidates.map((candidate, index) => (
            <article className="subtitle-search-result" key={index}>
              <div>
                <strong>{language(candidate.language)}</strong>
                {" · "}
                <SourceLink url={candidate.source_url}>
                  {tr("Source")}
                </SourceLink>
                {" · "}
                <span
                  className={
                    candidate.status === "needs_review"
                      ? "needs-input"
                      : "muted"
                  }
                >
                  {candidate.status === "removed"
                    ? tr("Removed from this source")
                    : candidate.status === "added"
                      ? tr("Added as track #{value1}", {
                          value1: candidate.track_id,
                        })
                      : candidate.status === "needs_review"
                        ? tr("Needs human review")
                        : tr("Checking")}
                </span>
              </div>
              <p>{candidate.reason}</p>
              {candidate.issues.length > 0 && (
                <ul>
                  {candidate.issues.map((issue, i) => (
                    <li key={i}>{issue}</li>
                  ))}
                </ul>
              )}
            </article>
          ))}
          {!!report.missing?.length && (
            <p className="needs-input">
              {tr("Still missing: ")}
              {report.missing.map(language).join(", ")}
              {tr(
                ". Review the source links, try another search, or upload a subtitle you have aligned.",
              )}
            </p>
          )}
          {report.source_job_id !== job.id && (
            <p>
              <a href={`/jobs/${report.source_job_id}/tracks`}>
                {tr("Open the source job’s agent transcript")}
              </a>
            </p>
          )}
        </details>
      )}
    </section>
  );
}
