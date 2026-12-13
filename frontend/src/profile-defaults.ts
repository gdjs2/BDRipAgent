import type { Profile } from "./types";

export const profileCategories = [
  "x264_1080p",
  "x265_1080p",
  "x265_uhd",
] as const;
export type ProfileCategory = (typeof profileCategories)[number];
export type ProfileDefaults = Partial<
  Record<`default_profile_${ProfileCategory}`, string>
>;
export const categoryLabels: Record<ProfileCategory, string> = {
  x264_1080p: "x264 1080p",
  x265_1080p: "x265 1080p",
  x265_uhd: "x265 UHD",
};
const legacyDefaults: Record<ProfileCategory, string> = {
  x264_1080p: "x264-live",
  x265_1080p: "x265-live",
  x265_uhd: "x265-uhd",
};

export function profileCategory(
  profile?: Profile,
): ProfileCategory | undefined {
  if (!profile) return undefined;
  if (profile.workflow === "uhd")
    return profile.codec === "x265" ? "x265_uhd" : undefined;
  if (profile.codec === "x264") return "x264_1080p";
  if (profile.codec === "x265") return "x265_1080p";
}

export function categoryProfiles(
  profiles: Record<string, Profile>,
  category: ProfileCategory,
) {
  return Object.keys(profiles).filter(
    (name) => profileCategory(profiles[name]) === category,
  );
}

export function selectedProfile(
  profiles: Record<string, Profile>,
  defaults: ProfileDefaults | undefined,
  choices: Partial<Record<ProfileCategory, string>>,
  category: ProfileCategory,
) {
  const chosen = choices[category] ?? defaults?.[`default_profile_${category}`];
  if (chosen !== undefined)
    return profileCategory(profiles[chosen]) === category ? chosen : "";
  // Compatibility with an older API or a custom profile installation.
  const names = categoryProfiles(profiles, category).sort((a, b) => {
    const rank = (name: string) =>
      name === legacyDefaults[category]
        ? 0
        : profiles[name].tune === "animation"
          ? 2
          : 1;
    return rank(a) - rank(b) || a.localeCompare(b);
  });
  return names[0] ?? "";
}
