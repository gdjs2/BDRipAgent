// Exercise the composed workspaces against disposable data; never mutate real jobs.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdirSync } = require('node:fs');
const { launchBrowser } = require('./browser-engine.cjs');

(async () => {
  const base = 'http://127.0.0.1:4216';
  const output = process.env.UI_SCREENSHOT_DIR || '/tmp/bdrip-workspace';
  mkdirSync(output, { recursive: true });
  const server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', 'preview', '--host', '127.0.0.1', '--port', '4216', '--strictPort', ...(process.env.UI_TEST_DIST ? ['--outDir', process.env.UI_TEST_DIST] : [])], { stdio: 'pipe', detached: true });
  let browser;
  const profile = { codec: 'x265', encoder: 'x265_10bit', preset: 'slower', bit_depth: 10, crf_min: 0, crf_max: 51 };
  const task = { id: 'encode', type: 'encode', status: 'RUNNING', stage: 'ENCODING', attempt: 1, progress: 42, progress_detail: { fps: 24, eta_seconds: 2400, internal_diagnostic: 'Keep in Activity' }, created_at: '2026-11-30T00:00:00Z' };
  const track = id => ({ track_id: id, kind: id === 1 ? 'audio' : 'subtitles', info: { extractable: true, source_order: id, language: 'en', name: `Original track ${id}`, codec: id === 1 ? 'DTS-HD MA' : 'PGS', default: true, forced: false, hearing_impaired: false, visual_impaired: false, commentary: false } });
  let job = { id: 'movie', title: 'The Night Train', year: 2026, source_path: 'The.Night.Train.mkv', source_size: 2e10, source_mtime_ns: '1', analysis_profile: 'x265-live', state: 'ENCODING', analysis: { video: { codec: 'hevc', bit_depth: 10, width: 1920, height: 1080, duration: 7200, fps: '24/1' }, release_details: { chinese_name: '夜行列车', source: 'Original Blu-ray', tracker: 'https://tracker.example/announce', extra_description: '', movie_description: '[b]Keep original content[/b]', upload_screenshots: false } }, validation: {}, tasks: [task], tracks: [track(1), track(2)], track_analysis_complete: true, tracks_editable: true, original_languages: [{ code: 'en', name: 'English' }], screenshot_policy: { strategy: 'local', best_count: 30, min_spacing_seconds: 30 }, artifacts: [1,2,3].map(id => ({ id: `image${id}`, path: `frame${id}.png`, artifact_type: 'SCREENSHOT_CANDIDATE', size: 1000 })), crf: { data: { profile_snapshot: profile, samples: [{ crf: 13, bitrate_kbps: 18000, average_qp: 18 }, { crf: 20, bitrate_kbps: 7000, average_qp: 26 }] } } };
  const shots = [1,2,3].map(id => ({ id: `shot${id}`, candidate_id: id, shortlisted: true, selected: false, reservation: id === 3 ? { codec: 'x264', frame_number: 72000, spacing_seconds: 30, job_id: 'other' } : null, info: { source_frame_number: id * 24000, source_pts_seconds: id * 1000, timeline_seconds: id * 1000, path: `frame${id}.png`, thumbnail: `frame${id}.png`, reason: `Scene ${id} · original evidence`, recommendation_rank: id, b_frames_verified: true, review_comparisons: { src: `frame${id}.png`, encode: `frame${id}.png` } } }));
  const mutations = [], errors = [];
  try {
    browser = await launchBrowser({ headless: true });
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'en-US' });
    await context.addInitScript(() => { window.EventSource = class extends EventTarget { close() {} }; localStorage.setItem('bdrip.ui.language', 'en'); });
    await context.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      if (request.method() !== 'GET') { mutations.push({ path, body: request.postDataJSON() }); return route.fulfill({ json: job }); }
      if (/\/artifacts\/image/.test(path)) return route.fulfill({ contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="540"><rect width="960" height="540" fill="#243348"/><circle cx="650" cy="160" r="90" fill="#d8bc80"/><path d="M0 500L300 200L600 540" fill="#516e6c"/></svg>' });
      let body = [];
      if (path === '/api/config') body = { profiles: { 'x265-live': profile }, screenshots: job.screenshot_policy, stages: ['NEW','ENCODING','COMPLETE'] };
      else if (path === '/api/jobs') body = [job, { ...job, id: 'other', analysis_profile: 'x264-live' }];
      else if (path === '/api/jobs/movie') body = job;
      else if (path.endsWith('/screenshots')) body = { candidates: 3, shortlisted: 3, recommended: 3, final: 0, items: shots };
      else if (path.endsWith('/encoder-info')) body = { filename: 'encoder.txt', text: 'Original encoder output' };
      else if (path === '/api/system/cpu') body = { available: false, cores: [] };
      else if (path === '/api/queue') body = { paused: false, running: [], queued: [], capacity: 5, max_encoding_tasks: 1, max_crf_tasks: 1, max_other_tasks: 3, effective_encoding_limit: 1, effective_crf_limit: 1, effective_other_limit: 3, running_encoding_tasks: 0, running_crf_tasks: 0, running_other_tasks: 0 };
      else if (path.endsWith('/logs')) body = { text: 'Original log content' };
      await route.fulfill({ json: body });
    });
    const page = await context.newPage();
    page.on('pageerror', error => errors.push(error.message));
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base)).ok) break; } catch {} await new Promise(resolve => setTimeout(resolve, 100)); }
    await page.goto(base);
    await page.locator('.library-film').waitFor();
    assert.equal(await page.locator('.library-film').count(), 1, 'One movie row holds both encoding variants');
    await page.getByLabel('Encoding variant').selectOption('other');
    assert.equal(await page.getByRole('link', { name: 'Open workspace' }).getAttribute('href'), '/jobs/other');

    await page.goto(base + '/jobs/movie/video');
    await page.getByRole('button', { name: 'Progress & quality', exact: true }).waitFor();
    assert.equal(await page.getByRole('button', { name: 'Progress & quality', exact: true }).getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('.tabs a').count(), 5);
    assert.equal(await page.locator('.task-card').filter({ visible: true }).getByText('Keep in Activity').count(), 0);
    await page.getByRole('button', { name: 'Calibration & target', exact: true }).click();
    await page.getByRole('heading', { name: 'Find your encoding target' }).waitFor();
    await page.getByRole('button', { name: 'Activity', exact: true }).click();
    await page.getByRole('dialog').waitFor();
    await page.locator('.activity-attempt summary').click();
    await page.getByText(/Keep in Activity/).waitFor();
    await page.keyboard.press('Escape');
    await page.getByRole('dialog').waitFor({ state: 'hidden' });
    assert.equal(await page.getByRole('button', { name: 'Activity', exact: true }).evaluate(element => element === document.activeElement), true, 'Closing a utility restores keyboard focus');
    assert.equal(await page.getByRole('button', { name: 'Calibration & target', exact: true }).getAttribute('aria-pressed'), 'true', 'Opening utilities keeps the work view');

    await page.goto(base + '/jobs/movie/tracks');
    await page.locator('[aria-controls="track-details-1"]').click();
    await page.locator('#track-name-1').fill('Unsaved original name');
    await page.getByRole('button', { name: 'Files', exact: true }).click();
    await page.getByRole('dialog').waitFor();
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#track-name-1').inputValue(), 'Unsaved original name');
    await page.locator('[aria-controls="track-details-2"]').click();
    assert.equal(await page.locator('.track-details').count(), 1, 'Only the selected track occupies the inspector');
    await page.locator('[aria-controls="track-details-1"]').click();
    assert.equal(await page.locator('#track-name-1').inputValue(), 'Unsaved original name');
    await page.screenshot({ path: output + '/workspace-tracks-desktop.png', fullPage: true });

    job = { ...job, state: 'WAITING_FOR_SCREENSHOT_SELECTION', tasks: [{ ...task, status: 'SUCCEEDED', progress: 100 }] };
    await page.goto(base + '/jobs/movie/review');
    await page.locator('.review-filmstrip .shot-card img').first().waitFor();
    await page.getByRole('group', { name: 'Screenshot views' }).getByRole('button', { name: /^Best/ }).click();
    await page.getByLabel('Choose candidate 1', { exact: true }).check();
    assert.equal(await page.getByLabel('Choose candidate 3', { exact: true }).isDisabled(), true, 'Cross-encode frame reservations remain enforced');
    assert.equal(await page.locator('.review-viewer').count(), 0, 'Inspection does not consume space below the candidate picker');
    const reservation = page.locator('.review-tile .shot-reservation');
    assert.match(await reservation.innerText(), /Reserved by x264/);
    assert.match(await reservation.innerText(), /72000.*30s minimum spacing/);
    assert.equal(await page.getByLabel('Choose candidate 3', { exact: true }).getAttribute('aria-describedby'), await reservation.getAttribute('id'));

    const inspect = page.getByRole('button', { name: 'Inspect candidate 2', exact: true });
    await inspect.click();
    const quickLook = page.getByRole('dialog', { name: 'Screenshot comparison', exact: true });
    await quickLook.getByRole('heading', { name: /Candidate #2.*Frame 48000/ }).waitFor();
    await page.screenshot({ path: output + '/workspace-review-quick-look-desktop.png', fullPage: true });
    await page.keyboard.press('Escape');
    await quickLook.waitFor({ state: 'hidden' });
    assert.equal(await inspect.evaluate(element => element === document.activeElement), true, 'Closing inspection returns focus to its image');
    await page.getByRole('group', { name: 'Candidate layout', exact: true }).getByRole('button', { name: 'Overview', exact: true }).click();
    assert.equal(await page.getByLabel('Choose candidate 1', { exact: true }).isChecked(), true);
    await page.screenshot({ path: output + '/workspace-review-desktop.png', fullPage: true });

    await page.goto(base + '/jobs/movie/release');
    const draft = '[b]Unsaved user content / 保留原文[/b]';
    await page.getByLabel('PT-Gen description (BBCode, optional)', { exact: true }).fill(draft);
    assert.equal(await page.locator('.release-draft-preview textarea').inputValue(), draft);
    await page.waitForResponse(response => response.url().endsWith('/api/jobs/movie'), { timeout: 10000 });
    assert.equal(await page.getByLabel('PT-Gen description (BBCode, optional)', { exact: true }).inputValue(), draft, 'Polling preserves edited content');
    await page.screenshot({ path: output + '/workspace-release-desktop.png', fullPage: true });

    for (const [legacy, target] of [['crf','video'], ['encode','video'], ['screenshots','review'], ['artifacts','']]) {
      await page.goto(base + '/jobs/movie/' + legacy);
      await page.waitForURL(url => url.pathname === '/jobs/movie' + (target ? '/' + target : ''));
      if (legacy === 'artifacts') { await page.getByRole('dialog').waitFor(); await page.keyboard.press('Escape'); }
    }
    for (const width of [1440, 834, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      for (const tab of ['', 'video', 'tracks', 'review', 'release']) {
        await page.goto(base + '/jobs/movie/' + tab);
        await page.locator('main h1').waitFor();
        if (tab === 'tracks') await page.locator('[aria-controls="track-details-1"]').click();
        await page.evaluate(() => document.fonts.ready);
        const geometry = await page.evaluate(() => ({ width: document.documentElement.scrollWidth, viewport: innerWidth }));
        assert.ok(geometry.width <= geometry.viewport, `${width}/${tab} overflow: ${JSON.stringify(geometry)}`);
        if (width === 390) await page.screenshot({ path: `${output}/workspace-${tab || 'overview'}-mobile.png`, fullPage: true });
      }
    }
    assert.deepEqual(mutations, [], 'Inspection, curation drafts and navigation must not send job mutations');
    assert.deepEqual(errors, []);
    console.log('PASS: grouped variants; five-tab workspace; focused video; utility/draft preservation; track inspector; Quick Look, overview and reserved screenshot choices; live release preview; polling; legacy links; 20 populated responsive layouts.');
  } finally {
    await browser?.close();
    try { process.kill(-server.pid, 'SIGTERM'); } catch {}
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
