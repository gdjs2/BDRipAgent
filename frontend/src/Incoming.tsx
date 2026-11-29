import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, size } from "./api";
import { IncomingUpload } from "./IncomingUpload";

type Entry = {
  name: string;
  path: string;
  kind: "file" | "directory" | "link";
  size: number;
  modified_at: number;
  version: string;
  can_delete: boolean;
  reason: string | null;
  jobs: { id: string; title: string; state: string }[];
};

export function Incoming() {
  const [params, setParams] = useSearchParams();
  const path = params.get("path") ?? "";
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<Entry | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const query = useQueryClient();
  const listing = useQuery({
    queryKey: ["incoming", path],
    queryFn: () =>
      api<{ path: string; entries: Entry[]; upload_max_bytes?: number }>(
        `/incoming?path=${encodeURIComponent(path)}`,
      ),
    refetchInterval: 10000,
  });
  const remove = useMutation({
    mutationFn: (entry: Entry) =>
      api(
        "/incoming/files",
        {
          path: entry.path,
          version: entry.version,
          confirm: entry.path,
        },
        "DELETE",
      ),
    onSuccess: () => {
      setSelected(null);
      query.invalidateQueries({ queryKey: ["incoming"] });
      query.invalidateQueries({ queryKey: ["sources"] });
    },
    onError: () => query.invalidateQueries({ queryKey: ["incoming"] }),
  });
  useEffect(() => {
    if (selected) dialog.current?.showModal();
    else dialog.current?.close();
  }, [selected]);
  function open(value: string) {
    setParams(value ? { path: value } : {});
    setSearch("");
  }
  const segments = path.split("/").filter(Boolean);
  const entries = [...(listing.data?.entries ?? [])]
    .filter((entry) =>
      entry.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()),
    )
    .sort(
      (a, b) =>
        Number(b.kind === "directory") - Number(a.kind === "directory") ||
        a.name.localeCompare(b.name),
    );
  return (
    <>
      <header>
        <div>
          <div className="eyebrow">SOURCE FILES</div>
          <h1>Incoming directory</h1>
          <p>
            Upload videos, browse incoming files, and remove files you no longer
            need.
          </p>
        </div>
        <Link className="button" to="/new">
          New movie job
        </Link>
      </header>
      <IncomingUpload
        path={path}
        maxBytes={listing.data?.upload_max_bytes ?? 256 * 1024 ** 3}
      />
      <section>
        <nav className="incoming-breadcrumbs" aria-label="Incoming folders">
          <button className="text-button" onClick={() => open("")}>
            Incoming
          </button>
          {segments.map((segment, index) => (
            <span key={index}>
              {" "}
              /{" "}
              <button
                className="text-button"
                onClick={() => open(segments.slice(0, index + 1).join("/"))}
              >
                {segment}
              </button>
            </span>
          ))}
        </nav>
        <div className="library-toolbar">
          <label>
            Find a file
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search this directory"
            />
          </label>
          <button
            className="secondary"
            disabled={listing.isFetching}
            onClick={() => listing.refetch()}
          >
            Refresh
          </button>
        </div>
        <p className="muted">
          Deletion permanently removes the incoming file. Files used by retained
          jobs are protected, including completed jobs.
        </p>
        {listing.isPending && <p role="status">Reading incoming directory…</p>}
        {listing.error && (
          <p className="error" role="alert">
            {listing.error.message}
          </p>
        )}
        {!listing.isPending && !listing.error && !entries.length && (
          <div className="empty">
            <h3>No files here</h3>
            <p>
              {search
                ? "Try another search."
                : "Upload an MKV above to start a movie job."}
            </p>
          </div>
        )}
        {entries.map((entry) => (
          <article className="incoming-row" key={entry.path}>
            <div className="grow">
              {entry.kind === "directory" ? (
                <button
                  className="text-button incoming-name"
                  onClick={() => open(entry.path)}
                >
                  ▣ {entry.name} →
                </button>
              ) : (
                <strong className="incoming-name">{entry.name}</strong>
              )}
              <small className="muted">
                {entry.kind === "directory"
                  ? "Folder"
                  : entry.kind === "link"
                    ? "Link or special file"
                    : size(entry.size)}{" "}
                · {new Date(entry.modified_at * 1000).toLocaleString()}
              </small>
              {entry.jobs.length > 0 && (
                <p className="muted">
                  Used by{" "}
                  {entry.jobs.map((job, index) => (
                    <span key={job.id}>
                      {index > 0 && ", "}
                      <Link to={`/jobs/${job.id}`}>{job.title}</Link>
                    </span>
                  ))}
                </p>
              )}
              {entry.reason && entry.kind !== "directory" && (
                <small className="muted">{entry.reason}</small>
              )}
            </div>
            {entry.kind !== "directory" && (
              <button
                className="secondary danger"
                disabled={!entry.can_delete || remove.isPending}
                onClick={() => {
                  remove.reset();
                  setSelected(entry);
                }}
                aria-label={`Delete ${entry.name}`}
              >
                Delete file
              </button>
            )}
          </article>
        ))}
      </section>
      <dialog
        ref={dialog}
        className="remove-dialog"
        aria-labelledby="incoming-delete-title"
        onCancel={(event) => {
          if (remove.isPending) event.preventDefault();
          else setSelected(null);
        }}
      >
        <h2 id="incoming-delete-title">Delete incoming file?</h2>
        <p className="incoming-name">{selected?.path}</p>
        <p>
          This permanently deletes this source file from incoming storage. This
          cannot be undone.
        </p>
        {remove.error && (
          <p className="error" role="alert">
            {remove.error.message}
          </p>
        )}
        <div className="dialog-actions">
          <button
            autoFocus
            className="secondary"
            disabled={remove.isPending}
            onClick={() => setSelected(null)}
          >
            Keep file
          </button>
          <button
            disabled={remove.isPending}
            onClick={() => selected && remove.mutate(selected)}
          >
            {remove.isPending ? "Deleting…" : "Delete permanently"}
          </button>
        </div>
      </dialog>
    </>
  );
}
