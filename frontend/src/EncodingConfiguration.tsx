import { t as tr, locale } from "./i18n";
import {
  displayCommand,
  outputDimensions,
  recordedEncodingCommand,
} from "./encoding-configuration";
import type { Job } from "./types";

export function EncodingConfiguration({ job }: { job: Job }) {
  const config = job.encode_config?.data;
  if (!config)
    return (
      <section>
        <h2>{tr("Encoding configuration")}</h2>
        <p className="muted">
          {tr(
            "Choose the encoding target in CRF analysis to save the full configuration here.",
          )}
        </p>
      </section>
    );
  const profile = config.profile_snapshot;
  const smoke = config.execution_mode === "smoke";
  const bitrate = config.rate_control === "bitrate";
  const video = job.analysis.video;
  const crop = job.analysis.crop;
  const dimensions = outputDimensions(job);
  const { task, argv } = recordedEncodingCommand(job);
  const rows: [string, string | number][] = [
    ["Profile", config.profile],
    ["Codec / encoder", `${profile.codec} / ${profile.encoder}`],
    ["Bit depth", `${profile.bit_depth}-bit`],
    ["Preset", profile.preset],
    ["Tune", profile.tune || tr("None")],
    ["Video profile", profile.video_profile || tr("Automatic")],
    ["Level", profile.level ?? tr("Automatic")],
    [
      "Rate control",
      smoke
        ? tr("Skipped — source video reused")
        : bitrate
          ? tr("Average bitrate (2-pass)")
          : tr("Constant quality (CRF)"),
    ],
    ...(!smoke
      ? bitrate
        ? ([
            [
              "Target video bitrate",
              `${config.bitrate_kbps?.toLocaleString(locale())} kbps (${((config.bitrate_kbps ?? 0) / 1000).toFixed(3)} Mbps)`,
            ],
            ["Passes", tr("2 · full first pass (turbo disabled)")],
          ] as [string, string][])
        : ([
            ["CRF", config.crf ?? tr("Not recorded")],
            ["Passes", 1],
          ] as [string, string | number][])
      : []),
    ["Source", job.source_path],
    [
      "Source video",
      video
        ? `${video.width} × ${video.height} · ${video.codec} · ${video.bit_depth}-bit`
        : tr("Not recorded"),
    ],
    ["Source frame rate", video?.fps ?? tr("Not recorded")],
    [
      "Output dimensions",
      dimensions
        ? `${dimensions.width} × ${dimensions.height}`
        : tr("Not recorded"),
    ],
    [
      "Crop (top / bottom / left / right)",
      smoke
        ? tr("Not applied — source video reused")
        : crop
          ? `${crop.top} / ${crop.bottom} / ${crop.left} / ${crop.right} pixels`
          : tr("Not recorded"),
    ],
    ...(!smoke
      ? ([
          ["Frame timing", tr("Source timing (VFR)")],
          ["Pixel aspect ratio", tr("Square pixels (non-anamorphic)")],
          [
            "Filters",
            tr(
              "Comb detection, deinterlace, decomb, detelecine, denoise and sharpening disabled",
            ),
          ],
          ["Encoding container", tr("Matroska · video only")],
        ] as [string, string][])
      : []),
    [
      "Audio / subtitles",
      tr(
        "Selected original audio and processed subtitles are added during muxing",
      ),
    ],
    ["Chapters", tr("Source chapters are added during muxing")],
    ["Selected by", config.selected_by ?? tr("Not recorded")],
    [
      "Selected at",
      config.selected_at
        ? new Date(config.selected_at).toLocaleString(locale())
        : tr("Not recorded"),
    ],
  ];
  return (
    <section className="encoding-configuration">
      <h2>{tr("Encoding configuration")}</h2>
      <p className="muted">
        {tr(
          "Current saved encoding target and profile. Recorded commands below belong to the indicated attempt.",
        )}{" "}
        {smoke &&
          tr(
            "Smoke mode skips HandBrake; the saved encoder profile is shown for reference.",
          )}
      </p>
      <dl className="configuration-grid">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{tr(label)}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <details className="configuration-command">
        <summary>{tr("Encoder options and exact command")}</summary>
        <h3>{tr("Additional encoder options")}</h3>
        <pre>{profile.extra_options || tr("None")}</pre>
        <h3>
          {tr("HandBrake command")}
          {argv && task
            ? tr(" · attempt {value1}", { value1: task.attempt })
            : ""}
        </h3>
        {smoke ? (
          <p className="muted">
            {tr("No encoding command runs in smoke mode.")}
          </p>
        ) : argv ? (
          <pre>{displayCommand(argv)}</pre>
        ) : (
          <p className="muted">
            {tr("The exact command will appear when the encoder starts")}
            {task ? tr(" attempt {value1}", { value1: task.attempt }) : ""}.
          </p>
        )}
      </details>
      <details>
        <summary>{tr("Complete saved configuration (JSON)")}</summary>
        <pre>
          {JSON.stringify(
            {
              ...config,
              source_path: job.source_path,
              source_video: job.analysis.video,
              crop: job.analysis.crop,
              selected_tracks: job.track_selection,
            },
            null,
            2,
          )}
        </pre>
      </details>
    </section>
  );
}
