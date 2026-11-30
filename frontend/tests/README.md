# Browser regression checks

The optional browser checks share [browser-engine.cjs](browser-engine.cjs).
Set `BROWSER_ENGINE=webkit` to check Safari's engine, or omit it for Chromium.
Playwright and its matching browser binaries must be available in Node's module
path; they are not production dependencies.

From the frontend directory:

```sh
npm install --no-save --package-lock=false playwright
npx playwright install --with-deps chromium webkit
npm run build
BROWSER_ENGINE=webkit node tests/browser-layout.cjs
BROWSER_ENGINE=chromium node tests/browser-layout.cjs
BROWSER_ENGINE=firefox node tests/browser-layout.cjs
BROWSER_ENGINE=webkit node tests/browser-tracks.cjs
BROWSER_ENGINE=webkit node tests/browser-audio-upload.cjs
BROWSER_ENGINE=webkit node tests/browser-transfers.cjs
BROWSER_ENGINE=webkit node tests/browser-release-description.cjs
BROWSER_ENGINE=webkit node tests/browser-release-naming.cjs
BROWSER_ENGINE=webkit node tests/browser-posters.cjs
BROWSER_ENGINE=webkit node tests/browser-incoming-uhd.cjs
```

[browser-layout.cjs](browser-layout.cjs) checks all application routes plus UHD
settings at desktop, tablet, iPhone and narrow iPhone widths. It opens track
editing, advanced UHD settings and incoming-file confirmation, checks document
overflow, clipped form controls, small mobile input fonts, header badge stretching
beside multiline queue explanations and script errors,
and saves screenshots and a JSON report. Use `UI_SCREENSHOT_DIR` to choose the
output directory. The API data are deterministic fixtures; no real jobs change.

Other fixture suites cover queue controls, subtitle operations, release forms,
charts, quality metrics, prompts and the CPU monitor. Run suites sequentially:
some reuse preview-server ports. The track suite receives an actual HTTP upload
on port 8000 because WebKit's debugging protocol omits binary XHR bodies. Mouse
and keyboard reordering run in both engines; CDP touch injection is Chromium-only.

The real-media checks require the isolated APIs provided by
[container_media_preview.py](../../tests/container_media_preview.py) and
[container_screenshot_frame_picker.py](../../tests/container_screenshot_frame_picker.py).
Point `MEDIA_TEST_API` or `MEDIA_FIXTURE_URL` at those fixtures; never use the
mutating acceptance checks against production data.

Linux Playwright WebKit is an engine regression check. It does not replace
testing shipping Safari on macOS or iOS for native picker appearance, the
on-screen keyboard, browser chrome, hardware decoding or OS media controls.
Firefox uses the same narrow viewport and user agent fixtures with mobile-mode
emulation disabled, since Playwright does not support that option for Firefox.

`browser-douban-connection.cjs` requires the disposable Docker login fixture
(`DOUBAN_LOGIN_TEST_URL=http://douban-test-frontend:8080`). It exercises actual
noVNC pointer input, browser-cookie capture, API authentication and origin checks,
session reuse, viewer closure and profile removal. Its fake account never contacts
Douban. `douban-browser/tests/fixture.mjs` supplies the fake login page and provider
health endpoints. Never point this suite at production.
