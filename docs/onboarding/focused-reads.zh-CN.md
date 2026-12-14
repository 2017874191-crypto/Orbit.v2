# 按需读取代码

在 Orbit 配置的 runtime 对象中设置 `"focusedReads": true` 启用。默认关闭。该模式适合指定文件或函数的小范围代码维护，尤其是完整文件会挤占上下文的任务。

- 在系统消息中加入按需补读提示，建议先查目标文件、只追踪具体依赖，修改后复核有关行。该提示只进入模型请求，持久化历史不写入它。没有系统文本或未注册 read_file 时不会添加。
- read_file 新增可选参数 anchor。例如 `{"path":"cmd/orbitd/store.go","anchor":"func (s *store) admit(","limit":50}`。从 offset 开始查找首次出现的区分大小写的字面子串，返回从匹配行开始的带行号片段。注释或调用点也可能匹配，可用更精确的声明或调整 offset。
- 指定 anchor 时默认 80 行，不指定时沿用 2,000 行。仍可显式设置 limit。文件权限边界不变。实现仍将文件完整读入本地内存，改动针对送入模型的文本量。
- 额外系统提示和参数也会消耗 Token。量化结果应对照独立产物验收、调用数和运行状态一起看。若中断频率上升，请保持默认配置。

离线回归可运行 `python -m pytest -q tests/test_focused_reads.py tests/test_tool_registry_execution.py`。
