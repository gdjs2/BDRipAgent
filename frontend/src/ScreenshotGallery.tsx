import { t as tr } from "./i18n";
import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, clock, readable } from "./api";
import { ScreenshotFramePicker } from "./ScreenshotFramePicker";
import type { Job, Shot } from "./types";

type View = "best" | "shortlist" | "new" | "final";
type GalleryData = {
  shared_best?: { revision: number; total: number; unavailable: number };
  candidates: number;
  shortlisted: number;
  recommended: number;
  final: number;
  items: Shot[];
};

export function ScreenshotGallery({
  job,
  controls,
}: {
  job: Job;
  controls: ReactNode;
}) {
  const query = useQueryClient();
  const target = job.screenshot_policy.best_count ?? 30;
  const strategy = job.screenshot_policy.strategy ?? "local";
  const [bestCount, setBestCount] = useState(target);
  useEffect(() => setBestCount(target), [target, job.id]);
  const validCount =
    Number.isInteger(bestCount) && bestCount >= 2 && bestCount <= 40;
  const reviewing = job.tasks.some(
    (task) =>
      [
        "generate_candidates",
        "select_screenshots",
        "sync_screenshots",
        "capture_screenshot",
      ].includes(task.type) && task.status === "RUNNING",
  );
  const saveCount = useMutation({
    mutationFn: () =>
      api<Job>(
        `/jobs/${job.id}/screenshots/best-count`,
        { best_count: bestCount },
        "PATCH",
      ),
    onSuccess: (updated) => query.setQueryData(["job", job.id], updated),
  });
  const saveStrategy = useMutation({
    mutationFn: (strategy: "local" | "agent") =>
      api<Job>(`/jobs/${job.id}/screenshots/strategy`, { strategy }, "PATCH"),
    onSuccess: (updated) => query.setQueryData(["job", job.id], updated),
  });
  const data = useQuery({
    queryKey: ["screenshots", job.id],
    queryFn: () => api<GalleryData>(`/jobs/${job.id}/screenshots`),
    refetchInterval: 5000,
  });
  const [view, setView] = useState<View>(
    ["WAITING_FOR_RELEASE_DETAILS", "GENERATING_RELEASE", "COMPLETE"].includes(
      job.state,
    )
      ? "final"
      : strategy === "local"
        ? "shortlist"
        : "best",
  );
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [draft, setDraft] = useState<number[] | null>(null);
  const [previewBrightness, setPreviewBrightness] = useState(100);
  const [previewSize, setPreviewSize] = useState("large");
  const items = data.data?.items ?? [];
  const best = items
    .filter((s) => s.info.recommendation_rank)
    .sort((a, b) => a.info.recommendation_rank! - b.info.recommendation_rank!);
  const newCandidates = new Set(
    job.analysis.screenshot_more?.candidate_ids ?? [],
  );
  const shortlist = items
    .filter((s) => s.shortlisted)
    .sort((a, b) => a.info.source_frame_number - b.info.source_frame_number);
  const latestBatch = shortlist.filter((s) =>
    newCandidates.has(s.candidate_id),
  );
  const final = items.filter((s) => s.selected);
  const displayed =
    view === "best"
      ? best
      : view === "shortlist"
        ? shortlist
        : view === "new"
          ? latestBatch
          : final;
  const focused =
    displayed.find((shot) => shot.id === focusedId) ?? displayed[0];
  const focusedComparisons =
    focused &&
    (view === "final"
      ? focused.info.comparisons
      : (focused.info.review_comparisons ?? focused.info.comparisons));
  const chosen = (
    draft ?? best.filter((s) => s.selected).map((s) => s.candidate_id)
  ).filter((id) => best.some((s) => s.candidate_id === id && !s.reservation));
  const canEdit = [
    "WAITING_FOR_SCREENSHOT_SELECTION",
    "WAITING_FOR_RELEASE_DETAILS",
    "COMPLETE",
  ].includes(job.state);
  const canChoose = canEdit && best.length > 0;
  const imageURL = (path?: string) => {
    const artifact = path && job.artifacts.find((a) => a.path === path);
    return artifact ? `/api/artifacts/${artifact.id}` : undefined;
  };
  const choose = useMutation({
    mutationFn: () =>
      api<Job>(`/jobs/${job.id}/screenshots/selection`, {
        candidate_ids: chosen,
      }),
    onSettled: () => query.invalidateQueries({ queryKey: ["screenshots"] }),
    onSuccess: (updated) => {
      query.setQueryData(["job", job.id], updated);
      query.invalidateQueries({ queryKey: ["screenshots", job.id] });
      setDraft(null);
      setOpenId(null);
      setView("final");
    },
  });
  const prepare = useMutation({
    mutationFn: (resample: boolean) =>
      api(`/jobs/${job.id}/screenshots/review`, {
        best_count: bestCount,
        strategy,
        resample,
      }),
    onSuccess: () => {
      query.invalidateQueries({ queryKey: ["job", job.id] });
      setDraft(null);
      setOpenId(null);
      setView(strategy === "local" ? "shortlist" : "best");
    },
  });
  const more = useMutation({
    mutationFn: () => api(`/jobs/${job.id}/screenshots/more`, { count: 15 }),
    onSuccess: () => {
      query.invalidateQueries({ queryKey: ["job", job.id] });
      setOpenId(null);
      setView("new");
    },
  });
  const curate = useMutation({
    onError: () =>
      query.invalidateQueries({ queryKey: ["screenshots", job.id] }),
    onMutate: () => query.cancelQueries({ queryKey: ["screenshots", job.id] }),
    mutationFn: (candidate_ids: number[]) =>
      api<GalleryData>(
        `/jobs/${job.id}/screenshots/best`,
        { candidate_ids, shared_revision: data.data?.shared_best?.revision },
        "PATCH",
      ),
    onSuccess: (updated) => {
      query.setQueryData(["screenshots", job.id], updated);
      setDraft(
        chosen.filter((id) =>
          updated.items.some(
            (shot) => shot.candidate_id === id && shot.info.recommendation_rank,
          ),
        ),
      );
      choose.reset();
    },
  });
  const editing =
    curate.isPending ||
    choose.isPending ||
    prepare.isPending ||
    more.isPending ||
    saveCount.isPending ||
    saveStrategy.isPending;
  function editBest(id: number, add: boolean) {
    const ids = best.map((s) => s.candidate_id);
    curate.mutate(add ? [...ids, id] : ids.filter((value) => value !== id));
  }
  function toggle(id: number) {
    setDraft(
      chosen.includes(id)
        ? chosen.filter((value) => value !== id)
        : [...chosen, id],
    );
    choose.reset();
  }
  const open = items.find((s) => s.id === openId);
  const comparisons =
    open &&
    (view === "final"
      ? open.info.comparisons
      : (open.info.review_comparisons ?? open.info.comparisons));
  return (
    <div
      className="screenshot-review"
      style={
        { "--review-brightness": previewBrightness / 100 } as CSSProperties
      }
    >
      <div className="workspace-section-heading">
        <div>
          <div className="eyebrow">
            {tr("SHARED BEST · FINAL PICKS PER ENCODE")}
          </div>
          <h2>{tr("Screenshot review")}</h2>
          <p>
            {tr(
              "One frame at a time. Build your Best list, then choose the final pairs.",
            )}
          </p>
        </div>
      </div>
      <details className="workspace-disclosure review-guidance">
        <summary>{tr("Selection rules & shared choices")}</summary>
        <p>
          {tr(
            "Keep up to 40 best choices, remove any you do not want, or add replacements from the full shortlist. Choose 1–15 final pairs. Both images in every pair must be B-frames. Frames reserved by the other codec, including nearby frames within the required spacing, cannot be selected.",
          )}
        </p>
        <p className="muted">
          {tr(
            "Sampling is shared by all jobs using this source. New batches appear in each encode’s shortlist in source frame order after its frame checks. Best choices are shared; final selections stay separate for each encode.",
          )}
        </p>
      </details>
      {controls}
      <details className="workspace-disclosure review-tools">
        <summary>{tr("Sampling, strategy & frame tools")}</summary>
        <ScreenshotFramePicker job={job} onAdded={() => setView("new")} />
        <section className="screenshot-best-settings">
          <label>
            {tr("Screenshot selection strategy")}
            <select
              aria-label={tr("Screenshot selection strategy")}
              value={strategy}
              disabled={reviewing || editing}
              onChange={(e) =>
                saveStrategy.mutate(e.target.value as "local" | "agent")
              }
            >
              <option value="local">
                {tr("Local filtering · 200 scene samples (default)")}
              </option>
              <option value="agent">
                {tr("Agent review · adaptive sampling")}
              </option>
            </select>
          </label>
          <p className="muted">
            {strategy === "local"
              ? tr(
                  "Sample 200 regions across the movie and filter them locally. Best starts empty: open Shortlist and use Add to best for each frame you want. Local checks cannot judge spoilers or reliably identify credits. No agent is used.",
                )
              : tr(
                  "The agent visually reviews candidates and samples fresh windows if fewer than the requested best choices are suitable. Default: 30 choices; up to four sampling rounds and two hours.",
                )}
          </p>
          {saveStrategy.error && (
            <p className="error">{tr(saveStrategy.error.message)}</p>
          )}
          {strategy === "agent" && (
            <>
              <label>
                {tr("Best screenshot candidates")}
                <input
                  type="number"
                  min="2"
                  max="40"
                  step="1"
                  required
                  value={bestCount}
                  disabled={reviewing || editing}
                  onChange={(e) => {
                    setBestCount(Number(e.target.value));
                    saveCount.reset();
                  }}
                />
              </label>
              <button
                className="secondary"
                disabled={
                  reviewing || editing || !validCount || bestCount === target
                }
                onClick={() => saveCount.mutate()}
              >
                {saveCount.isPending
                  ? tr("Saving…")
                  : tr("Save candidate count")}
              </button>
              <p className="muted">
                {tr(
                  "Rank 2–40 best choices per encode, then choose your final pairs (for example, 7 from each codec). Refresh reuses prepared candidates. Sample again explores new moments across the movie. If too few suitable frames remain, the review reports the shortfall.",
                )}
              </p>
            </>
          )}
          {reviewing && (
            <p role="status">
              {tr(
                "Screenshot processing is running. Settings can be changed when it finishes or is cancelled.",
              )}
            </p>
          )}
          {saveCount.isSuccess && (
            <p role="status">
              {tr("Candidate count saved for the next review.")}
            </p>
          )}
        </section>
        {(canEdit ||
          [
            "SCREENSHOT_AGENT_SELECTION",
            "SCREENSHOT_CANDIDATE_GENERATION",
          ].includes(job.state)) && (
          <div className="screenshot-actions">
            <button
              className="secondary"
              disabled={
                editing ||
                reviewing ||
                !validCount ||
                job.tasks.some(
                  (t) =>
                    !["quality", "metadata"].includes(t.lane ?? "pipeline") &&
                    (t.status === "QUEUED" || t.status === "RUNNING"),
                )
              }
              onClick={() => more.mutate()}
            >
              {more.isPending
                ? tr("Queuing more screenshots…")
                : tr("Find 15 more screenshots")}
            </button>
            <p className="muted">
              {tr(
                "Sample new moments and append up to 15 quality-checked frames. Your Best list and final choices are kept.",
              )}
            </p>
            {!canEdit && (
              <button
                className="secondary"
                disabled={
                  editing ||
                  reviewing ||
                  !validCount ||
                  job.tasks.some(
                    (t) =>
                      !["quality", "metadata"].includes(t.lane ?? "pipeline") &&
                      (t.status === "QUEUED" || t.status === "RUNNING"),
                  )
                }
                onClick={() => prepare.mutate(false)}
              >
                {tr("Retry with selected strategy")}
              </button>
            )}
          </div>
        )}
      </details>
      {more.error && <p className="error">{tr(more.error.message)}</p>}
      {job.analysis.screenshot_more && (
        <p
          className={
            job.analysis.screenshot_more.warning
              ? "callout needs-input"
              : "muted"
          }
        >
          {job.analysis.screenshot_more.warning ??
            tr(
              "Added {value1} screenshots to Shortlist. Add any you like to Best.",
              { value1: job.analysis.screenshot_more.added },
            )}
        </p>
      )}
      {job.analysis.screenshot_review?.warning && (
        <p className="callout needs-input">
          {job.analysis.screenshot_review.warning}
        </p>
      )}
      {job.state === "WAITING_FOR_RELEASE_DETAILS" && (
        <div className="callout needs-input">
          <h3>{tr("Your final screenshots are ready")}</h3>
          <p>
            {tr(
              "Add the Chinese name, source, extra description, and tracker to generate release files, with optional screenshot uploads.",
            )}
          </p>
          <Link className="button" to={`/jobs/${job.id}/release`}>
            {tr("Continue to release →")}
          </Link>
        </div>
      )}

      {!!data.data?.shared_best?.unavailable && (
        <p className="muted">
          {data.data.shared_best.unavailable}{" "}
          {tr(
            "shared Best frame(s) are not available as verified B-frame pairs in this encode. They remain saved for the other versions.",
          )}
        </p>
      )}
      <div
        className="screenshot-views"
        role="group"
        aria-label={tr("Screenshot views")}
      >
        {(
          [
            ["best", `${tr("Best")} ${best.length}`],
            ["shortlist", `${tr("Shortlist")} (${shortlist.length})`],
            ["new", `${tr("New batch")} (${latestBatch.length})`],
            ["final", `${tr("Final")} (${final.length})`],
          ] as [View, string][]
        ).map(([value, label]) => (
          <button
            key={value}
            className={view === value ? "" : "secondary"}
            aria-pressed={view === value}
            onClick={() => setView(value)}
          >
            {tr(label)}
          </button>
        ))}
      </div>
      {strategy === "local" && view === "best" && !best.length && (
        <section className="callout needs-input">
          <h3>{tr("Your Best list is empty")}</h3>
          <p>
            {tr(
              "Open Shortlist and use Add to best to collect the frames you like.",
            )}
          </p>
          <button className="secondary" onClick={() => setView("shortlist")}>
            {tr("Browse shortlist")}
          </button>
        </section>
      )}
      {strategy === "agent" &&
        view === "best" &&
        !best.length &&
        job.state === "COMPLETE" &&
        shortlist.length > 0 && (
          <section>
            <h3>
              {tr("Prepare the best ")}
              {bestCount} {tr("from your saved shortlist")}
            </h3>
            <p>
              {tr(
                "Your existing final images stay available. Rank the saved candidates using your chosen strategy and prepare comparison pairs for review.",
              )}
            </p>
            <button
              disabled={editing || !validCount}
              onClick={() => prepare.mutate(false)}
            >
              {prepare.isPending
                ? tr("Queuing review…")
                : tr("Prepare best {value1}", { value1: bestCount })}
            </button>
          </section>
        )}
      {[
        data.error,
        choose.error,
        prepare.error,
        curate.error,
        saveCount.error,
      ].map(
        (error, index) =>
          error && (
            <p className="error" role="alert" key={index}>
              {tr(error.message)}
            </p>
          ),
      )}
      {view === "shortlist" && (
        <p className="muted">
          {tr(
            "Browse the available quality-checked source frames and use Add to best for your favorites. New batches appear first. Click a frame for its full-resolution preview; comparison pairs are rendered when you confirm your final choices. Best can hold up to 40 frames.",
          )}
        </p>
      )}
      {!displayed.length && (
        <div className="empty">
          <h3>
            {view === "final"
              ? tr("No final pairs chosen yet")
              : tr("Review images will appear here")}
          </h3>
          <p>
            {job.state === "WAITING_FOR_SCREENSHOT_SELECTION"
              ? tr("Open Best to choose your final pairs.")
              : tr("Screenshot review follows validation and remuxing.")}
          </p>
        </div>
      )}
      <section
        aria-label={
          view === "new" ? tr("New screenshot batch") : tr("Screenshot gallery")
        }
        className={`review-stage ${view === "new" ? "screenshot-new-batch" : ""}`}
      >
        {view === "new" && (
          <div className="section-heading">
            <div>
              <h3>{tr("Latest added screenshots")}</h3>
              <p className="muted">
                {latestBatch.length
                  ? tr(
                      "Only the latest additions are shown here, in frame order. Add your favorites to Best; they also remain in the full shortlist.",
                    )
                  : reviewing || more.isPending
                    ? tr(
                        "Preparing additional frames. They will appear here when the batch is ready.",
                      )
                    : tr(
                        "No additional batch yet. Use Find 15 more screenshots to explore more frames.",
                      )}
              </p>
            </div>
            <button className="secondary" onClick={() => setView("best")}>
              {tr("Open Best (")}
              {best.length})
            </button>
          </div>
        )}
        <div className="review-picker-heading">
          <div>
            <h3>{tr("Candidate picker")}</h3>
            <p>
              {tr(
                "Browse larger previews, brighten dark scenes, or inspect a frame at full resolution.",
              )}
            </p>
          </div>
          <div className="review-preview-controls">
            <label>
              {tr("Preview size")}
              <select
                aria-label={tr("Candidate preview size")}
                value={previewSize}
                onChange={(event) => setPreviewSize(event.target.value)}
              >
                <option value="large">{tr("Large previews")}</option>
                <option value="compact">{tr("Compact previews")}</option>
              </select>
            </label>
            <PreviewBrightness
              value={previewBrightness}
              onChange={setPreviewBrightness}
            />
          </div>
          <p className="review-preview-note">
            {tr(
              "Brightness affects previews only. Saved screenshots keep their original appearance.",
            )}
          </p>
        </div>
        <div
          className={`gallery review-filmstrip review-grid-${previewSize}`}
          aria-label={tr("Candidate preview grid")}
        >
          {displayed.map((shot) => (
            <div
              key={shot.id}
              className={`review-tile ${focused?.id === shot.id ? "focused" : ""} ${chosen.includes(shot.candidate_id) && view === "best" ? "chosen" : ""}`}
            >
              <button
                className="shot-card"
                aria-pressed={focused?.id === shot.id}
                aria-controls="candidate-preview"
                onClick={() => setFocusedId(shot.id)}
              >
                <img
                  loading="lazy"
                  src={imageURL(
                    shot.info.thumbnail ??
                      shot.info.comparisons?.src ??
                      shot.info.path,
                  )}
                  alt={tr("Source frame {value1}", {
                    value1: shot.info.source_frame_number,
                  })}
                />
                <div>
                  <small>
                    {newCandidates.has(shot.candidate_id) && tr("NEW BATCH · ")}
                    {shot.info.recommendation_rank &&
                      tr("BEST #{value1} · ", {
                        value1: shot.info.recommendation_rank,
                      })}
                    {clock(shot.info.timeline_seconds)} {tr("· FRAME")}{" "}
                    {shot.info.source_frame_number}
                  </small>
                  <h3>
                    {tr("Candidate #")}
                    {shot.candidate_id}
                    {shot.info.category
                      ? ` · ${readable(shot.info.category)}`
                      : ""}
                  </h3>
                  <p>{shot.info.reason ?? tr("Source shortlist candidate")}</p>
                </div>
              </button>
              {shot.reservation && (
                <ReservationNotice
                  reservation={shot.reservation}
                  id={`reservation-${shot.id}`}
                />
              )}
              {canEdit && view !== "final" && (
                <div className="screenshot-curation">
                  {shot.info.recommendation_rank ? (
                    <button
                      className="secondary"
                      disabled={editing}
                      aria-label={tr("Remove candidate {value1} from best", {
                        value1: shot.candidate_id,
                      })}
                      onClick={() => editBest(shot.candidate_id, false)}
                    >
                      {tr("Remove from best")}
                    </button>
                  ) : (
                    <button
                      className="secondary"
                      disabled={
                        editing ||
                        best.length >= 40 ||
                        Boolean(shot.reservation)
                      }
                      aria-label={tr("Add candidate {value1} to best", {
                        value1: shot.candidate_id,
                      })}
                      onClick={() => editBest(shot.candidate_id, true)}
                    >
                      {best.length >= 40
                        ? tr("Best list full (40/40)")
                        : tr("Add to best")}
                    </button>
                  )}
                  <button
                    className="secondary"
                    aria-label={tr(
                      "Inspect candidate {value1} at full resolution",
                      {
                        value1: shot.candidate_id,
                      },
                    )}
                    onClick={() => setOpenId(shot.id)}
                  >
                    {tr("Inspect frame")} ↗
                  </button>
                </div>
              )}
              {view === "best" && canChoose && (
                <label className="screenshot-pick">
                  <input
                    type="checkbox"
                    aria-label={tr("Choose candidate {value1}", {
                      value1: shot.candidate_id,
                    })}
                    checked={chosen.includes(shot.candidate_id)}
                    disabled={editing || Boolean(shot.reservation)}
                    aria-describedby={
                      shot.reservation ? `reservation-${shot.id}` : undefined
                    }
                    onChange={() => toggle(shot.candidate_id)}
                  />
                  {tr("Choose this pair")}
                </label>
              )}
            </div>
          ))}
        </div>
        {focused && (
          <div className="review-viewer" id="candidate-preview">
            <div className="section-heading">
              <div>
                <small>
                  {clock(focused.info.timeline_seconds)} · {tr("Candidate #")}
                  {focused.candidate_id}
                </small>
                <h3>
                  {tr("Frame")} {focused.info.source_frame_number}
                </h3>
              </div>
              <button
                className="secondary"
                onClick={() => setOpenId(focused.id)}
              >
                {tr("Open full-resolution comparison")} ↗
              </button>
            </div>
            <div
              className={
                focusedComparisons
                  ? "review-comparison-pair"
                  : "review-source-frame"
              }
            >
              {(focusedComparisons
                ? (["src", "encode"] as const)
                : (["src"] as const)
              ).map((type) => (
                <figure key={type}>
                  <img
                    src={imageURL(
                      focusedComparisons?.[type] ??
                        focused.info.path ??
                        focused.info.thumbnail,
                    )}
                    alt={
                      type === "src"
                        ? tr("Full-resolution source")
                        : tr("Full-resolution encode")
                    }
                  />
                  <figcaption>
                    {type === "src"
                      ? tr("Source")
                      : job.analysis.smoke_test
                        ? tr("Smoke test — source reused")
                        : job.release_name || job.analysis_profile}
                  </figcaption>
                </figure>
              ))}
            </div>
            <p>{focused.info.reason ?? tr("Source shortlist candidate")}</p>
            {focused.reservation && (
              <ReservationNotice
                reservation={focused.reservation}
                id={`preview-reservation-${focused.id}`}
              />
            )}
          </div>
        )}
        {canChoose && view === "best" && (
          <section
            className={`screenshot-choice-bar ${job.state === "WAITING_FOR_SCREENSHOT_SELECTION" ? "needs-input" : ""}`}
            aria-label={tr("Final screenshot choices")}
          >
            <div>
              <h3 aria-live="polite">
                {chosen.length} {tr("of up to 15 pairs chosen")}
              </h3>
              <p>
                {tr("Select your favorites in Best ")}
                {best.length}
                {tr(". Frame spacing and B-frame checks still apply.")}
              </p>
            </div>
            <div
              className="final-selection-tray"
              aria-label={tr("Chosen pairs")}
            >
              {best
                .filter((shot) => chosen.includes(shot.candidate_id))
                .map((shot) => (
                  <button
                    className="secondary"
                    key={shot.id}
                    onClick={() => setFocusedId(shot.id)}
                    aria-label={tr("Inspect chosen candidate {value1}", {
                      value1: shot.candidate_id,
                    })}
                  >
                    <img
                      src={imageURL(shot.info.thumbnail ?? shot.info.path)}
                      alt=""
                    />
                    <span>#{shot.candidate_id}</span>
                  </button>
                ))}
            </div>
            <div className="screenshot-actions">
              {strategy === "agent" && (
                <button
                  className="secondary"
                  disabled={editing || !validCount}
                  onClick={() => prepare.mutate(false)}
                >
                  {prepare.isPending
                    ? tr("Queuing review…")
                    : tr("Refresh best {value1}", { value1: bestCount })}
                </button>
              )}
              <button
                className="secondary"
                disabled={editing}
                onClick={() => {
                  setDraft(
                    best
                      .filter((s) => !s.reservation)
                      .slice(0, 15)
                      .map((s) => s.candidate_id),
                  );
                  choose.reset();
                }}
              >
                {tr("Choose up to 15 available")}
              </button>
              <button
                className="secondary"
                disabled={editing}
                onClick={() => {
                  setDraft([]);
                  choose.reset();
                }}
              >
                {tr("Clear choices")}
              </button>
              <button
                disabled={!chosen.length || chosen.length > 15 || editing}
                onClick={() => choose.mutate()}
              >
                {choose.isPending
                  ? tr("Saving…")
                  : tr("Confirm {value1} & render", { value1: chosen.length })}
              </button>
            </div>
          </section>
        )}
      </section>
      {open && (
        <div
          className="modal"
          role="dialog"
          aria-modal="true"
          aria-label={tr("Screenshot comparison")}
          onClick={() => setOpenId(null)}
        >
          <div
            className="modal-inner"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="section-heading">
              <h2>
                {tr("Candidate #")}
                {open.candidate_id} {tr("· Frame")}{" "}
                {open.info.source_frame_number} ·{" "}
                {clock(open.info.timeline_seconds)}
              </h2>
              <button className="secondary" onClick={() => setOpenId(null)}>
                {tr("Close ×")}
              </button>
            </div>
            <div className="review-preview-controls">
              <PreviewBrightness
                value={previewBrightness}
                onChange={setPreviewBrightness}
              />
              <p className="muted">
                {tr(
                  "Brightness affects previews only. Saved screenshots keep their original appearance.",
                )}
              </p>
            </div>
            <div className={comparisons ? "two-column" : ""}>
              {(comparisons
                ? (["src", "encode"] as const)
                : (["src"] as const)
              ).map((type) => {
                const path = comparisons?.[type] ?? open.info.path;
                return (
                  <div key={type}>
                    <h3>
                      {type === "src"
                        ? tr("Source")
                        : job.analysis.smoke_test
                          ? tr("Smoke test — source reused")
                          : job.release_name}
                    </h3>
                    <a href={imageURL(path)} target="_blank" rel="noreferrer">
                      <img
                        className="comparison"
                        src={imageURL(path)}
                        alt={
                          type === "src"
                            ? tr("Full-resolution source")
                            : tr("Full-resolution encode")
                        }
                      />
                    </a>
                  </div>
                );
              })}
            </div>
            {!comparisons && (
              <p className="muted">
                {tr(
                  "Source shortlist preview. Add this frame to your best list and confirm your choices to render its comparison pair.",
                )}
              </p>
            )}
            <p>{open.info.reason}</p>
            <small>
              {tr("Source PTS: ")}
              {open.info.source_pts_seconds.toFixed(6)}{" "}
              {tr("seconds · B-frames verified in both videos")}
            </small>
            {canChoose && view === "best" && open.info.recommendation_rank && (
              <label className="screenshot-pick">
                <input
                  type="checkbox"
                  aria-label={tr("Choose candidate {value1} in preview", {
                    value1: open.candidate_id,
                  })}
                  checked={chosen.includes(open.candidate_id)}
                  disabled={editing || Boolean(open.reservation)}
                  onChange={() => toggle(open.candidate_id)}
                />
                {tr("Choose this pair")}
              </label>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function PreviewBrightness({
  value,
  onChange,
}: {
  value: number;
  onChange: (value: number) => void;
}) {
  return (
    <div className="review-brightness">
      <label>
        <span>
          {tr("Preview brightness")} <output>{value}%</output>
        </span>
        <input
          type="range"
          min="100"
          max="250"
          step="10"
          value={value}
          aria-label={tr("Preview brightness")}
          aria-valuetext={`${value}%`}
          onChange={(event) => onChange(Number(event.target.value))}
        />
      </label>
      <button
        type="button"
        className="secondary"
        disabled={value === 100}
        onClick={() => onChange(100)}
      >
        {tr("Reset brightness")}
      </button>
    </div>
  );
}

function ReservationNotice({
  reservation,
  id,
}: {
  reservation: NonNullable<Shot["reservation"]>;
  id: string;
}) {
  return (
    <div className="shot-reservation" id={id} role="note">
      <strong>{tr("Reserved by {codec}", { codec: reservation.codec })}</strong>
      <span>
        {tr("Frame {frame} · {seconds}s minimum spacing", {
          frame: reservation.frame_number,
          seconds: reservation.spacing_seconds,
        })}
      </span>
    </div>
  );
}
