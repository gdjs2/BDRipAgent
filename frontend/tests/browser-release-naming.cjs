// Isolated fixtures: no production jobs, credentials or agent calls.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {launchBrowser} = require('./browser-engine.cjs');

(async () => {
  const base = 'http://127.0.0.1:4197';
  const server = spawn('npm', ['run', 'preview', '--', '--host', '127.0.0.1', '--port', '4197', '--strictPort'], {stdio: 'pipe', detached: true});
  const browser = await launchBrowser({headless: true, args: ['--no-sandbox']});
  try {
    for (let i = 0; i < 100; i++) {try {if ((await fetch(base)).ok) break;} catch {} await new Promise(resolve => setTimeout(resolve, 100));}
    const description = '◎译　　名　寂静的朋友/你是不会当树吗(台)\n◎主　　演　梁朝伟\n◎简　　介　银杏树见证三个时代。';
    const suggested = '寂静的朋友/你是不会当树吗/「梁朝伟」';
    let details = {chinese_name: '', movie_description: '', source: '', tracker: 'https://tracker.example/announce', extra_description: '', upload_screenshots: false};
    let draft = {request_id: 'r1'};
    let task = {id: 'naming1', type: 'name_release', lane: 'metadata', stage: 'NAMING_RELEASE', status: 'RUNNING', progress: 0, progress_detail: {phase: 'Fetching PT-Gen movie information'}, attempt: 1, created_at: '2026-11-29T00:00:00Z'};
    let descriptions = 0, preparations = 0, fileGenerations = 0;
    const job = () => ({id: 'movie', title: 'Silent Friend', imdb_id: 'tt27811632', year: 2025, state: 'WAITING_FOR_RELEASE_DETAILS', source_path: 'Movie.mkv', analysis_profile: 'x264-live', analysis: {release_naming: draft, release_details: {...details, chinese_name: details.chinese_name || (!draft.result?.needs_review && draft.result?.chinese_name) || '', movie_description: details.movie_description || draft.description || ''}}, tasks: [task], tracks: [], artifacts: [], validation: {}, screenshot_policy: {}});
    const page = await browser.newPage({viewport: {width: 1440, height: 1100}}), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {window.EventSource = class extends EventTarget {constructor(url) {super();if(url.includes('/jobs/'))window.__jobEvents=this;} close() {}};});
    await page.route('**/api/**', async route => {
      const request = route.request(), path = new URL(request.url()).pathname;
      let body = [];
      if (path === '/api/config') body = {profiles: {'x264-live': {codec: 'x264'}}, screenshots: {}, stages: []};
      else if (path === '/api/queue') body = {paused: false, running: [], queued: [], max_encoding_tasks: 1, max_other_tasks: 3};
      else if (path === '/api/jobs/movie') body = job();
      else if (path === '/api/jobs/movie/release/posters') body = {posters:[],provider:request.postDataJSON().provider,source_url:'https://www.imdb.com/title/tt27811632/',page:0,has_more:false,warnings:[]};
      else if (path === '/api/jobs/movie/release/movie-ids') body = {imdb_id:'tt27811632',douban_id:null,tmdb_id:null};
      else if (path === '/api/release/description/status') body = {available: true};
      else if (path === '/api/jobs/movie/release/description') {descriptions++; body = {description};}
      else if (path === '/api/jobs/movie/release/naming') {preparations++; assert.equal(request.postDataJSON().description, description); task = {...task, status: 'QUEUED'}; body = job();}
      else if (path === '/api/jobs/movie/release') {if(request.method()==='POST')fileGenerations++; const {shared_revision,...saved}=request.postDataJSON();details=saved;body=job();}
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
    });
    const refresh = () => page.evaluate(() => window.__jobEvents.dispatchEvent(new Event('task_completed')));
    await page.goto(base + '/jobs/movie/release'); await page.getByText('Naming assistance', {exact:true}).click();
    const name = page.getByLabel('Chinese name', {exact: true});
    const source = page.getByLabel('Source', {exact: true});
    const text = page.getByLabel('PT-Gen description (BBCode, optional)');
    await page.getByText('Fetching PT-Gen movie information', {exact: true}).waitFor();
    assert.equal(await name.isEnabled(), true);
    await source.fill('1080p Blu-ray AVC-GROUP');
    draft = {...draft, description}; task = {...task, progress_detail: {phase: 'Generating Chinese release name'}};
    await refresh(); await page.getByText('Generating Chinese release name', {exact: true}).waitFor();
    assert.equal(await text.inputValue(), description, 'Fetched description fills while other fields are being edited');
    assert.equal(await source.inputValue(), '1080p Blu-ray AVC-GROUP');
    draft = {...draft, result: {chinese_name: suggested, needs_review: false, warnings: [], evidence: [{field:'highlight',source_excerpt:'梁朝伟'}]}};
    task = {...task, status: 'SUCCEEDED'};
    await refresh(); await page.getByText(/Chinese name generated/).waitFor();
    assert.equal(await name.inputValue(), suggested, 'An empty name fills automatically after completion');
    assert.equal(descriptions, 0, 'Background extraction must not be duplicated by the form');
    await page.getByRole('button', {name: 'Save details', exact: true}).click();
    await page.getByText('Release details saved.', {exact: true}).waitFor();
    assert.equal(details.chinese_name, suggested);
    assert.equal(details.source, '1080p Blu-ray AVC-GROUP');
    assert.equal(fileGenerations, 0);
    await page.reload(); await page.getByText('Naming assistance', {exact:true}).click(); await name.waitFor();
    assert.equal(await name.inputValue(), suggested);
    draft = {...draft, request_id: 'r2', result: undefined}; task = {...task, status: 'RUNNING'};
    await refresh(); await page.getByText('Generating Chinese release name', {exact: true}).waitFor();
    await name.fill('用户手工片名');
    const alternative = '寂静的朋友/「银杏树见证三个时代」';
    draft = {...draft, result: {chinese_name: alternative, needs_review: false, warnings: [], evidence: []}};
    task = {...task, status: 'SUCCEEDED'};
    await refresh(); const proposal = page.getByLabel('Suggested Chinese name'); await proposal.waitFor();
    assert.equal(await name.inputValue(), '用户手工片名', 'Typing during naming wins');
    assert.equal(await proposal.inputValue(), alternative);
    await page.getByRole('button', {name: 'Use suggested Chinese name', exact: true}).click();
    assert.equal(await name.inputValue(), alternative);
    await name.fill('');
    draft = {...draft, request_id: 'r3', result: {...draft.result, chinese_name: suggested}};
    await refresh(); await page.waitForTimeout(1400);
    assert.equal(await name.inputValue(), '', 'An explicitly cleared name stays empty');
    task = {...task, status: 'FAILED', error_message: 'Test agent unavailable'};
    await refresh(); await page.getByText(/Automatic naming failed/).waitFor();
    await page.getByRole('button', {name: 'Retry Chinese naming', exact: true}).click();
    await page.getByText('Movie information and naming queued…', {exact: true}).waitFor();
    assert.equal(preparations, 1);
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({width, height: 1000});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
    assert.deepEqual(errors, []);
    console.log('PASS: background extraction, automatic title filling during source edits, saved draft reload, protected manual/cleared names, suggestion replacement, retry, and responsive layout.');
  } finally {await browser.close();try {process.kill(-server.pid, 'SIGTERM');} catch {}}
})().catch(error => {console.error(error);process.exitCode=1;});
