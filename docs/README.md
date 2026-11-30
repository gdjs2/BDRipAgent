# Documentation / 文档

**Read the current guides:** [English](site/en/index.md) · [简体中文](site/zh/index.md).
The root [README](../README.md) introduces the project; the guides describe how
to use, operate, and develop it. / 根目录说明介绍项目，指南负责使用、运维与开发。

## Preview locally / 本地预览

From the repository root, with Python 3.12+ and virtual-environment support:

```sh
python3 -m venv .venv-docs
.venv-docs/bin/python -m pip install -r docs/requirements.txt
python3 scripts/check_docs.py
.venv-docs/bin/mkdocs build --strict --config-file docs/mkdocs.yml
.venv-docs/bin/mkdocs serve --config-file docs/mkdocs.yml --dev-addr 127.0.0.1:8002
```

Open **<http://127.0.0.1:8002/BDRipAgent/>** (or the URL printed by MkDocs).
The preview uses a dedicated port; it does not start or modify the media stack.
Generated files go to the ignored `.cache/docs-site/` build directory.
Do not commit the generated site. Documentation dependencies are separate from
the Python application's dependencies.

在仓库根目录运行以上命令。预览使用独立端口，不启动或修改媒体服务；生成文件位于已忽略的
`.cache/docs-site/` 缓存目录，不要提交。文档依赖与应用依赖分开管理。

## Publish after review / 审阅后发布

The [Documentation workflow](../.github/workflows/docs.yml) builds pull requests
but does **not** deploy on push, pull request, or merge. To publish an approved version:

1. Merge the reviewed documentation into the default branch.
2. In GitHub **Settings → Pages → Build and deployment**, choose **GitHub Actions**.
3. In **Actions → Documentation → Run workflow**, choose the default branch and
   explicitly enable **Publish the reviewed documentation to GitHub Pages**.
4. Check the deployment environment and open its reported URL. The configured
   project-site address is `https://gdjs2.github.io/BDRipAgent/`.

The publish input defaults to false; dispatches from other branches only build.
Repository/account permissions and Pages availability must be configured by a
maintainer. If the owner, repository name, or custom domain changes, update
[site_url and repository links](mkdocs.yml) and links in the guides.

工作流会构建 PR，但 push、PR 或合并都不会自动部署。
审阅并合并到默认分支后，在 Pages 选择 GitHub Actions，再手动运行 Documentation 并勾选发布。
非默认分支的手动运行只构建。仓库权限与 Pages 可用性由维护者配置；地址变化时需同步修改配置和文档链接。

## Maintain both languages / 双语维护

Each English page has a Chinese page with the same basename. Keep their tasks,
limits, defaults, and safety-relevant behavior aligned. A short language link at
the top opens the corresponding page; the header language menu opens its language
home. A small [theme override](overrides/partials/language.html) selects English or
Chinese theme controls and the HTML language from the guide's path. Search indexes
both languages. It is one site, without runtime translation of guide content.
The [repository-link override](overrides/partials/source.html) removes the theme's
background GitHub statistics requests while retaining the source link.

Use short task-focused sections, tables for comparisons, and complete runnable
commands with prerequisites. Spell out where to run commands. Link to current
code for detailed contracts; do not copy large implementation histories into
the user tutorial. Mark plans and dated results explicitly. Verify new examples
against the implementation rather than copying a previous README.

每篇英文页面有同名中文页面，任务、限制、默认值和重要行为应同步。
页首链接切换对应页面，页眉语言菜单进入各语言首页；主题控件与 HTML 语言跟随指南路径，搜索支持中英文。
章节围绕操作目标组织，命令说明前提与运行目录，计划和历史结果必须明确标注。

## Publication boundary / 发布范围

Only [site/](site/) becomes Pages content. Nothing is copied automatically from
the repository root, runtime storage, acceptance reports, or screenshots elsewhere.
The workflow uploads only the generated site. All committed repository documents
still need a confidentiality review even when they are outside Pages.

Run [check_docs.py](../scripts/check_docs.py) to check repository documentation
links, bilingual page parity, and selected high-confidence sensitive-data patterns.
`--compare-env` additionally compares local `.env` credential values with document
text without printing values; it is optional and is not used in CI. The script
does not contact providers or scan Git history. It cannot determine image rights,
semantic confidentiality, or every secret format. Manually inspect new images and
examples. Never paste its potential findings' surrounding lines into public logs.

仅 [site/](site/) 作为 Pages 内容，工作流只上传构建产物。
其他已提交文档仍需审查。检查脚本验证链接、双语页面对应和部分高置信度敏感模式；
可选 `--compare-env` 在本机内部比对凭据，不输出值。脚本不扫描 Git 历史，不能替代图片和内容人工审查。

## Reference and historical documents / 参考与历史文档

| Document | How to use it |
| --- | --- |
| [Integration reference](integrations.md) | Detailed tool contracts and pinned versions; check current code for evolving behavior |
| [UHD contract](4k-foundation.md) | Technical HDR/DoVi format and validation boundaries |
| [Testing notes](testing.md) | Test harnesses and dated validation results; not a current CI status badge |
| [Original specification](impl.md), [additions](impl-add.md) | Historical requirements; superseded where the current implementation differs |
| [Open decisions](open-questions.md) | Current review topics and superseded assumptions |
| [Product roadmap](product-roadmap.md) | Proposals and baseline findings; not a feature availability list |
| [Dated acceptance report](e2e-review-2026-09-21.md) | Anonymized historical evidence, not a reproducible public-media fixture |
| [Documentation review](documentation-review.md) | First-version findings, publication limits, and maintainer review items |

历史设计、报告和路线图不能替代当前使用指南；测试结果只代表报告中描述的范围与时间。
