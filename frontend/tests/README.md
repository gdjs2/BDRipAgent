# Browser regression checks

[browser-rerip.cjs](browser-rerip.cjs) checks new-job ReRIP defaults, paired
requests, manual/IMDb/UHD filename previews, stale preview responses and Chinese
labels with disposable API fixtures. Run `node tests/browser-rerip.cjs` after
building; it uses port 4187 and never calls a production API.

The optional browser checks share [browser-engine.cjs](browser-engine.cjs).
Set `BROWSER_ENGINE=webkit` to check Safari's engine, or omit it for Chromium.
Playwright and its matching browser binaries must be available in Node's module
path; they are not production dependencies.
For a custom browser installation or launcher, set `BROWSER_EXECUTABLE` to its
absolute path. The launcher must match `BROWSER_ENGINE`.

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
BROWSER_ENGINE=chromium node tests/browser-movie-title.cjs
BROWSER_ENGINE=webkit node tests/browser-posters.cjs
BROWSER_ENGINE=webkit node tests/browser-incoming-uhd.cjs
BROWSER_ENGINE=chromium node tests/browser-preferences.cjs
BROWSER_ENGINE=webkit node tests/browser-preferences.cjs
```

[browser-layout.cjs](browser-layout.cjs) checks all application routes plus UHD
settings at desktop, tablet, iPhone and narrow iPhone widths. It opens track
editing, advanced UHD settings and incoming-file confirmation, checks document
overflow, clipped form controls, small mobile input fonts, header badge stretching
beside multiline queue explanations and script errors,
and saves screenshots and a JSON report. Use `UI_SCREENSHOT_DIR` to choose the
output directory. The API data are deterministic fixtures; no real jobs change.

[browser-workspace.cjs](browser-workspace.cjs) exercises grouped variants,
five-page navigation, contextual utilities, inspector drafts, screenshot frame
reservations, the live release preview, polling and legacy links. It checks 20
populated layouts from 320px through desktop widths. It supports `UI_TEST_DIST`
for an alternate production build directory.

Other fixture suites cover queue controls, subtitle operations, release forms,
charts, quality metrics, prompts and the CPU monitor. Run suites sequentially:
some reuse preview-server ports. The track suite receives an actual HTTP upload
on port 8000 because WebKit's debugging protocol omits binary XHR bodies. Mouse
and keyboard reordering run in both engines; CDP touch injection is Chromium-only.

`browser-profile-defaults.cjs` checks saved per-category profile defaults, paired
and UHD creation payloads, manual overrides, delayed/polled settings, and missing
defaults with disposable API fixtures. It supports `UI_TEST_DIST` and uses port 4186.

[browser-movie-title.cjs](browser-movie-title.cjs) checks shared IMDb title changes
across encoding variants while encoding or release work runs and after completion.
It covers deferred rebuilding, newer pending selections, regeneration errors and
same-title retries, cache refreshes, Chinese labels, and narrow layouts using
disposable API fixtures. Set `UI_TEST_DIST` to preview an alternate build directory.

[browser-preferences.cjs](browser-preferences.cjs) checks every application route
in English and Simplified Chinese, light and dark themes, and desktop/mobile
viewports. It also checks login preferences, blocked storage, cross-tab updates,
operating-system theme changes, mobile navigation, preservation of unsaved movie
and prompt drafts, and the exact release-details payload after a language
switch. Movie titles and editable/generated content remain untranslated. The
only mutation goes to a disposable release-details fixture.

By default these suites preview the production build in `dist`. Set
`UI_TEST_DIST` for the preference suite to preview an alternate build directory,
for example a build created with `npm run build -- --outDir /tmp/bdrip-ui-dist`.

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
