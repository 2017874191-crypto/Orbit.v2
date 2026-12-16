# Orbit.v2

Orbit 是一套面向开发者的 Agent 运行时。你可以从终端、定时任务或消息渠道发起任务，让 Agent 阅读代码、修改文件并返回结果。

**Orbit.v2 从 Orbit 第一版迁移而来，保留了原有的 Git 提交历史。** 第二版在第一版的会话调度和工具执行基础上，增加了可选的 Go 进程管理器 `orbitd`，支持请求去重、进程故障恢复和任务记录查询。

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Go 1.24+](https://img.shields.io/badge/Go-1.24%2B-00ADD8?logo=go&logoColor=white)
![License](https://img.shields.io/badge/License-Apache--2.0-0B7285)
![Status](https://img.shields.io/badge/Status-Alpha-F59E0B)

[快速开始](#快速开始) · [使用指南](README.zh-CN.md) · [飞书接入](docs/onboarding/feishu.zh-CN.md) · [English](docs/onboarding/README.en.md)

## Orbit 如何执行任务

各入口将请求提交给同一个调度器。同一会话里的任务依次执行，不同会话可以并发。每轮调用模型前，Orbit 会组装上下文。模型请求调用工具时，Orbit 校验参数、执行工具，再把结果交给模型决定下一步。

```mermaid
flowchart LR
    H["终端 · TUI · 网关 · 定时任务 · 飞书"] --> S["会话调度"]
    S --> T["任务执行"]
    T --> A["Agent 循环"]
    A <--> C["上下文与会话历史"]
    A <--> P["模型服务"]
    A <--> X["本地工具与 MCP"]
    T --> E["执行记录与结果投递"]
```

## 写入文件后进程崩溃，如何避免重复执行？

假设 Agent 刚改完文件，执行进程却在回传结果前退出。调用方如果直接重试，就可能重复写入。

启用 `orbitd` 后，管理器会把任务状态和事件保存在 SQLite 中。用原请求键重试可以找回同一笔任务。对于已经派发、无法确定结果的任务，管理器会标记为 `unknown`，留给开发者核查文件。新的 Python Worker 可以继续接单。

在 Windows 上准备 Go 1.24+ 和 uv，然后在本仓库根目录运行以下演示。脚本使用固定的本地模型响应，实际启动 Worker 并写入文件。

```powershell
.\scripts\demo-orbitd.ps1
```

[配置工作区托管](docs/onboarding/orbitd.zh-CN.md) · [查看故障演示和性能对照](docs/onboarding/orbitd-evidence.zh-CN.md)

**开发分支**　[任务控制台与独立复测](https://github.com/2017874191-crypto/Orbit.v2/blob/codex/verified-delivery/docs/onboarding/console.zh-CN.md) 位于 `codex/verified-delivery`。该分支支持从终端提交任务，在只读网页查看执行过程、代码改动和复测结果。

## 快速开始

准备 Python 3.12 和 uv，克隆仓库并安装命令行工具。

```bash
git clone https://github.com/2017874191-crypto/Orbit.v2.git
cd Orbit.v2
uv tool install --editable .
```

进入希望 Agent 处理的项目目录，按向导配置模型服务。当前版本未附带外部记忆后端，首次使用可通过 `--skip-memory` 跳过配置。

```bash
orbit onboard --skip-memory
orbit run -m "这个项目从哪里接收请求？请列出入口文件和调用顺序。"
```

## 文档

| 目标 | 入口 |
| --- | --- |
| 配置模型、管理会话和查看运行记录 | [使用指南](README.zh-CN.md) |
| 连接飞书机器人 | [飞书接入](docs/onboarding/feishu.zh-CN.md) |
| 排查配置和连接问题 | [故障排查](docs/onboarding/troubleshooting.md) |
| 了解评测方法和适用范围 | [评测索引](docs/evaluation/README.md) |
| 参与开发 | [贡献指南](CONTRIBUTING.md) |

## 许可证与致谢

Orbit 基于 [nanobot](https://github.com/HKUDS/nanobot) 开发，采用 [Apache License 2.0](LICENSE)。第三方代码归属和许可条款见 [NOTICES.md](NOTICES.md) 和 [LICENSES](LICENSES/)。
