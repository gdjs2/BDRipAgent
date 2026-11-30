# BDRip Agent expansion roadmap

> **Roadmap and historical baseline.** This document mixes proposals with findings
> from the stated baseline revision. It is not a current feature list. Use the
> [current guides](site/en/index.md) for available workflows and the
> [UHD contract](4k-foundation.md) for implemented HDR behavior.

The current application is a usable foundation. Extend it through three workstreams: complete the missing workflow operations, organize the website around those operations, and prepare a separate 4K path with encoding parameters left undecided. Preserve the working 1080p pipeline while adding these capabilities incrementally.

The functional findings below are based on the implementation at `209790a`. “Missing” means that the current user-facing workflow has no supported operation for the scenario, even when some lower-level machinery already exists. Proposed additions are distinguished from existing capabilities.

## Initial implementation

The first implementation adds:

- A source-wide removal endpoint and controls for manual uploads as well as discovered subtitles. Files remain retained, source tracks remain immutable, and active sibling tasks still fence removal.
- Explicit target languages and an alternative-search mode. A covered language can now be searched; existing duplicate results do not count as finding an alternative. Existing tracks remain until the user chooses a replacement.
- Library search and status filters, with variants grouped by unchanged source identity. Filter state is retained in the URL.
- A [4K workflow](4k-foundation.md) with explicit per-job settings, native HDR10/HDR10+/DoVi preservation, frame validation, final-container checks and SDR review previews. Preset and quality targets remain user choices. DoVi Profile 7 conversion requires explicit acceptance of base-layer-only output.
- An [Incoming files interface](../frontend/src/Incoming.tsx) with folder browsing, search, job references and confirmed permanent deletion of unused regular files. Retained jobs protect their sources; stale file identities, symlink paths and traversal are rejected.

F1 and F2 are therefore partially delivered: restore, explicit suitability/rejection state and persistent rejection history still need implementation. F3 and the broader site reorganization below remain roadmap work.

## 1 Complete the existing workflows

### The uploaded subtitle problem

At the audit baseline, the reported SUP problem had three connected causes:

1. Manual SUP uploads enter the shared inventory with `origin="upload"`. The removal handler explicitly accepts only `origin="discovery"`, and the website only renders removal controls for agent-found subtitles. This is an API restriction as well as a missing button. See [upload registration](../backend/app/subtitle_uploads.py), [removal](../backend/app/subtitle_removal.py), and [discovery controls](../frontend/src/SubtitleDiscovery.tsx).
2. [Language coverage](../shared/subtitle_discovery.py) counts subtitle presence, excluding forced and commentary tracks. It has no user judgement that a track is unsuitable. Unchecking a track for remux does not remove it from the inventory used for coverage.
3. “Search again” refreshes discovery but still searches and processes missing languages. The request has no target-language or replacement override, and [candidate processing](../worker/pipeline/subtitle_discovery.py) skips languages already covered. An unusable existing subtitle can therefore prevent acquisition of an alternative.

Simply exposing Delete would fix one route through the problem. A complete solution also needs **Reject or ignore this subtitle** and **Find another subtitle for this language**. Embedded source tracks need rejection or exclusion without changing the original MKV.

### Confirmed gaps and proposed additions

| ID | Baseline capability and missing operation | Proposed functionality | Priority |
| --- | --- | --- | --- |
| F1 | Manual and agent subtitles can be added; only agent-found tracks can be removed | Remove and restore uploaded or discovered tracks from the shared inventory, with safe handling of current selections and retained files | First |
| F2 | Discovery fills missing original-language, English and Chinese coverage; track presence is treated as coverage | Mark a track unsuitable independently of mux selection; search a chosen language even when one exists; retain rejection reasons and avoid reacquiring the same rejected result | First |
| F3 | Text uploads can queue, fail and retry; their input record has no edit, replacement or discard operation | Manage pending and failed imports: cancel, discard, correct language or SDH, and replace the file through an explicit new input revision | First |
| F4 | Automated alignment uses readable cues from embedded source tracks; no usable reference is a dead end | Choose a trusted reference, prepare eligible uploaded tracks as references, and provide an explicit manual alignment path with preview and checks | Next |
| F5 | Uploaded SRT/ASS/SSA can become PGS; embedded text subtitles are not selectable through the same conversion path | Convert a source text track directly into a selectable PGS track, reusing existing review and conversion stages | Next |
| F6 | Uploaded SUP is parsed and accepted with supplied timing and layout; it bypasses the text review and crop workflow | Preview supplied PGS, inspect timing and canvas, and optionally retime or crop a derived version before selection; preserve the original | Next |
| F7 | Movie title, year and IMDb identity are chosen at creation; there is no identity-edit endpoint | Correct identity or refresh metadata without throwing away an encode; version affected filenames, labels and release documents explicitly | Next |
| F8 | Crop and profile are chosen during scan and creation; re-encode changes CRF or bitrate only | Override automatic crop and change a profile through a controlled revision; rerun dependent analysis and encoding when necessary | Next |
| F9 | Failed reviews retry, and subtitle reviews accept guidance; completed source-track review cannot be selectively rerun | Re-review selected tracks with guidance while preserving video work and user overrides; scope agent instructions to the job or operation | Next |
| F10 | Best choices can be curated and final sets changed; there is no persistent candidate rejection state | Reject and restore screenshot candidates with reasons; keep rejected frames out of later suggestions. Expose the existing single-final-replacement endpoint in the UI | Later |
| F11 | Generating files approves shared release details; saving changed details revokes that revision | Explicitly revoke or suspend shared approval without editing a field as a workaround; show which encodes will generate automatically | Next |
| F12 | Failed quality measurement retries; a successful request always returns the existing task | Explicitly remeasure a completed encode when tools or options change, retaining prior reports and identifying the measured video revision | Later |
| F13 | Job removal also schedules generated-file deletion | Archive completed jobs independently of deletion, and expose pending or failed cleanup operations | Later |

These gaps are not an absence of the whole feature. Track names, flags and language overrides, subtitle continuation guidance, remuxing, re-encoding targets, final screenshot reselection, file regeneration and task cancellation already exist.

### Subtitle lifecycle contract

Implement F1–F3 together around a shared source inventory, rather than adding separate rules for every origin:

- Keep **origin**, **review suitability**, **language coverage**, **alignment-reference eligibility**, **per-encode mux selection**, and **removed state** distinct. A file can exist and be useful as evidence while being unsuitable for the final output.
- Removal means removal from the active inventory first. Retain files needed by existing outputs, active tasks, audit history or restoration. Never delete an embedded track from the immutable source file.
- Rejecting a track should not require lying about its language, setting a false Forced flag, deleting a whole job, or changing the source MKV.
- A targeted search should preserve the old track while looking for alternatives. Accepting the replacement is a separate decision. Make requested languages configurable instead of changing the movie's original language to manipulate discovery.
- Store rejected candidate identities or hashes and reasons. Allow a deliberate reconsideration, but do not automatically resurrect a rejected result on every search.
- Update coverage and shared revisions after inventory changes. Fence concurrent review and mux operations, and keep running task snapshots consistent.
- After a subtitle change, reuse the encoded video. Existing finished media stays unchanged until a remux succeeds; release files must identify which output revision they describe.

**Acceptance scenario:** upload an original-language SUP, decide it is unsuitable, reject or remove it, search specifically for an alternative, review and select the replacement, and remux both source variants without rerunning video encoding. Repeat for an embedded source subtitle, an agent-found subtitle, and a failed text import. Verify cross-job sharing, restoration, stale edits and active-task restrictions.

**Important dependency:** removing a bad subtitle is not enough when no readable alignment reference remains. [Current imports](../worker/pipeline/subtitle_imports.py) fail in that case. Add a trusted-reference or manual-alignment route; do not turn off timing checks and report automatic success.

### Code evidence for the remaining gaps

- F3: [import records and retry chain](../backend/app/subtitle_imports.py), [upload UI](../frontend/src/SubtitleUpload.tsx).
- F4–F6: [reference gathering and processing](../worker/pipeline/subtitle_discovery.py), [native extraction](../worker/adapters/source_tracks.py), [supported source tracks](../worker/adapters/media.py), [selection validation](../backend/app/track_choices.py), [PGS crop adapter](../worker/adapters/integrations.py).
- F7–F9: [creation and mutation routes](../backend/app/main.py), [review eligibility](../backend/app/services.py), [re-encode contract](../backend/app/reencode.py), [crop and encoding command](../worker/adapters/handbrake.py), [subtitle guidance](../backend/app/subtitle_guidance.py).
- F10–F13: [gallery actions](../frontend/src/ScreenshotGallery.tsx), [release approvals](../backend/app/release_defaults.py), [quality request idempotency](../backend/app/video_quality.py), [job cleanup](../worker/job_cleanup.py).

## 2 Organize the website around complete workflows

Use a movie and its source variants as the main workspace. Keep technical detail available, but put the decisions and resource operations in the same place. This is an incremental reorganization of the existing React application, not a replacement of the backend.

### Proposed navigation

```text
Library
  Movie workspace
    Overview
    Tracks and subtitles       Shared source inventory and review
    Encodes                    x264 / x265 / future 4K variants
    Screenshots                Shared pool / each variant's final selection
    Releases                   Each variant's approval and generated files
    Files and history          Current files / retained revisions / task logs
Activity
  Processing queue
  Agent activity
Settings
  Connections and readiness
  Profiles and defaults
  Agent instructions
  Storage and retention
```

Preserve existing job URLs and deep links during the transition. “Add another encode” should reuse the source and saved movie identity while keeping a separate encode configuration.

### Page changes tied to functionality

| Area | Arrangement and behavior |
| --- | --- |
| Library | Group source variants; add search and status filters; put actionable movies first. Fetch summary data rather than every task and artifact on each refresh. |
| Overview | Show one next action, remaining blockers, independent background work and the current output revision. Show failures in the operation they affect. |
| Tracks and subtitles | Put source, uploaded, agent-found, rejected and removed tracks in one manageable inventory. Row actions expose preview, select, reject, remove, restore, replace and search alternatives according to capability. Keep mux selection separate from suitability. |
| Subtitle search | Show coverage by language, the track providing it, why it counts, and “Find another.” Put pending imports and alignment problems beside the affected track. |
| Encodes | Use variant cards for configuration, analysis, progress and validation. Move CRF curves and raw encoder options into advanced detail. Show unconfigured 4K options clearly when the foundation is introduced. |
| Screenshots | Center the gallery, valid final selection and frame picker. Move strategy and decoder settings out of the primary task. Add keyboard image navigation and predictable dialog focus. |
| Releases | Provide a readiness checklist, approval scope, input revision, text copy and explicit downloads. Show whether existing documents are stale after a remux or metadata edit. |
| Settings | Consolidate readiness, profiles, agent instructions and retention. Do not make users read terminal logs to discover missing login or optional service configuration. |

Use consistent cards, spacing, typography, status colors, action menus and responsive layouts. Keep a stable page header and a compact primary-action area. Preserve drafts across navigation and reconnects, show field errors beside their inputs, and use an expandable detail panel for evidence and technical logs. These changes make the existing functions easier to discover without hiding expert controls or adding confirmation to routine actions.

**First website delivery:** improve the existing Tracks page and subtitle controls with F1–F3, then introduce the grouped Library and movie workspace. A visual refresh alone would not solve the reported blocker.

## 3 Prepare the 4K path

### Current boundaries

At the audit baseline, native dimensions alone did not make the complete workflow 4K-ready:

- [Source analysis](../worker/adapters/media.py) rejects HDR, Dolby Vision and wide-gamut inputs.
- [Release naming](../shared/naming.py) fixes `1080p.BluRay` and the existing profiles supply 1080p-oriented settings.
- [CRF integration](../worker/adapters/integrations.py) fixes measured CRF endpoints; the future 4K sampling policy is undecided.
- Validation, dynamic metadata, subtitle geometry, screenshot color conversion, browser preview and release classification must agree on the source and output formats.

### Foundation now and completion later

| Milestone | Scope | Acceptance |
| --- | --- | --- |
| K0 — Explicit 4K foundation | Define a 2160p workflow and stage contracts; leave encoder settings and presets unset; distinguish SDR, static HDR and dynamic metadata requirements | Configuration reports what is missing; existing 1080p behavior is retained; an unset profile cannot silently inherit a 1080p preset |
| K1 — Configured 4K SDR encoding | Connect a chosen profile to the existing encode and validation machinery; preserve cropped source dimensions; use explicit 2160p naming | Real synthetic UHD sample passes encoding, frame correspondence, remux and naming checks |
| K2 — Static HDR preservation | Capture mastering-display and content-light metadata and colorimetry; configure a deliberate HDR encode; validate the resulting bitstream | Metadata and pixel format are independently verified; no implicit tone mapping or unverified preservation claim |
| K3 — HDR10+ and Dolby Vision | Extract source dynamic metadata, apply an explicit profile and crop policy, inject when required, then validate before mux | Metadata corresponds to the encoded frames; supported DoVi profiles and conversion behavior are documented and tested |
| K4 — Whole 4K pipeline | Complete CRF policy, PGS handling, SDR review previews, screenshots, scoring and release labels | A representative full-length 4K release passes all stages with selected final presets |

The stage boundaries should be explicit:

```text
Inspect source and metadata
  → Prepare metadata required by the chosen output policy
  → Encode video and carry HDR/dynamic metadata with an explicit profile
  → Validate encoded frame correspondence
  → Validate the final video bitstream and HDR metadata
  → Prepare tracks and remux
  → Validate final container
  → Review screenshots and generate release files
```

HDR10 static metadata, HDR10+ metadata and Dolby Vision RPU are separate concerns. The [dovi_tool documentation](https://github.com/quietvoid/dovi_tool) describes RPU extraction and injection and profile conversion modes; [hdr10plus_tool](https://github.com/quietvoid/hdr10plus_tool) provides separate HDR10+ processing. Extracting and reinjecting metadata alone does not establish that a Dolby Vision profile or enhancement-layer conversion is correct. Tool selection and profile policy remain part of K3.

The follow-up implementation connects K0–K3 and the existing screenshot/release stages through an explicit UHD profile. Metadata injection occurs during native HandBrake encoding, followed by independent checks. Source rejection remains in the standard SDR profiles. See the [current support matrix and verification scope](4k-foundation.md); Profile 5 and enhancement-layer-preserving Profile 7 remain unsupported. K4 still includes representative full-length acceptance and choosing final presets/CRF sampling policy.

## Delivery sequence

1. **Complete the subtitle correction loop:** F1–F3 and the related track-management UI. This directly resolves the reported dead end.
2. **Build the 4K foundation independently:** K0 can proceed without choosing final presets or changing the default pipeline.
3. **Complete subtitle review and correction:** F4–F6, selected re-review from F9, and the consolidated Tracks workspace.
4. **Add controlled revisions:** identity correction, crop and profile revision, explicit approval revocation, and their downstream invalidation rules.
5. **Expand the site organization:** grouped Library, variant workspace, release checklist and settings, preserving old links.
6. **Finish later lifecycle operations and 4K acceptance:** F10, F12, F13 and K4 production tuning/full-length acceptance as policies and representative inputs become available.

Every implementation should preserve immutable sources, source-wide ownership, running-task snapshots and the current encoded video until replacement succeeds. Track or subtitle revisions should not restart an unrelated video encode. Validate the correction and rejection paths as well as successful creation.

## Review verification

The uploaded-SUP restriction and coverage behavior were checked directly, and eight targeted removal, import and coverage tests passed before implementation. The original discovery-only deletion route retains its compatibility contract; the new general added-subtitle route supplies manual-upload removal. Implementation regressions cover source sharing, coverage, duplicate alternative candidates, task fencing and the 4K contracts. No production jobs or subtitles were changed during the audit or tests.

Validation of the initial implementation passed 195 affected Python tests and 42 frontend tests. Two cases were skipped in the general Python image; the native UHD case was then run separately and passed with actual HandBrake encoding of an eight-frame 3840 × 2160 synthetic source. Python lint, frontend formatting, TypeScript/Vite build, and desktop/mobile browser checks for Library filtering and subtitle operations also passed.
