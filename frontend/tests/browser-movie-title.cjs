// Disposable API fixtures only: never sends actions to a running encoder.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {launchBrowser} = require('./browser-engine.cjs');

(async () => {
  const base = 'http://127.0.0.1:4199';
  const server = spawn('npm', ['run', 'preview', '--', '--host', '127.0.0.1', '--port', '4199', '--strictPort', ...(process.env.UI_TEST_DIST ? ['--outDir', process.env.UI_TEST_DIST] : [])], {stdio: 'pipe', detached: true});
  const browser = await launchBrowser({headless: true, args: ['--no-sandbox']});
  try {
    for (let i = 0; i < 100; i++) {try {if ((await fetch(base)).ok) break;} catch {} await new Promise(resolve => setTimeout(resolve, 100));}
    const original = 'Le Fabuleux Destin d’Amélie Poulain', alternative = 'Amélie';
    const waiting = 'Title saved for all variants. Waiting for active tasks and required confirmations before rebuilding final files. You can choose another title; the latest selection will be used.';
    const applying = 'Updating final muxes, screenshots and release files. You can choose another title; the latest selection will be used.';
    const encode = {id: 'encoding', type: 'encode', status: 'RUNNING', stage: 'ENCODING', attempt: 1, progress: 48, created_at: '2026-12-02T00:00:00Z', progress_detail: {fps: 15}};
    const release = {id: 'release', type: 'generate_release', status: 'RUNNING', stage: 'GENERATING_RELEASE', attempt: 1, progress: 22, created_at: '2026-12-02T00:00:00Z', progress_detail: {}};
    const common = {title: original, release_name: 'Le.Fabuleux.Destin.2001.x265.mkv', year: 2001, imdb_id: 'tt0211915', imdb_metadata: {title: original, title_options: [{title: original}, {title: alternative}, {title: alternative}]}, title_selection: {available: true, reason: null, selected_title: original, pending: false, error: null, phase: null, variant_count: 2, affected_variant_ids: ['movie', 'sibling']}, source_path: 'Movie.mkv', source_size: 123456, source_mtime_ns: '1000', analysis: {}, tracks: [], artifacts: [], validation: {}, screenshot_policy: {}};
    const jobs = {
      movie: {...common, id: 'movie', state: 'ENCODING', analysis_profile: 'x265-live', tasks: [encode]},
      sibling: {...common, id: 'sibling', state: 'GENERATING_RELEASE', analysis_profile: 'x264-live', tasks: [release]},
    };
    const setSelection = (title, phase = 'pending', error = null) => {
      for (const item of Object.values(jobs)) {
        item.title = title;
        item.title_selection = {...item.title_selection, selected_title: title, pending: phase !== 'applied', phase, error, needs_sync: false};
      }
    };
    let mutationGate, delayNext = true, rejectNext = false, libraryReads = 0, queueReads = 0;
    const detailReads = {movie: 0, sibling: 0}, mutations = [];
    const page = await browser.newPage({viewport: {width: 1280, height: 1000}}), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {window.EventSource = class extends EventTarget {constructor() {super(); window.__jobEvents = this;} close() {}};});
    await page.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      let body = [], status = 200;
      if (request.method() !== 'GET') mutations.push({path, method: request.method(), body: request.postDataJSON()});
      if (path === '/api/config') body = {profiles: {'x265-live': {codec: 'x265'}, 'x264-live': {codec: 'x264'}}, screenshots: {}, stages: []};
      else if (path === '/api/queue') {queueReads++; body = {paused: false, running: [], queued: [], max_encoding_tasks: 1, max_other_tasks: 3};}
      else if (path === '/api/jobs') {libraryReads++; body = Object.values(jobs);}
      else if (path.match(/^\/api\/jobs\/(movie|sibling)$/)) {const id = path.split('/').at(-1); detailReads[id]++; body = jobs[id];}
      else if (path.match(/^\/api\/jobs\/(movie|sibling)\/title$/)) {
        if (rejectNext) {rejectNext = false; status = 409; body = {detail: 'Fixture title save failed'};}
        else {
          if (delayNext) {delayNext = false; await new Promise(resolve => {mutationGate = resolve;});}
          const requested = request.postDataJSON().title;
          const retry = jobs.movie.title_selection.error && requested === jobs.movie.title;
          setSelection(requested, retry ? 'applying' : 'pending');
          body = jobs[path.split('/')[3]];
        }
      }
      return route.fulfill({status, contentType: 'application/json', body: JSON.stringify(body)});
    });
    const refresh = () => page.evaluate(() => window.__jobEvents.dispatchEvent(new Event('title_updated')));
    const title = page.getByLabel('IMDb title', {exact: true});
    const save = page.getByRole('button', {name: 'Change title for all variants', exact: true});
    await page.goto(base + '/jobs/movie'); await title.waitFor();
    assert.equal(await title.inputValue(), original);
    assert.equal(await title.locator('option').count(), 2, 'Duplicate IMDb names are shown once');
    assert.equal(await save.isDisabled(), true);
    await page.getByLabel('Encoding variant', {exact: true}).selectOption('sibling'); await title.waitFor();
    await page.getByLabel('Encoding variant', {exact: true}).selectOption('movie'); await title.waitFor();
    const before = {library: libraryReads, queue: queueReads, sibling: detailReads.sibling};
    await title.selectOption(alternative);
    assert.equal(mutations.length, 0, 'Selecting an option does not implicitly save');
    await save.click();
    const pending = page.getByRole('button', {name: 'Saving title…', exact: true});
    await pending.waitFor();
    assert.equal(await pending.isDisabled(), true);
    assert.equal(await title.isDisabled(), true);
    mutationGate();
    await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    await page.getByText(waiting, {exact: true}).waitFor();
    assert.equal(await title.isEnabled(), true, 'A pending change can be replaced by a newer selection');
    assert.equal(await save.isDisabled(), true, 'An unchanged pending title is not submitted twice');
    assert.deepEqual(mutations, [{path: '/api/jobs/movie/title', method: 'PATCH', body: {title: alternative}}]);
    assert.deepEqual(jobs.movie.tasks, [encode]); assert.deepEqual(jobs.sibling.tasks, [release]);
    assert.equal(jobs.movie.state, 'ENCODING'); assert.equal(jobs.sibling.state, 'GENERATING_RELEASE');
    assert.equal(jobs.movie.release_name, common.release_name, 'A requested title does not claim the final file has already changed');
    await page.waitForTimeout(100);
    assert.ok(libraryReads > before.library, 'The source library cache refreshes after saving');
    assert.ok(queueReads > before.queue, 'The queue cache refreshes after saving');
    await page.getByLabel('Encoding variant', {exact: true}).selectOption('sibling');
    await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    assert.ok(detailReads.sibling > before.sibling, 'An inactive cached sibling is invalidated');
    assert.equal(await title.inputValue(), alternative, 'The sibling shows the desired shared title while release work runs');
    await title.selectOption(original); await save.click();
    await page.getByRole('heading', {name: original, exact: true}).waitFor();
    await page.getByText(waiting, {exact: true}).waitFor();
    assert.equal(mutations.at(-1).path, '/api/jobs/sibling/title');
    assert.equal(jobs.movie.title, original, 'The latest source-wide choice replaces the earlier pending request');
    const beforeSse = {library: libraryReads, queue: queueReads};
    setSelection(original, 'applying'); await refresh();
    await page.getByText(applying, {exact: true}).waitFor();
    assert.ok(libraryReads > beforeSse.library && queueReads > beforeSse.queue, 'Title SSE refreshes source and queue data');
    for (const item of Object.values(jobs)) item.title_selection.awaiting_release_confirmation = true;
    await refresh();
    await page.getByText('Release details need confirmation in Release before all files can be regenerated.', {exact: true}).waitFor();
    assert.equal(await page.getByText(applying, {exact: true}).count(), 0, 'The required release confirmation takes priority over generic regeneration status');
    for (const item of Object.values(jobs)) item.title_selection.awaiting_release_confirmation = false;
    await refresh(); await page.getByText(applying, {exact: true}).waitFor();
    setSelection(original, 'error', 'Fixture mux failed'); await refresh();
    await page.getByRole('alert').filter({hasText: 'Fixture mux failed'}).waitFor();
    const retry = page.getByRole('button', {name: 'Retry title update for all variants', exact: true});
    assert.equal(await retry.isEnabled(), true, 'The same selected title can retry failed regeneration');
    await retry.click(); await page.getByText(applying, {exact: true}).waitFor();
    assert.equal(mutations.at(-1).body.title, original);
    assert.equal(await page.getByText('Fixture mux failed', {exact: true}).count(), 0);
    for (const item of Object.values(jobs)) {item.state = 'COMPLETE'; item.release_name = 'Updated.2001.mkv';}
    setSelection(original, 'applied'); await refresh();
    await page.getByText('Movie title updated for all variants.', {exact: true}).waitFor();
    await title.selectOption(alternative); rejectNext = true; await save.click();
    await page.getByRole('alert').filter({hasText: 'Fixture title save failed'}).waitFor();
    assert.equal(jobs.sibling.title, original, 'A rejected request keeps the last saved shared selection');
    await save.click(); await page.getByText(waiting, {exact: true}).waitFor();
    await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    assert.equal(jobs.sibling.state, 'COMPLETE', 'A completed variant permits another title request');
    await page.reload(); await title.waitFor();
    assert.equal(await title.inputValue(), alternative, 'The newest pending title survives a reload');
    for (const width of [1280, 390, 320]) {
      await page.setViewportSize({width, height: 1000});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `No overflow at ${width}px`);
    }
    await page.evaluate(() => localStorage.setItem('bdrip.ui.language', 'zh-CN')); await page.reload();
    await page.getByLabel('IMDb 片名', {exact: true}).waitFor();
    await page.getByText('所有版本的片名已保存。等待当前任务结束并完成必要确认后，将重新生成最终文件。你可以选择其他片名，系统将使用最新选择。', {exact: true}).waitFor();
    assert.equal(await page.getByRole('button', {name: '更改所有版本的片名', exact: true}).isDisabled(), true);
    setSelection(alternative, 'error', 'Fixture mux failed'); await refresh();
    await page.getByRole('button', {name: '重试所有版本的片名更新', exact: true}).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'The long localized retry label fits mobile');
    jobs.movie.title = original;
    jobs.movie.title_selection = {...jobs.movie.title_selection, selected_title: original, pending: false, phase: 'applied', error: null, needs_sync: true};
    jobs.sibling.title_selection = {...jobs.sibling.title_selection, pending: false, phase: 'applied', error: null, needs_sync: true};
    await page.evaluate(() => localStorage.setItem('bdrip.ui.language', 'en')); await page.reload();
    await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    assert.equal(await title.inputValue(), alternative);
    const synchronize = page.getByRole('button', {name: 'Apply this title to all variants', exact: true});
    assert.equal(await synchronize.isEnabled(), true, 'The current title can be applied when a sibling has a different name');
    await synchronize.click(); await page.getByText(waiting, {exact: true}).waitFor();
    assert.equal(jobs.movie.title, alternative, 'Applying an unchanged local title synchronizes the divergent sibling');
    assert.equal(mutations.at(-1).body.title, alternative);
    assert.equal(await save.isDisabled(), true, 'The same request is disabled once synchronization is pending');
    for (const item of Object.values(jobs)) item.imdb_metadata = {...item.imdb_metadata, title_options: [{title: alternative}]};
    await page.reload(); await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    assert.equal(await page.locator('.movie-title-picker').count(), 0, 'A single IMDb title hides the change control');
    for (const item of Object.values(jobs)) item.imdb_metadata = undefined;
    await page.reload(); await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    assert.equal(await page.locator('.movie-title-picker').count(), 0, 'Legacy jobs without IMDb options render normally');
    assert.equal(mutations.length, 6, 'Only explicitly requested title changes, retries and synchronization are sent');
    assert.ok(mutations.every(item => item.path.endsWith('/title') && item.method === 'PATCH'), 'No encode restart or task cancellation action is sent');
    assert.deepEqual(jobs.movie.tasks, [encode]); assert.deepEqual(jobs.sibling.tasks, [release]);
    assert.deepEqual(errors, []);
    console.log('PASS: source-wide IMDb title change during encode/release and after completion, inactive sibling invalidation, pending replacement, SSE refresh, regeneration/error/same-title retry, request errors, persisted desired name, Chinese labels and mobile layout.');
  } finally {await browser.close();try {process.kill(-server.pid, 'SIGTERM');} catch {}}
})().catch(error => {console.error(error);process.exitCode = 1;});
