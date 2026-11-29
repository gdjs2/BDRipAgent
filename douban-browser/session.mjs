import {mkdir, readFile, writeFile, rename, rm, unlink, readdir} from 'node:fs/promises';
import {join} from 'node:path';
import {chromium} from 'playwright-core';

const LOGIN_URL = 'https://accounts.douban.com/passport/login';
const HOME_URL = 'https://www.douban.com/mine/';

export async function readSession(file) {
  try {return JSON.parse(await readFile(file, 'utf8'));} catch {return null;}
}

async function atomic(file, data) {
  const temporary = file + '.tmp';
  await writeFile(temporary, JSON.stringify(data), {mode: 0o600});
  await rename(temporary, file);
}

export class DoubanSession {
  constructor({profile = '/profile', session = '/session', loginUrl = LOGIN_URL,
    homeUrl = HOME_URL, executablePath = process.env.CHROMIUM_PATH || '/usr/bin/chromium'} = {}) {
    this.profile = profile;
    this.file = join(session, 'douban.json');
    this.storage = join(profile, 'auth-state.json');
    this.loginUrl = loginUrl;
    this.homeUrl = homeUrl;
    this.executablePath = executablePath;
    this.context = null;
    this.page = null;
    this.viewerUntil = 0;
    this.lastRefresh = 0;
    this.lastError = null;
    this.lastStorage = null;
    this.loginRequired = false;
    this.operations = Promise.resolve();
  }

  exclusive(action) {
    const result = this.operations.then(action);
    this.operations = result.catch(() => {});
    return result;
  }

  async status() {
    const saved = await readSession(this.file);
    return {
      browser_open: Boolean(this.context),
      viewer_active: Boolean(this.context) && Date.now() < this.viewerUntil,
      cookie_saved: Boolean(saved?.header),
      last_sync: saved?.updated_at ?? null,
      last_error: this.lastError,
      login_required: this.loginRequired,
    };
  }

  async start({interactive = true} = {}) {
    return this.exclusive(async () => {
      this.lastError = null;
      this.loginRequired = false;
      if (interactive) this.viewerUntil = Date.now() + 15 * 60 * 1000;
      if (!this.context) {
        await mkdir(this.profile, {recursive: true, mode: 0o700});
        await mkdir(join(this.file, '..'), {recursive: true, mode: 0o700});
        // This service is the only profile owner; old containers can leave stale Chrome locks.
        for (const name of ['SingletonLock', 'SingletonSocket', 'SingletonCookie']) {
          await unlink(join(this.profile, 'chromium', name)).catch(() => {});
        }
        this.context = await chromium.launchPersistentContext(join(this.profile, 'chromium'), {
          executablePath: this.executablePath, headless: false, viewport: null,
          acceptDownloads: false,
          args: ['--no-sandbox', '--disable-dev-shm-usage', '--kiosk', '--window-size=1280,900',
            '--window-position=0,0', '--disable-notifications', '--disable-session-crashed-bubble',
            '--disk-cache-size=52428800'],
        });
        const saved = await readSession(this.storage);
        if (Array.isArray(saved?.cookies)) {
          await this.context.addCookies(saved.cookies.filter(cookie => cookie.expires === -1 || cookie.expires > Date.now() / 1000));
        }
        this.context.on('close', () => {this.context = null; this.page = null;});
        // Keep this dedicated browser on Douban. Third-party captcha frames/assets still work.
        const fixtureOrigin = new URL(this.loginUrl).origin;
        await this.context.route('**/*', route => {
          const request = route.request();
          const url = new URL(request.url());
          const mainNavigation = request.isNavigationRequest() && !request.frame().parentFrame();
          const douban = url.hostname === 'douban.com' || url.hostname.endsWith('.douban.com');
          if (mainNavigation && !douban && url.origin !== fixtureOrigin) return route.abort();
          if (!['http:', 'https:', 'data:', 'blob:', 'about:'].includes(url.protocol)) return route.abort();
          return route.continue();
        });
      }
      this.page = this.context.pages()[0] || await this.context.newPage();
      await this.page.goto(interactive ? this.loginUrl : this.homeUrl,
        {waitUntil: 'domcontentloaded', timeout: 30000}).catch(() => {
          this.lastError = 'Douban could not be reached. Check the login browser or try again.';
        });
      this.lastRefresh = Date.now();
      if (!interactive) this.checkLoginRedirect();
      await this.capture();
      return this.status();
    });
  }

  async capture() {
    if (!this.context) return this.status();
    const cookies = await this.context.cookies();
    const selected = cookies.filter(cookie => ['douban.com', '.douban.com', 'movie.douban.com',
      '.movie.douban.com', 'www.douban.com', new URL(this.loginUrl).hostname].includes(cookie.domain)
      && (cookie.expires === -1 || cookie.expires > Date.now() / 1000));
    const values = new Map(selected.map(cookie => [cookie.name, cookie.value]));
    const header = values.has('dbcl2') ? [...values].map(([name, value]) => `${name}=${value}`).join('; ') : '';
    if (/[\r\n\0]/.test(header) || header.length > 65536) throw new Error('Invalid browser cookies');
    const previous = await readSession(this.file);
    // Persist session cookies explicitly as well as the Chromium profile so they survive restarts.
    const storage = JSON.stringify({cookies});
    if (storage !== this.lastStorage) {
      await atomic(this.storage, {cookies});
      this.lastStorage = storage;
    }
    if (previous?.header !== header && (header || previous)) {
      await atomic(this.file, {version: 1, header, updated_at: new Date().toISOString()});
      const host = this.page ? new URL(this.page.url()).hostname : '';
      if (header && !['accounts.douban.com', 'sec.douban.com'].includes(host)) {
        this.loginRequired = false; this.lastError = null;
      }
    }
    return this.status();
  }

  async sync() {return this.exclusive(() => this.capture());}

  checkLoginRedirect() {
    const host = this.page ? new URL(this.page.url()).hostname : '';
    if (host === 'accounts.douban.com' || host === 'sec.douban.com') {
      this.loginRequired = true;
      this.lastError = 'Douban requires login or verification. Reconnect to continue.';
    }
  }

  async finish() {
    return this.exclusive(async () => {
      await this.capture();
      this.viewerUntil = 0;
      return this.status();
    });
  }

  async tick() {
    return this.exclusive(async () => {
      if (!this.context) return;
      // Normal browser visits can receive replacement cookies; leave interactive login undisturbed.
      const saved = await readSession(this.file);
      if (saved?.header && Date.now() > this.viewerUntil && Date.now() - this.lastRefresh > 30 * 60 * 1000) {
        await this.page.goto(this.homeUrl, {waitUntil: 'domcontentloaded', timeout: 30000}).catch(() => {});
        this.lastRefresh = Date.now();
        this.checkLoginRedirect();
      }
      await this.capture();
    });
  }

  async close() {
    return this.exclusive(async () => {
      await this.capture();
      if (this.context) await this.context.close();
      this.context = null;
      this.viewerUntil = 0;
    });
  }

  async forget() {
    return this.exclusive(async () => {
      if (this.context) await this.context.close();
      this.context = null;
      this.page = null;
      this.viewerUntil = 0;
      for (const name of await readdir(this.profile)) {
        await rm(join(this.profile, name), {recursive: true, force: true});
      }
      await mkdir(this.profile, {recursive: true, mode: 0o700});
      this.lastStorage = null;
      this.loginRequired = false;
      await atomic(this.file, {version: 1, header: '', updated_at: new Date().toISOString()});
      this.lastError = null;
      return this.status();
    });
  }
}
