import { useState } from "react";
import { useSystemSettings } from "./SystemSettings";
import type { BitrateUnit } from "./types";

function format(kbps: number, unit: BitrateUnit) {
  return String(unit === "Kbps" ? kbps : kbps / 1000);
}

function parse(text: string, unit: BitrateUnit) {
  const n = Number(text);
  const scale = unit === "Kbps" ? 1 : 1000;
  const kbps = Math.round(n * scale);
  // Reject excess precision rather than silently rounding the requested target.
  return kbps >= 1 && kbps <= 1_000_000 && n === kbps / scale ? kbps : null;
}

export function useBitrateInput(saved?: number | null, readOnly = false) {
  const requested = useSystemSettings().data?.encoding_bitrate_unit ?? "Mbps";
  const [pending, setDraft] = useState<{
    text: string;
    unit: BitrateUnit;
  } | null>(null);
  const draft = readOnly ? null : pending;
  const kbps = draft ? parse(draft.text, draft.unit) : (saved ?? null);
  // A settings refresh must convert a valid draft, not reinterpret its digits.
  // An invalid nonempty draft stays in its original unit until corrected.
  const unit = draft?.text && kbps === null ? draft.unit : requested;
  const value =
    draft && draft.unit === unit
      ? draft.text
      : kbps === null
        ? ""
        : format(kbps, unit);
  const step = unit === "Kbps" ? 1 : 0.001;
  return {
    unit,
    kbps,
    input: { value, min: step, step, max: unit === "Kbps" ? 1_000_000 : 1000 },
    edit: (text: string) => setDraft({ text, unit }),
    choose: (kbps: number) =>
      setDraft({ text: format(kbps, requested), unit: requested }),
    reset: () => setDraft(null),
  };
}
