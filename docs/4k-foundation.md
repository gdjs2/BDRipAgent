# 4K HDR and Dolby Vision workflow

Choose the **x265-uhd** profile when creating a single movie job. Source analysis opens a dedicated **Encode settings** page. Choose an encoder preset and either CRF or two-pass average bitrate; preset and target start empty. Optional tune and x265 parameters are per-job choices. The UHD workflow uses HEVC Main10 and native cropped source dimensions, with no upscaling. Existing 1080p profiles keep their SDR workflow and CRF Studio analysis. UHD CRF sampling and final production presets remain undecided.

## Supported formats

| Input | Encoded output |
| --- | --- |
| 4K SDR, progressive, square pixels, up to 10 bit | HEVC Main10 SDR |
| HDR10, BT.2020/PQ | HDR10 with mastering-display and content-light metadata preserved |
| HDR10+ | Frame-associated HDR10+ metadata passed through by HandBrake |
| HLG, BT.2020 | HLG |
| Dolby Vision 8.1 / 8.4 | Same single-layer profile and compatibility ID |
| Dolby Vision 7.6 | Profile 8.1 base layer, **only after explicit per-job opt-in**; enhancement layer is not retained |
| Dolby Vision 5, other profiles, 12-bit, interlaced or anamorphic input | Rejected with an explanation |

Profile 7 enhancement-layer preservation is outside this encoder's contract. Do not select base-layer conversion if you require the enhancement layer. Profile 5 needs a separate color-processing path; it is deliberately rejected.

## Pipeline and validation

1. Scan the source and authoritative crop; inspect stream and decoded-frame metadata.
2. Snapshot the user's preset, target, tune, extra parameters and Dolby Vision policy.
3. Encode with HandBrake's native x265 10-bit path and `--hdr-dynamic-metadata all`. HandBrake associates metadata with frames and adjusts Dolby Vision metadata when cropping. Static HDR metadata is carried by the same encode path. Separate post-encode injection is unnecessary.
4. Decode source and encoded video in full. Check dimensions, depth, colorimetry, frame count, timestamps, static metadata and expected Dolby Vision output profile.
5. Check decoded dynamic metadata counts and frame positions, plus HDR10+ payload hashes. For uncropped Dolby Vision preservation, require identical raw RPU payload hashes. Missing decoder evidence fails validation rather than asserting preservation.
6. Prepare selected audio/subtitle tracks and remux. Before publishing the final MKV, recheck HDR declarations and require identical HEVC codec configuration and coded NAL payload hashes. Normalize only byte-identical codec headers that MKV may repeat in its first packet; picture and dynamic-metadata NALs stay in stream order.
7. Use consistent SDR tone mapping for browser playback, frame inspection, screenshot candidates and final source/encode comparison pairs. The review transform is fixed Hable, 1000-nit peak to SDR BT.709; it is labeled as a review view. DoVi enhancement processing and display-specific dynamic tone mapping are not simulated. The downloadable encoded video retains HDR.
8. Generate the normal release files with 2160p and HDR/HLG/HDR10Plus/DV classification and the verified HDR/DoVi format in the NFO. UHD encoder summaries verify complete frame totals while allowing preset-dependent optional log lines. Existing quality measurement treats standard VMAF scores for HDR as informational.

Reports are retained as source/encoded HDR metadata, frame validation and final-mux validation artifacts. A failed preservation check prevents the output from advancing.

See [format checks and review conversion](../shared/hdr.py), [native encoding command](../worker/adapters/uhd.py), [metadata checks](../worker/adapters/hdr.py), [worker stages](../worker/pipeline/stages.py), and [UHD settings interface](../frontend/src/UHDEncoding.tsx).

## Worker build and installation

Rebuild the API, frontend and all worker roles before using this workflow. The [worker image](../worker/Dockerfile) builds checksum-pinned HandBrake 1.11.2 with **libdovi enabled**, using pinned Rust and cargo-c build tools. The previous worker binary lacks libdovi and drops Dolby Vision metadata even when the CLI flag is accepted. Validation catches that failure, but an old binary cannot complete a DoVi job. Rebuild the specialized encoder when no active encodes are running, following the normal encoder-update procedure.

The global `uhd_preparation` options remain empty for compatibility and planning. Actual jobs use the explicit [UHD profile](../profiles/x265-uhd.yaml) plus user settings. No sample regression preset or CRF should be interpreted as a production recommendation.

## Validation scope

Regression coverage includes real synthetic 3840 × 2160 HDR10, HDR10+, HLG and DoVi 8.1/8.4 encoding, with and without crop for DoVi 8.1; full frame metadata checks; final MKV bitstream identity; and HDR-to-SDR image conversion. The fixtures contain generated metadata and test patterns, with no film content. Profile 7 conversion is additionally guarded by API/policy tests. Representative full-length discs and display-device playback remain acceptance work before choosing final presets.

The implementation follows HandBrake's [HDR format contract](https://handbrake.fr/docs/en/latest/technical/hdr.html), [CLI metadata options](https://handbrake.fr/docs/en/latest/cli/command-line-reference.html) and [libdovi build requirements](https://handbrake.fr/docs/en/latest/developer/build-linux.html).

Validation completed across the full regression run and targeted reruns: 1,000 existing Python checks passed, with five skipped; all 11 HDR policy/native acceptance cases passed, including CRF and two-pass DoVi, 1080p PGS on a 4K HDR browser preview, and a fresh saved job through final torrent/NFO generation. The frontend build, 42 unit tests, three desktop/mobile browser suites, changed-file Python lint, formatting and Compose validation passed. Production services and incoming media were not modified during verification.
