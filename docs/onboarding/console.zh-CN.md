# Orbit 本地任务控制台

## 从空目录复现

需要 Go 1.24+、Python 3.12、uv 和能调用模型的 Orbit 配置。用可信源码副本。运行模型会消耗 API 额度，复测会导入工作区代码。Python 的 `-I` 能减少环境干扰，无法提供系统级隔离。执行不可信任务前需要另配沙箱。

准备 `C:\orbit-lab\work`，从 [more-itertools 基线版本](https://github.com/more-itertools/more-itertools/tree/a6df84dc0cc1ba03a7e54f8e6c5a5450b1bfffe5) 复制 `more_itertools` 包和许可证进去，确认有 `C:\orbit-lab\work\more_itertools\more.py`。工作区不要放密钥、任务记录或验收脚本。下面在 Orbit 仓库根目录运行。模型配置见[托管指南](orbitd.zh-CN.md)。

```powershell
uv sync --frozen --no-dev
go build -o orbitd.exe ./cmd/orbitd
$env:ORBITD_TOKEN = [Guid]::NewGuid().ToString('N')
$env:ORBITD_VIEW_TOKEN = [Guid]::NewGuid().ToString('N')
```

将 `ORBITD_TOKEN` 安全地传给提交任务的第二个终端，将 `ORBITD_VIEW_TOKEN` 用于网页登录。两者不得相同。只读凭据允许查看本机所有托管工作区的任务说明、模型回复、补丁和测试输出。共享屏幕前完成登录。未设置只读凭据时控制台关闭。

```powershell
.\orbitd.exe --python .\.venv\Scripts\python.exe --state C:\orbit-lab\state --config "$HOME\.orbit\config.json" --workspace "repair=C:\orbit-lab\work"
```

在第二个终端进入同一个 Orbit 仓库根目录，创建请求。任务目录 `run1` 首次运行时必须不存在。提交脚本会先执行测试，预期失败退出码为 1。检查终端输出，确认是目标故障。

```powershell
@"
修复 more-itertools 取不出队列最近两项的问题
SequenceView 包装 collections.deque 时不能切片。支持省略边界、负索引、正负步长和越界截断，底层不支持切片时返回 list。原生支持切片的类型保留原有类型和语义，保持单索引、零步长报错和视图的实时性。
只修改 more_itertools/more.py。目标类在 2953 行附近。只使用 read_file 和 edit_file，外部会独立执行测试。
"@ | Set-Content -Encoding utf8 C:\orbit-lab\prompt.txt
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -X utf8 scripts/maintenance.py submit C:\orbit-lab\run1 --work C:\orbit-lab\work --workspace repair --target more_itertools/more.py --check scripts/check_sequence_view.py --prompt C:\orbit-lab\prompt.txt
```

打开终端输出的任务链接，输入只读密钥。按任务编号查找，观察工具事件。若提交响应丢失，重复执行 `& $python -X utf8 scripts/maintenance.py submit C:\orbit-lab\run1`，同一记录会复用请求键。若显示结果未知，先检查实际文件，避免重复写入。

任务正常结束后，先查看目标文件差异，并核对整个工作区有没有额外修改。确认可信后再运行第二条命令。

```powershell
& $python -X utf8 scripts/maintenance.py diff C:\orbit-lab\run1
& $python -X utf8 scripts/maintenance.py review C:\orbit-lab\run1
```

`diff` 保存目标文件快照。`review` 会检查文件和测试脚本是否变化，复测并提交结果，退出码非零的复测也会记录。服务端核对目标文件 SHA-256，仅接受该工作区最新且正常结束的任务，每笔只允许一次。复测请求上限为 512 KiB，目标文件上限为 16 MiB。页面显示复测时的快照。再做一轮时，使用干净副本和新记录目录。

## 反例实验

当切片统一转成 list 时，用户给出的队列示例会通过，但元组切片的返回类型就变了。下面的命令只在当前 Python 进程内替换方法，复用原来的回归脚本，不修改源码，不请求模型。成功拦截时打印期望和实际类型。

```powershell
$control = (Resolve-Path scripts/sequence_view_control.py).Path
Push-Location C:\orbit-lab\work
try { & $python -I -B -X utf8 $control } finally { Pop-Location }
```

## 2026-12-16 本机实测

| 历史缺陷 | 修复前 | 修复后 | 过程 |
|---|---|---|---|
| [more-itertools](https://github.com/more-itertools/more-itertools/commit/4348a0ec0bae76c537765599e2229d6272daabb0) | 对队列取最近两项时报 TypeError | 得到 `['C', 'D']`。6 种输入共 1,296 组切片、零步长和实时更新检查通过 | 6 次工具调用，11,061 Token |
| [humanize](https://github.com/python-humanize/humanize/commit/318888db38ac12e5aaf3144546a11b8ebe60555d) | 显示远期日期时报 OverflowError | 9999 年日期可显示。5 组时间差、过去与未来方向和大跨度格式检查通过 | 15 次工具调用，26,739 Token，其中两次命令超时 |

第二项用 [humanize 基线版本](https://github.com/python-humanize/humanize/tree/d16e6352c9785c5ab86de0133222bd22e89b0db2) 的 `src/humanize` 包作为另一工作区的 `humanize` 目录。目标为 `humanize/time.py`，检查脚本为 `scripts/check_humanize_time.py`。要求修复 `naturaltime` 和 `precisedelta` 的溢出，保留微秒精度和时间方向。两次超时由本地 Worker 会话确认，工具事件仅保留失败标记与耗时。

两题均使用已有历史题目和代码位置提示。核验了同一请求重复提交仍返回同一编号，浏览器只读跟踪、重启后历史记录和补丁下载。另行注入的错误补丁通过了用户示例，随后因元组变成列表被复测拦截。以上为本地集成验证，不用于估算真实项目成功率。

## 边界

- 终端负责提交和复测，Web 只读。未验证飞书、跨设备操作、多人隔离和生产部署。
- 模型回复、工具成功、任务正常结束和外部测试通过分别记录。复测由可信操作者执行，服务端不能仅凭哈希证明测试过程可信。
- 复测覆盖指定文件和选定行为。其他文件变更、性能影响及完整上游测试套件仍需单独检查。
