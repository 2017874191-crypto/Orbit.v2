# Orbit 任务交付验收

运行结束后，调用方要决定能否接收文件。请读取终态事件的 data.delivery.decision。模型的最后一条回复可能在验收前已经显示，HTTP 的 completed 只表示这次 Worker 调用结束。

## 如何读结果

|执行状态 execution|产物 artifact.verdict|decision|处置|
|---|---|---|---|
|completed|passed|accepted|按当前规则接收|
|interrupted、skipped 等|passed|review_execution|保留产物，复核未完成事项|
|任意|failed|review_artifact|检查缺失、内容不符或失败断言|
|任意|error|review_verifier|检查验收器、超时和路径，避免直接重跑任务|
|completed|unchecked|unchecked|没有匹配的验收证据|
|其他|unchecked|review_execution|检查执行记录|

失败、取消或进程崩溃仍使用原有 failed、cancelled、unknown 终态，不会补造交付结果。旧事件缺失 delivery 时也没有验收依据。验收层不会自动重试、修改产物或覆盖原始状态。AgentLoop 抛出异常时由原有调度器处理。

## 在 orbitd 上开启文件验收

在 Worker 启动前，由可信宿主写入管理目录下的 workers/workspace-<工作区 ID>/delivery.json。工作区 alpha 的 PowerShell 示例使用一个已有的预期文件作基准。参考文件保存在工作区外。把 $state 改为 orbitd 的 --state 对应目录。

```powershell
$state = 'D:\orbit-state'
$folder = Join-Path $state 'workers\workspace-alpha'
New-Item -ItemType Directory -Path $folder -Force | Out-Null
$prompt = '生成交付清单'
$sha = [System.Security.Cryptography.SHA256]::Create()
$bytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($prompt))
$sha.Dispose()
$rule = @{
  'manifest-job' = @{
    path = 'outputs/manifest.json'
    prompt_sha256 = ([BitConverter]::ToString($bytes)).Replace('-', '').ToLowerInvariant()
    sha256 = (Get-FileHash 'D:\expected\manifest.json' -Algorithm SHA256).Hash.ToLowerInvariant()
  }
}
$rule | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $folder 'delivery.json')
```

使用 conversation_id 为 manifest-job、text 与 $prompt 完全相同的请求。通过 orbitd inspect <turn_id> 或 GET /turns/{id}/events 查看最后事件。规则按工作区、会话及提示词匹配，文件按原始字节比较，换行差异也会导致摘要变化。Worker 只在启动时读规则。无配置时默认不验收，规则格式非法会阻止 Worker 启动。

此规则检查结束时的单文件内容，上限 16 MiB。不证明文件是本轮新生成、没有其他副作用或符合业务语义。已有同内容文件也可以通过。需要证明新写入时使用独立空工作区或由宿主检查操作回执。只用于本地可信工作区，避免其他进程并发改写。校验器默认超时 10 秒，取消会向上传播。线程中的同步读取可能在超时后结束。

## 接入代码任务

宿主可将异步函数传给 AgentTurnRunner 的 verifier 参数。函数接收 TurnRequest，返回 orbit.spine.verification.ArtifactCheck。把独立测试服务的通过、断言失败、基础设施错误分别映射到 passed、failed、error。使用简短、非敏感的 reason 和可选产物摘要。由宿主绑定不可变任务版本与验收材料。避免接受模型提供的测试命令或自评分数。校验发生在最终回复之后、调度器释放会话之前，耗时计入本轮。

只在已审查的 Orbit10 材料上运行下面的回放。它会执行候选 Python 代码。当前目录为 Orbit.v2 根目录，Python 环境已安装项目和测试依赖。

```powershell
$env:ORBIT_V2 = (Get-Location).Path
python -m scripts.replay_delivery D:\pico\output\Orbit10
python -m pytest -q tests/test_turn_verification.py
go test ./cmd/orbitd
```

回放复用历史执行状态并重新执行产物测试，不调用模型。负责 T05 行为验收的是回放脚本，内置 Worker 默认仅支持单文件摘要。Go 与真实 Python Worker 的端到端测试见 tests/integration/verify_orbitd.py，使用本地模型夹具。此次没有改动消息入口的界面、模型策略或上游 nanobot。
