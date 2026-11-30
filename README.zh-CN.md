<div align="center">

<img src="docs/site/assets/banner.svg" alt="BDRipAgent — 自托管视频压制，由你掌握最终决定" width="880">

# BDRipAgent

**从已提取的 MKV，到经过检查的压制成品与发布文件。**

媒体处理由程序完成，内容审阅由 AI 辅助，最终选择由你决定。

[English](README.md) · [简体中文](README.zh-CN.md)

[快速开始](docs/site/zh/getting-started.md) · [使用教程](docs/site/zh/tutorial.md) · [开发指南](docs/site/zh/development.md) · [文档首页](docs/site/index.md)

</div>

---

**首个 Beta 版本：`v0.1.0-beta.1`。** 安装、验证范围与已知限制见[版本说明](CHANGELOG.md)。

BDRipAgent 是面向**已提取 MKV 文件**的自托管视频压制流水线。
源文件检查、音轨与字幕审阅、CRF 采样分析、编码、校验、混流、对比截图和发布文件生成，
都可以在同一个浏览器工作区中完成。HandBrake、FFmpeg 和 MKVToolNix 负责媒体处理；
独立的 Codex 服务辅助审阅轨道、修复并对齐字幕、建议中文发布名称，也可以辅助挑选截图。

你决定保留哪些轨道、采用什么编码参数，以及导出哪些对比截图。
本项目接收现有 MKV，不负责从光盘提取内容；向站点提交种子和做种也需要另行操作。

## 主要功能

| 功能 | 你可以做什么 |
| --- | --- |
| **统一的影片工作区** | 搜索片库、管理同源编码版本、查看实时进度与任务记录；切换中英文和明暗主题 |
| **有依据的编码选择** | 使用 CRF Studio 分析 1080p SDR 配置；选择 CRF 或双遍平均码率；使用独立 UHD 流程 |
| **可审阅的轨道处理** | 比较音轨、查看字幕语言与 SDH 判断依据、编辑标记和顺序、导入外部音轨与字幕 |
| **发布前校验** | 全量解码、逐帧与时间戳检查、适用格式的 HDR 元数据检查，以及后台 VMAF/XPSNR 测量 |
| **对比截图** | 本地筛选或可选的 AI 审阅、双侧 B 帧验证、手动选帧、全分辨率 PNG 导出 |
| **发布准备** | 生成 NFO、BBCode、MD5 和经过校验的私有种子；可选图片上传与 ZIP 下载 |

## 快速开始

准备一台 Linux 主机，安装 Docker Engine、Docker Compose 插件、Bash、OpenSSL 和 `flock`，
并确保当前用户能访问 Docker。为源文件、中间文件和成品预留磁盘空间。
首次构建会编译媒体工具，可能耗时较长；运行应用不需要在主机上安装 Python、Node.js 或媒体工具。

```sh
git clone https://github.com/gdjs2/BDRipAgent.git
cd BDRipAgent
./start.sh
```

1. 按终端提示登录 Codex。即使截图使用本地筛选，轨道审阅仍会调用 Agent。
2. 打开 **<http://localhost:8080>**，使用本地生成的 `.env` 中的 `API_TOKEN` 登录。
   请妥善保存该文件，不要上传到仓库。
3. 在 **Incoming files（待处理文件）→ Upload videos（上传视频）** 中上传完整 MKV，
   或复制到 `data/incoming/`。直接复制时，先使用 `.mkv.partial` 后缀，传输完成后再重命名。
4. 选择 **New movie job（新建影片任务）**，按[首次压制教程](docs/site/zh/tutorial.md)继续。

启动脚本会生成四个独立凭据、准备存储并启动服务，同时保留已有设置。
暂不登录可使用 `./start.sh --no-login`，稍后运行
`docker compose exec agent codex login --device-auth` 完成登录。
使用 NAS 时，请在启动前设置 `STORAGE_ROOT`。远程访问请参考
[SSH 隧道或 HTTPS 反向代理](docs/site/zh/getting-started.md#远程访问)。

## 工作流程

```text
源 MKV → 扫描 ─┬→ 轨道审阅 → 确认保留轨道 ──────────────┐
               └→ CRF 分析 / UHD 设置                   │
                   → 确认编码目标 → 编码 → 校验 ────────┤
                                                        ↓
                                     混流 → 确认截图 → 生成发布文件
```

轨道审阅与视频处理可以独立进行。队列优先安排 CRF 分析，必要时会暂时暂停正在进行的编码。
完成后仍可[调整轨道并重新混流，或更改目标重新编码](docs/site/zh/advanced.md)。

## 按需阅读

| 你的目标 | 对应文档 |
| --- | --- |
| 安装并完成第一个任务 | [安装入门](docs/site/zh/getting-started.md) → [首次压制](docs/site/zh/tutorial.md) |
| 导入字幕、处理 UHD、调整截图 | [进阶工作流](docs/site/zh/advanced.md) |
| 设置存储、外部服务、并发上限 | [配置参考](docs/site/zh/configuration.md) |
| 安全升级、备份、排查失败 | [运维与故障排查](docs/site/zh/operations.md) |
| 理解代码或参与开发 | [架构说明](docs/site/zh/architecture.md) · [开发指南](docs/site/zh/development.md) · [贡献指南](CONTRIBUTING.md) |
| 了解哪些数据会离开服务器 | [隐私与公开发布](docs/site/zh/privacy.md) · [安全问题报告](SECURITY.md) |
| 阅读英文版本 | [English README](README.md) · [English 文档](docs/site/en/index.md) |

文档站已为 GitHub Pages 准备好。在正式发布前，所有指南都可以直接在仓库中阅读。
本地预览与发布方式见[文档维护说明](docs/README.md)。

## 适用范围与重要限制

- 项目仍在持续开发。合成素材回归测试不能证明长片的实际画质；分享前请检查成品。
- 标准配置面向逐行扫描 SDR；**x265-uhd** 遵循明确的
  [HDR / Dolby Vision 支持范围](docs/site/zh/advanced.md#uhd-hdr-与-dolby-vision)。
  Dolby Vision Profile 7 转换会丢弃增强层，需要单独确认。
- 暂停编码保留的是运行中的进程，**不能在编码容器重启后续传**。
- **移除任务会删除该任务生成的文件。** 源 MKV 会保留，删除源文件需要另行确认。
  请先导出需要保存的成品。
- Agent 审阅会将选定证据发送给配置的模型服务；可选的元数据查询、字幕搜索和图片上传也会使用外部服务。

## 技术与致谢

应用基于 React/TypeScript、FastAPI、Celery、PostgreSQL、Redis 和 Codex CLI，
媒体流水线集成了 [HandBrake](https://handbrake.fr/)、[FFmpeg](https://ffmpeg.org/)、
[MKVToolNix](https://mkvtoolnix.download/)、[BDRip_Scripts](docs/integrations.md)、
[Sup2Sup](docs/integrations.md)、[Subtitle Edit](https://github.com/SubtitleEdit/subtitleedit)
和 [PT-Gen-Refactor](https://github.com/rabbitwit/PT-Gen-Refactor)。
固定版本与集成边界见[集成说明](docs/integrations.md)。

**许可证：**仓库目前没有项目级许可证文件，请勿据此推定已获得开源许可。
第三方组件分别遵循各自的许可证。请仅处理和分享你有权使用的媒体内容。
