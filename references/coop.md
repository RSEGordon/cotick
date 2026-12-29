# 26.2 的兼容协作模式

## 找到工具和实例

将压缩包顶层的 `cotick` 目录放在 `$HOME/.codex/skills/` 下。检查 `cotick/SKILL.md` 后，在 Codex 中用 `$cotick` 调用同刻 CoTick。升级时把原来的 `mc-agent-lab` 目录备份到 skills 目录外，保留已有的实验目录。需要完整模式和[本地编译的旧版协作桥](bridge.md)。日常任务请先用[普通脚本](plain.md)。

PowerShell 示例。安装位置不同就换成当前 Skill 的目录。需要 Windows x64、Python 3.11+、Java 25 和本机已安装的 Fabric 26.2。此模式使用 Python 标准库和 JDK 25，读取已关闭存档另需 nbtlib，定位普通窗口另需 psutil。

```powershell
$cli = Join-Path $HOME '.codex/skills/cotick/scripts/cotick.py'
$run = Join-Path (Get-Location) ('work/cotick-' + [guid]::NewGuid().ToString('N').Substring(0,10))
python -X utf8 $cli doctor
```

- 已有本轮协作端时沿用原 `$run`，不要为接手新开一局。忘记路径时在本任务的 work 下找 `session.json`，核对 `.cotick`（旧局为 `.mc-agent-lab`）和 `status`。多局时根据任务、版本、PID、创建时间精确定位。
- `doctor` 会找项目 `.sandbox` 和常见 MC 目录。也可在 `doctor`、`start`、`build` 后加 `--instance <完整版本目录>` 或 `--sandbox <含 lib 和 assets 的实验环境>`，加 `--jdk <JDK25>` 指定 Java。环境变量可用 `COTICK_INSTANCE`、`COTICK_SANDBOX`、`COTICK_JDK`。未设置新变量时兼容原 `MC_LAB_*` 变量。核对游戏 JAR 内的 26.2 / 4903、资源索引 32 和唯一 Fabric Loader。支持合并后的完整版本 JSON 或预备好的实验环境。
- 工作机仅在用户明确提出接手且确实需要兼容桥时执行 `python -X utf8 $cli start $run --take`。不要后台开游戏。`start` 在全新目录创建静音、窗口化、禁止多人游戏的独立测试端。默认新建超平坦创造世界，`--menu` 停在主菜单，`--world <已关闭的世界>` 只进入副本。含链接、锁冲突或 DataVersion 不符时停止。不要复制运行中的世界。不会整包引入日常 mods。用 `--mod <本地JAR>` 逐个加入可信目标和依赖，`--pack <载具ZIP>` 可重复传入。只对新进程应用这些选项。
- `start` 同时启动只属于本局的后台监测器。核实 `monitor_ready` 和 `status` 中的 `monitor.online`、`last_client_ms`、`last_server_ms`。若没有正常更新，检查 `bridge/observer.log` 和 `client.log`。可用 `monitor $run` 重连。`take` 不因观察进程故障而拖延。没有监听端口或计划任务，测试端退出后监测器会处理剩余标记再结束。
- 要带固定配置用 `--config <可信顶层配置文件>`，按文件名放入新实例的 config 并单独保留输入副本。不带入完整日常配置。`--gamepad 0` 只在确实要观察指定手柄时选用，记录该槽位的 GLFW 标准轴和按钮。未明确需要时不采集。`--gap-ms 200` 调整长刻与长帧的提示阈值。`--on-return continue` 仅用于必须持续推进的实验，默认归还是 `hold`。
- 指定 `--take` 后，启动后在目标就绪时交接。默认等待 120 秒，慢机器可调 `--timeout`。仅单独的测试机可在明确指定 `--isolated-guest` 后选 `--no-wait`，用 `ready $run --timeout 5` 或 `status` 短查。已在加载时用户要立刻接手，直接 `take`。若在标题界面前就接手，会停止自动开世界，由用户选世界。
- 本机没有与目标匹配的依赖时，先找其他已安装资源或项目运行环境，说明实际缺项。不要拿空白世界的测试代替目标模组的验收。

## 同一局内的操作

以下每行对应一种意图，按实际需要调用。

```powershell
python -X utf8 $cli status $run
python -X utf8 $cli move $run --keys forward jump --ticks 12 --dx 1
python -X utf8 $cli halt $run
python -X utf8 $cli shot $run
python -X utf8 $cli view $run
python -X utf8 $cli take $run
python -X utf8 $cli watch $run --until-back --seconds 12 --interval 2
python -X utf8 $cli mark $run '松杆后仍偏转'
python -X utf8 $cli events $run --last 8
python -X utf8 $cli incidents $run
python -X utf8 $cli report $run --mark last --before 10 --after 5
python -X utf8 $cli report $run --handoff --html "$run/flight.html" --csv "$run/flight.csv" --server-csv "$run/server.csv"
python -X utf8 $cli report $run --handoff-index 1
python -X utf8 $cli holds $run
python -X utf8 $cli back $run --released
python -X utf8 $cli status $run
python -X utf8 $cli resume $run
python -X utf8 $cli hold $run
python -X utf8 $cli stop $run
```

### 交给用户

- 接手优先于普通动作。`take` 释放模拟按键和鼠标状态，解除本探针暂停，显示并请求聚焦本局 GLFW 窗口。不要替用户关闭他自己打开的界面。`view` 只展示，按 F10 可接手。F7 切换 HUD，F8 标记，0.9 秒内连按两次 F9 归还。快捷键仅在游戏窗口内生效，尽量先松开修饰键。有冲突用 `start --no-hotkeys`，在对话里交接和标记。`--no-hud` 默认隐藏提示，原版 F1 一并隐藏。
- 只在用户模式、游戏窗口可见、未最小化、GLFW 有焦点且 Windows 前台句柄一致时，才允许游戏抓取系统鼠标。切到其他应用立刻释放游戏鼠标和残留按键，归属保持 USER。切回后在游戏内单击一次继续。展示、后台模拟、重演均不应锁住桌面。`status` 的 `cursorWarning` 出现时先检查 `os.cursorScope` 和 `cursor-release` 事件。只读诊断，禁止通过全局解锁、全局键鼠钩子或反复切窗干扰其他程序。
- 命令返回 0 表示请求正常处理，2 表示错误，3 表示实际效果尚未核实。交接要看最新的 `mode`、`fresh`、`os.matched`、`foregroundVerified`，并说明当前是游戏、暂停页还是菜单。切换延迟时先重新读 `status`。系统若仍阻止激活，提示点一下标题含 同刻 CoTick 的窗口，不能循环抢焦点。已在 `USER` 即停止自动输入。
- `watch` 默认回读最近一次展示或接手以来的事件、异常和警告，无交接时回读最近 5 秒。第一次读取不要设 `--recent 0`。后续短窗口可用 `--recent 2` 并按刻号和事件 ID 去重，定期核对 `incidents` 与 `report`，减少工具调用交界的盲区。监测器负责持续读盘，Agent 仍要检查目标信号。别把监测器的延迟说成 Agent 的响应时间。检查 `age_ms`、`screen`、`paused` 和 `client.log` 区分失焦、暂停、退出与断流。失焦后仅应用户要求再次激活。
- `report --handoff` 自动选最近一次接手段。要回看第一次用 `report $run --handoff-index 1`。该段的 `return_hold` 与 `holds $run` 可核对对应的归还现场。`--mark last` 可换成标记名或其客户端刻。未指定范围时默认看最近 5 秒。`--html`、`--csv`、`--server-csv` 需未使用的文件名，最后一项需要独立服务端流。只在明确收到交还后使用 `back --released`。双击 F9 已经归还时不要再发一次。用户只说“停”就先停采样或动作，根据上下文判断是否结束游戏。
- `move` 通过游戏内 KeyMapping 执行 1–200 客户端刻。`--dx`、`--dy` 为每刻相对鼠标增量。`--bind key.mcoo_like_jagger.star_rise` 等按精确注册名选动作。回执仅表明接受，需再看 `completed` 或 `interrupted`、输入和目标状态。`shot` 在后台保存游戏内 PNG。`AGENT` 默认 900 秒无指令正常退出，长实验可用 `--idle` 或 `ping`。`USER` 和 `VIEW` 不自动收回。
- 归还后 `stop` 仅向本局请求保存退出。检查 `exit=0`、`verified`、存档和 `client.log` 的各维度保存记录。若超时保留现场。每项测试都保留必要证据，清理须另按用户授权。

### 故障现场

1. 用户按 F8 会保留游戏画面和时间标记，默认取前 10 秒及后 5 秒。只在无菜单、无覆盖层且世界就绪时截游戏帧。画面可能含模组 HUD 或聊天叠层，分享前检查。`--no-captures` 禁用 F8 截图。相邻截图至少间隔 750 毫秒，时间标记仍保留。Agent 可 `mark $run '转向异常'` 只记时间。
2. 两端长刻、长帧、控制限流、遥测中断、异常鼠标锁定和暂停漂移等自动写入 `bridge/alerts.jsonl`。同类提示间隔 3 秒，自动归档间隔 5 秒，每局最多 32 份自动包。手动标记独立保存。自动归档没有游戏截图。定位异常先核对触发时是否刚切窗、启动或暂停，再查日志、输入及两端时序。
3. `incidents $run` 列出近期告警、待处理数量和已完成的归档。`incidents/<标记ID>.zip` 包括 `summary.json`、`client.jsonl`、`server.jsonl`、事件、筛选日志及异常栈、环境指纹和可用的游戏帧。检查 `complete` 和 `issues`。若卡顿正好跨越窗口边界，`boundaries` 会给出相邻记录的时间和序号。开局不足、过早结束、无独立服务端数据或文件轮换会导致截取不完整。条件允许时至少等过标记后 5 秒并核查归档再退出。
4. 仍可从原局按标记另存 `incident $run --mark last --out "$run/case.zip"`。可将 last 换成名称、刻号或告警 ID。压缩包是本地排查材料，打包前会筛除常见敏感行和聊天，不能保证任意模组日志和图像不含隐私。不要直接外发。
5. 交还后确认 `held`、`paused`、`server.paused`，再检查 `monitor.hold` 中的持续时长、两端最大位移与 `tick_advanced`。连续至少 500 毫秒、两端暂停后位移各不超过 0.001 格且服务端刻没变，才报告 `stable`。从交还瞬间至暂停的客户端位移另看 `max_return_drift`。移动或重演前先 `resume`。若仅需现场截图、分析、正常退出或直接再让用户接手，保持暂停即可。

## 普通客户端

```powershell
python -X utf8 $cli window $gameDir
python -X utf8 $cli window $gameDir --pid $clientPid --raise
python -X utf8 $cli follow "$gameDir/logs/latest.log" --seconds 20
```

只在用户希望前台操作时使用 `--raise`。要求唯一匹配 `--gameDir` 的可见或最小化 GLFW 窗口。参数不完整、专用隐藏探针、找不到窗口或多窗口时不猜。普通客户端只能读取它已经输出的内容。`follow` 从调用时文件末尾开始，识别截断与轮换，默认过滤聊天和常见凭据。可传 `--pattern` 指定目标遥测。需要跨一整次试验时，先在独立工具进程开足够长的 follow，再激活窗口，保留本次输出；多次新开 follow 之间可能遗漏消息。
