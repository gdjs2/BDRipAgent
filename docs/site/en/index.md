# Start here

[简体中文](../zh/index.md)

**BDRipAgent turns an already-ripped MKV into an encode you can inspect and package.**
It runs the media tools in containers and brings the decisions into your browser.

<div class="grid cards" markdown>

-   **Make your first encode**

    Prepare a Linux host, start the app, and follow a complete source-to-release tutorial.

    [Install →](getting-started.md) · [First encode →](tutorial.md)

-   **Refine your workflow**

    Import tracks, work with HDR, choose screenshots, and revise an existing output.

    [Advanced workflows →](advanced.md)

-   **Run it reliably**

    Configure storage and integrations, understand the queue, and update safely.

    [Configuration →](configuration.md) · [Operations →](operations.md)

-   **Develop and contribute**

    Understand the services, set up a development environment, and verify changes.

    [Architecture →](architecture.md) · [Developer guide →](development.md)

</div>

## What you control

You confirm the audio and subtitle tracks, the encoding target, and the final
screenshot pairs. Release generation requires saved release information; an
approved revision can be reused by other encodes of the same source.
AI suggestions remain reviewable, and media commands use validated inputs.

## Terms used in these guides

| Term | Meaning |
| --- | --- |
| Source | The complete input MKV; the app does not rip discs |
| Job / variant | One encoding workflow for a source and profile |
| Profile | The encoder settings used for analysis and encoding |
| CRF | Constant Rate Factor; a quality target whose resulting bitrate depends on the content |
| Remux | Combine encoded video and selected tracks into an MKV without re-encoding video |
| PGS / SUP | Bitmap subtitle format / its common standalone file extension |
| SDH | Subtitles for deaf and hard-of-hearing viewers, including relevant sound descriptions |
| Best / final | The shared curated screenshot list / the pairs chosen for one encode |
| Release | Locally generated posting files, hashes, torrent, and media package |

The UI supports English and Simplified Chinese. These guides use English control
names so they also match diagnostic messages. Theme and language choices are
stored in your browser and do not translate movie names, logs, or release content.

Read [privacy and publication](privacy.md) before sending private media evidence
to an agent or exporting a release containing a tracker passkey.
