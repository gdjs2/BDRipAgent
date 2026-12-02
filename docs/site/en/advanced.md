# Advanced workflows

[简体中文](../zh/advanced.md)

Start with the [first-encode tutorial](tutorial.md). These workflows reuse the
same source, review evidence, and task history.

## Import subtitles

In **Tracks → Add subtitles from a file**, upload SRT, ASS/SSA, or PGS `.sup`.
Text files support UTF-8/UTF-16 and are limited to 16 MB; SUP files to 128 MB.
Confirm language and SDH, then review the result before selecting the track.

Text imports undergo agent cleanup, language/SDH review, alignment against source
subtitles, local PGS conversion, and crop checks. They become selectable only
after required checks succeed. ASS styling is normalized to plain subtitle text;
font attachments are not uploaded. Manual SUP imports keep the supplied timing
and layout, so inspect them yourself.

**Uploaded subtitle reviews** provides status, cancellation, retry, and retained
original downloads. If a review fails, use **Add guidance & continue review**.
Completed batches are reused; **Re-review all cues with this guidance** applies
your instructions to completed work too. A new import requires fresh track
confirmation, even if you leave it unselected.

## Find missing or alternative subtitles

Use **Tracks → Find missing subtitles**, or opt into discovery when creating a
job. Discovery covers verified original languages, English, Simplified Chinese,
and Traditional Chinese. Choose target languages or **Find alternative** when an
existing subtitle is unsuitable.

The agent searches for editable single-language subtitles, ranks candidates,
and reviews the text. The worker checks downloads and independently verifies
timing alignment using dialogue matches across the movie. A mismatched cut,
nonlinear drift, or insufficient evidence requires human intervention. Accounts,
captchas, and paywalls are not bypassed. PGS-only search results are left for
manual review; automatic imports require editable text.

Review provenance, cleanup changes, timing scale/offset, warnings, and any critical
issues. A converted subtitle is not a guarantee of translation accuracy. Imports
remain unselected until you choose them. Unwanted uploads or discovered tracks
can be removed from the shared inventory when source tasks permit; embedded
source tracks remain immutable. Existing MKVs change only after remuxing.

## Import audio

Use **Tracks → Add audio from files → Upload & review audio**. You can upload up
to 32 files per batch, up to 16 GB each. Inputs include AC3/EAC3, DTS, TrueHD,
FLAC, WAV, AAC/M4A, MP3, Opus, Ogg, and single-track MKA. Each must contain one
audio stream and no video or subtitles.

The worker reviews properties, samples, optional local speech transcripts, and
agent comparisons. Resolve uncertain language and flags yourself. Reviewed audio
remains unselected until chosen and is copied without re-encoding.
**Audio timing is used as supplied:** check sync and that it belongs to the same
cut. Duration warnings do not constitute automatic alignment. Interrupted batches
retain received files and offer **Review pending audio**.

## Refine screenshot choices

| Control | Result |
| --- | --- |
| Local filtering | Technical filtering and B-frame checks; curate Best yourself |
| Agent review | Semantic suggestions; default 30 recommendations, adjustable from 2–40 |
| Refresh best N | Re-review the prepared pool in agent mode |
| Find 15 more screenshots | Sample new windows and append eligible frames; Best and final choices are preserved |
| Open frame picker | Scrub a silent preview or jump to a zero-based source frame |
| Previous / Next B/B frame | Find the nearest verified source/encode B-frame pair |
| Add frame to pool | Queue a capture; add it to Best manually afterward |

The shared **Best** list follows source frame numbers. A saved frame may be
unavailable in a sibling encode when that encode lacks a matching B-frame.
Final choices and spacing reservations remain per encode. Local filtering cannot
reliably identify spoilers or credits; inspect the images. If too few frames
qualify, add another batch rather than assuming the constraints were relaxed.

NVIDIA scanning falls back to CPU on initialization or unsupported-codec failures.
Decode errors after output begins fail the attempt; select CPU and retry. Final
full-resolution rendering uses CPU decoding and rechecks both picture types.

## UHD, HDR, and Dolby Vision

Choose **x265-uhd** for a single movie job. Its **Encode settings** page requires
an explicit preset and either CRF or two-pass average bitrate; these start empty.
It uses HEVC Main10 and native cropped dimensions without upscaling. It does not
use the standard 1080p CRF Studio flow.

| Source | Supported output |
| --- | --- |
| Progressive square-pixel 4K SDR, up to 10 bit | HEVC Main10 SDR |
| HDR10 / HDR10+ | HDR with static / frame-associated dynamic metadata preservation checks |
| HLG | HLG |
| Dolby Vision 8.1 / 8.4 | Same single-layer profile and compatibility ID |
| Dolby Vision 7.6 | Profile 8.1 base layer only, with explicit opt-in; enhancement layer is discarded |
| Dolby Vision 5, other unsupported profiles, 12-bit, interlaced, anamorphic | Rejected |

Validation checks decoded metadata and the final muxed bitstream. Missing
preservation evidence fails the stage. Browser playback and comparisons use the
same SDR review transform; they do not simulate a Dolby Vision display. Standard
VMAF scores on HDR are informational. Full-length material and device playback
still need your review before choosing production presets.

## Remux or re-encode

After active work finishes, **Tracks → Edit tracks & remux** lets you change
tracks, order, names, flags, or language codes. **Save choices & remux** reuses
the validated encoded video and retained tracks; the source is still required
for chapters and tags. Shared choices can remux finished sibling variants too.
Screenshots are rendered again for updated labels. Regenerate release files
when required.

To change quality, use **Video → Encode Status → Re-encode video**. Choose a new
CRF or bitrate. It reuses the saved codec/profile and crop; changing profile or
crop requires a new job. Validation and downstream review run again. Sibling
encodes are not restarted.

Failed replacements preserve the previous video. **Successful replacements
remove superseded video files**, including exported video copies. Older metadata
uses the retention period in `OUTPUT_BACKUP_DAYS`; it is not a video backup.

## Metadata, prompts, and ZIPs

In **Release**, generate a description from an IMDb, Douban, or TMDB URL, review
the editable draft, and save. Verified Chinese metadata can trigger a naming
suggestion; identity conflicts or missing evidence require review. The movie
information panel shows verified IMDb, TMDB, and Douban IDs with links. The
separate poster panel offers IMDb and Douban galleries; replacing the cover
preserves the PT-Gen description body. Connect Douban in **System settings →
Douban connection** if required.

IMDb job lookup, default covers, poster galleries, and release documents share the
`imdbinfo` client, pinned to 0.16.1. It uses GraphQL instead of the failing HTML
reference pages. PT-Gen descriptions use a separate GraphQL client. To apply this
fix, follow the [safe update procedure](operations.md#update-safely) and rebuild
the API, worker, and encoder images; restarting existing images is insufficient.
Jobs with an IMDb ID stop release generation for retry if metadata is unavailable.
Manual jobs without an IMDb ID retain the title/year fallback.

**Agent prompts** edits shared instructions. Each task attempt freezes its prompt
versions; saving does not change running tasks or rerun completed work. Retry after
saving to use a new revision. Evidence and output schemas are supplied separately.

Enable **System settings → Generate artifact ZIP downloads automatically** to
prepare complete ART bundles for download. It is off by default, needs roughly
one extra copy of the release size, and serializes preparation. Turning it off
preserves existing ZIPs and individual downloads.

## Downstream smoke test

After CRF analysis, **Test the remaining steps → Run smoke test — skip encoding**
exercises remuxing, screenshot review/rendering, and release preparation using
source video. Outputs are labeled **SMOKE-TEST** and encode validation is
**SKIPPED**. This does not verify encoding quality or cropped-subtitle alignment.
Use a separate job for an actual encode. Real I/O, decoding, and selected agent
calls still run.
