import { t as tr } from "./i18n";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "./api";
import { DoubanConnection } from "./DoubanConnection";
import { PreferencesControls } from "./PreferencesControls";

import type { BitrateUnit, RateControl } from "./types";

type Settings = {
  generate_artifact_archives: boolean;
  default_rate_control: RateControl;
  encoding_bitrate_unit: BitrateUnit;
};

export function useSystemSettings(enabled = true) {
  return useQuery({
    queryKey: ["system-settings"],
    queryFn: () => api<Settings>("/system/settings"),
    refetchInterval: 5000,
    enabled,
  });
}

export function SystemSettings() {
  const query = useQueryClient();
  const { data, error } = useSystemSettings();
  const [choice, setChoice] = useState<boolean | null>(null);
  const change = useMutation({
    mutationFn: (settings: Partial<Settings>) =>
      api<Settings>("/system/settings", settings, "PATCH"),
    onSuccess: (result) => {
      query.setQueryData(["system-settings"], result);
      query.invalidateQueries({ queryKey: ["job"] });
      query.invalidateQueries({ queryKey: ["queue"] });
    },
    onSettled: () => setChoice(null),
  });
  return (
    <>
      <header>
        <div>
          <div className="eyebrow">{tr("APPLICATION PREFERENCES")}</div>
          <h1>{tr("System settings")}</h1>
          <p>
            {tr("Settings apply to all jobs and are saved across restarts.")}
          </p>
        </div>
      </header>
      {(error || change.error) && (
        <p className="error" role="alert">
          {(error || change.error)?.message}
        </p>
      )}
      <section className="appearance-settings">
        <h2>{tr("Workspace preferences")}</h2>
        <p>
          {tr(
            "Appearance and language are saved in this browser. Generated files, movie details, and agent instructions keep their original content.",
          )}
        </p>
        <PreferencesControls />
      </section>
      <section>
        <h2>{tr("Encoding preferences")}</h2>
        <div className="inline-form">
          <label>
            {tr("Default Bitrate Control Method")}
            <select
              disabled={!data || change.isPending}
              value={data?.default_rate_control ?? "crf"}
              onChange={(event) =>
                change.mutate({
                  default_rate_control: event.target.value as RateControl,
                })
              }
            >
              <option value="crf">{tr("Constant quality (CRF)")}</option>
              <option value="bitrate">{tr("Average bitrate (2-pass)")}</option>
            </select>
          </label>
          <label>
            {tr("Encoding Bitrate Unit")}
            <select
              disabled={!data || change.isPending}
              value={data?.encoding_bitrate_unit ?? "Mbps"}
              onChange={(event) =>
                change.mutate({
                  encoding_bitrate_unit: event.target.value as BitrateUnit,
                })
              }
            >
              <option value="Kbps">Kbps</option>
              <option value="Mbps">Mbps</option>
            </select>
          </label>
        </div>
        <p>
          {tr(
            "New jobs start with the selected method. The unit applies to all 2-pass target inputs.",
          )}
        </p>
      </section>
      <DoubanConnection />
      <section>
        <h2>{tr("Artifact downloads")}</h2>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={choice ?? data?.generate_artifact_archives ?? false}
            disabled={!data || change.isPending}
            aria-describedby="artifact-zip-description"
            onChange={(event) => {
              setChoice(event.target.checked);
              change.mutate({
                generate_artifact_archives: event.target.checked,
              });
            }}
          />
          {tr("Generate artifact ZIP downloads automatically")}
        </label>
        <p id="artifact-zip-description">
          {tr(
            "Off by default. When enabled, prepare a ZIP of each completed release folder, including existing releases. Videos are stored without recompression, so each ZIP needs about as much extra storage as the release itself.",
          )}
        </p>
        <p>
          {tr(
            "Turning this off stops queued and active ZIP preparation. Existing ZIPs and individual artifact downloads remain available.",
          )}
        </p>
        <p role="status">
          {change.isPending
            ? tr("Saving…")
            : data
              ? tr("Automatic ZIP generation is {value1}.", {
                  value1: tr(data.generate_artifact_archives ? "on" : "off"),
                })
              : tr("Loading settings…")}
        </p>
      </section>
    </>
  );
}
