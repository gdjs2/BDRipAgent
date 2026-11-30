# 安装入门

[English](../en/getting-started.md)

**目标：**打开自己的 BDRipAgent 工作区，并准备好一个完整的源 MKV。

## 1. 准备主机

| 要求 | 说明 |
| --- | --- |
| Linux | 部署会读取 Linux 主机的 CPU 统计信息；本指南以 Linux 为运行平台 |
| Docker Engine 与 Compose 插件 | 当前用户应能运行 `docker info` 和 `docker compose version` |
| Bash、OpenSSL、`flock` | 启动脚本必需；`flock` 通常由 util-linux 提供 |
| 存储空间 | 容纳源文件、提取轨道、编码尝试、最终视频和发布文件 |
| 网络访问 | 首次构建、Codex 登录与模型请求，以及所选外部服务需要联网 |
| Codex 使用权限 | 轨道审阅及其他 Agent 操作需要登录 |

项目尚未公布最低内存或 CPU 配置。建议先使用默认队列上限，观察 CPU、内存和磁盘占用后再提高并发。
现有标准编码配置可能较慢，无法承诺固定的压制耗时。

运行应用不需要在主机上安装 Python、Node.js、HandBrake 或 FFmpeg，它们都包含在镜像中。

## 2. 选择存储并启动

```sh
git clone https://github.com/gdjs2/BDRipAgent.git
cd BDRipAgent
./start.sh
```

如需自定义存储，请在运行脚本**之前**将 `.env.example` 复制为 `.env`，编辑 `STORAGE_ROOT`，
例如设为 `/srv/bdripagent`。凭据占位符无需手工替换，脚本会自动生成。
避免让源文件与输出目录相互重叠，并确保运行账户对存储有写入权限。

启动脚本会创建存储目录、生成四个独立凭据、记录 UID/GID、构建镜像、应用数据库迁移并启动服务。
首次构建会编译 HandBrake 等依赖，后续构建可复用缓存层。已有 `.env` 设置和登录状态会保留。

!!! tip "NVIDIA GPU 为可选项"
    已安装 NVIDIA 驱动和 NVIDIA Container Toolkit 时，可运行 `./start.sh --gpu`。
    GPU 用于截图候选扫描，最终编码仍使用所选的软件编码器。后续启动也应保留 `--gpu`。
    仅使用 CPU 的主机直接运行 `./start.sh` 即可。

## 3. 登录

按终端显示的浏览器或设备登录提示完成 Codex 登录。
这是 Agent 服务的登录，与网页应用的访问令牌不同。
暂不登录可运行 `./start.sh --no-login`，稍后再执行：

```sh
docker compose exec agent codex login --device-auth
```

打开 **<http://localhost:8080>**，使用本地 `.env` 中的 `API_TOKEN` 登录。
不要将该文件贴到 Issue 或聊天中。浏览器会获得会话 Cookie，不需要把令牌放入 URL。

侧栏包含 **Library（片库）**、**Incoming files（待处理文件）**、**Queue（队列）**、
**Agent Live（Agent 动态）**、**Agent prompts（Agent 提示词）** 和 **System settings（系统设置）**。
登录页和侧栏均可切换语言与主题。

## 4. 添加完整 MKV

选择 **Incoming files → Upload videos（上传视频）**，或将文件复制到
`STORAGE_ROOT/incoming/`，默认位置为 `data/incoming/`。

在应用之外复制文件时，请先使用 `Example.Movie.mkv.partial`，完成后再改名为 `Example.Movie.mkv`。
应用无法判断一个直接复制的 `.mkv` 是否仍在写入。任务运行期间不要修改源文件；
路径、大小和修改时间共同标识可共享的数据。

默认单文件上传上限为 256 GiB。上传直接写入磁盘，不覆盖已有文件；取消或失败时会清理未完成的上传。
调整上限的方法见[配置参考](configuration.md)。

## 远程访问

默认只发布前端端口，并绑定 `127.0.0.1`。在自己的电脑上运行以下命令，
将 `user@server.example` 替换为实际 SSH 地址：

```sh
ssh -N -L 8080:127.0.0.1:8080 user@server.example
```

随后在本机打开 <http://localhost:8080>。使用 HTTPS 反向代理时，
按部署环境配置 `BIND_ADDRESS` 并设置 `COOKIE_SECURE=true`。
代理需要支持流式响应与 WebSocket，供实时事件和豆瓣登录查看器使用。
向可信主机之外开放访问前，请先配置身份验证和 TLS。

## 检查与停止

```sh
docker compose ps
docker compose logs --tail=100 api worker encoder agent
```

确认服务健康、网页可以登录、待处理文件列表能够找到源文件。
分享日志前请先脱敏。

`docker compose down` 会停止服务，但保留命名卷与挂载目录中的文件。
它**也会停止正在进行的编码**，请先等待任务完成。
除非确实要删除持久化卷，否则不要添加 `--volumes`。

**下一步：**[完成首次压制](tutorial.md)。
