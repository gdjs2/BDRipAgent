// Run only against the disposable Docker login fixture, never the production app.
const assert = require('node:assert/strict');
const {launchBrowser} = require('./browser-engine.cjs');
(async () => {
  const base = process.env.DOUBAN_LOGIN_TEST_URL;
  assert(base && new URL(base).hostname === 'douban-test-frontend', 'Use the disposable Douban fixture');
  const browser = await launchBrowser({headless: true, args: ['--no-sandbox']});
  try {
    const context = await browser.newContext({viewport: {width: 1440, height: 1250}});
    const login = await context.request.post(base + '/api/session', {data: {token: 'fixture-web-token-at-least-24-characters'}});
    assert.equal(login.status(), 200);
    const blocked = await context.request.get(base + '/douban-browser/vnc.html');
    assert.equal(blocked.status(), 403, 'An authenticated operator must start the viewer first');
    const page = await context.newPage(), errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/system');
    const panel = page.locator('.douban-connection');
    await panel.getByText('Not connected', {exact: true}).waitFor();
    await panel.getByRole('button', {name: 'Connect Douban', exact: true}).click();
    const frame = page.frameLocator('iframe[title="Douban login browser"]');
    const canvas = frame.locator('canvas').first();
    await canvas.waitFor({state: 'visible', timeout: 45000});
    await page.waitForTimeout(1000);
    const bounds = await canvas.boundingBox(); assert(bounds && bounds.width > 100 && bounds.height > 100);
    // Click the fixture's large, centered sign-in button through the actual VNC canvas.
    await page.mouse.click(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
    await panel.getByText('Connected', {exact: true}).waitFor({timeout: 40000});
    const state = await (await context.request.get(base + '/api/douban/session')).json();
    assert.equal(state.cookie_saved, true); assert.equal(state.cookie_valid, true);
    assert(!JSON.stringify(state).includes('fixture-login'));
    assert.equal((await context.request.get(base + '/douban-browser/vnc.html', {headers: {Origin: 'https://evil.example'}})).status(), 403);
    const detached = await context.newPage();
    const websocket = detached.waitForEvent('websocket');
    await detached.goto(base + '/douban-browser/vnc.html?autoconnect=true&resize=scale&path=douban-browser/websockify');
    const stream = await websocket;
    await detached.locator('canvas').first().waitFor({state: 'visible'});
    const closed = stream.waitForEvent('close');
    await panel.getByRole('button', {name: 'Done', exact: true}).click();
    await closed;
    await detached.close();
    await page.waitForFunction(() => !document.querySelector('iframe[title="Douban login browser"]'));
    assert.equal((await context.request.get(base + '/douban-browser/vnc.html')).status(), 403);
    await page.reload(); await panel.getByText('Connected', {exact: true}).waitFor();
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({width, height: 1000});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
    if (process.env.DOUBAN_TEST_RETAIN !== '1') {
      await panel.getByRole('button', {name: 'Forget Douban login', exact: true}).click();
      await panel.getByText('Not connected', {exact: true}).waitFor();
      assert.equal((await (await context.request.get(base + '/api/douban/session')).json()).cookie_saved, false);
    }
    const anonymous = await browser.newContext();
    assert.equal((await anonymous.request.get(base + '/douban-browser/vnc.html')).status(), 401);
    assert.equal((await anonymous.request.get(base + '/douban-browser/core/rfb.js')).status(), 401);
    assert.equal((await anonymous.request.get(base + '/_douban_browser_auth')).status(), 404);
    assert.deepEqual(errors, []);
    await anonymous.close();
    console.log('PASS: real authenticated noVNC login, pointer input, automatic cookie sync, session reuse, viewer closure, cross-origin/anonymous denial, forget, and desktop/mobile layouts.');
  } finally {await browser.close();}
})().catch(error => {console.error(error); process.exitCode = 1;});
