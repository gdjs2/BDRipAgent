import { t as tr } from "./i18n";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { Job } from "./types";

type EncodeSizes = {
  encoded_bytes: number | null;
  source_bytes: number | null;
  percent_of_source: number | null;
  encoding_skipped: boolean;
};

function fileSize(bytes: number | null) {
  if (bytes === null) return tr("Unavailable");
  if (bytes < 1024) return `${bytes} B`;
  const exponent = Math.min(4, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${(bytes / 1024 ** exponent).toFixed(2)} ${["B", "KiB", "MiB", "GiB", "TiB"][exponent]}`;
}

export function EncoderSummary({ job }: { job: Job }) {
  const task = [...job.tasks]
    .filter((t) => t.type === "encode")
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const ready = task?.status === "SUCCEEDED";
  const query = useQuery({
    queryKey: ["encoder-info", job.id, task?.id],
    queryFn: () =>
      api<{ filename: string; text: string; sizes?: EncodeSizes }>(
        `/jobs/${job.id}/encoder-info`,
      ),
    enabled: ready,
    retry: false,
    staleTime: Infinity,
  });
  if (!ready) return null;
  return (
    <section className="encoder-summary">
      <h2>{tr("Encoder information")}</h2>
      {query.isPending && <p role="status">{tr("Reading encoder summary…")}</p>}
      {query.error && (
        <p className="error">
          {tr(query.error.message)}{" "}
          <button className="secondary" onClick={() => query.refetch()}>
            {tr("Retry")}
          </button>
        </p>
      )}
      {query.data && (
        <>
          {query.data.sizes && !query.data.sizes.encoding_skipped && (
            <>
              <dl
                className="encode-sizes"
                aria-label={tr("Encoding file sizes")}
              >
                <div>
                  <dt>{tr("Encoded video")}</dt>
                  <dd
                    title={tr("{value1} bytes", {
                      value1: query.data.sizes.encoded_bytes ?? "Unknown",
                    })}
                  >
                    {fileSize(query.data.sizes.encoded_bytes)}
                  </dd>
                </div>
                <div>
                  <dt>{tr("Original source file")}</dt>
                  <dd
                    title={tr("{value1} bytes", {
                      value1: query.data.sizes.source_bytes ?? "Unknown",
                    })}
                  >
                    {fileSize(query.data.sizes.source_bytes)}
                  </dd>
                </div>
                <div>
                  <dt>{tr("Size ratio")}</dt>
                  <dd>
                    {query.data.sizes.percent_of_source === null
                      ? tr("Unavailable")
                      : tr("{value1}% of original", {
                          value1: query.data.sizes.percent_of_source.toFixed(1),
                        })}
                  </dd>
                </div>
              </dl>
              <p className="muted">
                {tr(
                  "The encoded size is video only. The original file includes its audio and subtitles.",
                )}
              </p>
            </>
          )}
          <p className="artifact-path">{query.data.filename}</p>
          <pre tabIndex={0} aria-label={tr("Encoder information")}>
            {query.data.text}
          </pre>
        </>
      )}
    </section>
  );
}
