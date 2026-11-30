# Documentation review — first version

Prepared for maintainer review on branch `docs/bilingual-guides`.
Application baseline: `4d12901`. This review changes documentation and its build
checks; it does not exercise or alter the running encoding deployment.

## Deliverables

- Matching [English](../README.md) and [Simplified Chinese](../README.zh-CN.md)
  READMEs with a repository-owned SVG banner, quick start, scope, and guided links.
- [Bilingual documentation](site/index.md): installation, first encode, advanced
  workflows, configuration, operations, architecture, development/API, and privacy.
- A [MkDocs Material configuration](mkdocs.yml) with responsive navigation,
  search, system fonts, light/dark themes, local assets, and per-page language links.
- A [GitHub Pages workflow](../.github/workflows/docs.yml) that checks PRs and
  publishes only after an explicit manual dispatch from the default branch.
- [Contribution](../CONTRIBUTING.md), [security reporting](../SECURITY.md), and
  [documentation maintenance](README.md) guidance.

## Correctness findings addressed

The earlier root README had grown into a chronological feature log. It described
both old and new job-removal behavior, mixed two-pool and three-pool scheduling,
and retained a CPU-frequency description after the UI stopped displaying it.
The replacement follows the current workspace navigation and separates tutorials,
reference, operational procedures, and developer explanations.

Current guides explain source-wide choices and release approval, CRF preemption,
pause/restart limits, generated-file deletion, UHD limitations, and the difference
between native validation and subjective visual quality. Historical specifications,
test results, and roadmap material are marked as historical or proposed;
[open decisions](open-questions.md) no longer present superseded assumptions as facts.

## Confidentiality and publication review

The text review covers Git-visible Markdown, HTML, and SVG documentation, including
component READMEs and agent prompt resources. Local runtime data is not promoted
into documentation. Checks report only locations/categories, withholding matching
values. A local optional comparison checks `.env` credential values without printing
them. This is a working-tree review, not a full audit of code or Git history.

Two local job IDs and a real source filename in the dated acceptance report were
removed/anonymized. Historical measured results remain labeled as historical;
they were not rerun during this documentation change.

The site build input is restricted to [site/](site/). No runtime media, database,
logs, browser sessions, Codex credentials, old design previews, or calibration
PNGs are included in its artifact. Documentation now explains that agent evidence
can leave the host and that torrents/ART ZIPs can contain tracker passkeys.

### Maintainer review items

| Item | Disposition |
| --- | --- |
| No project-level license | Stated transparently in both READMEs; no license chosen on the maintainer's behalf |
| Existing film-image calibration references | Manually inspected; no visible account credentials, but publication rights are unverified. Excluded from Pages; retained because tests use them |
| Historical identifiers in previous commits | Working-tree report is anonymized; no history rewrite performed |
| Private vulnerability reporting | Conditional guidance added; no private address or service-level promise invented |
| GitHub Pages settings | Prepared, not enabled or published by this change; maintainer must configure Pages after review |
| Site language | One bilingual site; theme controls and HTML language follow the guide path, and each page links to its counterpart. Search indexes both languages |

The calibration references are [source](43631.src.png) and [encoded](43631.wiki.png).
Before redistributing them further, confirm rights or plan a synthetic replacement
together with the overlay calibration tests. Excluding them from Pages does not
remove their existing visibility in the GitHub repository.

## Validation

| Check | Result |
| --- | --- |
| Offline documentation scanner | Passed across 55 Git-visible Markdown/HTML/SVG documents; nine matching language pairs |
| Local credential comparison | Passed; no credential values printed or copied into documentation |
| Strict MkDocs build | Passed with no warnings |
| Rendered internal links and anchors | Passed across 20 HTML files, including the generated 404 page |
| Publication artifact exclusions | No runtime media, torrents, databases, logs, credentials, or calibration images in the generated site |
| Chromium layout checks | 57 checks: 19 guide pages at 1440, 390, and 320 px; no page overflow or broken content images |
| Language, theme, search | Corresponding-page switching, Chinese HTML language, dark mode, and English/Chinese search passed |
| Browser errors and external requests | Zero JavaScript errors, failed HTTP responses, or external resource requests in the isolated check |

Visual inspection included desktop, Chinese mobile, and dark-mode captures.
The dark theme uses a dedicated readable link color. The browser harness served
only the built site in a disposable container with networking disabled; it had
no production mounts or credentials. Runtime encoding tests and an actual hosted
GitHub Pages deployment were not run for this documentation-only change.

## Review order

1. Read either root README to assess the introduction and visual presentation.
2. Follow installation → first encode in your preferred language.
3. Check operations/deletion wording, shared release approval, and privacy.
4. Review architecture/development for contributor accuracy.
5. Review the publication workflow and the unresolved maintainer items above.

中文审阅顺序：先看[中文 README](../README.zh-CN.md)，再按[安装入门](site/zh/getting-started.md)
→ [首次压制](site/zh/tutorial.md)阅读，重点检查删除、共享批准、升级与隐私说明，
最后审阅开发文档和发布流程。当前未发布 Pages，也未替维护者选择许可证或重写历史。
