# Douban web login

Open **System settings → Douban connection → Connect Douban**. A dedicated
Chromium browser opens in the embedded noVNC viewer. Complete the Douban login
and any QR, SMS, or captcha verification there. Cookies are captured automatically
and **Check connection** validates the login. **Done** closes the viewer while
retaining the browser and profile for future requests. **Reconnect Douban** opens
the viewer again; **Forget Douban login** removes the retained profile and disables
the saved cookies.

The `douban-profile` Docker volume stores the dedicated Chromium profile and an
explicit cookie snapshot, including session cookies needed after a restart.
`douban-session` contains only the handoff file consumed read-only by PT-Gen.
Neither volume belongs in Git or release artifacts. No passwords or cookie values
are returned by the application API. This service has no published host port or
Docker-socket access. The frontend authorizes both noVNC assets and WebSocket
connections with the existing operator session and checks request origins.

The browser captures changed cookies every five seconds and during explicit sync.
After an interactive viewer expires, normal background Douban visits every thirty
minutes can receive replacement cookies. The service restores a saved profile
after restart. It cannot guarantee that Douban keeps a login valid; a login or
verification challenge still requires the operator to reconnect.

PT-Gen reads the handoff before each request, so cookie changes need no environment
edits or restarts. The optional environment cookie remains a fallback until a
browser session has been saved. Forget writes an explicit empty handoff, preventing
an old environment cookie from silently reconnecting the account.

The image uses Debian Chromium, Xvfb, x11vnc, noVNC/websockify and a locked
Playwright Core dependency. Test using `tests/contract.mjs` in the image with
`--network none`; it signs into a fake local page and checks restoration, cookie
replacement and profile removal. The full viewer fixture is documented in
[the browser test guide](../frontend/tests/README.md).
