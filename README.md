# 同刻 CoTick

**你来操作，我盯每一刻。**

同刻让你和 Agent 在同一个 Minecraft 单人世界里排查问题。让它先在后台开好测试端、复现问题。你说「我来」，它就把这扇窗口交给你。手感不对时按 F8，双击 F9 交回。你不用在飞行途中切出去记坐标、翻日志。

[下载完整安装包](https://github.com/RSEGordon/cotick/releases/latest) · [操作手册](references/coop.md) · [复现实验](examples/first-press/README.md) · [重演与对照](references/replay.md) · [更新机制](references/update.md)

![水滴载具测试时的 CoTick 状态栏。左上角显示操作权和监测器状态，右上角是载具自己的仪表。](docs/images/handoff.png)

*隔离测试端的 F8 画面。左上角的「遥测在线」表示本机监测器最近读到了记录。右上角的载具仪表来自另装的 Mod。*

## 装一次，下一轮直接说

1. 准备 Windows x64、Python 3.11 或以上、JDK 25 和本机完整的 Minecraft Java 版 26.2 Fabric 环境。实测 Fabric Loader 0.19.3。当前探针只面向 26.2。
2. 从 [Releases](https://github.com/RSEGordon/cotick/releases/latest) 下载 `CoTick-3.0.1.zip`，解压到 `%USERPROFILE%\.codex\skills\`。确认文件在 `cotick\SKILL.md`。其他支持 Skill 的 Agent 可将同一目录放到自己的技能目录。升级旧版时，将旧 `mc-agent-lab` 移到技能目录外备份。
3. 在新一轮对话里输入下面这段话。也可以跳到下方直接运行命令。

> 用 $cotick 开一个隔离测试端，先在后台进超平坦世界。等我说「我来」再把 MC 切到前台。我按 F8 后，帮我看卡顿前后客户端和集成服各自发生了什么。

完整包已经带有编译好的客户端探针、源代码、Python 脚本和本地报告模板。**不要再把探针塞进日常 mods 目录。** 游戏本体、Java、第三方模组、载具包和个人存档都需要自行准备。

## 三种状态

| 状态 | 窗口与控制权 | 适合做什么 |
| --- | --- | --- |
| `AGENT` | 隐藏，按已授权的测试计划执行 | 准备场景、重复输入、截图、比对修复 |
| `VIEW` | 可见，暂停自动动作，不接受玩法输入 | 看一眼现场。按 F10 转为自己操作 |
| `USER` | 人操作，Agent 读遥测 | 试手感、查偶发异常。F7 切换提示，F8 标记，0.9 秒内连按两次 F9 交还 |

切到其他程序不会交还控制权。窗口不在系统前台时，同刻禁止抓取桌面鼠标。切回游戏后单击恢复。Windows 有时会拒绝将窗口激活，此时看 `foregroundVerified`，必要时手动点一下「同刻 CoTick」窗口。

交还后默认暂停并保留现场。持续运行实验可以在启动时传入 `--on-return continue`。普通 Minecraft 客户端只能做现有日志和窗口层面的观察，不能原地补装探针。

## 用 PowerShell 跑通第一局

在技能目录外找一个可写的工作目录，打开终端。每个任务只需运行一次更新检查。`doctor` 只检查本地依赖。发现多个安装时，给 `doctor` 和 `start` 都传同一份 `--instance`，或设置 `COTICK_INSTANCE`。

```powershell
$skill = Join-Path $HOME '.codex/skills/cotick'
$cli = Join-Path $skill 'scripts/cotick.py'
$run = Join-Path (Get-Location) ('work/cotick-' + [guid]::NewGuid().ToString('N'))
python -B -X utf8 "$skill/scripts/update.py"
python -B -X utf8 $cli doctor
python -B -X utf8 $cli start $run
python -B -X utf8 $cli status $run
```

自己准备好操作后执行下面两行。第一行会请求把测试窗口提到前台。可以一次选中两行运行，也可以只用第一行，独立监测器会持续记录。

```powershell
python -B -X utf8 $cli take $run
python -B -X utf8 $cli watch $run --until-back --seconds 60
```

进入游戏后移动几步，按 F8 标记。要保留完整窗口，让游戏在标记前运行至少 10 秒，标记后再等 5 秒。双击 F9 交还，确认 `status` 中 `mode` 为 `AGENT`，再导出并退出。

```powershell
python -B -X utf8 $cli status $run
python -B -X utf8 $cli incidents $run
python -B -X utf8 $cli report $run --handoff-index 1 --html "$run/trace.html" --csv "$run/client.csv" --server-csv "$run/server.csv"
python -B -X utf8 $cli stop $run
```

`F8` 保存的是标记前后的一段证据。要重演输入，请保留原始测试目录。`retest` 不会从分享出去的故障 ZIP 中执行任何代码。临时实例可能包含绝对路径、会话标记、截图和第三方日志，分享前请检查内容，避免公开整个目录。

## 一个可以自己验证的例子

[第一次按下前进键，游戏会停一下](examples/first-press/README.md)。示例只依赖 CoTick 的基础环境，单独构建两个同 ID 的测试 Mod。一个在第一次推进时故意等待 340 毫秒，另一个移除等待。用同一段 198 刻输入对照，首次前进对应的客户端刻间隔分别为 391.25 和 57.42 毫秒。换包后另有一处 211.95 毫秒的长刻，结论只覆盖这个触发条件。

## 开发与边界

- [Skill 入口](SKILL.md)决定何时需要真人和前台。[Python 入口](scripts/cotick.py)负责启动及读取回执。[客户端探针](bridge/src/dev/cotick/)负责交接、输入和逐刻记录。[后台监测器](scripts/observer.py)负责告警和归档。
- [构建探针](references/bridge.md)使用本机 Java 和游戏库。脚本版本是 3.0.1，客户端探针仍为 `CoTick-3.0.0+26.2.jar`，Fabric ID 为 `cotick`。无需同时安装旧探针。
- 另有[载具及渲染专项说明](references/specialized.md)和[后台实验选择](references/background.md)。第三方项目、独立服及回放工具各自安装。
- [更新说明](references/update.md)包含禁用方法。维护者改动随包文件后，运行 `python -B -X utf8 tools/package.py` 并一起提交清单。可用 `python -B -X utf8 tests/test_update.py` 离线检查更新逻辑。
- 只在可信的单人测试环境中使用。观察可记录游戏按键、相对鼠标增量、世界位置和画面。手柄槽位需要主动指定。后台记录在本机运行，Agent 通过调用工具读取，响应速度取决于实际调用。

## 致谢

本项目延续 `mc-client-debug` 的独立实例调试经验，参考了 Hgent 整理的 `mc-agent-lab` 中关于后台实验、逐刻测试和录制分工的思路。感谢参与试用、反馈切窗和载具操控问题的玩家与开发者。

同刻是独立的开发调试工具，与 Mojang、Microsoft 或 Fabric 项目没有隶属关系。
