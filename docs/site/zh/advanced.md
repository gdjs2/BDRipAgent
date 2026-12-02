# 进阶工作流

[English](../en/advanced.md)

建议先完成[首次压制教程](tutorial.md)。下列操作可复用同一源文件、审阅证据与任务记录。

## 导入字幕

在 **Tracks → Add subtitles from a file** 中上传 SRT、ASS/SSA 或 PGS `.sup`。
文本字幕支持 UTF-8/UTF-16，上限 16 MB；SUP 上限为 128 MB。
确认语言和 SDH 后，先审阅结果，再选择是否保留。

文本导入依次执行 Agent 清理、语言/SDH 审阅、基于源字幕的对齐、本地 PGS 转换与裁剪检查，
必要检查通过后才可选用。ASS 样式会归一化为纯字幕文本，不上传字体附件。
手动 SUP 导入沿用提供的时间轴与版式，需要自行核对。

**Uploaded subtitle reviews（已上传字幕审阅）**提供状态、取消、重试和原文件下载。
失败时可用 **Add guidance & continue review** 补充说明。默认复用已完成的批次；
**Re-review all cues with this guidance** 可将新说明应用到已完成内容。
导入新字幕后需要重新确认轨道，即使你没有选中它。

## 搜索缺失或替代字幕

使用 **Tracks → Find missing subtitles**，或在创建任务时启用自动搜索。
搜索覆盖经过验证的原始语言、英语、简体中文和繁体中文。
已有字幕不合适时，可指定目标语言或使用 **Find alternative（查找替代）**。

Agent 搜索可编辑的单语字幕，排序并审阅文本；Worker 检查下载，
并通过分布于影片前中后的对白匹配独立校验时间对齐。
剪辑版本不匹配、非线性漂移或证据不足时，需要人工介入。
流程不会绕过账号、验证码或付费限制。仅有 PGS 的搜索结果保留供人工处理；自动导入需要可编辑文本。

请检查来源、清理记录、时间缩放与偏移、警告及严重问题。
转换成功不代表译文一定准确。导入字幕保持未选中状态，直到你确认。
源文件相关任务允许时，可从共享清单移除不需要的上传或搜索字幕；内嵌源轨道不可修改。
已有 MKV 只有重新混流后才会改变。

## 导入音轨

使用 **Tracks → Add audio from files → Upload & review audio**。
每批最多 32 个文件，每个上限 16 GB，支持 AC3/EAC3、DTS、TrueHD、FLAC、WAV、
AAC/M4A、MP3、Opus、Ogg 和单音轨 MKA。每个文件必须仅含一条音轨，不能含视频或字幕。

Worker 会检查属性、采样、可选的本地语音转写，并进行 Agent 比较。
语言或标记不确定时需人工确认。通过审阅的音轨仍需手动选中，混流时直接复制，不重新编码。
**时间轴按上传文件原样使用**，请检查同步，并确认属于同一剪辑版本。
时长差异提示不代表完成了自动对齐。上传批次中断后保留已接收文件，可用 **Review pending audio** 继续。

## 调整截图

| 控件 | 效果 |
| --- | --- |
| Local filtering（本地筛选） | 技术筛选与 B 帧检查，由你维护 Best |
| Agent review（Agent 审阅） | 提供语义建议，默认推荐 30 张，可调为 2–40 张 |
| Refresh best N | 在 Agent 模式中重新审阅已准备的候选池 |
| Find 15 more screenshots | 从新时间窗口补充可用帧，不改动已有 Best 和最终选择 |
| Open frame picker | 拖动无声预览，或输入从零开始的源帧号 |
| Previous / Next B/B frame | 寻找最近的源视频与编码视频均为 B 帧的位置 |
| Add frame to pool | 排队捕获该帧，之后仍需手动加入 Best |

共享 **Best** 按源帧号保存。某帧在另一个编码版本中没有匹配的 B 帧时，会保留记录但显示不可用。
最终选择和间隔预留按编码版本分别管理。本地筛选不能可靠识别剧透或片尾字幕，仍需人工查看。
可用帧不足时应补充候选，不要假定系统已放宽约束。

NVIDIA 扫描在初始化失败或编码格式不受支持时回退 CPU；已输出帧后遇到解码错误则失败，
此时请选择 CPU 重试。最终全分辨率渲染使用 CPU，并再次验证双侧帧类型。

## UHD / HDR 与 Dolby Vision

创建单个影片任务时选择 **x265-uhd**。
**Encode settings** 要求明确选择预设，以及 CRF 或双遍平均码率，初始均为空。
流程使用 HEVC Main10，保留源裁剪后的原生尺寸，不放大；不采用标准 1080p CRF Studio 流程。

| 源格式 | 支持的输出 |
| --- | --- |
| 逐行扫描、方形像素、最高 10 位的 4K SDR | HEVC Main10 SDR |
| HDR10 / HDR10+ | 检查静态 / 逐帧动态元数据保留情况的 HDR 输出 |
| HLG | HLG |
| Dolby Vision 8.1 / 8.4 | 保留相同单层 Profile 和兼容 ID |
| Dolby Vision 7.6 | 仅在明确同意后转为 Profile 8.1 基础层；丢弃增强层 |
| Dolby Vision 5、其他不支持的 Profile、12 位、隔行扫描、非方形像素 | 拒绝处理 |

校验会检查解码元数据与最终混流码流，缺少保留证据时判定失败。
网页播放和对比截图使用相同的 SDR 审阅变换，不模拟 Dolby Vision 显示设备。
HDR 上的标准 VMAF 仅供参考。选定生产预设前，仍需检查实际长片与播放设备表现。

## 重新混流或编码

当前工作结束后，使用 **Tracks → Edit tracks & remux** 修改轨道、顺序、名称、标记或语言代码。
**Save choices & remux** 复用已校验的编码视频与保留轨道；章节和标签仍依赖源文件。
共享选择也可能触发已完成的同源版本重新混流。截图会重新渲染以更新标签，必要时重新生成发布文件。

调整画质时，使用 **Video → Encode Status → Re-encode video**，选择新的 CRF 或码率。
它复用已保存的编码配置与裁剪；若要更换配置或裁剪，需要新建任务。
校验和后续审阅会再次执行，但不会重新编码其他版本。

替换失败会保留原视频。**替换成功后，旧视频及其导出副本会被清理**。
旧发布元数据遵循 `OUTPUT_BACKUP_DAYS` 保留期，该设置不提供视频备份。

## 元数据、提示词与 ZIP

在 **Release** 中通过 IMDb、豆瓣或 TMDB 链接生成简介，审阅可编辑草稿后保存。
经过验证的中文元数据可触发命名建议；影片身份冲突或证据不足时需要人工处理。
影片信息面板显示经过验证的 IMDb、TMDB 和豆瓣 ID 及对应链接。
独立海报面板提供 IMDb 和豆瓣图库；更换封面会保留 PT-Gen 简介正文。
需要时可在 **System settings → Douban connection** 中登录豆瓣。

IMDb 任务查询、默认封面、海报图库和发布文档共用固定为 0.16.1 的 `imdbinfo` 客户端，
改用 GraphQL，避免依赖已无法正常访问的 HTML reference 页面。
PT-Gen 简介使用独立的 GraphQL 客户端。应用此修复时，请按[安全升级流程](operations.md#安全升级)
重新构建 API、worker 和 encoder 镜像；仅重启旧镜像不会安装修复。
有 IMDb ID 的任务在元数据获取失败时会停止发布生成，等待重试；未填 IMDb ID 的手动任务
仍使用已保存的片名与年份作为回退。

**Agent prompts** 用于编辑共享指令。每次任务尝试会固定提示词版本；
保存不会改变运行中任务，也不会重跑已完成工作。保存后启动或重试任务，才会使用新版本。
证据和输出结构由系统另行提供。

启用 **System settings → Generate artifact ZIP downloads automatically**，
可准备完整 ART 发布目录的 ZIP 下载。默认关闭，约需额外一份发布文件大小的空间，逐个准备。
关闭后会保留已有 ZIP 和单文件下载。

## 下游冒烟测试

CRF 分析完成后，使用 **Test the remaining steps → Run smoke test — skip encoding**，
通过复用源视频测试混流、截图审阅与渲染、发布准备。
输出标记为 **SMOKE-TEST**，编码校验标为 **SKIPPED（已跳过）**，
不能据此判断编码画质或裁剪字幕对齐。正式压制请另建任务。
实际 I/O、解码和选定的 Agent 调用仍会执行。
