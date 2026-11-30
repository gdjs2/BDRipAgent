import { t as tr, locale } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, clock } from "./api";
import type { Job, Task } from "./types";

type Preview = {
  display_transform?: string | null;
  indexed: boolean;
  version: string;
  duration: number;
  frames: number;
  playback: string;
};
type Frame = {
  frame_number: number;
  time: number;
  preview_time?: number;
  source_type: string;
  encoded_type: string;
  eligible: boolean;
  image?: string;
  candidate_id?: number | null;
};
const editable = [
  "WAITING_FOR_SCREENSHOT_SELECTION",
  "WAITING_FOR_RELEASE_DETAILS",
  "COMPLETE",
];

export function ScreenshotFramePicker({
  job,
  onAdded,
}: {
  job: Job;
  onAdded: () => void;
}) {
  const [open, setOpen] = useState(false);
  const query = useQueryClient();
  const indexTask = [...job.tasks]
    .reverse()
    .find((task) => task.type === "index_screenshot_frames");
  const indexing =
    indexTask && ["QUEUED", "RUNNING"].includes(indexTask.status);
  const available =
    editable.includes(job.state) && Boolean(job.analysis.source_frame_index);
  const info = useQuery({
    queryKey: [
      "screenshot-preview",
      job.id,
      job.analysis.encoded_path,
      job.analysis.source_frame_index,
    ],
    queryFn: () => api<Preview>(`/jobs/${job.id}/screenshots/preview`),
    enabled: open && available,
    retry: false,
    refetchInterval: open && indexing ? 2000 : false,
  });
  const prepare = useMutation({
    mutationFn: () => api(`/jobs/${job.id}/screenshots/preview/prepare`, {}),
    onSuccess: () => {
      query.invalidateQueries({ queryKey: ["job", job.id] });
      info.refetch();
    },
  });
  useEffect(() => {
    if (
      open &&
      available &&
      info.data &&
      !info.data.indexed &&
      (!indexTask || indexTask.status === "SUCCEEDED") &&
      prepare.isIdle
    )
      prepare.mutate();
  }, [open, available, info.data?.indexed, indexTask?.id, prepare.isIdle]);
  useEffect(() => {
    if (open && indexTask?.status === "SUCCEEDED") info.refetch();
  }, [open, indexTask?.status]);
  useEffect(() => {
    if (open && info.data?.indexed)
      query.invalidateQueries({ queryKey: ["job", job.id] });
  }, [open, info.data?.indexed]);
  return (
    <section className="frame-picker">
      <div className="section-heading">
        <div>
          <h3>{tr("Pick a frame from video")}</h3>
          <p className="muted">
            {tr(
              "Find your own moment, then add an exact B-frame pair to the shared pool.",
            )}
          </p>
        </div>
        <button
          type="button"
          className="secondary"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? tr("Close frame picker") : tr("Open frame picker")}
        </button>
      </div>
      {open && !available && (
        <p className="muted">
          {tr(
            "The frame picker is available after the initial screenshot pool is ready.",
          )}
        </p>
      )}
      {open && available && info.isPending && (
        <p role="status">{tr("Opening video preview…")}</p>
      )}
      {open && info.error && (
        <p className="error" role="alert">
          {tr(info.error.message)}{" "}
          <button className="secondary" onClick={() => info.refetch()}>
            {tr("Retry preview")}
          </button>
        </p>
      )}
      {open && info.data && !info.data.indexed && (
        <div className="frame-picker-index-status" role="status">
          <p className="muted">
            {indexing || prepare.isPending
              ? tr("Preparing fast frame browsing…")
              : tr("This older encode needs a one-time frame index.")}
            {indexTask?.status === "RUNNING" &&
              ` ${Math.round(indexTask.progress)}%`}
            {indexTask?.progress_detail.phase &&
              ` · ${indexTask.progress_detail.phase}`}
          </p>
          {(prepare.error ||
            indexTask?.status === "FAILED" ||
            indexTask?.status === "CANCELLED") && (
            <p className="error">
              {tr(
                prepare.error?.message ??
                  indexTask?.error_message ??
                  "Frame indexing was stopped.",
              )}
            </p>
          )}
          {!indexing && !prepare.isPending && (prepare.error || indexTask) && (
            <button
              className="secondary"
              disabled={prepare.isPending || indexing}
              onClick={() => prepare.mutate()}
            >
              {tr("Retry frame indexing")}
            </button>
          )}
        </div>
      )}
      {open && available && info.data && (
        <Picker
          key={info.data.version}
          job={job}
          info={info.data}
          onAdded={onAdded}
        />
      )}
    </section>
  );
}

function Picker({
  job,
  info,
  onAdded,
}: {
  job: Job;
  info: Preview;
  onAdded: () => void;
}) {
  const query = useQueryClient();
  const video = useRef<HTMLVideoElement>(null);
  const loader = useRef<import("hls.js").default | null>(null);
  const callback = useRef<number | null>(null);
  const position = useRef(0);
  const internal = useRef(false);
  const sequence = useRef(0);
  const mounted = useRef(true);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [selected, setSelected] = useState<Frame | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [playbackError, setPlaybackError] = useState("");
  const [loading, setLoading] = useState(false);
  const [draftTime, setDraftTime] = useState<number | null>(null);
  const [frameInput, setFrameInput] = useState("");
  const [retry, setRetry] = useState(0);
  const captureTask = [...job.tasks]
    .reverse()
    .find((t) => t.type === "capture_screenshot");
  const pendingCapture =
    captureTask && ["RUNNING", "QUEUED"].includes(captureTask.status);
  const blocked = job.tasks.some(
    (t) =>
      !["quality", "metadata"].includes(t.lane ?? "pipeline") &&
      ["RUNNING", "QUEUED"].includes(t.status),
  );
  const window = useQuery({
    queryKey: [
      "screenshot-frame-window",
      job.id,
      info.version,
      info.indexed,
      Math.floor(time / 6),
    ],
    queryFn: () =>
      api<Frame[]>(
        `/jobs/${job.id}/screenshots/preview/frames?v=${info.version}&at=${Math.floor(time / 6) * 6}`,
      ),
    staleTime: Infinity,
    retry: false,
  });
  const live = window.data
    ?.filter((f) => (f.preview_time ?? f.time) <= time + 0.00001)
    .at(-1);
  const current = playing ? live : selected;

  async function inspect(options: {
    at?: number;
    frame_number?: number;
    direction?: number;
  }) {
    add.reset();
    const request = ++sequence.current;
    if (video.current && !video.current.paused) {
      internal.current = true;
      video.current.pause();
    }
    setPlaying(false);
    setBusy(true);
    setSelected(null);
    setError("");
    const args = new URLSearchParams({
      v: info.version,
      ...Object.fromEntries(
        Object.entries(options).map(([key, value]) => [key, String(value)]),
      ),
    });
    try {
      const result = await api<Frame>(
        `/jobs/${job.id}/screenshots/preview/frame?${args}`,
      );
      if (!mounted.current || request !== sequence.current) return;
      setSelected(result);
      setTime(result.preview_time ?? result.time);
      position.current = result.preview_time ?? result.time;
      setFrameInput(String(result.frame_number));
      if (video.current && video.current.readyState > 0) {
        video.current.currentTime = position.current;
      }
    } catch (failure) {
      if (mounted.current && request === sequence.current)
        setError((failure as Error).message);
    } finally {
      if (mounted.current && request === sequence.current) setBusy(false);
    }
  }

  useEffect(() => {
    mounted.current = true;
    void inspect({ at: 0 });
    return () => {
      mounted.current = false;
      sequence.current++;
    };
    // The picker remounts when the source or encoded video changes.
  }, [info.version]);

  useEffect(() => {
    const element = video.current!;
    let disposed = false;
    let hls: import("hls.js").default | undefined;
    const loaded = () => {
      if (!disposed && position.current) element.currentTime = position.current;
    };
    element.addEventListener("loadedmetadata", loaded);
    void import("hls.js")
      .then(({ default: Hls }) => {
        if (disposed) return;
        if (Hls.isSupported()) {
          hls = new Hls({
            autoStartLoad: false,
            maxBufferLength: 12,
            maxMaxBufferLength: 18,
            backBufferLength: 6,
            startPosition: position.current,
          });
          loader.current = hls;
          hls.on(Hls.Events.ERROR, (_, data) => {
            if (data.fatal && !disposed) {
              setPlaybackError(
                "Playback could not load. Retry playback or use the frame controls.",
              );
              setLoading(false);
            }
          });
          hls.loadSource(info.playback);
          hls.attachMedia(element);
        } else if (element.canPlayType("application/vnd.apple.mpegurl")) {
          element.src = info.playback;
        } else {
          setPlaybackError(
            "Streaming playback is unavailable in this browser. You can still use the timeline and frame controls.",
          );
        }
      })
      .catch(() => {
        if (!disposed)
          setPlaybackError(
            "Could not load playback. Frame controls are still available.",
          );
      });
    return () => {
      disposed = true;
      if (callback.current !== null)
        element.cancelVideoFrameCallback?.(callback.current);
      element.removeEventListener("loadedmetadata", loaded);
      hls?.destroy();
      loader.current = null;
      element.removeAttribute("src");
      element.load();
    };
  }, [info.playback, retry]);

  function watchFrames() {
    const element = video.current;
    if (!element?.requestVideoFrameCallback) return;
    callback.current = element.requestVideoFrameCallback((_, metadata) => {
      if (!mounted.current || element.paused) return;
      position.current = metadata.mediaTime;
      setTime(metadata.mediaTime);
      watchFrames();
    });
  }
  async function playPause() {
    const element = video.current!;
    if (!element.paused) {
      element.pause();
      return;
    }
    setPlaybackError("");
    setLoading(true);
    loader.current?.startLoad(position.current);
    if (element.readyState > 0) element.currentTime = position.current;
    try {
      await element.play();
    } catch {
      setPlaybackError("Playback could not start. Retry playback.");
      setLoading(false);
    }
  }
  const add = useMutation({
    mutationFn: () =>
      api<Task>(`/jobs/${job.id}/screenshots/capture`, {
        frame_number: selected!.frame_number,
        version: info.version,
      }),
    onSuccess: () => {
      query.invalidateQueries({ queryKey: ["job", job.id] });
      query.invalidateQueries({ queryKey: ["screenshots", job.id] });
      onAdded();
    },
  });
  const exact = !playing && !busy && selected;
  const canAdd =
    exact &&
    selected.eligible &&
    !selected.candidate_id &&
    !blocked &&
    !add.isPending &&
    !add.isSuccess;

  return (
    <div className="frame-picker-body">
      <div className="frame-picker-screen" aria-busy={busy || loading}>
        <video
          ref={video}
          muted
          playsInline
          preload="none"
          aria-label={tr("Screenshot video preview")}
          onPlay={() => {
            sequence.current++;
            setBusy(false);
            setPlaying(true);
            setSelected(null);
            watchFrames();
          }}
          onPause={() => {
            loader.current?.stopLoad();
            if (internal.current) internal.current = false;
            else if (mounted.current) void inspect({ at: position.current });
          }}
          onTimeUpdate={(event) => {
            if (!event.currentTarget.requestVideoFrameCallback && playing) {
              position.current = event.currentTarget.currentTime;
              setTime(position.current);
            }
          }}
          onPlaying={() => setLoading(false)}
          onCanPlay={() => setLoading(false)}
          onWaiting={() => setLoading(true)}
          onEnded={() => setPlaying(false)}
        />
        {!playing && selected?.image && (
          <img
            src={selected.image}
            alt={tr("Exact encoded frame {value1}", {
              value1: selected.frame_number,
            })}
          />
        )}
        {(busy || loading) && (
          <span className="frame-picker-loading" role="status">
            {busy ? tr("Inspecting exact frame…") : tr("Loading video…")}
          </span>
        )}
      </div>
      <div className="frame-picker-timeline">
        <button
          type="button"
          className="secondary"
          onClick={() => void playPause()}
          aria-label={playing ? tr("Pause preview") : tr("Play preview")}
        >
          {playing ? "Ⅱ" : "▶"}
        </button>
        <span className="frame-picker-time">{clock(draftTime ?? time)}</span>
        <input
          type="range"
          min="0"
          max={Math.max(0, info.duration - 0.001)}
          step="0.001"
          value={draftTime ?? time}
          aria-label={tr("Frame picker timeline")}
          onChange={(event) => {
            video.current?.pause();
            setDraftTime(Number(event.target.value));
          }}
          onPointerUp={() => {
            if (draftTime !== null) {
              void inspect({ at: draftTime });
              setDraftTime(null);
            }
          }}
          onKeyUp={() => {
            if (draftTime !== null) {
              void inspect({ at: draftTime });
              setDraftTime(null);
            }
          }}
        />
        <span className="frame-picker-time">{clock(info.duration)}</span>
      </div>
      <div className="frame-picker-info" aria-live="polite">
        <span>
          {tr("Frame ")}
          <strong>
            {current?.frame_number.toLocaleString(locale()) ?? "—"}
          </strong>
          <small> / {(info.frames - 1).toLocaleString(locale())}</small>
        </span>
        <span
          className={`frame-type ${current?.source_type === "B" ? "is-b" : ""}`}
        >
          {tr("Original ")}
          <strong>{current?.source_type ?? "—"}</strong>
        </span>
        <span
          className={`frame-type ${current?.encoded_type === "B" ? "is-b" : ""}`}
        >
          {tr("Encoded ")}
          <strong>{current?.encoded_type ?? "—"}</strong>
        </span>
        <span className="frame-picker-verdict">
          {busy
            ? tr("Checking frames…")
            : playing
              ? tr("Pause to capture")
              : selected?.candidate_id
                ? tr("Already in pool")
                : selected?.eligible
                  ? tr("B/B pair · ready to add")
                  : tr("Use a B-frame in both videos")}
        </span>
      </div>
      <div className="frame-picker-controls">
        <div className="frame-picker-steps">
          <button
            type="button"
            className="secondary"
            disabled={!exact || selected?.frame_number === 0}
            onClick={() =>
              void inspect({
                frame_number: selected!.frame_number,
                direction: -1,
              })
            }
          >
            {tr("← Previous B/B frame")}
          </button>
          <button
            type="button"
            className="secondary"
            disabled={!exact || selected?.frame_number === info.frames - 1}
            onClick={() =>
              void inspect({
                frame_number: selected!.frame_number,
                direction: 1,
              })
            }
          >
            {tr("Next B/B frame →")}
          </button>
        </div>
        <form
          className="frame-picker-jump"
          onSubmit={(event) => {
            event.preventDefault();
            if (
              Number.isInteger(Number(frameInput)) &&
              Number(frameInput) >= 0 &&
              Number(frameInput) < info.frames
            )
              void inspect({ frame_number: Number(frameInput) });
          }}
        >
          <label htmlFor={`frame-number-${job.id}`}>{tr("Frame #")}</label>
          <input
            id={`frame-number-${job.id}`}
            aria-label={tr("Go to frame number")}
            type="number"
            min="0"
            max={info.frames - 1}
            value={frameInput}
            onChange={(event) => setFrameInput(event.target.value)}
          />
          <button
            type="submit"
            className="secondary"
            disabled={busy || frameInput === ""}
          >
            {tr("Go")}
          </button>
        </form>
        <button type="button" disabled={!canAdd} onClick={() => add.mutate()}>
          {add.isPending ? tr("Queuing frame…") : tr("Add frame to pool")}
        </button>
      </div>
      <p className="muted frame-picker-help">
        {info.display_transform && `${info.display_transform}. `}
        {tr(
          "Silent preview. Frame numbers start at 0. Previous/Next skips I- and P-frames until both original and encoded frames are B. Added frames appear in New batch; add your favorites to Best.",
        )}
      </p>
      {pendingCapture && (
        <p role="status" className="status-text">
          {captureTask.status === "QUEUED"
            ? tr("Frame capture queued")
            : tr("Adding frame to the shared pool…")}
        </p>
      )}
      {captureTask?.status === "FAILED" && (
        <p className="error" role="alert">
          {captureTask.error_message}
        </p>
      )}
      {add.isSuccess &&
        !pendingCapture &&
        captureTask?.status === "SUCCEEDED" && (
          <p className="success">{tr("Frame added to the screenshot pool.")}</p>
        )}
      {(error || add.error || window.error) && (
        <p className="error" role="alert">
          {tr(error || add.error?.message || window.error?.message || "")}
        </p>
      )}
      {playbackError && (
        <p className="error" role="alert">
          {tr(playbackError)}{" "}
          <button
            className="secondary"
            onClick={() => {
              setPlaybackError("");
              setRetry((value) => value + 1);
            }}
          >
            {tr("Retry playback")}
          </button>
        </p>
      )}
    </div>
  );
}
