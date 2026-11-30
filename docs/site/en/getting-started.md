# Getting started

[简体中文](../zh/getting-started.md)

**Goal:** open your own BDRipAgent workspace with a complete source MKV ready to use.

## 1. Prepare the host

| Requirement | Notes |
| --- | --- |
| Linux | The deployment reads Linux host CPU statistics; Linux is the documented host platform |
| Docker Engine + Compose plugin | Your user must be able to run `docker info` and `docker compose version` |
| Bash, OpenSSL, `flock` | Required by the launcher; `flock` normally comes with util-linux |
| Storage | Room for input, extracted tracks, encoding attempts, final videos, and release exports |
| Network access | Needed for initial builds, Codex login/model requests, and any selected external integrations |
| Codex access | Required for agent-based track review and other agent operations |

There is no published minimum RAM or CPU specification. Begin with the default
queue limits and increase concurrency only after watching CPU, memory, and disk
use. The existing standard profiles can be slow; no fixed encode time is promised.

You do not need to install Python, Node.js, HandBrake, or FFmpeg on the host to
run the application. They are included in the images.

## 2. Choose storage and start

```sh
git clone https://github.com/gdjs2/BDRipAgent.git
cd BDRipAgent
./start.sh
```

For custom storage, copy `.env.example` to `.env` **before** running the launcher
and edit `STORAGE_ROOT`, for example to `/srv/bdripagent`. Keep the template's
credential placeholders; the launcher replaces them. Avoid overlapping source
and output locations. Ensure the account running the app can write to the storage.

The launcher creates storage folders, generates four independent credentials,
records your UID/GID, builds images, applies migrations, and starts the services.
The first build compiles HandBrake and other dependencies; later builds reuse
cached layers. Existing `.env` values and saved authentication are preserved.

!!! tip "NVIDIA is optional"
    On a host with NVIDIA drivers and NVIDIA Container Toolkit, use
    `./start.sh --gpu`. This enables GPU-assisted screenshot candidate scanning;
    final encoding still uses the selected software encoder. Keep `--gpu` on
    subsequent starts. CPU-only hosts can use ordinary `./start.sh`.

## 3. Sign in

Follow the terminal's browser/device instructions to log into Codex. This login
belongs to the agent service and is separate from the web application's token.
To defer it, use `./start.sh --no-login`, then run:

```sh
docker compose exec agent codex login --device-auth
```

Open **<http://localhost:8080>** and sign in using `API_TOKEN` from your local
`.env`. Do not paste that file into an issue or chat. The browser receives a
session cookie; you do not need to put the token in a URL.

The sidebar offers **Library**, **Incoming files**, **Queue**, **Agent Live**,
**Agent prompts**, and **System settings**. Language and theme controls are
available in the sidebar and on the login screen.

## 4. Add a complete MKV

Choose **Incoming files → Upload videos**, or copy a file into
`STORAGE_ROOT/incoming/` (`data/incoming/` by default).

When copying outside the app, transfer as `Example.Movie.mkv.partial` and rename
it to `Example.Movie.mkv` only when complete. The app cannot detect whether a
directly copied `.mkv` is still being written. Do not modify a source while its
jobs are active; path, size, and modification time identify shared source data.

Uploads default to a 256 GiB per-file limit. They stream to disk and do not
overwrite existing files. Cancelled or failed transfers remove their incomplete
upload. See [configuration](configuration.md) to change the limit.

## Remote access

Only the frontend port is published, bound to `127.0.0.1` by default. From your
own computer, replace `user@server.example` with your SSH destination:

```sh
ssh -N -L 8080:127.0.0.1:8080 user@server.example
```

Then open <http://localhost:8080> locally. For an HTTPS reverse proxy, configure
`BIND_ADDRESS` for your deployment and set `COOKIE_SECURE=true`. Preserve
streaming responses and WebSocket forwarding for live events and the Douban
viewer. Configure authentication and TLS before exposing the service beyond a
trusted host.

## Check and stop

```sh
docker compose ps
docker compose logs --tail=100 api worker encoder agent
```

Check that services are healthy, that the UI accepts your login, and that
Incoming files lists your source. Do not share raw logs without redacting them.

`docker compose down` stops the stack while retaining volumes and bind-mounted
files. It **also stops active encodes**; wait for them to finish first. Do not add
`--volumes` unless you intend to delete persistent volumes.

**Next:** [make your first encode](tutorial.md).
