# 架构说明

[English](../en/architecture.md)

**数据库保存工作流状态，Worker 执行媒体工具，Agent 返回审阅建议。**
用户通过经过身份验证的 API 操作提交决定。

## 服务关系

```text
浏览器 → frontend → api → PostgreSQL（任务、尝试、选择、事件）
                        ↘ Redis（任务消息）
                            ├→ encoder：CRF 与最终视频编码
                            └→ worker：扫描、轨道、校验、混流、图片、发布
                                   └→ agent → Codex 模型服务
                        ↘ ptgen ← douban-browser（可选的持久化服务商登录）
```

| 服务 | 职责 | 持久化 / 访问范围 |
| --- | --- | --- |
| `frontend` | React 应用，NGINX API 与查看器代理 | 唯一发布的主机端口，默认仅本机 |
| `api` | FastAPI、操作会话、决策、SSE、产物访问 | PostgreSQL；源文件上传与确认后的删除 |
| `worker` | 通用媒体处理与任务分发 | 媒体、工作目录和缓存挂载 |
| `encoder` | CRF 分析与 HandBrake 最终编码 | 同一存储，独立容器，普通升级时保留 |
| `agent` | 串行 Codex 请求，结构化响应校验 | 登录卷；只读的预备证据挂载 |
| `postgres` | 权威状态与准入锁 | `postgres-data` 命名卷 |
| `redis` | Celery 消息传输 | `redis-data`；不是工作流状态的权威来源 |
| `ptgen` | 内部鉴权的元数据提取 | 服务商缓存，不挂载源视频或数据库 |
| `douban-browser` | 专用 Chromium/noVNC 登录与 Cookie 交接 | 私有浏览器卷，不发布主机端口 |

`permissions` 是一次性维护工具；`general-upgrade` 是旧版本升级临时桥接，
都不是正常运行时的额外处理池。

## 状态与并行工作

主流程依次扫描、分析并确认编码目标、编码、校验、准备轨道、混流、准备截图、等待选择、渲染和生成发布文件。
轨道审阅使用独立执行通道，可以与视频工作重叠。
元数据、质量测量、截图同步和 ZIP 准备等操作也在适用时使用独立任务通道。

人工关卡包括轨道选择、编码目标、最终截图和发布信息。
同源共享批准可以满足其他版本适用的下游关卡，但不会代替用户选择编码目标。
阶段定义见 [shared/state.py](https://github.com/gdjs2/BDRipAgent/blob/main/shared/state.py)，
状态协调和推进见 [backend/app/services.py](https://github.com/gdjs2/BDRipAgent/blob/main/backend/app/services.py)。

## 准入、尝试与恢复

数据库串行处理准入，并重新检查暂停、挂起、顺序、任务池上限和优先级。
Celery 负责投递，收到消息本身不代表可以运行。
Worker 定期分发排队记录、续租，并阻止过期尝试提交结果。每次尝试有独立输出和日志。

取消或超时会终止子进程组，只有仍拥有当前租约的 Worker 才能提交结果。
租约过期后任务失败；重试创建新尝试，并可复用有效的准备检查点。
清单文件是由数据库生成的快照，不是另一套可独立修改的状态。

## 源文件身份与共享

未变更的源文件身份用于共享轨道选择、发布信息、截图精选和导入文件。
提取缓存还考虑文件系统身份。替换或修改源文件会破坏这些前提，不要原地改动活动任务的输入。

| 同源版本共享 | 每个编码版本独立 |
| --- | --- |
| 有效证据与提取内容、音轨和字幕导入 | 编码配置快照与质量目标 |
| 轨道名称、顺序、语言和标记 | 编码视频、校验和质量结果 |
| 发布信息与批准版本 | 混流 / 发布快照与产物目录 |
| Best 精选源帧 | B 帧可用性、最终截图集与间隔预留 |

并发编辑通过版本检查处理，运行中任务使用快照。
新的共享选择可以触发重新混流而不重复编码，因此修改同源信息可能影响多个可见版本。

## 确定性处理与 AI 边界

适配层构造工具参数、解析输出、核验帧与元数据，并在检查通过后登记产物。
Agent 接收有界的预备证据，返回结构化结果。
Worker 独立校验 ID、引用证据、时间拟合和截图约束，不直接信任模型任意输出。

Codex 子进程关闭 Shell 工具，不配置 MCP 服务，使用只读沙箱，不能挂载源视频或成品视频。
需要时启用实时网页搜索，例如字幕发现。模型服务仍属于远程工作流：
选定图像、OCR、转写、字幕文本与影片元数据可能离开主机，详见[隐私说明](privacy.md)。

## 代码分工

| 路径 | 职责 |
| --- | --- |
| [backend/app](https://github.com/gdjs2/BDRipAgent/tree/main/backend/app) | 路由、决策校验、队列、SSE、前端服务 |
| [backend/migrations](https://github.com/gdjs2/BDRipAgent/tree/main/backend/migrations) | Alembic 数据库迁移 |
| [shared](https://github.com/gdjs2/BDRipAgent/tree/main/shared) | 模型、配置、状态、媒体约定与路径 |
| [worker/adapters](https://github.com/gdjs2/BDRipAgent/tree/main/worker/adapters) | 工具集成、解析和检查 |
| [worker/pipeline](https://github.com/gdjs2/BDRipAgent/tree/main/worker/pipeline) | 处理阶段与复用流程 |
| [worker/tasks.py](https://github.com/gdjs2/BDRipAgent/blob/main/worker/tasks.py) | Celery 执行、分发、租约与恢复 |
| [agent](https://github.com/gdjs2/BDRipAgent/tree/main/agent) | 审阅服务、提示词与模型传输 |
| [frontend/src](https://github.com/gdjs2/BDRipAgent/tree/main/frontend/src) | 工作区界面、本地化、进度和编辑 |

下一步：[开发环境与 API 约定](development.md)。
