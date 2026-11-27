# Synthetic HDR test metadata

[dovi8-rpu.bin](dovi8-rpu.bin) contains 16 generated Dolby Vision Profile 8.1 RPUs.
[dovi84-rpu.bin](dovi84-rpu.bin) uses the same configuration with `"profile":"8.4"`
for HLG-compatible Profile 8.4.
No movie or proprietary sample frames are included. Regenerate with
[dovi_tool 2.3.4](https://github.com/quietvoid/dovi_tool/releases/tag/2.3.4):

```sh
dovi_tool generate --json generator.json -o dovi8-rpu.bin
```

The generator input is:

```json
{"cm_version":"V40","length":16,"level6":{"max_display_mastering_luminance":1000,"min_display_mastering_luminance":1,"max_content_light_level":1000,"max_frame_average_light_level":400}}
```

Native regressions generate FFmpeg test patterns, inject this RPU with dovi_tool,
and mux a source MKV. dovi_tool is only needed to construct the test source;
production preservation uses HandBrake's compiled-in libdovi support.

The native HDR10+ test constructs a minimal one-window ST 2094-40 payload directly
and attaches it to generated HEVC test pictures. It avoids requiring a separate
HDR10+ tool or a media sample downloaded from a third party.
