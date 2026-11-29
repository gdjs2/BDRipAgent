const assert = require('node:assert/strict');
const {mkdtempSync, writeFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {spawn} = require('node:child_process');
(async () => {
  const root = mkdtempSync(join(tmpdir(), 'ptgen-cookie-sync-'));
  const file = join(root, 'douban.json');
  const child = spawn('node', ['dist/node.js'], {cwd: '/app', stdio: 'ignore', env: {...process.env,
    PORT: '3032', CACHE_DIR: root, DOUBAN_SESSION_FILE: file, DOUBAN_COOKIE: 'dbcl2=legacy-environment-cookie'}});
  const status = async () => (await (await fetch('http://127.0.0.1:3032/api/config')).json()).data.sources.douban.cookie;
  try {
    for (let i = 0; i < 100; i++) {try {await status(); break;} catch {} await new Promise(resolve => setTimeout(resolve, 100));}
    assert.equal(await status(), true);
    writeFileSync(file, JSON.stringify({version: 1, header: ''}));
    assert.equal(await status(), false, 'Forget must disable a legacy environment cookie');
    writeFileSync(file, JSON.stringify({version: 1, header: 'dbcl2=new-browser-cookie'}));
    assert.equal(await status(), true, 'A new browser session must be used without restart');
    const data = await (await fetch('http://127.0.0.1:3032/api/config')).text();
    assert(!data.includes('new-browser-cookie') && !data.includes('legacy-environment-cookie'));
    writeFileSync(file, JSON.stringify({version: 1, header: ''}));
    assert.equal(await status(), false);
    console.log('PASS: PT-Gen reads browser-cookie updates without restart, does not expose values, and disconnect overrides old environment credentials.');
  } finally {
    child.kill('SIGTERM'); await new Promise(resolve => child.once('exit', resolve));
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
