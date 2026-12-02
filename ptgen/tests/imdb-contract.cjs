// Run in the PT-Gen image with --network none. Set IMDB_LIVE=1 explicitly for live checks.
const assert = require('node:assert/strict');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {spawn} = require('node:child_process');

if (process.env.PTGEN_IMDB_MOCK === '1') {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    if (String(url).startsWith('http://127.0.0.1:')) return original(url, options);
    assert.equal(String(url), 'https://api.graphql.imdb.com/');
    const headers = new Headers(options.headers);
    assert.equal(headers.get('referer'), 'https://www.imdb.com/');
    assert.match(headers.get('x-imdb-client-name'), /^imdb-web-next(?:-localized)?$/);
    const payload = JSON.parse(options.body);
    const title = {
      id: 'tt7698468', titleText: {text: 'A Call to Spy'}, originalTitleText: {text: 'A Call to Spy'},
      releaseYear: {year: 2019}, titleType: {id: 'movie', text: 'Movie'},
      ratingsSummary: {aggregateRating: 6.7, voteCount: 1234},
      plot: {plotText: {plainText: 'Three women work as spies.'}},
      genres: {genres: [{text: 'Drama'}]}, releaseDate: {year: 2019, month: 6, day: 21},
    };
    const data = payload.query.includes('mainSearch')
      ? {mainSearch: {edges: [{node: {entity: title}}]}}
      : {title};
    return Response.json({data});
  };
} else {
  (async () => {
    const cache = mkdtempSync(join(tmpdir(), 'ptgen-imdb-'));
    const token = 'isolated-imdb-contract-token';
    const child = spawn('node', [
      ...(process.env.IMDB_LIVE === '1' ? [] : ['--require', __filename]), 'dist/node.js',
    ], {cwd: '/app', stdio: 'pipe', env: {
      ...process.env, CACHE_DIR: cache, PORT: '3033', API_TOKEN: token,
      PTGEN_IMDB_MOCK: process.env.IMDB_LIVE === '1' ? '' : '1',
      IMDB_BACKEND_URL: '', IMDB_COOKIE: '', DOUBAN_COOKIE: '', TMDB_API_KEY: '',
      RATING_REFRESH_SECONDS: '0',
    }});
    let diagnostics = '';
    child.stderr.on('data', value => {diagnostics += value;});
    child.stdout.resume();
    const base = 'http://127.0.0.1:3033';
    const get = async path => {
      const response = await fetch(base + path, {headers: {Authorization: 'Bearer ' + token}});
      const payload = await response.json();
      assert.equal(response.status, 200, JSON.stringify(payload));
      assert.equal(payload.code, 20000);
      return payload.data;
    };
    try {
      let ready = false;
      for (let i = 0; i < 100; i++) {
        try {if ((await fetch(base + '/health')).ok) {ready = true; break;}} catch {}
        await new Promise(resolve => setTimeout(resolve, 100));
      }
      assert(ready, 'PT-Gen did not start: ' + diagnostics);
      assert.equal((await fetch(base + '/api/v1/imdb/tt7698468')).status, 401);
      const title = await get('/api/v1/imdb/tt7698468');
      assert.equal(title.sid, 'tt7698468');
      assert.equal(title.year, 2019);
      assert.equal(title.title, 'A Call to Spy');
      assert(title.rating > 0 && title.vote_count > 0);
      assert(title.format.includes('A Call to Spy') && title.format.includes('tt7698468'));
      const search = await get('/api/v1/imdb/search?q=A%20Call%20to%20Spy&limit=3');
      assert(search.items.some(item => item.id === 'tt7698468'));
      console.log('PASS: IMDb title, rating, description, authenticated access and search (' +
        (process.env.IMDB_LIVE === '1' ? 'live' : 'offline') + ').');
    } finally {
      if (child.exitCode === null && child.signalCode === null) {
        const exited = new Promise(resolve => child.once('exit', resolve));
        child.kill('SIGTERM');
        await exited;
      }
      rmSync(cache, {recursive: true, force: true});
    }
  })().catch(error => {console.error(error); process.exitCode = 1;});
}
