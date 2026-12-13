// Real UI/requests with disposable API fixtures only; never contacts a real API.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { launchBrowser } = require("./browser-engine.cjs");

(async () => {
  const base = "http://127.0.0.1:4186";
  const server = spawn("npm", ["run", "preview", "--", "--host", "127.0.0.1", "--port", "4186", "--strictPort", ...(process.env.UI_TEST_DIST ? ["--outDir", process.env.UI_TEST_DIST] : [])], { stdio: "pipe", detached: true });
  let browser;
  try {
    browser = await launchBrowser({ headless: true, args: ["--no-sandbox"] });
    for (let n = 0; n < 100; n++) {
      try { if ((await fetch(base)).ok) break; } catch {}
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    const profile = { codec: "x265", encoder: "x265_10bit", bit_depth: 10, preset: "slower" };
    const profiles = {
      "x264-live": { ...profile, codec: "x264" },
      "x264-animation": { ...profile, codec: "x264", tune: "animation" },
      "x265-live": profile,
      "x265-live-veryslow": { ...profile, preset: "veryslow" },
      "x265-uhd": { ...profile, workflow: "uhd", preset: "" },
      "custom-uhd": { ...profile, workflow: "uhd", preset: "" },
    };
    let settings = {
      generate_artifact_archives: false, default_rate_control: "crf", encoding_bitrate_unit: "Mbps",
      default_profile_x264_1080p: "x264-live", default_profile_x265_1080p: "x265-live", default_profile_x265_uhd: "x265-uhd",
    };
    const patches = [], creates = [], errors = [];
    let settingsReads = 0;
    let delaySettings;
    const page = await browser.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/api/**", async (route) => {
      const request = route.request(), path = new URL(request.url()).pathname;
      let body = [];
      if (path.endsWith("/events") || path.endsWith("/agent-events")) return route.fulfill({ contentType: "text/event-stream", body: ": fixture\n\n" });
      if (path === "/api/config") body = { profiles, screenshots: { count: 7, representative: 4, encode_challenging: 3, min_spacing_seconds: 30, policy: "Fixture" }, stages: [] };
      if (path === "/api/system/settings") {
        if (request.method() === "PATCH") {
          patches.push(request.postDataJSON());
          settings = { ...settings, ...request.postDataJSON() };
        } else {
          settingsReads++;
          if (delaySettings) await delaySettings;
        }
        body = settings;
      }
      if (path === "/api/sources") body = [{ path: "Fixture.mkv", size: 100 }];
      if (path === "/api/queue") body = { running: [], queued: [], paused: false, max_encoding_tasks: 1, max_other_tasks: 3 };
      if (path === "/api/system/cpu") body = { available: false };
      if (path === "/api/jobs" || path === "/api/jobs/pair") {
        if (request.method() === "POST") {
          creates.push({ path, ...request.postDataJSON() });
          // A fixture failure leaves the form available for the next check.
          return route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "Fixture captured request" }) });
        }
      }
      return route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto(base + "/system");
    const x264 = page.getByRole("combobox", { name: "Default profile: x264 1080p", exact: true });
    const x265 = page.getByRole("combobox", { name: "Default profile: x265 1080p", exact: true });
    const uhd = page.getByRole("combobox", { name: "Default profile: x265 UHD", exact: true });
    await x264.selectOption("x264-animation");
    await x265.selectOption("x265-live-veryslow");
    await uhd.selectOption("custom-uhd");
    assert.deepEqual(await uhd.locator("option").evaluateAll((options) => options.map((option) => option.value)), ["x265-uhd", "custom-uhd"]);
    await page.reload();
    await page.waitForFunction(() => document.querySelector('[aria-label="Default profile: x265 UHD"]')?.value === "custom-uhd");
    assert.equal(await x264.inputValue(), "x264-animation");
    assert.equal(await x265.inputValue(), "x265-live-veryslow");
    assert.equal(patches.length, 3);

    const main = page.getByRole("combobox", { name: "Analysis & encode profile", exact: true });
    const second = page.getByRole("combobox", { name: "Second encode profile", exact: true });
    const category = page.getByRole("combobox", { name: "Encoding category", exact: true });
    const submit = page.getByRole("button", { name: "Create job & analyze →", exact: true });
    const fillSource = async () => {
      await page.getByRole("button", { name: /Fixture.mkv/ }).click();
      await page.getByLabel("Release year", { exact: true }).fill("2026");
    };
    await page.goto(base + "/new");
    await page.waitForFunction(() => document.querySelector('[aria-label="Analysis & encode profile"]')?.value === "x265-live-veryslow");
    assert.equal(await second.inputValue(), "x264-animation");
    await fillSource();
    await submit.click();
    await page.getByText("Fixture captured request", { exact: true }).waitFor();
    assert.equal(creates.at(-1).path, "/api/jobs/pair");
    assert.equal(creates.at(-1).analysis_profile, "x265-live-veryslow");
    assert.equal(creates.at(-1).second_profile, "x264-animation");
    await category.selectOption("x265_uhd");
    assert.equal(await main.inputValue(), "custom-uhd");
    assert.equal(await page.getByLabel("Create both x264 and x265 encodes", { exact: true }).isDisabled(), true);
    const singleResponse = page.waitForResponse((response) => response.url().endsWith("/api/jobs") && response.request().method() === "POST");
    await submit.click();
    await singleResponse;
    assert.equal(creates.at(-1).path, "/api/jobs");
    assert.equal(creates.at(-1).analysis_profile, "custom-uhd");
    await category.selectOption("x264_1080p");
    assert.equal(await main.inputValue(), "x264-animation");
    await main.selectOption("x264-live");
    await page.getByLabel("Create both x264 and x265 encodes", { exact: true }).check();
    assert.equal(await second.inputValue(), "x265-live-veryslow");
    await second.selectOption("x265-live");
    const beforePoll = settingsReads;
    settings = { ...settings, default_profile_x264_1080p: "x264-animation", default_profile_x265_1080p: "x265-live-veryslow" };
    await page.waitForTimeout(5300);
    assert.ok(settingsReads > beforePoll);
    assert.equal(await main.inputValue(), "x264-live");
    assert.equal(await second.inputValue(), "x265-live");

    // A late settings response must not replace either manual profile or text drafts.
    let releaseSettings;
    delaySettings = new Promise((resolve) => { releaseSettings = resolve; });
    await page.goto(base + "/new");
    await main.selectOption("x265-live");
    await second.selectOption("x264-live");
    await fillSource();
    await page.getByLabel("Movie title", { exact: true }).fill("Keep my draft");
    assert.equal(await submit.isDisabled(), true);
    const countBeforeLoad = creates.length;
    await page.locator("form").dispatchEvent("submit");
    assert.equal(creates.length, countBeforeLoad);
    releaseSettings();
    delaySettings = null;
    await page.waitForFunction(() => [...document.querySelectorAll("button")].some((button) => button.textContent === "Create job & analyze →" && !button.disabled));
    assert.equal(await main.inputValue(), "x265-live");
    assert.equal(await second.inputValue(), "x264-live");
    assert.equal(await page.getByLabel("Movie title", { exact: true }).inputValue(), "Keep my draft");

    settings = { ...settings, default_profile_x265_1080p: "removed" };
    await page.goto(base + "/new");
    await fillSource();
    await page.getByText("A default profile is unavailable. Choose a profile below or update System settings.", { exact: true }).waitFor();
    assert.equal(await submit.isDisabled(), true);
    await page.locator("form").dispatchEvent("submit");
    assert.equal(creates.length, countBeforeLoad);
    await main.selectOption("x265-live-veryslow");
    assert.equal(await submit.isDisabled(), false);
    assert.deepEqual(errors, []);
    console.log("PASS: saved settings, category defaults, paired/single payloads, manual choices, polling, delayed settings, missing defaults");
  } finally {
    if (browser) await browser.close();
    try { process.kill(-server.pid, "SIGTERM"); } catch {}
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
