import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import type { Job, RateControl } from "./types";

export function UHDEncoding({ job }: { job: Job }) {
  const query = useQueryClient();
  const [preset, setPreset] = useState("");
  const [mode, setMode] = useState<RateControl>("crf");
  const [target, setTarget] = useState("");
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
          ? { crf: Number(target) }
          : { bitrate_kbps: Math.round(Number(target) * 1000) }),
        dolby_vision_policy: policy,
      }),
    onSuccess: (updated) => {
      query.setQueryData(["job", job.id], updated);
      query.invalidateQueries({ queryKey: ["queue"] });
    },
  });
  return (
    <section aria-label="UHD encoding settings">
      <h2>4K encoding settings</h2>
      {job.analysis.video && (
        <p className="muted">
          Source: {job.analysis.hdr_label || "SDR"} · {job.analysis.video.width}{" "}
          × {job.analysis.video.height}
          {dovi ? ` · Dolby Vision Profile ${String(dovi.dv_profile)}` : ""}
        </p>
      )}
      <p>
        Encode at the cropped source resolution using HEVC Main10. HDR10, HDR10+
        and supported Dolby Vision metadata are preserved and checked before
        remuxing.
      </p>
      <p className="muted">
        Choose the preset and quality target for this job. No 1080p preset is
        substituted. The existing SDR CRF sampling workflow is not used for UHD
        jobs.
      </p>
      {job.encode_config && (
        <p role="status">
          Encoding settings saved.{" "}
          <Link to={`/jobs/${job.id}/encode`}>View encoding progress →</Link>
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (available) save.mutate();
        }}
      >
        <fieldset disabled={!available || save.isPending}>
          <div className="inline-form">
            <label>
              Encoder preset
              <select
                required
                aria-label="UHD encoder preset"
                value={preset}
                onChange={(e) => setPreset(e.target.value)}
              >
                <option value="">Choose a preset…</option>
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
              Rate control
              <select
                value={mode}
                onChange={(e) => {
                  setMode(e.target.value as RateControl);
                  setTarget("");
                }}
              >
                <option value="crf">Constant quality (CRF)</option>
                <option value="bitrate">Average bitrate (2-pass)</option>
              </select>
            </label>
            <label>
              {mode === "crf" ? "CRF" : "Video bitrate (Mbps)"}
              <input
                required
                aria-label="UHD encoding target"
                type="number"
                min={mode === "crf" ? 0 : 0.001}
                max={mode === "crf" ? 51 : 1000}
                step={mode === "crf" ? "0.1" : "0.001"}
                value={target}
                onChange={(e) => setTarget(e.target.value)}
              />
            </label>
          </div>
          {profile7 && (
            <div className="callout needs-input">
              <h3>Dolby Vision Profile 7</h3>
              <p>
                Re-encoding requires single-layer Profile 8.1 output. This uses
                the base layer and does not retain the enhancement layer.
              </p>
              <label>
                <input
                  type="checkbox"
                  checked={policy === "profile_81_base_layer"}
                  onChange={(e) =>
                    setPolicy(
                      e.target.checked ? "profile_81_base_layer" : "preserve",
                    )
                  }
                />{" "}
                Use Profile 8.1 base-layer output for this job
              </label>
            </div>
          )}
          <details>
            <summary>Advanced encoding options</summary>
            <label>
              Tune (optional)
              <select value={tune} onChange={(e) => setTune(e.target.value)}>
                <option value="">No tune</option>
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
              Additional x265 parameters
              <textarea
                value={extra}
                maxLength={8000}
                onChange={(e) => setExtra(e.target.value)}
                placeholder="Optional; color and HDR metadata are managed by the pipeline."
              />
            </label>
          </details>
          <button
            disabled={
              !preset ||
              !target ||
              (profile7 && policy !== "profile_81_base_layer")
            }
          >
            {save.isPending ? "Saving…" : "Confirm UHD settings & queue encode"}
          </button>
        </fieldset>
        {save.error && (
          <p className="error" role="alert">
            {save.error.message}
          </p>
        )}
      </form>
    </section>
  );
}
