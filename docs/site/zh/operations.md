# 运维与故障排查

[English](../en/operations.md)

## 理解队列

**Queue（队列）**包含两个任务池上限：**Maximum encoding + CRF tasks** 默认 1，
**Maximum other tasks** 默认 3。`WORKER_CAPACITY` 是 Worker 总容量上限，默认 8。
提高并发会让任务共享 CPU、内存和磁盘带宽。

CRF 分析优先于等待中的最终编码，并可临时暂停较晚开始的编码。
容量恢复后，这些编码自动获得恢复资格；手动暂停的编码需要选择 **Resume encoding**。
被挂起的 CRF 和暂停的队列不会触发抢占。

| 操作 | 效果 |
| --- | --- |
| 暂停队列 | 阻止新任务进入，运行中的工作通常继续 |
| 挂起任务 | 阻止该排队任务启动 |
| 调整顺序 | 改变等待顺序，但共享池内 CRF 仍优先于编码 |
| 降低编码上限 | 必要时暂停较晚开始的编码，直到活动数量符合上限 |
| 暂停编码 | Worker 确认后挂起运行中的编码进程 |
| 取消任务 | 请求终止；编辑或重试前应等待 Worker 停止 |
| Retry this stage | 创建新的尝试，保留旧日志 |

发布文件生成在所有任务间串行进行，并占用一个其他任务槽位。
Agent 另有一次仅运行一个模型请求的 FIFO 队列；处理任务等待模型时仍可能占用任务槽位。
暂停编码保留进程内存，通常也保留 Worker 位置，不能跨重启恢复。
失败任务需要明确重试。

## 安全升级

先做好备份。普通应用更新按仓库常规方式更新代码后，运行：

```sh
./start.sh
```

使用 GPU 时添加 `--gpu`。启动脚本重建应用服务并执行迁移，保留已有编码容器和镜像。
通用处理与 Agent 请求可能被中断，因此仍建议选择空闲维护窗口。

更新编码器或其环境时：

1. 在 **Queue** 暂停调度。
2. 等待编码与 CRF 活动任务结束。手动暂停的编码仍算活动任务，需恢复完成，或取消后等待停止。
3. 运行 `./start.sh --update-encoder`，需要时添加 `--gpu`。
4. 检查服务健康，再恢复调度。

脚本会检查安全更新条件。直接 Compose 重建或 `docker compose down` 会绕过编码器保留机制，
停止正在运行的编码。从旧版三任务池升级时，先暂停并排空编码/CRF，再更新全部 API/Worker，
之后移除旧 `crf` 容器。旧混合 Worker 升级可能通过临时桥接服务保留工作；
请遵循脚本提示，不要直接删除 Worker。

## 在独立端口预览片名修改

保持原有服务运行，在同一代码目录中使用已有私有 `.env`，启动此功能的 API 和前端：

```sh
docker compose -f docker-compose.title-preview.yml up -d --build --wait
```

打开 **<http://localhost:8081>**，使用原有 `API_TOKEN` 登录。
`TITLE_PORT` 与 `TITLE_BIND_ADDRESS` 可覆盖默认仅本机可访问的监听地址，
`TITLE_BACKEND_NETWORK` 默认为 `bdripagent_default`。
预览共用原有数据库、媒体存储与 Worker，因此其中的操作会影响真实任务。
它不会启动额外 Worker 或编码器，8080 端口的原应用继续运行。
新增 API 不执行数据库迁移或启动时任务协调（`API_STARTUP_MAINTENANCE=false`）；
原有 API 与 Worker 继续承担日常维护。
预览 API 还会每两秒协调一次已保存的同源片名更新请求
（`TITLE_RECONCILIATION_ENABLED=true`）：等待运行中的输出任务结束后，
将正常的混流、截图重绘和发布任务交给已有 Worker，无需额外 Worker 或数据库迁移。
请让新版 API 运行至待处理片名更新完成；请求可跨 API 重启恢复，无需保持浏览器开启。
旧版主 API 更新前尚不支持这一同源工作流，请在预览页面测试。

仅移除此预览时运行：

```sh
docker compose -f docker-compose.title-preview.yml down
```

## 备份与恢复

有效备份需要包含**数据库、媒体和工作目录、配置，以及必要的登录状态**。
备份本身也属于私有数据。

1. 暂停调度，等待活动任务结束，获得一致的备份集合。
2. 导出 PostgreSQL，并将备份保存在仓库之外的受保护位置。例如先暂存：

   ```sh
   mkdir -p .cache/private-backup
   docker compose exec -T postgres pg_dump -U movie -d movie > .cache/private-backup/database.sql
   ```

3. 将 `STORAGE_ROOT`、私有 `.env`、编码配置和行为配置备份到受保护的外部存储。
   `.cache` 下的目录只适合暂存，不能防止主机或磁盘故障。
4. 清点命名卷：`codex-auth`、`douban-profile`、`douban-session`、`postgres-data`、
   `redis-data`、`ptgen-cache`。使用受支持的逻辑导出或停机卷备份；
   不要将运行中的 PostgreSQL 数据目录直接复制后当作一致备份。
5. 在独立 Compose 项目中测试恢复，使用不同的存储和端口。
   恢复匹配的数据库结构、代码与凭据后再调度任务，不要将第二组 Worker 接入生产数据库。

PostgreSQL 保存任务状态，Redis 传递消息。租约丢失后任务会成为失败尝试，需明确重试。
保留的源文件和证据缓存可减少准备工作，但编码进程丢失后仍需从头编码。

## 删除与保留

**Remove job（移除任务）**会取消排队工作，并安排删除该任务生成的视频、发布目录、截图、日志和提取数据。
运行中工作需先停止。同源其他任务仍使用的缓存与上传文件会保留；即使队列暂停，也可执行清理。
**源 MKV 会保留。**

**Incoming files → Delete file** 在确认后永久删除未使用的源文件。
删除时只读取所选文件以校验内容，浏览目录不会读取影片内容。如果恢复已变动的文件会覆盖新到达的文件，错误消息会给出它在传入目录中的恢复路径。任何仍保留的任务，包括已完成任务，都会保护源文件。
移除任务不是归档操作，请先导出需要保存的内容。

编码器退出不会立即删除原有编码视频；只有新编码通过与源文件的校验后才会清理。重新混流缺少文件身份记录的旧任务时会重新校验保留的编码视频，无需重新编码。在原路径恢复的文件必须与已记录的摘要一致。新混流在每次尝试的独立目录中保留发布文件名，请从任务的当前最终产物访问，不要推测路径。混流失败或中断时会保留原产物；新混流成功后才删除旧混流文件。清理会保留未校验或已修改的失败候选文件，可在任务的 `mux-attempts` 目录中检查（清理中断或原文件名已被占用时，请检查私有的 `.reaping-*` 子目录）。这些文件不是已发布的最终产物。被替换的发布元数据默认保留三天；
当前输出和被修改的备份受保护。长期保留请另行备份。

## 排查问题

先查看 **Overview**、**Activity** 或 **Agent Live**，阅读失败尝试的日志，
修复原因后重试对应阶段。浏览器重连和刷新页面不需要重启整个服务。

| 现象 | 检查与处理 |
| --- | --- |
| 首次构建耗时长 | 查看 HandBrake 编译、依赖或模型下载进度 |
| 无法登录 | 核对本地 `API_TOKEN`、导出变量覆盖，以及 HTTPS 与 `COOKIE_SECURE` 是否一致 |
| 网页无法连接 API | 查看 `docker compose ps` 与 API 日志，检查代理和转发端口 |
| 找不到源文件 | 检查存储挂载、完整 `.mkv` 后缀和权限，不使用符号链接 |
| 审阅长时间等待或失败 | 检查 Agent 登录、FIFO 位置、模型权限、任务日志和超时，修复后重试 |
| 字幕对齐失败 | 核对影片剪辑版本、源参考和报告证据，补充指导或提供更合适的文件 |
| 没有合格截图 | 双侧需为 B 帧且满足间隔；补充候选或使用选帧器 |
| GPU 解码失败 | 选择 CPU 重试，核对 Toolkit 与 `--gpu` |
| 编码意外暂停 | 先检查是否由 CRF 优先级或降低队列上限触发，不要急于重启 |
| 权限不足 | 检查 `APP_UID`/`APP_GID`、存储所有者与启动脚本权限迁移 |
| 发布生成失败 | 检查已保存信息、已验证截图和 Tracker URL；只有上传图片时才需要 TTG 令牌 |
| ZIP 不可用 | 默认不自动准备；启用后留出额外空间并等待完成 |

容器诊断命令：

```sh
docker compose ps
docker compose logs --tail=100 api worker encoder agent
docker compose exec -T agent codex login status
docker compose exec -T encoder HandBrakeCLI --version
```

日志与发布文件可能含私有路径、提示词或 Tracker 信息。提交 Issue 时只提供脱敏片段，
不要附上 `.env`、浏览器配置、完整数据库或带 passkey 的种子。详见[隐私说明](privacy.md)。
