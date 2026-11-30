import { t as tr, locale } from "./i18n";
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
          <div className="eyebrow">{tr("SOURCE FILES")}</div>
          <h1>{tr("Incoming directory")}</h1>
          <p>
            {tr(
              "Upload videos, browse incoming files, and remove files you no longer need.",
            )}
          </p>
        </div>
        <Link className="button" to="/new">
          {tr("New movie job")}
        </Link>
      </header>
      <IncomingUpload
        path={path}
        maxBytes={listing.data?.upload_max_bytes ?? 256 * 1024 ** 3}
      />
      <section>
        <nav
          className="incoming-breadcrumbs"
          aria-label={tr("Incoming folders")}
        >
          <button className="text-button" onClick={() => open("")}>
            {tr("Incoming")}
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
            {tr("Find a file")}
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder={tr("Search this directory")}
            />
          </label>
          <button
            className="secondary"
            disabled={listing.isFetching}
            onClick={() => listing.refetch()}
          >
            {tr("Refresh")}
          </button>
        </div>
        <p className="muted">
          {tr(
            "Deletion permanently removes the incoming file. Files used by retained jobs are protected, including completed jobs.",
          )}
        </p>
        {listing.isPending && (
          <p role="status">{tr("Reading incoming directory…")}</p>
        )}
        {listing.error && (
          <p className="error" role="alert">
            {tr(listing.error.message)}
          </p>
        )}
        {!listing.isPending && !listing.error && !entries.length && (
          <div className="empty">
            <h3>{tr("No files here")}</h3>
            <p>
              {search
                ? tr("Try another search.")
                : tr("Upload an MKV above to start a movie job.")}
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
                  ? tr("Folder")
                  : entry.kind === "link"
                    ? tr("Link or special file")
                    : size(entry.size)}{" "}
                · {new Date(entry.modified_at * 1000).toLocaleString(locale())}
              </small>
              {entry.jobs.length > 0 && (
                <p className="muted">
                  {tr("Used by")}{" "}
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
                aria-label={tr("Delete {value1}", { value1: entry.name })}
              >
                {tr("Delete file")}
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
        <h2 id="incoming-delete-title">{tr("Delete incoming file?")}</h2>
        <p className="incoming-name">{selected?.path}</p>
        <p>
          {tr(
            "This permanently deletes this source file from incoming storage. This cannot be undone.",
          )}
        </p>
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
            onClick={() => setSelected(null)}
          >
            {tr("Keep file")}
          </button>
          <button
            disabled={remove.isPending}
            onClick={() => selected && remove.mutate(selected)}
          >
            {remove.isPending ? tr("Deleting…") : tr("Delete permanently")}
          </button>
        </div>
      </dialog>
    </>
  );
}
