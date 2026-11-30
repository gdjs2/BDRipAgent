import { t as tr } from "./i18n";
import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, size, uploadAudio } from "./api";
import type { Job } from "./types";

const formats =
  ".ac3,.eac3,.ec3,.dts,.dtshd,.thd,.truehd,.flac,.wav,.w64,.aac,.m4a,.mka,.mp3,.mp2,.opus,.ogg";

export function AudioUpload({
  job,
  disabled,
}: {
  job: Job;
  disabled: boolean;
}) {
  const query = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [progress, setProgress] = useState<number | null>(null);
  const [current, setCurrent] = useState("");
  const [confirm, setConfirm] = useState<string | null>(null);
  const imports = job.audio_uploads ?? [];
  const refresh = () =>
    Promise.all([
      query.invalidateQueries({ queryKey: ["job"] }),
      query.invalidateQueries({ queryKey: ["jobs"] }),
      query.invalidateQueries({ queryKey: ["queue"] }),
    ]);
  const upload = useMutation({
    mutationFn: async () => {
      let failure: unknown;
      for (let index = 0; index < files.length; index++) {
        const file = files[index];
        setCurrent(`${index + 1} / ${files.length} · ${file.name}`);
        setProgress(0);
        try {
          await uploadAudio(job.id, file, setProgress);
        } catch (error) {
          failure = error;
          break;
        }
      }
      // Queue successfully received files even if a later upload was interrupted.
      await refresh();
      const updated = await api<Job>(`/jobs/${job.id}`);
      if (updated.audio_uploads?.some((item) => item.status === "UPLOADED")) {
        await api(`/jobs/${job.id}/audio/review`, {});
      }
      if (failure) throw failure;
    },
    onSuccess: () => {
      setFiles([]);
      if (input.current) input.current.value = "";
    },
    onSettled: refresh,
  });
  const action = useMutation({
    mutationFn: ({ path, method }: { path: string; method?: string }) =>
      api(path, {}, method),
    onSuccess: () => {
      setConfirm(null);
      return refresh();
    },
  });
  const busy = disabled || upload.isPending || action.isPending;
  const fileError =
    files.length > 32
      ? tr("Choose up to 32 audio files at a time.")
      : files
          .map((file) =>
            !formats
              .split(",")
              .some((ext) => file.name.toLowerCase().endsWith(ext))
              ? tr("{filename}: unsupported audio format.", {
                  filename: file.name,
                })
              : !file.size
                ? tr("{filename}: this file is empty.", { filename: file.name })
                : file.size > 16 * 1024 ** 3
                  ? tr("{filename}: exceeds the 16 GB limit.", {
                      filename: file.name,
                    })
                  : "",
          )
          .find(Boolean);
  return (
    <details className="audio-upload">
      <summary>
        {tr("Add audio from files")}{" "}
        <span className="muted">
          {tr("AC3 · DTS · TrueHD · FLAC · WAV · AAC · MKA")}
        </span>
      </summary>
      <p>
        {tr(
          "Upload one or more files, each containing a single audio track. The agent reviews local audio evidence, identifies language and roles such as commentary or audio description, and suggests names and flags. Reviewed tracks remain unselected until you choose them.",
        )}
      </p>
      <p className="muted">
        {tr(
          "Files are shared across encodes of this source and retained for remuxing. Audio is copied without re-encoding. Timing is used as supplied; check synchronization and use audio from the same cut of the movie.",
        )}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy && files.length && !fileError) upload.mutate();
        }}
      >
        <label>
          {tr("Audio files")}
          <input
            ref={input}
            type="file"
            multiple
            accept={formats}
            disabled={busy}
            onChange={(event) => {
              setFiles(Array.from(event.target.files ?? []));
              upload.reset();
            }}
          />
          <small>
            {tr(
              "Up to 32 files per batch, 16 GB per file. Containers must contain one audio track only.",
            )}
          </small>
        </label>
        {!!files.length && (
          <ul>
            {files.map((file, index) => (
              <li key={index}>
                {file.name} · {size(file.size)}
              </li>
            ))}
          </ul>
        )}
        <button type="submit" disabled={busy || !files.length || !!fileError}>
          {upload.isPending
            ? tr("Uploading & queuing review…")
            : tr("Upload & review audio")}
        </button>
        {upload.isPending && (
          <div role="status">
            <p>{current}</p>
            <progress
              max={100}
              value={progress !== null && progress < 100 ? progress : undefined}
              aria-label={tr("Audio upload progress")}
            />
            <small>
              {progress === 100
                ? tr("Validating audio file…")
                : progress === null
                  ? tr("Uploading…")
                  : tr("{value1}% uploaded", { value1: Math.round(progress) })}
            </small>
          </div>
        )}
        {(fileError || upload.error) && (
          <p className="error" role="alert">
            {fileError || (upload.error && tr(upload.error.message))}
          </p>
        )}
        {upload.isSuccess && (
          <p role="status">
            {tr(
              "Audio uploads received. Review status appears below; choose the resulting tracks after review finishes.",
            )}
          </p>
        )}
      </form>
      {imports.length > 0 && (
        <div className="subtitle-imports">
          <h4>{tr("Uploaded audio reviews")}</h4>
          {imports.map((item) => (
            <div className="callout" key={item.id}>
              <strong>{item.filename}</strong>{" "}
              <span
                className={`badge ${["FAILED", "CANCELLED"].includes(item.status) ? "needs-input" : item.status === "SUCCEEDED" ? "succeeded" : "running"}`}
              >
                {item.status === "UPLOADED"
                  ? tr("Awaiting review")
                  : item.status}
              </span>
              <p>
                {item.error ||
                  item.detail?.phase ||
                  (item.status === "SUCCEEDED"
                    ? tr(
                        "Reviewed. Select the audio track below to include it.",
                      )
                    : tr("Waiting for audio review"))}
              </p>
              <div className="screenshot-actions">
                <a
                  href={`/api/jobs/${job.id}/audio/uploads/${item.id}/download`}
                  download
                >
                  {tr("Download uploaded audio")}
                </a>
                {item.status === "UPLOADED" && (
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() =>
                      action.mutate({ path: `/jobs/${job.id}/audio/review` })
                    }
                  >
                    {tr("Review pending audio")}
                  </button>
                )}
                {["FAILED", "CANCELLED"].includes(item.status) &&
                  item.task_id && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() =>
                        action.mutate({ path: `/tasks/${item.task_id}/retry` })
                      }
                    >
                      {tr("Retry audio review")}
                    </button>
                  )}
                {["QUEUED", "RUNNING"].includes(item.status) &&
                  item.task_id && (
                    <button
                      className="secondary"
                      disabled={upload.isPending || action.isPending}
                      onClick={() =>
                        action.mutate({ path: `/tasks/${item.task_id}/cancel` })
                      }
                    >
                      {tr("Cancel audio review")}
                    </button>
                  )}
                {!["QUEUED", "RUNNING"].includes(item.status) && (
                  <button
                    className="secondary danger"
                    disabled={
                      upload.isPending ||
                      action.isPending ||
                      job.subtitle_discovery?.removal?.allowed === false
                    }
                    onClick={() => setConfirm(item.id)}
                  >
                    {tr("Remove audio upload")}
                  </button>
                )}
              </div>
              {confirm === item.id && (
                <div role="alert">
                  <p>
                    {tr("Remove ")}
                    {item.filename}{" "}
                    {tr(
                      "from all encodes of this source? Existing output files retain their current audio until remuxed. Stored uploads are retained.",
                    )}
                  </p>
                  <div className="screenshot-actions">
                    <button
                      className="danger"
                      disabled={action.isPending}
                      onClick={() =>
                        action.mutate({
                          path: `/jobs/${job.id}/audio/uploads/${item.id}`,
                          method: "DELETE",
                        })
                      }
                    >
                      {tr("Confirm removal")}
                    </button>
                    <button
                      className="secondary"
                      disabled={action.isPending}
                      onClick={() => setConfirm(null)}
                    >
                      {tr("Keep audio")}
                    </button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {action.error && (
        <p className="error" role="alert">
          {tr(action.error.message)}
        </p>
      )}
    </details>
  );
}
