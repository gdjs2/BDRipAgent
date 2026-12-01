# BDRip Agent frontend

The studio interface uses the existing React, Vite, React Query and router
stack. API contracts, encoding decisions and artifact generation are unchanged.

## Movie workspaces

Each movie has five pages: Overview, Video, Tracks, Review and Release. Overview
separates decisions from running work. Video combines calibration and progress,
choosing its initial view from the encode state and retaining the user's choice
during polling. Tracks uses one inspector and a shared confirmation bar; Review
offers a remembered Strip/Overview picker, on-demand Quick Look inspection and
a final-selection tray. Release places the editor
beside a live draft or the generated package.

Files and Activity open as keyboard-accessible drawers without unmounting
editors. Previous `crf`, `encode`, `screenshots` and `artifacts` links remain
supported. Source-shared track choices, Best frames and release details remain
distinct from each encode's video, final pairs and generated files.
The library groups unchanged-source variants into one movie row. Queue shows
running processing lanes while preserving the waiting order. Agent Live keeps
a selected conversation visible while background events continue.

[workspace.css](src/workspace.css) defines the composition and responsive
layouts; [workspace-model.ts](src/workspace-model.ts) maps legacy pages and the
focused video state. Backend workflows and media formats remain unchanged.

## Appearance and language

The sidebar, login screen and System settings provide appearance and language
controls. Supported appearances are Light, Dark and System. Supported interface
languages are English and Simplified Chinese. Defaults follow the browser's
supported language preferences and operating-system appearance.

Preferences are browser-local, stored under `bdrip.ui.theme` and
`bdrip.ui.language`. They synchronize across tabs and remain usable in memory
when storage is blocked. Changing them re-renders existing components without
remounting editors or clearing drafts. The initial appearance is applied before
the stylesheet loads.

The screenshot picker independently remembers Strip or Overview under
`bdrip.ui.screenshotLayout`. Both layouts keep draft choices while switching
views. Clicking an image opens Quick Look with full-resolution source/encode
inspection, Fit/100% zoom, arrow-key navigation, and optional preview-only shadow
lift. Esc returns to the picker without moving its scroll position.

## Design system

[studio.css](src/studio.css) defines semantic colors, spacing, surfaces and the
responsive application shell. Existing tool styles in [style.css](src/style.css)
consume the same color tokens. Add new colors to the theme palettes rather than
hardcoding a light or dark component color. Chart renderers use
`themeColor()` and subscribe to preference changes because canvas cannot resolve
CSS custom properties itself.

The interface self-hosts the Latin subset of Geist; Chinese text uses platform
font fallbacks. The font license is included in
[public/fonts/geist-LICENSE.txt](public/fonts/geist-LICENSE.txt). Loading the UI
does not contact a third-party font service. Library artwork uses an existing
selected Amazon cover through the existing image proxy, or a local decorative
fallback; it never starts metadata or generation tasks.

## UI localization boundary

Use `t` from [i18n.ts](src/i18n.ts) for frontend-authored labels, instructions,
notifications, placeholders and accessibility names. English source messages
are the keys and fallback text. Add Simplified Chinese translations in
[locales/zh-CN.ts](src/locales/zh-CN.ts). Use named placeholders for complete
dynamic messages, for example:

```tsx
t("Move {value1} up", { value1: trackName })
```

Translate UI labels at render time. Keep machine identifiers used by logic,
filters, CSS state and API requests independent of their translated labels.
Unknown service messages fall back to their original text.

**Never translate content destined for generated files or editable fields.**
Movie names and metadata, track names and language codes, prompt bodies, agent
responses, source paths, filenames, logs, commands, JSON reports, NFO, BBCode,
torrents and checksums retain their original content. Preferences must not be
included in API payloads or influence backend generation. Labels surrounding
these values may be translated; the values themselves must be preserved.

## Development and validation

```sh
npm install
npm run dev
npm test
npm run build
npm run format:check
```

The unit suite checks translation coverage and placeholder parity, language
fallbacks, blocked storage, preference notifications and execution-status
semantics. See [tests/README.md](tests/README.md) for browser regression setup.
The new preference suite checks both languages and themes across application
routes, mobile navigation, operating-system changes, persistence, drafts and
unchanged release payloads using disposable API fixtures.

## Docker preview beside the existing application

From the repository root, with the existing application running:

```sh
docker compose -f docker-compose.preview.yml up -d --build --wait
```

Open `http://127.0.0.1:8081` and use the existing application access token.
For a remote SSH workspace, forward port 8081 to your local machine. The default
binding remains loopback, matching the existing deployment on port 8080.

This creates the separate `bdripagent-studio` Compose project and a distinct
frontend image. It connects to the existing `bdripagent_default` Docker network
and uses its `api` and `douban-browser` services. No database, worker or media
mount is duplicated, and the existing frontend is not recreated. **The preview
shares live jobs and settings with the existing application; actions taken in
either frontend affect the same data.** Theme and language remain independent
browser preferences for each port.

Optional environment overrides are `PREVIEW_PORT`, `PREVIEW_BIND_ADDRESS`, and
`PREVIEW_BACKEND_NETWORK`. They do not reuse the normal deployment's `PORT`.
For example, `PREVIEW_PORT=8082 docker compose -f docker-compose.preview.yml up
-d --build --wait` exposes the preview on port 8082 instead.

To stop only the preview:

```sh
docker compose -f docker-compose.preview.yml down
```
