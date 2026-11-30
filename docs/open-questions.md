# Open decisions and superseded assumptions

Use the [current guides](site/en/index.md) / [中文指南](site/zh/index.md) for
available behavior. This page replaces an older set of assumptions that no
longer described the implementation.

## Decisions still worth reviewing

1. **Project license.** There is no root license file. Choose the intended license
   and review third-party obligations before describing the project as open source.
2. **Public media fixtures.** The existing calibration PNGs contain feature-film
   imagery. Confirm publication rights or replace them with synthetic references
   while deliberately recalibrating the affected tests. They are excluded from Pages.
3. **Production quality presets.** UHD preset and target are explicit per-job
   choices. Representative full-length and playback-device review remains necessary;
   synthetic regression presets are not production recommendations.
4. **Screenshot spacing.** The default is 30 seconds across same-source variants.
   Short content may not provide enough valid pairs. Decide whether a separate
   documented policy is needed rather than silently weakening the current checks.
5. **Naming scope.** Current release naming follows WiKi conventions. Broader
   release-group, edition, and resolution policy should be an explicit feature.
6. **Private reporting and support.** A private security contact/reporting channel,
   supported-version policy, and response expectations have not been established.

## Earlier assumptions that are now superseded

| Earlier note | Current behavior |
| --- | --- |
| Only SDR/progressive workflows exist | Standard profiles retain that boundary; a separate UHD HDR/DoVi workflow exists |
| The agent always chooses screenshots | Local filtering is the default; optional agent review suggests frames |
| Best 15 / fixed seven-frame output | Agent recommendation count defaults to 30 (2–40); humans choose 1–15 final pairs |
| Release files are future work | Local BBCode/NFO/MD5/torrent generation is implemented; submission and seeding remain external |
| Job removal only hides the record and retains generated files | Removal schedules generated-file cleanup while preserving the source |
| Encoding, CRF and other tasks have three independent limits | Encoding and CRF share a pool; other tasks have a separate pool |
| CPU panel always reports a meaningful current frequency | Frequency display was removed; do not infer it from advertised CPU speed |

These distinctions are based on the implementation reviewed for this documentation
revision. Historical specifications and reports are retained as context, with
their status marked at the top.
