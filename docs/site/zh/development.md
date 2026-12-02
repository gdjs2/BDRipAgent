# 开发与 API

[English](../en/development.md)

## 准备工具链

使用 **Python 3.12+**、**uv** 和 **Node.js 22.18+**。
前端测试使用 Node 内置的 TypeScript 类型剥离功能。
容器镜像单独固定 Python 和工具版本；应用依赖应遵循锁文件。

在仓库根目录运行：

```sh
uv sync --frozen
uv run pytest -q
uv run ruff check .
```

然后在另一个终端运行：

```sh
cd frontend
npm ci
npm test
npm run build
npm run format:check
```

Python 测试通过夹具使用临时 SQLite 数据库和存储。
PostgreSQL 专用测试与原生媒体检查另有要求。
需要 FFmpeg、MKVToolNix 或 HandBrake 的测试，应安装对应工具或使用隔离测试镜像。
注意跳过项和失败项：单元测试通过不等于原生媒体流程或在线模型调用已通过。

## 运行本地 API 与界面

完整媒体处理的标准运行方式是 Docker。开发 API 或界面时，请准备**独立的开发 PostgreSQL 和 Redis**、
开发专用私有令牌及可丢弃存储。启动本地进程前覆盖以下设置，尤其是当前目录已有生产 `.env` 时：

| 设置 | 开发环境要求 |
| --- | --- |
| `DATABASE_URL`、`REDIS_URL` | 主机可访问的隔离实例；Compose 服务名只在其网络内部解析 |
| `SOURCE_ROOT`、`WORKSPACE_ROOT`、`COMPLETED_ROOT`、`ARTIFACTS_ROOT`、`CACHE_ROOT` | 指向可丢弃开发目录的绝对路径 |
| `API_TOKEN`、`AGENT_TOKEN`、`PTGEN_API_TOKEN` | 仅用于开发；API 令牌至少 24 字符 |
| `AGENT_URL`、`PTGEN_URL`、`DOUBAN_BROWSER_URL` | 开发服务或模拟服务，不连接生产端点 |
| `COOKIE_SECURE` | 本地 HTTP 使用 `false` |

先创建目录并准备 PostgreSQL/Redis，然后在根目录运行：

```sh
uv run alembic upgrade head
uv run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

在另一个终端进入 `frontend/` 运行 `npm run dev`，打开 Vite 显示的地址。
Vite 将 `/api` 代理到 `http://localhost:8000`。
现有开发服务器默认监听全部网卡；仅本机访问可用 `npm run dev -- --host 127.0.0.1`。
上述命令不启动 Worker。处理测试应使用独立完整栈，单独设置项目名、存储、卷、凭据和端口。

## API 约定

本地开发 API 提供 **<http://127.0.0.1:8000/docs>** 和
**<http://127.0.0.1:8000/openapi.json>**。
常规 Docker 部署只发布前端并代理 `/api`，默认不暴露 8000 端口或 API 的 `/docs`。

可使用 `Authorization: Bearer <your-development-token>`，
或向 `POST /api/session` 提交含 `token` 字段的 JSON，获得 HttpOnly 会话 Cookie。
`DELETE /api/session` 退出登录，不要通过 URL 查询参数传递凭据。

| 操作 | 代表路由 |
| --- | --- |
| 读取配置 / 任务 | `GET /api/config`、`GET /api/jobs` |
| 创建单版本 / 双版本 | `POST /api/jobs`、`POST /api/jobs/pair` |
| 为同源所有版本改选 IMDb 片名并重新生成输出 | `PATCH /api/jobs/{job_id}/title`，请求体 `{"title":"已保存的 IMDb 名称"}` |
| 读取 / 保存轨道选择 | `GET /api/jobs/{job_id}/tracks`、`POST /api/jobs/{job_id}/tracks/selection` |
| 确认编码目标 | `POST /api/jobs/{job_id}/encode-selection` |
| 读取 / 更新队列 | `GET /api/queue`、`PATCH /api/queue` |
| 重试 / 取消 / 暂停 / 恢复 | `POST /api/tasks/{task_id}/{retry\|cancel\|pause\|resume}` |
| 保存 / 生成发布 | `PATCH /api/jobs/{job_id}/release`、`POST /api/jobs/{job_id}/release` |
| 任务事件 | `GET /api/jobs/{job_id}/events`，SSE |

准确请求体和允许阶段以 OpenAPI 与路由模型为准。
`401` 表示需要身份验证，`409` 常表示状态或版本冲突，`422` 表示请求校验失败。
修改前先读取当前状态。响应丢失不代表操作失败，应先检查状态再决定重试。
SSE 重连使用 `Last-Event-ID`，界面必要时也会轮询。

## 安全修改流水线

命令构造、解析和原生检查放在适配层；状态推进遵循后端与 Worker 约定，
结构变更需要 Alembic 迁移。不要直接编辑数据库状态来跳过人工确认、租约或校验失败。
长时间媒体命令不能一直持有数据库锁。

新行为应测试外部可观察结果与失败边界，例如最终 MKV 的实际轨道顺序、过期尝试被拒绝、
取消是否终止正确的进程组。在线 Agent/网络测试保持显式启用，默认使用合成素材。
不要将会修改数据的浏览器或验收脚本指向生产 API。

| 改动 | 建议验证 |
| --- | --- |
| API / 状态 / 队列 | 针对性 Python 测试、并发与租约测试、静态检查 |
| 媒体适配或工具版本 | 真实原生合成夹具，加解析与校验测试 |
| UI / 布局 | 前端测试、构建、格式检查及相关桌面 / 移动浏览器套件 |
| 界面文案 | 中英文覆盖、占位符一致、生成内容不变 |
| 文档 | `python scripts/check_docs.py` 与 MkDocs 严格构建 |

隔离运行与夹具边界见[原生测试说明](https://github.com/gdjs2/BDRipAgent/blob/main/docs/testing.md)
和[浏览器测试指南](https://github.com/gdjs2/BDRipAgent/blob/main/frontend/tests/README.md)。
带日期的结果只代表历史测试，请记录本次改动实际运行的命令和结果。

## 前端与本地化

使用 `studio.css` 的语义变量和 `workspace.css` 的布局约定。
前端自有标签通过 `i18n.ts` 中的 `t` 翻译，简体中文位于 `locales/zh-CN.ts`。
动态完整消息使用命名占位符，机器标识和 API 请求不能依赖翻译文本。

不要翻译可编辑影片元数据、提示词、模型响应、源路径、命令、日志、文件名或生成的 NFO/BBCode/种子内容。
主题与语言是浏览器偏好，不是流水线设置。详见
[前端说明](https://github.com/gdjs2/BDRipAgent/blob/main/frontend/README.md)。

## 文档与贡献

行为变化应同步修改两种语言，核对当前控件名称，使用虚构示例，并明确区分计划与已实现能力。
本地预览和发布方式见[文档维护指南](https://github.com/gdjs2/BDRipAgent/blob/main/docs/README.md)。
项目尚无根目录许可证，维护者选择前不应宣称整个项目已采用开源许可。
