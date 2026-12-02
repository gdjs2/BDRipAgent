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
    const original = 'Le Fabuleux Destin d’Amélie Poulain';
    const alternative = 'Amélie';
    const locked = 'Choose a title before track preparation starts; final mux naming is already in progress.';
    const task = {id: 'encoding', type: 'encode', status: 'RUNNING', stage: 'ENCODING', attempt: 1, progress: 48, created_at: '2026-12-02T00:00:00Z', progress_detail: {fps: 15}};
    let job = {id: 'movie', title: original, release_name: 'Le.Fabuleux.Destin.2001.x265.mkv', year: 2001, imdb_id: 'tt0211915', imdb_metadata: {title: original, title_options: [{title: original}, {title: alternative}, {title: alternative}]}, title_selection: {available: true, reason: null}, state: 'ENCODING', source_path: 'Movie.mkv', analysis_profile: 'x265-live', analysis: {}, tasks: [task], tracks: [], artifacts: [], validation: {}, screenshot_policy: {}};
    let mutationGate, fail = false, libraryReads = 0, queueReads = 0;
    const mutations = [];
    const page = await browser.newPage({viewport: {width: 1280, height: 1000}}), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {window.EventSource = class extends EventTarget {constructor() {super(); window.__jobEvents = this;} close() {}};});
    await page.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      let body = [], status = 200;
      if (request.method() !== 'GET') mutations.push({path, method: request.method(), body: request.postDataJSON()});
      if (path === '/api/config') body = {profiles: {'x265-live': {codec: 'x265'}}, screenshots: {}, stages: []};
      else if (path === '/api/queue') {queueReads++; body = {paused: false, running: [], queued: [], max_encoding_tasks: 1, max_other_tasks: 3};}
      else if (path === '/api/jobs') {libraryReads++; body = [job];}
      else if (path === '/api/jobs/movie') body = job;
      else if (path === '/api/jobs/movie/title') {
        if (fail) {
          job = {...job, state: 'PREPARING_TRACKS', title_selection: {available: false, reason: locked}};
          status = 409; body = {detail: locked};
        } else {
          await new Promise(resolve => {mutationGate = resolve;});
          job = {...job, title: request.postDataJSON().title, release_name: 'Amelie.2001.x265.mkv'};
          body = job;
        }
      }
      return route.fulfill({status, contentType: 'application/json', body: JSON.stringify(body)});
    });
    await page.goto(base + '/jobs/movie');
    const title = page.getByLabel('IMDb title', {exact: true});
    const save = page.getByRole('button', {name: 'Change title', exact: true});
    await title.waitFor();
    assert.equal(await title.inputValue(), original);
    assert.equal(await title.locator('option').count(), 2, 'Duplicate IMDb names are shown once');
    assert.equal(await save.isDisabled(), true);
    await title.selectOption(alternative);
    assert.equal(mutations.length, 0, 'Selecting an option does not implicitly save');
    const readsBefore = {library: libraryReads, queue: queueReads};
    await save.click();
    const pending = page.getByRole('button', {name: 'Saving title…', exact: true});
    await pending.waitFor();
    assert.equal(await pending.isDisabled(), true);
    assert.equal(await title.isDisabled(), true);
    mutationGate();
    await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    await page.getByText('Movie title updated. Encoding continues.', {exact: true}).waitFor();
    await page.waitForFunction(() => document.querySelector('.movie-title-picker select')?.value === 'Amélie');
    assert.deepEqual(mutations, [{path: '/api/jobs/movie/title', method: 'PATCH', body: {title: alternative}}]);
    assert.deepEqual(job.tasks, [task], 'The running encoding task stays unchanged');
    assert.equal(job.state, 'ENCODING');
    await page.waitForTimeout(100);
    assert.ok(libraryReads > readsBefore.library, 'Library cache refreshes after a title save');
    assert.ok(queueReads > readsBefore.queue, 'Queue cache refreshes after a title save');
    await page.reload(); await title.waitFor();
    assert.equal(await title.inputValue(), alternative, 'The saved title survives a reload');
    await title.selectOption(original); fail = true; await save.click();
    await page.getByRole('alert').filter({hasText: locked}).waitFor();
    await page.waitForFunction(() => document.querySelector('.movie-title-picker select')?.disabled);
    assert.equal(await title.inputValue(), alternative, 'A state conflict restores the saved title');
    assert.equal(await save.isDisabled(), true);
    assert.deepEqual(job.tasks, [task]);
    for (const width of [1280, 390, 320]) {
      await page.setViewportSize({width, height: 1000});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `No overflow at ${width}px`);
    }
    await page.evaluate(() => localStorage.setItem('bdrip.ui.language', 'zh-CN'));
    await page.reload();
    await page.getByLabel('IMDb 片名', {exact: true}).waitFor();
    await page.getByText('请在音轨和字幕准备开始前选择片名；最终封装命名已开始，无法再更改。', {exact: true}).waitFor();
    assert.equal(await page.getByRole('button', {name: '更改片名', exact: true}).isDisabled(), true);
    job = {...job, imdb_metadata: {...job.imdb_metadata, title_options: [{title: alternative}]}};
    await page.reload(); await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    assert.equal(await page.locator('.movie-title-picker').count(), 0, 'A single IMDb name does not expose a change control');
    job = {...job, imdb_metadata: undefined};
    await page.reload(); await page.getByRole('heading', {name: alternative, exact: true}).waitFor();
    assert.equal(await page.locator('.movie-title-picker').count(), 0, 'Legacy jobs without IMDb options render normally');
    assert.equal(mutations.length, 2, 'Only the two requested title changes are sent');
    assert.deepEqual(errors, []);
    console.log('PASS: in-progress IMDb title selection, exact PATCH payload, pending protection, unchanged encode task, refreshed library/queue, saved reload, state conflict, Chinese labels, single/legacy titles and responsive layout.');
  } finally {await browser.close();try {process.kill(-server.pid, 'SIGTERM');} catch {}}
})().catch(error => {console.error(error);process.exitCode = 1;});
