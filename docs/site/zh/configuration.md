# 配置参考

[English](../en/configuration.md)

配置分为三个层次。应修改负责相应行为的配置；更改编码配置文件不会重写已有任务保存的参数。

| 层次 | 位置 | 负责内容 |
| --- | --- | --- |
| 部署配置 | 基于 `.env.example` 的 `.env` | 存储挂载、凭据、端口、Worker 容量、外部服务 |
| 流水线默认值 | `config/application.yaml` | 采样、超时、截图策略、Agent 默认值 |
| 编码配置 | `profiles/*.yaml` | 编码器、预设、参数、位深、分析范围 |

配置源文件：[环境模板](https://github.com/gdjs2/BDRipAgent/blob/main/.env.example)、
[行为默认值](https://github.com/gdjs2/BDRipAgent/blob/main/config/application.yaml)、
[编码配置目录](https://github.com/gdjs2/BDRipAgent/tree/main/profiles)。

## 部署设置

| 变量 | 默认值 / 初始化 | 用途 |
| --- | --- | --- |
| `STORAGE_ROOT` | `./data` | incoming、jobs、completed、artifacts、cache 的主机根目录 |
| `BIND_ADDRESS`、`PORT` | `127.0.0.1`、`8080` | 前端发布地址与端口 |
| `COOKIE_SECURE` | `false` | HTTPS 部署应设为 `true`；安全 Cookie 需要 HTTPS |
| `APP_UID`、`APP_GID` | 启动脚本填写 | 应用生成文件的主机所有者；使用非 root ID |
| `API_TOKEN` | 自动生成 | 网页与 API 操作凭据，至少 24 字符 |
| `AGENT_TOKEN` | 自动生成 | Worker 与 Agent 间的内部凭据 |
| `POSTGRES_PASSWORD` | 自动生成 | 应用数据库密码 |
| `PTGEN_API_TOKEN` | 自动生成 | PT-Gen 与豆瓣浏览器的内部凭据 |
| `WORKER_CAPACITY` | `8`，范围 1–64 | Worker 共享容量上限，区别于界面的任务池上限 |
| `QUALITY_THREADS` | `8`，范围 1–64 | 全片 VMAF/XPSNR 测量线程数 |
| `OUTPUT_BACKUP_DAYS` | `3`；`0` 不过期 | 被替换的发布元数据保留期；旧视频在替换成功后删除 |
| `INCOMING_UPLOAD_MAX_BYTES` | `274877906944`，即 256 GiB | 源 MKV 上传大小上限 |
| `IMDB_TIMEOUT_SECONDS` | `25` | 元数据查询超时 |
| `TITLE_RECONCILIATION_ENABLED` | `true` | API 协调同源片名更新与输出重建，至少一个新版 API 应保持启用 |
| `CODEX_VERSION` | 模板中的固定版本 | 构建进 Agent 镜像的 Codex CLI 版本 |

已导出的环境变量依照 Compose 优先级覆盖 `.env`。
不要运行 `source .env`，应将其视为配置数据。
`docker compose config` 的输出可能包含展开后的密钥，不要公开。

部署配置应通过启动脚本应用。已有编码容器继续保留旧环境，直到执行
[安全编码器更新](operations.md#安全升级)。仅修改 `.env` 中的数据库密码，
不会更改已初始化 PostgreSQL 卷中的密码，需要协调数据库与服务的变更。

## 存储映射

| 主机位置 | 容器位置 | 内容 |
| --- | --- | --- |
| `STORAGE_ROOT/incoming` | `/source` | 输入 MKV；媒体 Worker 只读，API 可上传和执行确认后的删除 |
| `STORAGE_ROOT/jobs` | `/workspace` | 任务尝试、清单、保留轨道、上传内容、日志 |
| `STORAGE_ROOT/completed` | `/completed` | 每个任务的最终 MKV |
| `STORAGE_ROOT/artifacts` | `/artifacts` | 发布目录与可选 ZIP |
| `STORAGE_ROOT/cache` | `/cache` | 同源共享证据、帧图像、语音模型 |

PostgreSQL、Redis、Codex 登录、PT-Gen 缓存和豆瓣状态使用命名卷。
仅复制媒体目录不等于完整备份。

## 可选外部服务

| 设置 | 何时需要 |
| --- | --- |
| `TU_TTG_TOKEN` | 将选中的对比截图上传 TTG；默认不上传 |
| `PTGEN_DOUBAN_COOKIE` | 手工提供豆瓣凭据；也可优先使用界面的浏览器连接 |
| `PTGEN_TMDB_API_KEY` | TMDB v3 密钥或 v4 读取令牌 |
| `PTGEN_IMDB_COOKIE` | IMDb 对直接请求发出验证时，可选的访问凭据 |

在 **System settings → Douban connection** 中连接、重新连接或忘记专用浏览器登录。
Cookie 自动同步至 PT-Gen，无需重启。手工 Cookie 只能保存在 `.env`；
包含双引号或美元符号时请用单引号包裹。手动更改服务商凭据后，仅重建 PT-Gen 容器：

```sh
docker compose up -d --no-deps --force-recreate ptgen
```

更改 `PTGEN_API_TOKEN` 需要在 Worker 空闲时协调重建相关消费者，详见
[PT-Gen 服务说明](https://github.com/gdjs2/BDRipAgent/blob/main/ptgen/README.md)。
TTG 设置需在安全时机应用到 API 和通用 Worker。使用 GPU 时，直接 Compose 操作也应保留 GPU 叠加文件。

## 流水线默认值

| `config/application.yaml` 中的设置 | 默认值 | 含义 |
| --- | --- | --- |
| `integrations.crf_studio.count` / `seconds` | `10` / `10.0` | CRF 采样数量与时长 |
| `integrations.audio_review.transcription` / `model` | `true` / `small` | 本地语音转写，首次使用下载模型 |
| `integrations.audio_review.max_rounds` | `6` | 音轨比较轮数上限，任务可设为 1–30 |
| `integrations.subtitle_discovery.max_candidates` | `9` | 搜索候选上限，最大 12 |
| `integrations.subtitle_discovery.max_seconds` | `1800` | 字幕搜索总预算，包含等待 |
| `integrations.subtitle_review.max_seconds` | `7200` | 独立的上传字幕处理预算 |
| `screenshots.strategy` / `decoder` | `local` / `cuda` | 本地挑选，GPU 扫描失败时回退 CPU |
| `screenshots.best_count` | `30` | Agent 推荐数量，范围 2–40 |
| `screenshots.min_spacing_seconds` | `30` | 最终截图间隔，包含同源其他版本 |
| `agent.model` | `null` | 未指定时使用 CLI 默认值 |
| `agent.subtitle_cleanup.model` / `reasoning_effort` | 以仓库默认配置为准 | 文本字幕清理专用覆盖值 |
| `agent.busy_timeout_seconds` | `1800` | 适用操作的 Agent 队列等待预算 |
| `agent.screenshots.request_timeout_seconds` / `max_seconds` / `max_sampling_rounds` | `1800` / `7200` / `4` | 截图响应、总预算、采样轮数 |

默认值和快照生效时机不同。新任务或新尝试会采用相关设置，运行中的工作可能已经固定了配置与提示词。
不要假定编辑文件会即时改变正在执行的任务。
界面最终允许选择 1–15 对截图；YAML 中保留的截图类别数量不代表人工最终选择上限。

## 编码配置与持久化偏好

标准配置为 `x264-live`、`x264-animation`、`x265-live`、`x265-animation`。
`x265-uhd` 要求每个任务明确选择参数。标准流程的最终编码复用 CRF 分析时的配置快照；
若要比较其他配置或裁剪，请新建任务。

队列上限、共享提示词和 ZIP 自动生成为数据库设置，在界面编辑。
主题与语言偏好仅保存在浏览器中，均不属于 `.env`。
界面语言不会改变发布内容。

在 **系统设置 → 编码偏好** 中，可为**新任务**预选 CRF 或双遍编码；每个任务仍须手动确认目标值。
**编码码率单位**适用于所有双遍目标码率输入框，包括修改排队任务和重新编码。1 Mbps 等于 1,000 Kbps；
切换单位不会改变已保存的目标码率或校准图表的单位。

可分别设置 **新任务的默认编码配置**：**x264 1080p**、**x265 1080p** 和 **x265 UHD**。
新任务表单中的 **编码类别** 会选用对应默认配置；同时创建两种编码时，分别使用各自的 1080p 默认配置。
每个任务仍可手动选择其他配置。默认设置重启后保留，不会修改现有任务或已保存的编码设置。
若默认配置已被移除，请手动选择已安装的配置或更新系统设置；不会将 SDR 配置替代 UHD 配置。
`x265-live-veryslow` 与 `x265-live` 完全相同，仅将编码器预设改为 `veryslow`。

API 客户端可省略 `analysis_profile`，并通过 `profile_category` 选择 `x264_1080p`、
`x265_1080p`（默认）或 `x265_uhd`。双编码请求省略 `second_profile` 时，使用另一编码器的 1080p 默认配置。
显式指定的配置优先；若同时指定类别，则必须与主配置匹配。
