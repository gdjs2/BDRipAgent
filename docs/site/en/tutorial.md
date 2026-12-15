# Your first encode

[简体中文](../zh/tutorial.md)

**Goal:** take one complete MKV through track selection, encoding, screenshot
review, and local release generation. Start with a 1080p progressive SDR source;
for HDR or 4K, follow the [UHD workflow](advanced.md#uhd-hdr-and-dolby-vision).

## 1. Create the job

Open **New movie job** and choose a source from Incoming files. Enter an IMDb ID
or title URL and select **Look up IMDb** to fill the title and year. You can also
leave IMDb empty and supply them manually. Check identity before creating the
job; correcting a wrong movie identity later is not a supported edit workflow.

Choose the matching live-action or animation profile. The form can create both
x264 and x265 variants; select one codec for a simpler first run. Each variant
has its own encoding target and final screenshots, while source evidence and
several user choices are shared.

For a replacement release, enable **ReRIP** before creating the job. It defaults
to off and adds uppercase `RERIP` directly after the year, for example
`Example.Movie.2026.RERIP.1080p.BluRay.x265.10bit-WiKi`. The filename preview
works with manually entered or IMDb titles. The flag applies to both variants
when creating a pair, but is not inherited by separately created jobs using the
same source. It cannot be toggled on existing jobs. Retries and later title changes
retain each job's choice. Final media and release packages use the marked name;
the movie title, source, and encoding settings stay unchanged.

Keep **Local filtering** for screenshots if you want to curate the frames
yourself. This disables the screenshot agent only; track review still uses Codex.
Leave automatic subtitle discovery off until you are familiar with the workflow.

After creation, open the movie workspace. **Overview** shows progress and actions
that need input; **Video**, **Tracks**, **Review**, and **Release** hold the main
work. **Files** and **Activity** open the output browser and task history.

If IMDb supplied several names, use **IMDb title** below the workspace heading
and **Change title for all variants** to choose another saved name. The choice
applies to every variant of the same unchanged source, including variants created
later. It changes the display name and release naming without restarting video
encoding or changing the IMDb identity and year.

You can also change the title while release files are being generated or after
completion. The workspace immediately shows the requested name. A running output
task finishes with its original snapshot, then the app remuxes the retained encode,
redraws the selected comparisons, and regenerates release files and any enabled
ZIP download. Existing selections and approved release details are reused. The
normal track and screenshot confirmations still apply before work proceeds. The
workspace shows progress or an error; **Retry title update for all variants** retries
after missing inputs have been restored. Further changes use the latest name.

## 2. Review and confirm tracks

The worker scans the source and starts track review alongside CRF analysis.
Supported audio and PGS subtitles are extracted and analyzed before selection.
Descriptions arrive incrementally in **Tracks**; prompts and responses are
available in **Agent Live** and the job's activity.

1. Read the audio comparison and subtitle language/SDH findings.
2. Select the tracks you want to retain. Expand **Details & edit** to correct
   names, language, Default, Forced, SDH, Commentary, or Audio description flags.
3. Resolve unknown flags for any selected track. Skip a subtitle whose language
   cannot be established, or provide a supported manual correction.
4. Drag handles to reorder within audio or subtitle groups, then **Confirm tracks**.

Language codes such as `en`, `zh-Hans`, and `zh-Hant` describe content; the label
alone is not evidence. Original-language choices are shared by source and drive
the Matroska Original flags. You can revise choices while video work continues;
track editing locks when preparation for remux starts.

!!! note "Shared choices"
    Saving tracks updates other variants of the same unchanged source. Finished
    siblings can automatically remux. If another variant saved while you were
    editing, load the latest shared choices before saving again.

## 3. Choose an encoding target

Open **Video → CRF analysis**. CRF Studio samples the selected profile and crop.
The chart relates measured video bitrate to average B-frame QP. A sample estimate
helps you choose; it does not guarantee a full-film bitrate or visual result.

| Mode | Choose it when… | Enter |
| --- | --- | --- |
| Constant quality (CRF) | You want a quality target and can accept a variable output size | A CRF value |
| Average bitrate (2-pass) | You want a target average video bitrate | Video bitrate in Mbps |

You can pin a point on the chart and use **Use CRF** or **Use bitrate for 2-pass**,
or enter a target directly. Estimates outside the sampled range are marked as
extrapolations. Lower CRF generally means higher quality and a larger file; there
is no universal recommended value for every film.

Choose **Confirm & add to queue**. The saved configuration includes the profile
snapshot, crop, rate-control mode, and target. Final encoding does not depend on
keeping the browser open.

## 4. Follow encoding and validation

**Video → Encode Status** shows the actual settings, command, progress, and
two-pass state. **Queue** shows scheduling and **Activity** keeps past attempts
and logs. A CRF task can temporarily preempt an encode; see
[queue behavior](operations.md#understand-the-queue).

After encoding, the worker fully decodes source and output, checks frame counts,
timestamps, geometry, and format metadata, then remuxes the selected tracks.
If track choices are still missing, the job waits for you.
VMAF/XPSNR measurements run separately after validation; they do not block remux
or release generation. Use scores alongside visual inspection.

!!! warning "Pause is not a restart checkpoint"
    **Pause encoding** keeps the existing process and progress. Restarting the
    encoder container loses that process and requires a fresh encoding attempt.

## 5. Choose your comparison images

Open **Review** after the candidate scan. In local mode, **Best starts empty**:
browse **Shortlist**, open full-resolution previews, and choose **Add to best**.
If you selected agent review, inspect its recommendations before confirming.

Choose **1–15 final pairs** from Best, then **Confirm N & render**. Both source
and encoded images must be verified B-frames. Final choices must be at least
30 seconds apart by default, including reservations in other variants of the
same source. The page explains unavailable or conflicting frames.

The renderer matches timestamps, applies the authoritative crop, and exports
separate full-resolution PNGs with labels. **Final** shows the exported set.
You can return to Best and render a different selection later.

## 6. Save release details and generate

Open **Release**. You may draft details while encoding; generation waits for
the final video and rendered comparisons.

| Field | What to check |
| --- | --- |
| Chinese name | Review generated suggestions; supply it manually when evidence is insufficient |
| Source | Original disc/release description, not a filesystem path; dotted-name conversion is optional |
| PT-Gen description | Editable BBCode body; poster selection is saved in the separate poster panel |
| Extra description | Separate text beside the title heading |
| Tracker announce URL | The destination's actual announce URL; any passkey is sensitive |
| Upload screenshots | Off by default; enabling it sends selected images to the TTG image host and requires a token |

Choose **Save details**, review the content, then **Generate files**. It creates
BBCode, NFO, MD5, encoder notes, and a private torrent with piece verification.
Without uploads, the BBCode comparison section has no hosted images. Generation
does not submit the post, announce the torrent, or start seeding.

Generating approves the saved release-information revision for the source.
Other variants can reuse the approved revision and shared Best list when valid
per-encode screenshot choices are available. Saving changed release information
revokes the old approval. Inspect siblings before approving a shared revision.

## 7. Inspect and download

Use **Release** or **Files** to preview text and download artifacts. The standard
layout under `STORAGE_ROOT/artifacts/` is:

```text
<UTC timestamp> [ART] <release-name>/
  <release-name>/
    <release-name>.mkv
    <release-name>.nfo
    <release-name>.md5
  <release-name>.bbcode.txt
  <release-name>.encoder.txt
  <release-name>.torrent
```

The torrent payload contains the inner MKV, NFO, and MD5 files. Naming currently
uses the WiKi conventions; do not assume the release-group suffix is configurable.
ZIP preparation is optional and needs approximately another release-sized copy
of disk space. Download the MKV for original-quality playback; the browser player
uses compatibility segments, and HDR review views are tone mapped to SDR.

**Before sharing:** verify tracks and sync, watch representative scenes, inspect
the text and images, and keep passkey-bearing files out of public repositories.
Continue with [advanced workflows](advanced.md) or [operations](operations.md).
