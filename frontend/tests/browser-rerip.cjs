// Disposable UI fixtures only; no production API, metadata provider or media.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { launchBrowser } = require("./browser-engine.cjs");

(async () => {
  const base = "http://127.0.0.1:4187";
  const server = spawn("npm", ["run", "preview", "--", "--host", "127.0.0.1", "--port", "4187", "--strictPort"], { stdio: "pipe", detached: true });
  let browser;
  try {
    browser = await launchBrowser({ headless: true, args: ["--no-sandbox"] });
    for (let n = 0; n < 100; n++) {
      try { if ((await fetch(base)).ok) break; } catch {}
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    const profiles = { "x264-live": { codec: "x264" }, "x265-live": { codec: "x265" }, "x265-uhd": { codec: "x265", workflow: "uhd" } };
    const creates = [], previews = [], errors = [];
    let imdbCalls = 0, releaseStale, staleReceived;
    const staleStarted = new Promise((resolve) => { staleReceived = resolve; });
    const page = await browser.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/api/**", async (route) => {
      const request = route.request(), path = new URL(request.url()).pathname;
      let body = [];
      if (path.endsWith("/events") || path.endsWith("/agent-events")) return route.fulfill({ contentType: "text/event-stream", body: ": fixture\n\n" });
      if (path === "/api/config") body = { profiles, screenshots: { count: 7, representative: 4, encode_challenging: 3, min_spacing_seconds: 30, policy: "Fixture" }, stages: [] };
      if (path === "/api/system/settings") body = { generate_artifact_archives: false, default_rate_control: "crf", encoding_bitrate_unit: "Mbps", default_profile_x264_1080p: "x264-live", default_profile_x265_1080p: "x265-live", default_profile_x265_uhd: "x265-uhd" };
      if (path === "/api/sources") body = [{ path: "Fixture.mkv", size: 100 }];
      if (path === "/api/queue") body = { running: [], queued: [], paused: false, max_encoding_tasks: 1, max_other_tasks: 3 };
      if (path === "/api/system/cpu") body = { available: false };
      if (path === "/api/metadata/release-names") {
        const value = request.postDataJSON(); previews.push(value);
        // Deliberately delay an old unmarked title response across a checkbox change.
        if (value.title === "Stale" && !value.rerip) {
          await new Promise((resolve) => { releaseStale = resolve; staleReceived(); });
        }
        body = { filenames: Object.fromEntries(value.codecs.map((codec) => [codec, `${value.title.replaceAll(" ", ".")}.${value.year}.${value.rerip ? "RERIP." : ""}${value.resolution_class}.BluRay.${codec}${codec === "x265" ? ".10bit" : ""}-WiKi.mkv`])) };
      }
      if (path === "/api/metadata/imdb") {
        imdbCalls++;
        body = { imdb_id: "tt0133093", title: "1917", year: 2019, url: "https://www.imdb.com/title/tt0133093/", title_options: [{ title: "1917", filenames: {} }, { title: "Alternate Movie", filenames: {} }] };
      }
      if ((path === "/api/jobs" || path === "/api/jobs/pair") && request.method() === "POST") {
        creates.push({ path, ...request.postDataJSON() });
        return route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "Fixture captured request" }) });
      }
      return route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto(base + "/new");
    const rerip = page.getByRole("checkbox", { name: "ReRIP", exact: true });
    const submit = page.getByRole("button", { name: "Create job & analyze →", exact: true });
    const codes = page.locator(".movie-preview code");
    assert.equal(await rerip.isChecked(), false);
    await page.getByRole("button", { name: /Fixture.mkv/ }).click();
    await page.getByLabel("Release year", { exact: true }).fill("2026");
    await codes.filter({ hasText: "Fixture.2026.1080p.BluRay.x265" }).waitFor();
    await submit.click();
    await page.getByText("Fixture captured request", { exact: true }).waitFor();
    assert.equal(creates.at(-1).rerip, false);
    await rerip.check();
    await codes.filter({ hasText: "Fixture.2026.RERIP.1080p.BluRay.x265" }).waitFor();
    assert.equal(await codes.count(), 2);
    await Promise.all([
      page.waitForResponse((response) => response.url().endsWith("/api/jobs/pair") && response.request().method() === "POST"),
      submit.click(),
    ]);
    assert.equal(creates.at(-1).rerip, true);
    assert.equal(creates.at(-1).path, "/api/jobs/pair");
    await page.getByRole("combobox", { name: "Encoding category", exact: true }).selectOption("x265_uhd");
    await codes.filter({ hasText: "Fixture.2026.RERIP.2160p.BluRay.x265" }).waitFor();
    assert.equal(await codes.count(), 1);
    await rerip.uncheck();
    await codes.filter({ hasText: "Fixture.2026.2160p.BluRay.x265" }).waitFor();
    await page.getByLabel("Movie title", { exact: true }).fill("Stale");
    await staleStarted;
    await rerip.check();
    await codes.filter({ hasText: "Stale.2026.RERIP.2160p" }).waitFor();
    releaseStale();
    await page.waitForTimeout(300);
    assert.ok((await codes.innerText()).includes(".RERIP."));
    await page.getByLabel("IMDb ID or URL", { exact: true }).fill("tt0133093");
    await page.getByRole("button", { name: "Look up IMDb", exact: true }).click();
    await codes.filter({ hasText: "1917.2019.RERIP.2160p" }).waitFor();
    await page.getByRole("combobox", { name: "Movie title", exact: true }).selectOption("Alternate Movie");
    await codes.filter({ hasText: "Alternate.Movie.2019.RERIP.2160p" }).waitFor();
    await page.locator('aside [data-preference="language"]').selectOption("zh-CN");
    await page.getByText("在此新发布的年份后添加 RERIP 标记，不改变编码设置。", { exact: true }).waitFor();
    assert.equal(await rerip.isChecked(), true);
    assert.equal(imdbCalls, 1);
    assert.ok(previews.some((value) => value.rerip && value.codecs.length === 2));
    assert.ok(previews.some((value) => value.rerip && value.resolution_class === "2160p"));
    await page.reload();
    assert.equal(await rerip.isChecked(), false);
    assert.deepEqual(errors, []);
    console.log("PASS: ReRIP default/toggle, paired payload, manual/IMDb/UHD preview, stale response, Chinese label and fresh-job reset");
  } finally {
    if (browser) await browser.close();
    try { process.kill(-server.pid, "SIGTERM"); } catch {}
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
