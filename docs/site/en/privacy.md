# Privacy and publication

[简体中文](../zh/privacy.md)

**Self-hosting stores the workflow on your server; it does not make every
integration offline.** Review the data flows before processing private material.

## What can leave the host?

| Operation | Data used outside the server |
| --- | --- |
| Codex track review | Prepared metadata, OCR/subtitle evidence, local speech transcripts and relevant review images |
| Subtitle cleanup/alignment | Subtitle text, source dialogue references, metadata and review instructions |
| Subtitle discovery | Movie identity, language requirements, web searches and candidate downloads |
| Agent screenshot review | Selected source-derived frames/contact sheets, movie metadata and policy |
| Release naming | Movie descriptions and evidence used to suggest names/highlights |
| Metadata/poster lookup | Movie IDs/URLs and provider requests; selected cover images may be fetched through the proxy |
| TTG upload, when enabled | Final selected comparison PNGs and the required image-host authentication |
| Initial builds/model setup | Dependency downloads and local speech-model weight downloads |

The agent container does not mount whole source or completed videos. It receives
prepared evidence, which may still reveal dialogue, faces, titles, and plot details.
Local speech recognition runs on the server, but its transcripts can be sent for
agent review. Local screenshot filtering avoids screenshot model calls only;
it does not disable agent-based track review. The project does not currently
document a complete offline replacement for every agent workflow.

Model/account terms determine service-side retention. These docs do not promise
zero retention or a specific provider privacy policy.

## Keep these private

- `.env`, operator/internal tokens, provider cookies, image-host keys, and tracker passkeys.
- Codex authentication, dedicated Douban browser profiles, and cookie handoff volumes.
- Database dumps, local job manifests, raw logs, agent conversations, and imported subtitles.
- Source files, comparison images, and outputs you do not have permission to publish.

The app uses one operator credential rather than separate user roles. Anyone
with that credential can access powerful media and deletion operations. Use the
loopback binding or an authenticated HTTPS deployment appropriate to your network.

## Review release files before sharing

A **private torrent** flag does not encrypt the torrent or hide its announce URL.
A tracker passkey can remain embedded in `.torrent` files, saved release details,
snapshots, and backups. Treat the whole ART directory and ZIP as potentially
sensitive until inspected. BBCode/NFO may also expose filenames, media metadata,
image URLs, and user-entered content.

Generating a release is local. **Upload screenshots** explicitly sends images
to the external host; a returned image URL may be shareable beyond your account.
Torrent submission and seeding happen outside this app. If a credential leaks,
rotate it with the issuing service; deleting a Git file alone is insufficient.

## Publish project documentation safely

The Pages build copies only the curated `docs/site/` tree. It does not copy the
runtime data directory, historical reports, calibration PNGs, or credentials.
Repository files are still visible on GitHub when committed: excluding something
from Pages does not make it private in the repository.

Use fictional movie names and `example` domains for tutorials. For screenshots,
prefer synthetic content and remove addresses, paths, jobs, account names,
prompts, and tokens. Verify permission to publish embedded images and fonts.
The documentation theme uses local assets and system fonts, without an external
font service, background repository-statistics requests, or analytics configured.

Before proposing a documentation change, run the repository's documentation
checker and strict build, then inspect any new images manually. Automated
patterns cannot establish that every sentence, screenshot, or historical commit
is free of confidential information. Follow the
[maintainer guide](https://github.com/gdjs2/BDRipAgent/blob/main/docs/README.md).

For a suspected vulnerability or exposure, use the
[security reporting guidance](https://github.com/gdjs2/BDRipAgent/blob/main/SECURITY.md)
and avoid posting live secrets in an issue.
