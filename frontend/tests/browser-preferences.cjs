// Theme/language integration checks use disposable fixtures, never a real API.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdirSync, writeFileSync } = require('node:fs');
const { launchBrowser } = require('./browser-engine.cjs');

(async () => {
  const base = 'http://127.0.0.1:4214';
  const output = process.env.UI_SCREENSHOT_DIR || '/tmp/bdrip-preferences';
  mkdirSync(output, { recursive: true });
  const server = spawn(process.execPath, ['node_modules/vite/bin/vite.js', 'preview', '--host', '127.0.0.1', '--port', '4214', '--strictPort', ...(process.env.UI_TEST_DIST ? ['--outDir', process.env.UI_TEST_DIST] : [])], { stdio: 'pipe', detached: true });
  const browser = await launchBrowser({ headless: true, args: ['--no-sandbox'] });
  const profile = { codec: 'x265', encoder: 'x265_10bit', bit_depth: 10, preset: 'slower', crf_min: 0, crf_max: 51 };
  const policy = { strategy: 'local', decoder: 'cpu', count: 7, representative: 4, encode_challenging: 3, min_spacing_seconds: 30, best_count: 30 };
  const details = { chinese_name: '原片中文名', source: 'Source.2026.BluRay', extra_description: 'Keep original release text', movie_description: '[b]Source[/b]\n原始影片描述', tracker: 'https://tracker.example/announce', upload_screenshots: false };
  let job = { id: 'source', title: 'Source', year: 2026, source_path: 'Source.2026.mkv', source_size: 31e9, source_mtime_ns: '1', analysis_profile: 'x265-live', state: 'WAITING_FOR_ENCODE_SELECTION', analysis: { video: { codec: 'hevc', bit_depth: 10, width: 1920, height: 1080, fps: '24/1', duration: 7200 }, crop: { top: 0, bottom: 0, left: 0, right: 0 }, release_details: details }, tasks: [], tracks: [{ track_id: 1, kind: 'audio', info: { source_order: 1, extractable: true, language: 'en', name: 'Default Original Audio', codec: 'DTS-HD MA', default: true, forced: false, hearing_impaired: false, visual_impaired: false, commentary: false } }, { track_id: 2, kind: 'subtitles', info: { source_order: 2, extractable: true, language: 'en', name: 'English PGS', codec: 'PGS', default: true, forced: false, hearing_impaired: false, visual_impaired: false, commentary: false } }], artifacts: [], validation: {}, screenshot_policy: policy, track_analysis_complete: true, tracks_editable: true, original_languages: [{ code: 'en', name: 'English' }], crf: { data: { profile_snapshot: profile, samples: [{ crf: 13, bitrate_kbps: 18000, average_qp: 18 }, { crf: 20, bitrate_kbps: 7000, average_qp: 26 }] } } };
  const mutations = [];
  const errors = [];
  const report = [];
  let activePage;
  const promptText = 'Keep this original instruction.\n保留原始提示词。';
  const queue = { paused: false, running: [], queued: [], capacity: 8, max_encoding_tasks: 1, max_crf_tasks: 1, max_other_tasks: 3, effective_encoding_limit: 1, effective_crf_limit: 1, effective_other_limit: 3, running_encoding_tasks: 0, running_crf_tasks: 0, running_other_tasks: 0 };
  async function fixture(context, { authenticated = true, storageBlocked = false } = {}) {
    await context.addInitScript(({ storageBlocked }) => {
      window.EventSource = class extends EventTarget { close() {} };
      if (storageBlocked) Object.defineProperty(window, 'localStorage', { configurable: true, get() { throw new DOMException('Blocked', 'SecurityError'); } });
    }, { storageBlocked });
    await context.route('**/api/**', async route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (!authenticated) return route.fulfill({ status: 401, contentType: 'application/json', body: '{"detail":"Authentication required"}' });
      if (request.method() !== 'GET') {
        assert.equal(path, '/api/jobs/source/release');
        assert.equal(request.method(), 'PATCH');
        const body = request.postDataJSON();
        mutations.push(body);
        job = { ...job, analysis: { ...job.analysis, release_details: { ...body } } };
        return route.fulfill({ contentType: 'application/json', body: JSON.stringify(job) });
      }
      let body = [];
      if (path === '/api/config') body = { profiles: { 'x265-live': profile, 'x264-live': { ...profile, codec: 'x264', encoder: 'x264', bit_depth: 8 } }, screenshots: policy, stages: ['NEW', 'ANALYZING_SOURCE', 'WAITING_FOR_ENCODE_SELECTION', 'ENCODING', 'COMPLETE'] };
      else if (path === '/api/jobs') body = [job];
      else if (path === '/api/jobs/source') body = job;
      else if (path === '/api/sources') body = [{ path: job.source_path, size: job.source_size }];
      else if (path === '/api/queue') body = queue;
      else if (path === '/api/system/cpu') body = { available: false, percent: null, cores: [], logical_cores: 0 };
      else if (path === '/api/system/settings') body = { generate_artifact_archives: false };
      else if (path === '/api/incoming') body = { path: '', entries: [] };
      else if (path === '/api/agent/history') body = { events: [], cursor: 0, has_more: false };
      else if (path === '/api/agent/prompts') body = [{ key: 'subtitle_cleanup', title: 'Subtitle cleanup & repair', description: 'Repair uploaded and downloaded subtitle text, remove ads, and normalize language and terminology.', text: promptText, default_text: promptText, revision: 0, customized: false }];
      else if (path.endsWith('/screenshots')) body = { candidates: 0, shortlisted: 0, recommended: 0, final: 0, items: [] };
      await route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
    });
    context.on('page', page => page.on('pageerror', error => errors.push(error.message)));
  }
  const pref = (scope, key) => scope.locator(`[data-preference="${key}"]`);
  async function layout(page, label) {
    await page.evaluate(() => document.fonts.ready);
    const geometry = await page.evaluate(() => ({ width: document.documentElement.scrollWidth, viewport: innerWidth, clipped: [...document.querySelectorAll('main input:not([type="checkbox"]):not([type="radio"]):not([type="range"]),main select,main textarea')].filter(el => { const r = el.getBoundingClientRect(); return r.width && r.height && (r.left < 0 || r.right > innerWidth + 1); }).map(el => el.outerHTML.slice(0, 100)) }));
    report.push({ label, ...geometry });
    assert.ok(geometry.width <= geometry.viewport, `${label}: horizontal overflow`);
    assert.deepEqual(geometry.clipped, [], `${label}: clipped form controls`);
  }
  try {
    for (let i = 0; i < 100; i++) { try { if ((await fetch(base)).ok) break; } catch {} await new Promise(resolve => setTimeout(resolve, 100)); }
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'en-US', colorScheme: 'light' });
    await fixture(context);
    const page = await context.newPage();
    activePage = page;
    await page.goto(base);
    await page.getByRole('heading', { name: 'Movie library', exact: true }).waitFor();
    await pref(page.locator('aside'), 'language').selectOption('zh-CN');
    await page.getByRole('heading', { name: '影片媒体库', exact: true }).waitFor();
    assert.equal(await page.locator('html').getAttribute('lang'), 'zh-CN');
    assert.ok((await page.locator('.library-film h3').innerText()).includes('Source'));
    await pref(page.locator('aside'), 'theme').selectOption('dark');
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
    await page.reload();
    await page.getByRole('heading', { name: '影片媒体库', exact: true }).waitFor();
    assert.equal(await pref(page.locator('aside'), 'theme').inputValue(), 'dark');
    const other = await context.newPage();
    await other.goto(base);
    await other.locator('main h1').waitFor();
    await pref(page.locator('aside'), 'language').selectOption('en');
    await other.getByRole('heading', { name: 'Movie library', exact: true }).waitFor();
    await other.close();

    // Switching preferences must not remount editors or change stored content.
    await page.goto(base + '/new');
    await page.getByRole('textbox', { name: 'Movie title', exact: true }).fill('Keep My Unsaved Movie Title');
    await pref(page.locator('aside'), 'language').selectOption('zh-CN');
    assert.equal(await page.getByRole('textbox', { name: '影片名称', exact: true }).inputValue(), 'Keep My Unsaved Movie Title');
    await pref(page.locator('aside'), 'theme').selectOption('light');
    assert.equal(await page.getByRole('textbox', { name: '影片名称', exact: true }).inputValue(), 'Keep My Unsaved Movie Title');
    await page.goto(base + '/agent/prompts');
    await page.locator('#agent-prompt-text').fill(promptText + '\nUnsaved addition');
    await pref(page.locator('aside'), 'language').selectOption('en');
    assert.equal(await page.locator('#agent-prompt-text').inputValue(), promptText + '\nUnsaved addition');
    await page.goto(base + '/jobs/source/release');
    const draft = 'Edited release text: Source / Default / 完整保留';
    await page.getByRole('textbox', { name: 'Extra description (optional)', exact: true }).fill(draft);
    await pref(page.locator('aside'), 'language').selectOption('zh-CN');
    assert.equal(await page.getByRole('textbox', { name: '附加说明（可选）', exact: true }).inputValue(), draft);
    await page.getByRole('button', { name: '保存信息', exact: true }).click();
    await page.getByText('发布信息已保存。', { exact: true }).waitFor();
    assert.equal(mutations.length, 1);
    assert.deepEqual(mutations[0], { ...details, poster_url: '', extra_description: draft, shared_revision: 0 });
    assert.equal(await page.locator('main h1').innerText(), 'Source');

    const routes = ['/', '/new', '/incoming', '/queue', '/agent', '/agent/prompts', '/system', ...['', 'tracks', 'crf', 'encode', 'screenshots', 'release', 'artifacts'].map(tab => '/jobs/source/' + tab)];
    for (const language of ['en', 'zh-CN']) for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width: 1440, height: 1000 });
      await pref(page.locator('aside'), 'language').selectOption(language);
      await pref(page.locator('aside'), 'theme').selectOption(theme);
      for (const width of [1440, 390]) {
        await page.setViewportSize({ width, height: 1000 });
        for (const route of routes) {
          await page.goto(base + route);
          await page.locator('main h1').waitFor();
          if (route.endsWith('/tracks')) await page.locator('[aria-controls="track-details-1"]').click();
          if (route.endsWith('/artifacts')) await page.getByRole('dialog').waitFor();
          await layout(page, `${language}/${theme}/${width}${route}`);
          if (route === '/' || (route.endsWith('/crf') && width === 1440)) await page.screenshot({ path: `${output}/${language}-${theme}-${width}-${route === '/' ? 'library' : 'crf'}.png`, fullPage: true });
          if (await page.locator('dialog[open]').count()) await page.locator('dialog').getByRole('button', { name: language === 'en' ? 'Close' : '关闭', exact: true }).click();
        }
      }
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(base);
    await page.getByRole('button', { name: '打开导航', exact: true }).click();
    await pref(page.locator('aside'), 'theme').selectOption('system');
    await page.emulateMedia({ colorScheme: 'light' });
    const light = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--surface').trim());
    await page.emulateMedia({ colorScheme: 'dark' });
    const dark = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--surface').trim());
    assert.notEqual(light, dark);
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.app-sidebar').isVisible(), false);
    await context.close();

    // Preferences also work before sign-in and when persistent storage is blocked.
    for (const storageBlocked of [false, true]) {
      const loginContext = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'en-US' });
      await fixture(loginContext, { authenticated: false, storageBlocked });
      const login = await loginContext.newPage();
      await login.goto(base);
      await login.getByRole('heading', { name: 'Your encoding workspace.', exact: true }).waitFor();
      await login.locator('input[type="password"]').fill('keep-token');
      await pref(login.locator('.login'), 'language').selectOption('zh-CN');
      await login.getByRole('heading', { name: '你的编码工作区。', exact: true }).waitFor();
      await pref(login.locator('.login'), 'theme').selectOption('dark');
      assert.equal(await login.locator('input[type="password"]').inputValue(), 'keep-token');
      assert.equal(await login.evaluate(() => getComputedStyle(document.documentElement).colorScheme), 'dark');
      await layout(login, `login/blocked-storage=${storageBlocked}`);
      await loginContext.close();
    }
    assert.deepEqual(errors, []);
    assert.equal(mutations.length, 1, 'Language/theme changes must never mutate server state');
    console.log(`PASS: ${report.length} language/theme/route/device checks; persistent and cross-tab preferences; OS theme changes; unsaved form/prompt preservation; unchanged release payload; login and blocked storage.`);
  } catch (error) {
    if (activePage && !activePage.isClosed()) {
      await activePage.screenshot({ path: output + '/failure.png', fullPage: true }).catch(() => {});
      writeFileSync(output + '/failure.txt', await activePage.locator('body').innerText().catch(() => 'Page unavailable'));
    }
    throw error;
  } finally {
    writeFileSync(output + '/report.json', JSON.stringify({ report, errors, mutations }, null, 2));
    await browser.close();
    try { process.kill(-server.pid, 'SIGTERM'); } catch {}
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
