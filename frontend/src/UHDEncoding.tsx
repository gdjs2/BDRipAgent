import { t as tr } from "./i18n";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { useBitrateInput } from "./useBitrateInput";
import type { Job, RateControl } from "./types";

export function UHDEncoding({ job }: { job: Job }) {
  const query = useQueryClient();
  const [preset, setPreset] = useState("");
  const saved = job.encode_config?.data;
  const [draftMode, setMode] = useState<RateControl | null>(null);
  const mode = saved
    ? (saved.rate_control ?? "crf")
    : (draftMode ?? job.analysis.default_rate_control ?? "crf");
  const [draftCRF, setCRF] = useState("");
  const crf = saved ? String(saved.crf ?? "") : draftCRF;
  const bitrate = useBitrateInput(saved?.bitrate_kbps, Boolean(saved));
  const [tune, setTune] = useState("");
  const [extra, setExtra] = useState("");
  const [policy, setPolicy] = useState("preserve");
  const dovi = job.analysis.video?.side_data_list?.find(
    (side) => side.side_data_type === "DOVI configuration record",
  );
  const profile7 = dovi?.dv_profile === 7;
  const available = job.state === "WAITING_FOR_ENCODE_SELECTION";
  const save = useMutation({
    mutationFn: () =>
      api<Job>(`/jobs/${job.id}/uhd-encode-selection`, {
        preset,
        tune: tune || null,
        extra_options: extra,
        rate_control: mode,
        ...(mode === "crf"
          ? { crf: Number(crf) }
          : { bitrate_kbps: bitrate.kbps }),
        dolby_vision_policy: policy,
      }),
    onSuccess: (updated) => {
      query.setQueryData(["job", job.id], updated);
      query.invalidateQueries({ queryKey: ["queue"] });
    },
  });
  return (
    <section aria-label={tr("UHD encoding settings")}>
      <h2>{tr("4K encoding settings")}</h2>
      {job.analysis.video && (
        <p className="muted">
          {tr("Source: ")}
          {job.analysis.hdr_label || "SDR"} · {job.analysis.video.width} ×{" "}
          {job.analysis.video.height}
          {dovi
            ? tr(" · Dolby Vision Profile {value1}", {
                value1: String(dovi.dv_profile),
              })
            : ""}
        </p>
      )}
      <p>
        {tr(
          "Encode at the cropped source resolution using HEVC Main10. HDR10, HDR10+ and supported Dolby Vision metadata are preserved and checked before remuxing.",
        )}
      </p>
      <p className="muted">
        {tr(
          "Choose the preset and quality target for this job. No 1080p preset is substituted. The existing SDR CRF sampling workflow is not used for UHD jobs.",
        )}
      </p>
      {job.encode_config && (
        <p role="status">
          {tr("Encoding settings saved.")}{" "}
          <Link to={`/jobs/${job.id}/encode`}>
            {tr("View encoding progress →")}
          </Link>
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (available && (mode !== "bitrate" || bitrate.kbps !== null))
            save.mutate();
        }}
      >
        <fieldset disabled={!available || save.isPending}>
          <div className="inline-form">
            <label>
              {tr("Encoder preset")}
              <select
                required
                aria-label={tr("UHD encoder preset")}
                value={saved?.profile_snapshot.preset ?? preset}
                onChange={(e) => setPreset(e.target.value)}
              >
                <option value="">{tr("Choose a preset…")}</option>
                {[
                  "ultrafast",
                  "superfast",
                  "veryfast",
                  "faster",
                  "fast",
                  "medium",
                  "slow",
                  "slower",
                  "veryslow",
                  "placebo",
                ].map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
            <label>
              {tr("Rate control")}
              <select
                value={mode}
                onChange={(e) => {
                  setMode(e.target.value as RateControl);
                  setCRF("");
                  bitrate.reset();
                }}
              >
                <option value="crf">{tr("Constant quality (CRF)")}</option>
                <option value="bitrate">
                  {tr("Average bitrate (2-pass)")}
                </option>
              </select>
            </label>
            <label>
              {mode === "crf"
                ? "CRF"
                : tr("Video bitrate ({unit})", { unit: bitrate.unit })}
              <input
                required
                aria-label={tr("UHD encoding target")}
                type="number"
                {...(mode === "crf"
                  ? { min: 0, max: 51, step: 0.1, value: crf }
                  : bitrate.input)}
                onChange={(e) =>
                  mode === "crf"
                    ? setCRF(e.target.value)
                    : bitrate.edit(e.target.value)
                }
              />
            </label>
          </div>
          {profile7 && (
            <div className="callout needs-input">
              <h3>{tr("Dolby Vision Profile 7")}</h3>
              <p>
                {tr(
                  "Re-encoding requires single-layer Profile 8.1 output. This uses the base layer and does not retain the enhancement layer.",
                )}
              </p>
              <label>
                <input
                  type="checkbox"
                  checked={
                    (saved?.profile_snapshot.dolby_vision_policy ?? policy) ===
                    "profile_81_base_layer"
                  }
                  onChange={(e) =>
                    setPolicy(
                      e.target.checked ? "profile_81_base_layer" : "preserve",
                    )
                  }
                />{" "}
                {tr("Use Profile 8.1 base-layer output for this job")}
              </label>
            </div>
          )}
          <details>
            <summary>{tr("Advanced encoding options")}</summary>
            <label>
              {tr("Tune (optional)")}
              <select
                value={saved ? (saved.profile_snapshot.tune ?? "") : tune}
                onChange={(e) => setTune(e.target.value)}
              >
                <option value="">{tr("No tune")}</option>
                {[
                  "grain",
                  "animation",
                  "fastdecode",
                  "zerolatency",
                  "psnr",
                  "ssim",
                ].map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
            <label>
              {tr("Additional x265 parameters")}
              <textarea
                value={
                  saved ? (saved.profile_snapshot.extra_options ?? "") : extra
                }
                maxLength={8000}
                onChange={(e) => setExtra(e.target.value)}
                placeholder={tr(
                  "Optional; color and HDR metadata are managed by the pipeline.",
                )}
              />
            </label>
          </details>
          <button
            disabled={
              !preset ||
              (mode === "crf" ? crf === "" : bitrate.kbps === null) ||
              (profile7 && policy !== "profile_81_base_layer")
            }
          >
            {save.isPending
              ? tr("Saving…")
              : tr("Confirm UHD settings & queue encode")}
          </button>
        </fieldset>
        {save.error && (
          <p className="error" role="alert">
            {tr(save.error.message)}
          </p>
        )}
      </form>
    </section>
  );
}
