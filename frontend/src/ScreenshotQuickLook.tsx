import { useEffect, useId, useRef, useState, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import { clock } from "./api";
import { t as tr } from "./i18n";
import type { Job, Shot } from "./types";
import "./screenshot-quick-look.css";

type InspectionView = "src" | "encode" | "side-by-side";

export function ScreenshotQuickLook({
  job,
  shot,
  shots,
  final,
  imageURL,
  chosen,
  canChoose,
  canCurate,
  editing,
  bestCount,
  onChoose,
  onCurate,
  onNavigate,
  onClose,
}: {
  job: Job;
  shot: Shot;
  shots: Shot[];
  final: boolean;
  imageURL: (path?: string) => string | undefined;
  chosen: number[];
  canChoose: boolean;
  canCurate: boolean;
  editing: boolean;
  bestCount: number;
  onChoose: (candidateId: number) => void;
  onCurate: (candidateId: number, add: boolean) => void;
  onNavigate: (shotId: string) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const filterId = `quick-look-shadows-${useId().replace(/:/g, "")}`;
  const instructionsId = useId();
  const reservationId = useId();
  const [view, setView] = useState<InspectionView>("src");
  const [zoom, setZoom] = useState(false);
  const [liftShadows, setLiftShadows] = useState(false);
  const comparisons = final
    ? shot.info.comparisons
    : (shot.info.review_comparisons ?? shot.info.comparisons);
  const visibleView = comparisons ? view : "src";
  const index = shots.findIndex((item) => item.id === shot.id);
  const selected = chosen.includes(shot.candidate_id);
  const inBest = Boolean(shot.info.recommendation_rank);
  const selectionFull = !selected && chosen.length >= 15;
  const bestFull = !inBest && bestCount >= 40;
  const reserved = Boolean(shot.reservation);

  useEffect(() => {
    // A navigation button can disappear when the next frame has no encode.
    // Keep focus in the modal so arrow-key browsing continues naturally.
    if (
      dialog.current?.open &&
      !dialog.current.contains(document.activeElement)
    ) {
      closeButton.current?.focus({ preventScroll: true });
    }
  }, [shot.id, visibleView]);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    const previousPadding = document.body.style.paddingRight;
    const scrollbarWidth =
      window.innerWidth - document.documentElement.clientWidth;
    if (scrollbarWidth > 0) {
      const padding = Number.parseFloat(
        window.getComputedStyle(document.body).paddingRight,
      );
      document.body.style.paddingRight = `${padding + scrollbarWidth}px`;
    }
    document.body.style.overflow = "hidden";
    // A native modal makes the page inert and contains keyboard focus.
    element.showModal();
    closeButton.current?.focus({ preventScroll: true });
    return () => {
      element.close();
      document.body.style.overflow = previousOverflow;
      document.body.style.paddingRight = previousPadding;
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) {
        previousFocus.focus({ preventScroll: true });
      }
    };
  }, []);

  function navigate(offset: number) {
    const next = shots[index + offset];
    if (index >= 0 && next) onNavigate(next.id);
  }

  const imageTypes =
    visibleView === "side-by-side"
      ? (["src", "encode"] as const)
      : ([visibleView] as const);

  return createPortal(
    <dialog
      ref={dialog}
      className="screenshot-quick-look"
      aria-label={tr("Screenshot comparison")}
      aria-describedby={instructionsId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        // Backdrop clicks target the dialog outside its bounding box.
        if (event.target !== event.currentTarget) return;
        const bounds = event.currentTarget.getBoundingClientRect();
        if (
          event.clientX < bounds.left ||
          event.clientX > bounds.right ||
          event.clientY < bounds.top ||
          event.clientY > bounds.bottom
        ) {
          onClose();
        }
      }}
      onKeyDown={(event) => {
        if (
          event.altKey ||
          event.ctrlKey ||
          event.metaKey ||
          (event.target instanceof HTMLElement &&
            (event.target.matches(
              "input:not([type=checkbox]):not([type=radio]), select, textarea",
            ) ||
              event.target.isContentEditable))
        ) {
          return;
        }
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          event.preventDefault();
          navigate(event.key === "ArrowLeft" ? -1 : 1);
        }
      }}
    >
      <div className="quick-look-heading">
        <div className="quick-look-title">
          <p>{tr("Quick Look")}</p>
          <h2 aria-live="polite" aria-atomic="true">
            {tr("Candidate #{candidate} · Frame {frame} · {time}", {
              candidate: shot.candidate_id,
              frame: shot.info.source_frame_number,
              time: clock(shot.info.timeline_seconds),
            })}
          </h2>
        </div>
        <div
          className="quick-look-navigation"
          role="group"
          aria-label={tr("Screenshot navigation")}
        >
          <button
            type="button"
            className="secondary"
            aria-label={tr("Previous screenshot")}
            disabled={index <= 0}
            onClick={() => navigate(-1)}
          >
            <span aria-hidden="true">←</span>
          </button>
          <span className="quick-look-count">
            {tr("Screenshot {current} of {total}", {
              current: Math.max(1, index + 1),
              total: shots.length,
            })}
          </span>
          <button
            type="button"
            className="secondary"
            aria-label={tr("Next screenshot")}
            disabled={index < 0 || index >= shots.length - 1}
            onClick={() => navigate(1)}
          >
            <span aria-hidden="true">→</span>
          </button>
        </div>
        <button
          ref={closeButton}
          type="button"
          className="secondary quick-look-close"
          aria-label={tr("Close Quick Look")}
          onClick={onClose}
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>

      <div className="quick-look-toolbar">
        {comparisons ? (
          <div
            className="quick-look-segmented"
            role="group"
            aria-label={tr("Inspection view")}
          >
            {(
              [
                ["src", tr("Source")],
                ["encode", tr("Encode")],
                ["side-by-side", tr("Side by side")],
              ] as [InspectionView, string][]
            ).map(([value, label]) => (
              <button
                type="button"
                className="secondary"
                key={value}
                aria-pressed={visibleView === value}
                onClick={() => setView(value)}
              >
                {label}
              </button>
            ))}
          </div>
        ) : (
          <strong className="quick-look-source-label">{tr("Source")}</strong>
        )}
        <div className="quick-look-inspection-controls">
          <div
            className="quick-look-segmented"
            role="group"
            aria-label={tr("Image zoom")}
          >
            <button
              type="button"
              className="secondary"
              aria-pressed={!zoom}
              onClick={() => setZoom(false)}
            >
              {tr("Fit")}
            </button>
            <button
              type="button"
              className="secondary"
              aria-pressed={zoom}
              onClick={() => setZoom(true)}
            >
              {tr("100%")}
            </button>
          </div>
          <label className="quick-look-shadow-toggle">
            <input
              type="checkbox"
              checked={liftShadows}
              onChange={(event) => setLiftShadows(event.target.checked)}
            />
            {tr("Lift shadows")}
          </label>
        </div>
      </div>

      <div
        className={`quick-look-stage ${visibleView === "side-by-side" ? "quick-look-stage-pair" : ""}`}
      >
        {imageTypes.map((type) => {
          const url =
            type === "src"
              ? (imageURL(comparisons?.src) ?? imageURL(shot.info.path))
              : imageURL(comparisons?.encode);
          return (
            <figure className="quick-look-figure" key={type}>
              <figcaption className="quick-look-image-caption">
                <strong>{type === "src" ? tr("Source") : tr("Encode")}</strong>
                {type === "encode" && (
                  <span title={job.release_name}>{job.release_name}</span>
                )}
                {url && (
                  <a href={url} target="_blank" rel="noreferrer">
                    {type === "src"
                      ? tr("Open original source")
                      : tr("Open original encode")}{" "}
                    <span aria-hidden="true">↗</span>
                  </a>
                )}
              </figcaption>
              <InspectionImage
                key={`${shot.id}-${type}-${url}`}
                url={url}
                alt={
                  type === "src"
                    ? tr("Full-resolution source")
                    : tr("Full-resolution encode")
                }
                zoom={zoom}
                filterId={filterId}
                liftShadows={liftShadows}
              />
            </figure>
          );
        })}
      </div>

      <div className="quick-look-footer">
        <div className="quick-look-actions">
          {canChoose && inBest && (
            <label className="quick-look-selection">
              <input
                type="checkbox"
                aria-label={tr("Choose candidate {value1} in preview", {
                  value1: shot.candidate_id,
                })}
                checked={selected}
                disabled={editing || reserved || selectionFull}
                aria-describedby={reserved ? reservationId : undefined}
                onChange={() => {
                  if (!editing && !reserved && !selectionFull) {
                    onChoose(shot.candidate_id);
                  }
                }}
              />
              {tr("Choose this pair")}
            </label>
          )}
          {canCurate && (
            <button
              type="button"
              className="secondary"
              disabled={editing || (!inBest && reserved) || bestFull}
              aria-describedby={reserved ? reservationId : undefined}
              onClick={() => {
                if (!editing && (inBest || !reserved) && !bestFull) {
                  onCurate(shot.candidate_id, !inBest);
                }
              }}
            >
              {inBest ? tr("Remove from best") : tr("Add to best")}
            </button>
          )}
          {shot.reservation && (
            <p
              className="quick-look-reservation"
              id={reservationId}
              role="note"
            >
              <strong>
                {tr("Reserved by {codec}", { codec: shot.reservation.codec })}
              </strong>{" "}
              {tr("Frame {frame} · {seconds}s minimum spacing", {
                frame: shot.reservation.frame_number,
                seconds: shot.reservation.spacing_seconds,
              })}
            </p>
          )}
          {selectionFull && canChoose && (
            <span className="quick-look-limit" role="status">
              {tr("Final selection is full (15 pairs).")}
            </span>
          )}
          {bestFull && canCurate && (
            <span className="quick-look-limit" role="status">
              {tr("Best list is full (40 frames).")}
            </span>
          )}
        </div>
        {shot.info.reason && (
          <p className="quick-look-reason">{shot.info.reason}</p>
        )}
        {liftShadows && (
          <p className="quick-look-lift-note" role="status">
            {tr(
              "Lift shadows affects this preview only. Saved screenshots keep their original appearance.",
            )}
          </p>
        )}
        <p className="quick-look-instructions" id={instructionsId}>
          {zoom
            ? tr("Scroll or drag to inspect at original size.")
            : tr("Use arrow keys to browse. Press Esc to close.")}
        </p>
      </div>

      <svg className="quick-look-filter" aria-hidden="true" focusable="false">
        <defs>
          <filter id={filterId} colorInterpolationFilters="sRGB">
            <feComponentTransfer>
              <feFuncR type="gamma" amplitude="1" exponent="0.6" offset="0" />
              <feFuncG type="gamma" amplitude="1" exponent="0.6" offset="0" />
              <feFuncB type="gamma" amplitude="1" exponent="0.6" offset="0" />
            </feComponentTransfer>
          </filter>
        </defs>
      </svg>
    </dialog>,
    document.body,
  );
}

function InspectionImage({
  url,
  alt,
  zoom,
  filterId,
  liftShadows,
}: {
  url?: string;
  alt: string;
  zoom: boolean;
  filterId: string;
  liftShadows: boolean;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    pointer: number;
    x: number;
    y: number;
    left: number;
    top: number;
  } | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const element = viewport.current;
    if (element) {
      element.scrollLeft = 0;
      element.scrollTop = 0;
    }
  }, [zoom]);

  function endDrag(event: PointerEvent<HTMLDivElement>) {
    drag.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }

  return (
    <div
      ref={viewport}
      className={`quick-look-image-viewport ${zoom ? "quick-look-actual-size" : "quick-look-fit"}`}
      tabIndex={zoom ? 0 : undefined}
      aria-label={
        zoom ? tr("Scroll or drag to inspect at original size.") : undefined
      }
      onPointerDown={(event) => {
        if (!zoom || event.button !== 0 || event.pointerType === "touch")
          return;
        drag.current = {
          pointer: event.pointerId,
          x: event.clientX,
          y: event.clientY,
          left: event.currentTarget.scrollLeft,
          top: event.currentTarget.scrollTop,
        };
        event.currentTarget.setPointerCapture(event.pointerId);
        event.preventDefault();
      }}
      onPointerMove={(event) => {
        const currentDrag = drag.current;
        if (!currentDrag || currentDrag.pointer !== event.pointerId) return;
        event.currentTarget.scrollLeft =
          currentDrag.left - (event.clientX - currentDrag.x);
        event.currentTarget.scrollTop =
          currentDrag.top - (event.clientY - currentDrag.y);
      }}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onLostPointerCapture={() => {
        drag.current = null;
      }}
    >
      {url && !failed ? (
        <img
          src={url}
          alt={alt}
          draggable={false}
          style={liftShadows ? { filter: `url(#${filterId})` } : undefined}
          onError={() => setFailed(true)}
        />
      ) : (
        <p className="quick-look-unavailable" role="status">
          {tr("Image preview unavailable.")}
        </p>
      )}
    </div>
  );
}
