import test from "node:test";
import assert from "node:assert/strict";
import { categoryProfiles, selectedProfile } from "../src/profile-defaults.ts";

const profiles = {
  "x264-live": { codec: "x264" },
  "x264-animation": { codec: "x264", tune: "animation" },
  "x265-live": { codec: "x265" },
  "x265-live-veryslow": { codec: "x265", preset: "veryslow" },
  "x265-uhd": { codec: "x265", workflow: "uhd" },
  "x265-custom-uhd": { codec: "x265", workflow: "uhd" },
};
const defaults = {
  default_profile_x264_1080p: "x264-animation",
  default_profile_x265_1080p: "x265-live-veryslow",
  default_profile_x265_uhd: "x265-custom-uhd",
};

test("each category applies its saved default without crossing SDR/UHD", () => {
  for (const [category, expected] of [["x264_1080p", "x264-animation"], ["x265_1080p", "x265-live-veryslow"], ["x265_uhd", "x265-custom-uhd"]]) {
    assert.equal(selectedProfile(profiles, defaults, {}, category), expected);
  }
  assert.deepEqual(categoryProfiles(profiles, "x265_uhd"), ["x265-uhd", "x265-custom-uhd"]);
});

test("manual selections survive delayed settings and later polling for either paired codec", () => {
  const choices = { x264_1080p: "x264-live", x265_1080p: "x265-live" };
  for (const settings of [undefined, defaults, { ...defaults, default_profile_x265_1080p: "x265-live-veryslow" }]) {
    assert.equal(selectedProfile(profiles, settings, choices, "x264_1080p"), "x264-live");
    assert.equal(selectedProfile(profiles, settings, choices, "x265_1080p"), "x265-live");
  }
});

test("missing or incompatible saved defaults require a choice, legacy API prefers live profiles", () => {
  assert.equal(selectedProfile(profiles, undefined, {}, "x265_1080p"), "x265-live");
  assert.equal(selectedProfile(profiles, { default_profile_x265_1080p: "removed" }, {}, "x265_1080p"), "");
  assert.equal(selectedProfile(profiles, { default_profile_x265_1080p: "x265-uhd" }, {}, "x265_1080p"), "");
});
