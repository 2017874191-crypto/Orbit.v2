# Evolver 模型生成候选案例

2026-12-10 在 Orbit 提交 `c83c678` 的干净工作区运行一次候选生成。使用公开的小型代码夹具，
基础提交为 `2a30e1951919`。模型输入只有基础代码、训练失败断言和修改约束。
留出任务的断言在候选冻结后参与评分。公开夹具的任务数量为训练 10 项、留出 4 项。

## 生成记录

一次 DeepSeek 请求，输出上限 4,096 Token，实际输入 808、输出 782 Token。
请求模型名为 `deepseek-v4-flash`，回执模型名为 `deepseek-flash`，两个字段分别保留。
生成耗时约 10.56 秒。候选提交为 `d775f3a90c7392a5de2084eb855a6968f9d8f370`。
模型只添加了小时单位换算。

```diff
-_UNIT_SECONDS = {"s": 1, "m": 60}
+_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600}
```

## 对照结果

| 任务集 | 基线通过 | 候选通过 | 修复 | 回归 |
| --- | ---: | ---: | ---: | ---: |
| 训练 10 项 | 4 | 6 | 2 | 0 |
| 留出 4 项 | 1 | 2 | 1 | 0 |

训练修复任务为 `duration-hours`、`duration-mixed`，留出修复任务为
`sealed-duration-hour-seconds`。基线和候选的每项任务都评分两次，这张对照表对应 56 次
评分执行。漏斗另有候选筛选评分，不能把 56 当作整个流程的总评分次数。

Evolver 的训练晋升判定为 `accepted`。留出结果的 `sealed_z=1.0`，
`sealed_credited_2sigma=false`。这些数据记录一次生成与验收案例，样例规模限制了统计结论。
候选保留为独立提交，启用仍由操作人员决定。

## 复现

以下命令读取本机 Orbit 配置中的 DeepSeek 凭证，会发起一次模型生成请求。
输出目录必须是新目录。重跑时模型可能生成不同候选，所有结果按当次记录解释。

```powershell
.\.venv\Scripts\python.exe scripts/evolver_model_evidence.py --execute-model-call --output .orbit/evidence/evolver-model-new
```

输出包括源版本清单、完整模型输入和响应、用量回执、节点判定、候选 diff、训练结果及封闭测试结果。
`comparison.json` 根据逐项评分结果重建通过、修复及回归列表。该工具复用现有 Evolver
候选生成、晋升和封闭评分流程。API 凭证只放在请求头，输出记录不包含请求头。
