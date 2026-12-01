// PT-Gen form interactions with isolated API fixtures; never mutates live jobs.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {launchBrowser} = require('./browser-engine.cjs');

(async () => {
  const base = 'http://127.0.0.1:4198';
  const server = spawn('npm', ['run', 'preview', '--', '--host', '127.0.0.1', '--port', '4198', '--strictPort'], {stdio: 'pipe', detached: true});
  const browser = await launchBrowser({headless: true, args: ['--no-sandbox']});
  try {
    for (let i = 0; i < 100; i++) {try {if ((await fetch(base)).ok) break;} catch {} await new Promise(resolve => setTimeout(resolve, 100));}
    let details = {chinese_name: '寂静的朋友', source: '1080p Blu-ray AVC-GROUP', movie_description: '', extra_description: '', tracker: 'https://tracker.example/announce', upload_screenshots: false};
    let generationCount = 0, saveCount = 0, fileGenerationCount = 0, fail = false, available = true, delayed = false, completeRequest, snapshotGenerated = false;
    const generated = '◎译　　名　寂静的朋友\n◎片　　名　Silent Friend\n\n◎获奖情况\n\n第82届威尼斯电影节';
    const job = () => ({id: 'movie', title: 'Silent Friend', imdb_id: 'tt27811632', year: 2025, state: snapshotGenerated ? 'COMPLETE' : 'WAITING_FOR_RELEASE_DETAILS', source_path: 'Silent.Friend.mkv', analysis_profile: 'x264-live', analysis: {release_details: details, ...(snapshotGenerated ? {release_result: {task_id: 'release', auto_movie_description: true, details: {...details, movie_description: generated}, warnings: [], artifacts: [], package_path: 'fixture', infohash: 'fixture'}} : {})}, tasks: [], tracks: [], artifacts: [], validation: {}, screenshot_policy: {}});
    const page = await browser.newPage({viewport: {width: 1440, height: 1100}}), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {window.EventSource = class extends EventTarget {close() {}};});
    await page.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      let body = [];
      if (path === '/api/config') body = {profiles: {'x264-live': {codec: 'x264'}}, screenshots: {}, stages: []};
      else if (path === '/api/queue') body = {paused: false, running: [], queued: [], max_encoding_tasks: 1, max_other_tasks: 3};
      else if (path === '/api/jobs/movie') body = job();
      else if (path === '/api/jobs/movie/release/posters') body = {posters:[],provider:request.postDataJSON().provider,source_url:'https://www.imdb.com/title/tt27811632/',page:0,has_more:false,warnings:[]};
      else if (path === '/api/jobs/movie/release/movie-ids') body = {imdb_id:'tt27811632',tmdb_id:'123',douban_id:'26967871'};
      else if (path === '/api/release/description/status') body = {available, douban_cookie: false, tmdb_key: false};
      else if (path === '/api/jobs/movie/release/description') {
        generationCount++;
        assert.equal(request.method(), 'POST');
        if (delayed) await new Promise(resolve => {completeRequest = resolve;});
        if (fail) return route.fulfill({status: 502, contentType: 'application/json', body: JSON.stringify({detail: 'This provider needs credentials on the server before it can generate descriptions.'})});
        body = {description: generated, provider: 'douban', source_url: 'https://movie.douban.com/subject/26967871/'};
      } else if (path === '/api/jobs/movie/release') {
        if (request.method() === 'POST') fileGenerationCount++;
        else saveCount++;
        const {shared_revision, ...saved} = request.postDataJSON(); details = saved; body = job();
      }
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
    });
    await page.goto(base + '/jobs/movie/release');
    const url = page.getByLabel('Movie information URL', {exact: true});
    const text = page.getByLabel('PT-Gen description (BBCode, optional)');
    const generate = page.getByRole('button', {name: 'Generate PT-Gen Description', exact: true});
    await page.getByText(/Douban cookie: not configured/).waitFor();
    await page.getByText(/PT-Gen description updated/).waitFor();
    assert.equal(generationCount, 1, 'An empty release description generates automatically');
    assert.equal(await text.inputValue(), generated);
    assert.equal(await url.inputValue(), 'https://movie.douban.com/subject/26967871/');
    const ids = page.getByLabel('Movie platform IDs');
    assert.equal(await ids.getByRole('link', {name:'tt27811632 ↗',exact:true}).getAttribute('href'),'https://www.imdb.com/title/tt27811632/');
    assert.equal(await ids.getByRole('link', {name:'123 ↗',exact:true}).getAttribute('href'),'https://www.themoviedb.org/movie/123');
    assert.equal(await ids.getByRole('link', {name:'26967871 ↗',exact:true}).getAttribute('href'),'https://movie.douban.com/subject/26967871/');
    await text.fill('');
    await url.fill('https://movie.douban.com/subject/26967871/');
    await url.press('Enter');
    await page.getByText(/PT-Gen description updated/).waitFor();
    assert.equal(await text.inputValue(), generated);
    assert.equal(saveCount, 0); assert.equal(fileGenerationCount, 0);
    await text.fill('My manually written description');
    await generate.click();
    const preview = page.getByLabel('Generated PT-Gen description', {exact: true}); await preview.waitFor();
    assert.equal(await text.inputValue(), 'My manually written description');
    assert.equal(await preview.innerText(), generated);
    await page.getByRole('button', {name: 'Discard generated description', exact: true}).click();
    assert.equal(await text.inputValue(), 'My manually written description');
    await generate.click(); await preview.waitFor();
    await page.getByRole('button', {name: 'Replace movie description', exact: true}).click();
    assert.equal(await text.inputValue(), generated);
    await page.getByRole('button', {name: 'Save details', exact: true}).click();
    await page.getByText('Release details saved.', {exact: true}).waitFor();
    assert.equal(details.movie_description, generated);
    const beforeReload = generationCount;
    await page.reload();  await text.waitFor(); assert.equal(await text.inputValue(), generated);
    await page.waitForTimeout(300); assert.equal(generationCount, beforeReload, 'Saved descriptions must not regenerate');
    details = {...details, movie_description: ''}; delayed = true; completeRequest = undefined;
    await page.reload();
    await page.getByText('Fetching movie information…', {exact: true}).waitFor();
    assert.equal(await page.getByRole('button', {name: 'Generating PT-Gen description…', exact: true}).isDisabled(), true);
    assert.equal(await page.getByRole('button', {name: 'Generate files', exact: true}).isDisabled(), true);
    await text.fill('Typed while the provider was responding');
    while (!completeRequest) await page.waitForTimeout(20);
    completeRequest(); await preview.waitFor();
    assert.equal(await text.inputValue(), 'Typed while the provider was responding');
    await page.getByRole('button', {name: 'Discard generated description', exact: true}).click();
    delayed = false; fail = true;
    await generate.click();
    await page.getByText(/This provider needs credentials/).waitFor();
    assert.equal(await text.inputValue(), 'Typed while the provider was responding');
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({width, height: 1000});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
    available = false;
    await page.reload();  await page.getByText(/The description service is unavailable/).waitFor();
    assert.equal(await generate.isDisabled(), true);
    assert.equal(await text.isEnabled(), true);
    available = true; details = {...details, movie_description: ''};
    await page.reload();  await page.getByText(/This provider needs credentials/).waitFor();
    const afterFailure = generationCount;
    await page.getByLabel('Extra description (optional)').fill('A different field can still be edited');
    await page.waitForTimeout(500); assert.equal(generationCount, afterFailure, 'A failed automatic attempt must not retry on every render');
    snapshotGenerated = true;
    await page.reload();
    assert.equal(await text.inputValue(), generated, 'Worker-generated text must be editable after completion');
    await page.waitForTimeout(300); assert.equal(generationCount, afterFailure, 'A generated release snapshot must not be fetched again');
    await page.getByRole('button', {name: 'Current draft', exact: true}).click();
    await text.fill('Edited after release generation');
    await page.getByRole('button', {name: 'Save details', exact: true}).click();
    await page.getByText('Release details saved.', {exact: true}).waitFor();
    assert.equal(details.movie_description, 'Edited after release generation');
    assert.equal(fileGenerationCount, 0); assert.deepEqual(errors, []);
    console.log('PASS: automatic empty descriptions, preserved saved/manual edits, safe replacement/discard, edits during automatic requests, single automatic failure attempt, shared save, Enter handling, and desktop/mobile layouts.');
  } finally {await browser.close(); try {process.kill(-server.pid, 'SIGTERM');} catch {}}
})().catch(error => {console.error(error); process.exitCode = 1;});
