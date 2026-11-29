// Offline integration: real persistent Chromium profile and cookie handoff, no real account.
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {spawn} from 'node:child_process';
import {mkdtemp, mkdir, readFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {DoubanSession} from '/app/session.mjs';

const root = await mkdtemp(join(tmpdir(), 'douban-contract-'));
const display = spawn('Xvfb', [':99', '-screen', '0', '1280x900x24', '-nolisten', 'tcp'], {stdio: 'ignore'});
process.env.DISPLAY = ':99';
const fixture = createServer((request, response) => {
  response.writeHead(200, {'Content-Type': 'text/html'});
  response.end('<button id="login" onclick=\'document.cookie="dbcl2=fixture-login; path=/";document.cookie="ck=fixture-check; path=/"\'>Fixture sign in</button>');
});
await new Promise(resolve => fixture.listen(8099, '127.0.0.1', resolve));
await mkdir(join(root, 'session'));
const options = {profile: join(root, 'profile'), session: join(root, 'session'),
  loginUrl: 'http://127.0.0.1:8099/login', homeUrl: 'http://127.0.0.1:8099/home'};
let session = new DoubanSession(options);
try {
  await delay(300);
  await session.start();
  await session.page.locator('#login').click();
  await session.sync();
  assert.equal((await session.status()).cookie_saved, true);
  const saved = JSON.parse(await readFile(join(root, 'session/douban.json')));
  assert(saved.header.includes('dbcl2=fixture-login'));
  assert(!JSON.stringify(await session.status()).includes('fixture-login'));
  await session.finish();
  assert.equal((await session.status()).viewer_active, false);
  await session.close();
  session = new DoubanSession(options);
  await session.start({interactive: false});
  assert((await session.context.cookies()).some(cookie => cookie.name === 'dbcl2' && cookie.value === 'fixture-login'));
  await session.context.addCookies([{name: 'dbcl2', value: 'replacement-login', url: 'http://127.0.0.1:8099'}]);
  await session.sync();
  assert(JSON.parse(await readFile(join(root, 'session/douban.json'))).header.includes('replacement-login'));
  await session.forget();
  assert.equal(JSON.parse(await readFile(join(root, 'session/douban.json'))).header, '');
  session = new DoubanSession(options);
  await session.start();
  assert(!(await session.context.cookies()).some(cookie => cookie.name === 'dbcl2'));
  console.log('PASS: real browser login, private cookie export, session-cookie restoration, automatic replacement cookies, viewer close, and profile removal. No external network or real account used.');
} finally {
  await session.close().catch(() => {});
  fixture.close(); display.kill('SIGTERM');
  await rm(root, {recursive: true, force: true});
}
