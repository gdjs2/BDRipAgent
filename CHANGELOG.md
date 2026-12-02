# Changelog / 版本记录

## Unreleased / 未发布

- Share IMDb title changes across every variant of an unchanged source. Accept
  changes during release generation or after completion and regenerate the mux,
  selected comparisons, release files, and enabled ZIP without re-encoding video.
  Persist pending changes across API restarts and wait for active output tasks.
  Keep the separate API/frontend preview on port 8081.
- IMDb 片名修改同步至同源全部版本；发布生成期间或完成后也可改名，并复用编码视频
  重建混流、已选对比图、发布文件及启用的 ZIP。待处理请求可跨 API 重启恢复，
  自动等待正在运行的输出任务结束，独立 API/前端 Compose 预览仍使用 8081 端口。

- Restore IMDb job lookup, default covers, poster galleries, and release metadata
  with the shared GraphQL client upgrade. Add real-client transport regressions
  and independent PT-Gen IMDb contract checks.
- 升级共享 GraphQL 客户端，修复 IMDb 任务查询、默认封面、海报图库与发布元数据获取；
  增加真实客户端传输回归测试及独立 PT-Gen IMDb 契约检查。

## v0.1.0-beta.1 — 2026-11-30

BDRipAgent's first public beta. This is a prerelease for self-hosted evaluation;
interfaces and workflows can change before a stable release.

### Included

- A browser workspace for already-ripped MKVs, with English/Simplified Chinese,
  light/dark themes, source variants, progress, and task history.
- Track inspection and review, external audio/subtitle imports, subtitle repair
  and alignment, and human confirmation before processing.
- CRF analysis, CRF/two-pass encoding, a separate UHD/HDR workflow, validation,
  remuxing, and background video-quality measurements.
- A shared encoding/CRF queue that prioritizes analysis, with acknowledged
  encoder pause/resume, concurrency limits, cancellation, and retries.
- Verified comparison screenshots, manual frame selection, and release exports
  (NFO, BBCode, MD5, private torrent, and optional ZIP/image uploads).
- Bilingual installation, workflow, operations, privacy, and developer guides.

This release also exposes its version in the UI and both Python services'
health/OpenAPI responses, aligns component package versions and lockfiles, adds
version-consistency regressions, repairs the browser service's test entry point,
and resolves existing Python import-order lint findings.

### Install this version

Use a Linux host with Docker Engine, Docker Compose, Bash, OpenSSL, and `flock`:

```sh
git clone --branch v0.1.0-beta.1 --depth 1 https://github.com/gdjs2/BDRipAgent.git
cd BDRipAgent
./start.sh
```

Open <http://localhost:8080> and use the locally generated `API_TOKEN` to sign in.
The initial build compiles native tools and can take time. Complete Codex login
when prompted. See the [getting-started guide](docs/site/en/getting-started.md).
GitHub's source archives contain source code; there are no prebuilt installers
or published container images attached to this release.

Existing development installations should back up the database, storage,
configuration, and authentication state, then drain active work before switching
versions. Follow [safe update instructions](docs/site/en/operations.md#update-safely),
especially when migrating an older three-pool scheduler. This beta does not add a
database migration. Python uses the equivalent PEP 440 version `0.1.0b1`; the Git
tag and Node packages use `0.1.0-beta.1`.

### Release validation

- Python: 1,162 passed in the full native-tool suite, plus six PostgreSQL lock
  tests and one ownership-migration test passed in separate disposable containers.
  Four synthetic Dolby Vision cases were skipped because the fixture-generation
  tool `dovi_tool` was unavailable. The full suite used Python 3.13; the production
  Python 3.12 API and agent images were built and their runtime versions checked.
- Frontend: 53 unit tests and 114 Chromium language/theme/route/device checks
  passed; production build and formatting passed.
- Integrations: four poster-gallery tests, the offline Chromium login/cookie
  contract, all 10 native HandBrake profile/rate-control combinations, and native
  NFO/BBCode/MD5/torrent generation with independent piece verification passed.
- API, agent, and frontend container builds, Python lint, frozen-lock validation,
  Bash syntax, strict documentation build, documentation links/language parity,
  and high-confidence credential checks passed.

Tests used disposable storage and fixtures. Live model calls, provider accounts,
image uploads, and feature-film visual quality were not revalidated for this tag.

### Known limits

- Synthetic fixtures do not certify feature-film visual quality. Review outputs.
- Paused encoders retain live processes and cannot survive container restarts.
- UHD/HDR/Dolby Vision support has an explicit [format contract](docs/site/en/advanced.md#uhd-hdr-and-dolby-vision);
  Profile 7 conversion discards the enhancement layer and requires opt-in.
- Agent review needs a configured Codex account. Optional provider lookups and
  uploads use external services and may need separate credentials.
- Source disc ripping, tracker submission, and seeding are outside this program.
- No project-level license has been selected; do not assume open-source rights.
  Third-party components retain their own licenses.

### 首个 Beta 版本

这是供自托管评估使用的预发布版本，稳定版前接口和工作流仍可能调整。
包含中英文与明暗主题界面、轨道审阅、字幕修复和对齐、CRF 分析、编码、
UHD/HDR 工作流、验证、混流、对比截图和发布文件导出。共享编码队列优先处理
CRF 分析，并支持有确认反馈的暂停、恢复、并发控制、取消与重试。
本次同步组件版本和锁文件，在界面及两个 Python 服务的健康检查/OpenAPI 中显示
版本，并补充版本一致性测试、修正浏览器服务测试入口和 Python 导入顺序。

上面的命令安装固定版本；启动后访问 <http://localhost:8080>，使用本机生成的
`API_TOKEN` 登录，并按提示完成 Codex 登录。首次构建需要编译原生工具。
GitHub 附带的是源码归档，本次不提供预构建安装包或容器镜像。
详见[安装指南](docs/site/zh/getting-started.md)。已有开发版部署应先备份数据库、
存储、配置和认证状态，等待任务完成，再按照[安全更新说明](docs/site/zh/operations.md)
切换版本；旧三池调度器尤其需要先排空任务。本次未增加数据库迁移。
Python 版本 `0.1.0b1` 与标签/Node 版本 `0.1.0-beta.1` 表示同一预发布版本。

验证结果：Python 完整原生工具测试通过 1,162 项，另在独立容器中通过 6 项
PostgreSQL 锁测试及 1 项所有权迁移测试；4 项合成 Dolby Vision 用例因缺少
夹具生成工具 `dovi_tool` 跳过。完整测试使用 Python 3.13，生产用 Python 3.12
API/Agent 镜像另行构建并核对运行时版本。前端 53 项单元测试、114 项 Chromium
语言/主题/路由/设备检查、4 项海报测试、离线浏览器登录契约、10 种原生编码组合、
原生发布文件生成及 torrent 分片验证均通过。镜像构建、格式、lint、锁文件、Bash
语法、严格文档构建和文档/凭据检查通过。本次未重新验证在线模型、真实服务商账户、
图片上传或整部影片观感；测试均使用临时存储和夹具。

合成测试不能保证整部影片的观感，请人工检查输出。暂停依赖存活的编码进程，不能跨
容器重启恢复。UHD/HDR/Dolby Vision 遵循[明确的格式限制](docs/site/zh/advanced.md)，
Profile 7 转换会丢弃增强层，需主动启用。Agent 需要 Codex 账户，可选外部服务
可能需要独立凭据。光盘抓取、Tracker 提交及做种不在范围内。项目尚无项目级许可证，
请勿推定已授予开源许可；第三方组件保留各自许可证。
