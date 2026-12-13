// Real UI and requests, backed only by local fixtures.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { launchBrowser } = require("./browser-engine.cjs");

(async () => {
  const base = "http://127.0.0.1:4185";
  const server = spawn(
    "npm",
    [
      "run",
      "preview",
      "--",
      "--host",
      "127.0.0.1",
      "--port",
      "4185",
      "--strictPort",
    ],
    { stdio: "pipe", detached: true },
  );
  const browser = await launchBrowser({
    headless: true,
    args: ["--no-sandbox"],
  });
  try {
    for (let n = 0; n < 100; n++) {
      try {
        if ((await fetch(base)).ok) break;
      } catch {}
      await new Promise((r) => setTimeout(r, 100));
    }
    const page = await browser.newPage();
    const errors = [],
      patches = [],
      selections = [];
    page.on("pageerror", (e) => errors.push(e.message));
    let settings = {
      generate_artifact_archives: true,
      default_rate_control: "crf",
      encoding_bitrate_unit: "Mbps",
    };
    const samples = [
      { crf: 13, bitrate_kbps: 12000, average_qp: 17 },
      { crf: 20, bitrate_kbps: 6000, average_qp: 23 },
    ];
    const profile = {
      codec: "x265",
      encoder: "x265_10bit",
      bit_depth: 10,
      preset: "slow",
      crf_min: 10,
      crf_max: 26,
    };
    const job = {
      id: "sdr",
      title: "SDR",
      release_name: "SDR",
      year: 2026,
      source_path: "sdr.mkv",
      state: "WAITING_FOR_ENCODE_SELECTION",
      analysis_profile: "x265-live",
      analysis: { default_rate_control: "bitrate" },
      crf: {
        data: {
          samples,
          predicted: [],
          profile_snapshot: profile,
          statistics: {},
        },
      },
      tasks: [],
      tracks: [],
      artifacts: [],
      validation: {},
      screenshot_policy: {},
    };
    const uhd = {
      ...job,
      id: "uhd",
      title: "UHD",
      analysis_profile: "x265-uhd",
      crf: null,
      analysis: { default_rate_control: "bitrate", workflow: "uhd" },
    };
    const legacy = { ...job, id: "old", title: "Old job", analysis: {} };
    const jobs = [job, uhd, legacy];
    await page.route("**/api/**", async (route) => {
      const r = route.request(),
        path = new URL(r.url()).pathname;
      let body = [];
      if (path.endsWith("/events") || path.endsWith("/agent-events"))
        return route.fulfill({
          contentType: "text/event-stream",
          body: ": fixture\n\n",
        });
      if (path === "/api/system/settings") {
        if (r.method() === "PATCH") {
          const patch = r.postDataJSON();
          patches.push(patch);
          settings = { ...settings, ...patch };
        }
        body = settings;
      }
      if (path === "/api/config")
        body = {
          profiles: {
            "x265-live": profile,
            "x265-uhd": { ...profile, workflow: "uhd" },
          },
          screenshots: {},
          stages: [],
        };
      if (path === "/api/queue")
        body = {
          running: [],
          queued: [],
          paused: false,
          max_encoding_tasks: 1,
          max_other_tasks: 3,
        };
      if (path === "/api/jobs") body = jobs;
      for (const j of jobs) {
        if (path === "/api/jobs/" + j.id) body = j;
        if (
          path === "/api/jobs/" + j.id + "/encode-selection" ||
          path === "/api/jobs/" + j.id + "/uhd-encode-selection"
        ) {
          const selection = r.postDataJSON();
          selections.push(selection);
          j.encode_config = {
            data: { ...selection, profile_snapshot: profile },
          };
          j.state = "ENCODING";
          body = j;
        }
      }
      return route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(body),
      });
    });
    await page.goto(base + "/system");
    await page
      .getByLabel("Default Bitrate Control Method")
      .selectOption("bitrate");
    await page.getByLabel("Encoding Bitrate Unit").selectOption("Kbps");
    await page.waitForFunction(() =>
      [...document.querySelectorAll("select")].some(
        (s) => !s.disabled && s.value === "Kbps",
      ),
    );
    assert.deepEqual(patches, [
      { default_rate_control: "bitrate" },
      { encoding_bitrate_unit: "Kbps" },
    ]);
    assert.equal(settings.generate_artifact_archives, true);
    await page.goto(base + "/jobs/old/crf");
    assert.equal(
      await page.getByLabel("Rate control", { exact: true }).inputValue(),
      "crf",
      "No retroactive change for legacy jobs",
    );
    await page.goto(base + "/jobs/sdr/crf");
    assert.equal(
      await page.getByLabel("Rate control", { exact: true }).inputValue(),
      "bitrate",
    );
    await page
      .getByLabel("Video bitrate (Mbps)", { exact: true })
      .fill("8.001");
    await page
      .getByRole("button", { name: "Pin bitrate", exact: true })
      .click();
    await page.getByRole("button", { name: "Use bitrate for 2-pass" }).click();
    const input = page.getByLabel("Target video bitrate (Kbps)", {
      exact: true,
    });
    assert.equal(await input.inputValue(), "8001");
    assert.deepEqual(selections, []);
    await page
      .getByRole("button", { name: "Confirm & add to queue →" })
      .click();
    await page.getByText(/^target saved$/i).waitFor();
    assert.deepEqual(selections[0], {
      codec: "x265",
      profile: "x265-live",
      rate_control: "bitrate",
      bitrate_kbps: 8001,
    });
    await page.goto(base + "/jobs/uhd/crf");
    assert.equal(
      await page.getByRole("combobox", { name: /Rate control/ }).inputValue(),
      "bitrate",
    );
    const target = page.getByLabel("UHD encoding target");
    await target.waitFor();
    await page.waitForFunction(
      () =>
        document.querySelector('[aria-label="UHD encoding target"]')?.step ===
        "1",
    );
    assert.equal(await target.inputValue(), "");
    await page.getByLabel("UHD encoder preset").selectOption("slow");
    await target.fill("1000000");
    await page
      .getByRole("button", { name: "Confirm UHD settings & queue encode" })
      .click();
    await page
      .getByText("Encoding settings saved.", { exact: false })
      .waitFor();
    assert.deepEqual(selections[1], {
      preset: "slow",
      tune: null,
      extra_options: "",
      rate_control: "bitrate",
      bitrate_kbps: 1000000,
      dolby_vision_policy: "preserve",
    });
    assert.deepEqual(errors, []);
    console.log(
      "PASS: partial preference saves, legacy/default method, no auto-submit, curve transfer, exact SDR and UHD payloads",
    );
  } finally {
    await browser.close();
    try {
      process.kill(-server.pid, "SIGTERM");
    } catch {}
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
