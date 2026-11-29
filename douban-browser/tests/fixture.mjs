// Isolated end-to-end login page and PT-Gen health fixture for the real noVNC viewer.
import {createServer} from 'node:http';
import {spawn} from 'node:child_process';
import {readFile} from 'node:fs/promises';
const server = createServer(async (request, response) => {
  if (request.url.startsWith('/api/') || request.url === '/health') {
    let saved;
    try {saved = JSON.parse(await readFile('/session/douban.json', 'utf8'));} catch {}
    const active = Boolean(saved?.header);
    response.writeHead(200, {'Content-Type': 'application/json'});
    response.end(JSON.stringify({code: 20000, data: {configured: active, valid: active,
      capabilities: {doubanCookieStatus: active ? 'valid' : 'unconfigured'},
      sources: {douban: {cookie: active}, imdb: {}, tmdb: false}}}));
    return;
  }
  response.writeHead(200, {'Content-Type': 'text/html'});
  response.end(`<html><head><style>html,body{margin:0;height:100%;background:#18332b;color:white;font-family:sans-serif}body{display:grid;place-items:center}button{font-size:32px;padding:80px}</style></head><body><button onclick='document.cookie="dbcl2=fixture-login; path=/";document.cookie="ck=fixture-check; path=/";this.textContent="Login complete"'>Fixture Douban login</button></body></html>`);
});
await new Promise(resolve => server.listen(8099, '0.0.0.0', resolve));
const child = spawn('node', ['server.mjs'], {cwd: '/app', stdio: 'inherit', env: {...process.env,
  DOUBAN_LOGIN_URL: 'http://127.0.0.1:8099/login', DOUBAN_HOME_URL: 'http://127.0.0.1:8099/home'}});
process.on('SIGTERM', () => {child.kill('SIGTERM'); server.close();});
child.on('exit', code => {server.close(); process.exit(code || 0);});
