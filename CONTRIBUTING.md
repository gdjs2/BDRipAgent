# Contributing / 参与贡献

Start with the [architecture](docs/site/en/architecture.md) and
[developer guide](docs/site/en/development.md), or their
[中文架构](docs/site/zh/architecture.md)与[开发指南](docs/site/zh/development.md)。

For a change, explain the user-visible problem, keep the scope focused, and record
relevant validation. Media tests should use synthetic fixtures and disposable
storage; live agent and provider checks must be explicit. Never run mutating
acceptance tools against a production stack.

Documentation changes should update English and Simplified Chinese together,
use fictional examples, and pass the [documentation checks](docs/README.md).
Do not commit `.env`, private account state, local logs, media, or release bundles.
For security issues, read [SECURITY.md](SECURITY.md) before opening an issue.

改动应说明用户可观察的问题、保持范围集中，并记录相关验证。
媒体测试使用合成夹具和可丢弃存储；在线模型与服务商检查需要明确启用，不能对生产环境运行修改数据的验收工具。
文档同步维护中英文，并检查示例、链接和敏感信息。

There is currently no project-level license file. The maintainer needs to choose
one before contributors can rely on a project-wide open-source license.
当前没有项目级许可证，维护者选择前请勿推定已获得开源许可。
