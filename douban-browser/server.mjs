import {createServer} from 'node:http';
import {spawn} from 'node:child_process';
import {timingSafeEqual} from 'node:crypto';
import {existsSync} from 'node:fs';
import {setTimeout as delay} from 'node:timers/promises';
import {DoubanSession, readSession} from './session.mjs';

process.umask(0o077);
const token = process.env.API_TOKEN || '';
if (token.length < 24) throw new Error('Set a private API_TOKEN before starting the browser');
const children = [];
let stopping = false;
let session, server, timer;
let viewerWasActive = false;
function start(command, args) {
  const child = spawn(command, args, {stdio: 'ignore'});
  child.on('error', () => shutdown(1));
  child.on('exit', () => {if (!stopping) shutdown(1);});
  children.push(child);
  return child;
}
start('Xvfb', [':99', '-screen', '0', '1280x900x24', '-nolisten', 'tcp']);
for (let attempt = 0; attempt < 100 && !existsSync('/tmp/.X11-unix/X99'); attempt++) await delay(100);
if (!existsSync('/tmp/.X11-unix/X99')) throw new Error('Login display did not start');
start('x11vnc', ['-display', ':99', '-forever', '-shared', '-rfbport', '5900', '-localhost', '-nopw', '-noxdamage', '-quiet']);
start('websockify', ['--web=/usr/share/novnc', '0.0.0.0:6080', '127.0.0.1:5900']);
session = new DoubanSession({loginUrl: process.env.DOUBAN_LOGIN_URL, homeUrl: process.env.DOUBAN_HOME_URL});

function authorized(request) {
  const supplied = Buffer.from((request.headers.authorization || '').replace(/^Bearer /, ''));
  const expected = Buffer.from(token);
  return supplied.length === expected.length && timingSafeEqual(supplied, expected);
}
function respond(response, status, data) {
  response.writeHead(status, {'Content-Type': 'application/json', 'Cache-Control': 'no-store'});
  response.end(JSON.stringify(data));
}
async function disconnectViewers() {
  // Close existing streams too; rejecting only new handshakes would leave a detached tab active.
  await new Promise(resolve => {
    const command = spawn('x11vnc', ['-display', ':99', '-R', 'disconnect:all'], {stdio: 'ignore'});
    const timeout = setTimeout(() => {command.kill('SIGTERM'); resolve();}, 5000);
    command.once('error', () => {clearTimeout(timeout); resolve();});
    command.once('exit', () => {clearTimeout(timeout); resolve();});
  });
}
server = createServer(async (request, response) => {
  const path = new URL(request.url, 'http://browser').pathname;
  if (path === '/health' && request.method === 'GET') return respond(response, 200, {ready: true});
  if (!authorized(request)) return respond(response, 401, {detail: 'Authentication required'});
  try {
    if (path === '/status' && request.method === 'GET') return respond(response, 200, await session.status());
    if (path === '/start' && request.method === 'POST') {
      const result = await session.start(); viewerWasActive = true;
      return respond(response, 200, result);
    }
    if (path === '/sync' && request.method === 'POST') return respond(response, 200, await session.sync());
    if (path === '/finish' && request.method === 'POST') {
      const result = await session.finish(); await disconnectViewers(); viewerWasActive = false;
      return respond(response, 200, result);
    }
    if (path === '/session' && request.method === 'DELETE') {
      const result = await session.forget(); await disconnectViewers(); viewerWasActive = false;
      return respond(response, 200, result);
    }
    return respond(response, 404, {detail: 'Not found'});
  } catch {
    return respond(response, 503, {detail: 'The login browser could not complete this action. Try reconnecting.'});
  }
});
server.listen(3001, '0.0.0.0');
timer = setInterval(async () => {
  try {
    await session.tick();
    if (viewerWasActive && !(await session.status()).viewer_active) {
      await disconnectViewers(); viewerWasActive = false;
    }
  } catch {}
}, 5000);
timer.unref();
// Resume the retained profile after a service restart; interactive verification stays manual.
if ((await readSession('/session/douban.json'))?.header) session.start({interactive: false}).catch(() => {});

async function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  clearInterval(timer);
  const timeout = setTimeout(() => process.exit(code), 15000);
  timeout.unref();
  if (session) await session.close().catch(() => {});
  for (const child of children) child.kill('SIGTERM');
  if (server) server.close(() => process.exit(code));
  else process.exit(code);
}
process.on('SIGTERM', () => shutdown());
process.on('SIGINT', () => shutdown());
