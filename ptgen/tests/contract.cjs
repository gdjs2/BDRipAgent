// Run inside the built PT-Gen image with --network none; no live provider requests.
const assert = require('node:assert/strict');
const {mkdtempSync, mkdirSync, writeFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {spawn} = require('node:child_process');

(async () => {
  const cache = mkdtempSync(join(tmpdir(), 'ptgen-contract-'));
  const data = {
    site: 'douban', sid: '26967871', link: 'https://movie.douban.com/subject/26967871/',
    chinese_title: '寂静的朋友', foreign_title: 'Silent Friend', year: '2025',
    aka: ['Silent Friend'], region: ['德国', '匈牙利'], genre: ['剧情'], language: ['英语'],
    duration: '147分钟', playdate: ['2025-09-05'], imdb_id: 'tt27811632',
    imdb_link: 'https://www.imdb.com/title/tt27811632/', imdb_rating_average: '7.3', imdb_votes: '3809',
    douban_rating_average: '7.8', douban_votes: '43990', director: [{name: '伊尔蒂科·茵叶蒂'}],
    writer: [], cast: [{name: '梁朝伟'}], introduction: '一棵古老的银杏树。',
    awards: [{festival: '第82届威尼斯电影节', awards: ['金狮奖(提名)']}],
  };
  mkdirSync(join(cache, 'douban'));
  writeFileSync(join(cache, 'douban/26967871.json'), JSON.stringify({v: 1, ts: Date.now(), data}));
  const token = 'isolated-contract-test-token';
  const child = spawn('node', ['dist/node.js'], {
    cwd: '/app', stdio: 'pipe', env: {...process.env, CACHE_DIR: cache, PORT: '3031',
      API_TOKEN: token, DOUBAN_COOKIE: '', TMDB_API_KEY: '', IMDB_COOKIE: '', RATING_REFRESH_SECONDS: '0'},
  });
  let diagnostics = '';
  child.stderr.on('data', value => {diagnostics += value;});
  const base = 'http://127.0.0.1:3031';
  try {
    let ready = false;
    for (let i = 0; i < 100; i++) {
      try {if ((await fetch(base + '/health')).ok) {ready = true; break;}} catch {}
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert(ready, 'PT-Gen did not start: ' + diagnostics);
    const publicRequest = await fetch(base + '/api/v1/douban/26967871');
    assert.equal(publicRequest.status, 401);
    const response = await fetch(base + '/api/v1/douban/26967871', {headers: {Authorization: 'Bearer ' + token}});
    assert.equal(response.status, 200, await response.clone().text());
    const payload = await response.json();
    assert.equal(payload.code, 20000);
    assert.equal(payload.meta.cached, true);
    for (const value of ['寂静的朋友', 'Silent Friend', '梁朝伟', '获奖情况', '金狮奖', '7.3', '7.8', '银杏树']) {
      assert(payload.data.format.includes(value), 'Missing formatted field: ' + value);
    }
    const config = await (await fetch(base + '/api/config')).json();
    assert.equal(config.data.sources.douban.cookie, false);
    assert.equal(config.data.sources.tmdb, false);
    console.log('PASS: pinned PT-Gen starts on Node, requires bearer auth, loads its filesystem cache, and formats Chinese metadata/cast/awards without network access.');
  } finally {
    child.kill('SIGTERM');
    await new Promise(resolve => child.once('exit', resolve));
    rmSync(cache, {recursive: true, force: true});
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
