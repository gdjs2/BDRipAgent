import { t as tr } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { size, uploadIncoming } from "./api";
import { uploadProgress, type UploadProgress } from "./upload-progress";

export function IncomingUpload({
  path,
  maxBytes,
}: {
  path: string;
  maxBytes: number;
}) {
  const query = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const controller = useRef<AbortController | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [current, setCurrent] = useState("");
  const [destination, setDestination] = useState(path);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [completed, setCompleted] = useState<{ path: string; size: number }[]>(
    [],
  );
  const [cancelled, setCancelled] = useState(false);
  useEffect(() => () => controller.current?.abort(), []);
  const upload = useMutation({
    mutationFn: async () => {
      const target = path;
      setDestination(target);
      setCompleted([]);
      setCancelled(false);
      const cancel = new AbortController();
      controller.current = cancel;
      for (let index = 0; index < files.length; index++) {
        const file = files[index];
        setCurrent(`${index + 1} / ${files.length} · ${file.name}`);
        setProgress(uploadProgress(0, file.size, 0));
        const result = await uploadIncoming(
          target,
          file,
          setProgress,
          cancel.signal,
        );
        setCompleted((previous) => [...previous, result]);
        await Promise.all([
          query.invalidateQueries({ queryKey: ["incoming"] }),
          query.invalidateQueries({ queryKey: ["sources"] }),
        ]);
      }
    },
    onSuccess: () => {
      setFiles([]);
      if (input.current) input.current.value = "";
    },
    onError: (error) => {
      if (error.name === "AbortError") setCancelled(true);
    },
    onSettled: () => {
      controller.current = null;
      query.invalidateQueries({ queryKey: ["incoming"] });
      query.invalidateQueries({ queryKey: ["sources"] });
    },
  });
  const error =
    files.length > 32
      ? tr("Choose up to 32 videos at a time.")
      : files
          .map((file) =>
            !file.name.toLowerCase().endsWith(".mkv")
              ? tr("{filename}: choose an MKV video.", { filename: file.name })
              : !file.size
                ? tr("{filename}: this file is empty.", { filename: file.name })
                : file.size > maxBytes
                  ? tr("{filename}: exceeds the {limit} upload limit.", {
                      filename: file.name,
                      limit: size(maxBytes),
                    })
                  : "",
          )
          .find(Boolean);
  return (
    <section className="incoming-upload">
      <h2>{tr("Upload videos")}</h2>
      <p>
        {tr(
          "Upload MKV videos into the current Incoming folder. Each file can be up to ",
        )}
        {size(maxBytes)}
        {tr(
          ". Existing files are protected; completed uploads become available for new movie jobs.",
        )}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (files.length && !error && !upload.isPending) upload.mutate();
        }}
      >
        <label>
          {tr("Video files")}
          <input
            ref={input}
            type="file"
            multiple
            accept=".mkv,video/x-matroska"
            disabled={upload.isPending}
            onChange={(event) => {
              setFiles(Array.from(event.target.files ?? []));
              upload.reset();
              setCancelled(false);
            }}
          />
        </label>
        <p className="muted">
          {tr("Destination: Incoming")}
          {(upload.isPending ? destination : path)
            ? `/${upload.isPending ? destination : path}`
            : ""}
          {tr(". Keep this page open while the transfer runs.")}
        </p>
        {!!files.length && !upload.isPending && (
          <ul>
            {files.map((file, index) => (
              <li key={index}>
                {file.name} · {size(file.size)}
              </li>
            ))}
          </ul>
        )}
        <div className="screenshot-actions">
          <button
            type="submit"
            disabled={upload.isPending || !files.length || !!error}
          >
            {upload.isPending ? tr("Uploading videos…") : tr("Upload videos")}
          </button>
          {upload.isPending && (
            <button
              type="button"
              className="secondary"
              onClick={() => controller.current?.abort()}
            >
              {tr("Cancel upload")}
            </button>
          )}
        </div>
        {upload.isPending && progress && (
          <div className="transfer-progress" role="status" aria-live="polite">
            <strong>{current}</strong>
            <progress
              max={100}
              value={progress.percent}
              aria-label={tr("Video upload progress")}
            />
            <div className="transfer-stats">
              <span>
                {Math.round(progress.percent)}% · {size(progress.loaded)} /{" "}
                {size(progress.total)}
              </span>
              <span>
                {size(progress.bytesPerSecond)}
                {tr("/s")}
              </span>
              {progress.percent < 100 && progress.remainingSeconds !== null && (
                <span>
                  {tr("About")}{" "}
                  {progress.remainingSeconds < 60
                    ? `${Math.ceil(progress.remainingSeconds)} s`
                    : tr("{value1} min", {
                        value1: Math.ceil(progress.remainingSeconds / 60),
                      })}{" "}
                  {tr("remaining")}
                </span>
              )}
            </div>
            {progress.percent >= 100 && (
              <small>
                {tr(
                  "Transfer complete. Validating the MKV and publishing it to Incoming…",
                )}
              </small>
            )}
          </div>
        )}
        {(error || (upload.error && !cancelled)) && (
          <p className="error" role="alert">
            {error || (upload.error && tr(upload.error.message))}
          </p>
        )}
        {cancelled && (
          <p role="status">
            {tr(
              "Upload cancelled. Completed files remain available; the unfinished file is removed.",
            )}
          </p>
        )}
        {completed.length > 0 && (
          <div role="status">
            <strong>
              {completed.length} {tr("video")}
              {completed.length === 1 ? "" : "s"} {tr("uploaded")}
            </strong>
            <ul>
              {completed.map((file) => (
                <li key={file.path}>
                  <Link to={`/new?source=${encodeURIComponent(file.path)}`}>
                    {file.path} {tr("· New movie job →")}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
      </form>
    </section>
  );
}
