# 同刻 CoTick

**你操作 Minecraft，Agent 在后台看数据。默认无需安装 CoTick Mod。**

你在转向时碰到一次卡顿，可以按 F2 留下标记，让 Agent 对照当时的进程负载、窗口焦点和日志。想看客户端与集成服各自的耗时，按 F3+L 留一份原版性能记录。已经在玩的客户端可以直接接入。

[下载纯脚本版](https://github.com/RSEGordon/cotick/releases/download/v3.1.1/CoTick-3.1.1-NoMod.zip) · [全部发行包](https://github.com/RSEGordon/cotick/releases/latest) · [脚本操作手册](references/plain.md) · [更新机制](references/update.md)

## 先用脚本

1. 在 Windows x64 上准备 Python 3.11 或更高版本。下载 `CoTick-3.1.1-NoMod.zip` 并解压到 `%USERPROFILE%\.codex\skills\`，确认 `cotick\SKILL.md` 存在。其他支持 Skill 的 Agent 可使用同一目录。两种安装包选一个，换版本类型时先将旧目录移出技能目录备份。
2. 启动你准备调试的游戏。只读接入已有窗口使用 Python 的 `psutil`。只分析性能 ZIP 无需额外依赖。新开隔离实例还需要本机游戏文件和对应的 Java，后台独立桌面测试需要 `pywin32`。
3. 在新对话里可以这样说。

> 用 $cotick 看我现在开的 MC。先别动窗口，我自己来复现。按 F2 时帮我看前 10 秒和后 5 秒，留意有没有失焦、进程占用上升或服务端落后。

| 想做的事 | 推荐做法 |
| --- | --- |
| 查卡顿 | 先用 `plain profile` 解析 F3+L 的 ZIP。可以加 `--compare` 比较另一份记录 |
| 原地接手 | `plain attach` 接入普通客户端。说「我来」后用 `plain take` 请求前台，`plain watch` 持续看数据 |
| 干净环境里复现 | `plain prepare` 备好独立目录。首次接手才启动游戏，交还后最小化，后续可恢复同一窗口 |
| 不打扰当前桌面 | `plain smoke` 在独立非输入桌面跑一局，截图、采集、保存、退出。这个桌面不能直接移窗交给用户 |
| 查玩家和载具移动 | 新建独立世界时可选 `--trace`，用原版数据包输出游戏刻和姿态。短动作可用 `--replay` 近似重演并量出差异 |

### 第一份原版报告

在版本目录的 `debug/profiling` 找到 F3+L 生成的 ZIP。把第一行路径换成自己的文件即可。

```powershell
$zip = 'D:\test\recording.zip'
$skill = Join-Path $HOME '.codex/skills/cotick'
$cli = Join-Path $skill 'scripts/cotick.py'
python -B -X utf8 "$skill/scripts/update.py"
python -B -X utf8 $cli plain profile $zip --html .\profile.html --csv .\profile.csv
```

报告使用本机浏览器离线打开。客户端循环和服务端游戏刻分别统计，周期可能包含限帧或下一刻等待。不会用 CPU 占用代替帧时间。原始性能 ZIP 可能含个人信息，不要直接公开。

### 实测范围与限制

[查看五个版本的实测表、重演偏差和踩坑记录](docs/no-mod-validation.md)

- 已在 **1.21.1、1.21.7、1.21.10、1.21.11、26.2** 的本地原版资源上测试进入超平坦世界、F2、F3+L 及保存退出。来自完整合并 Fabric 目录的游戏资源也能以原版入口运行。其他版本可先尝试日志、性能 ZIP 或已有客户端只读接入。
- 可选轨迹数据包仅生成在新建的单人测试世界。1.21.1 记录位置与朝向。其余四个实测版本还能记录服务端接收的七种移动意图。数据包会产生额外日志，测性能基线时请关闭。调试目标模组本身时可明确指定 `--mod` 和依赖。
- 现有普通客户端的停止操作只断开监测。独立实例若从前台切走后光标裁剪范围持续匹配游戏，会在复核后请求一次最小化，保留操作权。脚本不重置全局鼠标范围，不抢回焦点。
- 纯脚本版不含 JAR 和探针源码，更新时保留这个选择。完整包也默认使用脚本。两个包都不包含游戏、第三方模组、账号或存档。

## 可选的 Fabric 26.2 探针

如果需要在同一进程里完成隐藏运行和真人接手、游戏内 HUD、相对鼠标输入、手柄或更严格的回归，使用 [完整包](https://github.com/RSEGordon/cotick/releases/download/v3.1.1/CoTick-3.1.1.zip) 的高级命令。需要本机 26.2 Fabric 环境和 JDK 25，实测 Fabric Loader 0.19.3。探针只进隔离实例，日常游戏目录不用装。以下 F7 至 F10 操作属于[探针模式](references/coop.md)。

![探针模式下的水滴载具测试](docs/images/handoff.png)

### 探针的三种状态

| 状态 | 窗口与控制权 | 适合做什么 |
| --- | --- | --- |
| `AGENT` | 隐藏，按已授权的测试计划执行 | 准备场景、重复输入、截图、比对修复 |
| `VIEW` | 可见，暂停自动动作，不接受玩法输入 | 看一眼现场。按 F10 转为自己操作 |
| `USER` | 人操作，Agent 读遥测 | 试手感、查偶发异常。F7 切换提示，F8 标记，0.9 秒内连按两次 F9 交还 |

切到其他程序不会交还控制权。窗口不在系统前台时，同刻禁止抓取桌面鼠标。切回游戏后单击恢复。Windows 有时会拒绝将窗口激活，此时看 `foregroundVerified`，必要时手动点一下「同刻 CoTick」窗口。

交还后默认暂停并保留现场。持续运行实验可以在启动时传入 `--on-return continue`。已有客户端可用脚本监测，不能原地补装探针。

### 运行探针实验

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

[第一次按下前进键，游戏会停一下](examples/first-press/README.md)。示例使用完整包的 26.2 探针，单独构建两个同 ID 的测试 Mod。一个在第一次推进时故意等待 340 毫秒，另一个移除等待。用同一段 198 刻输入对照，首次前进对应的客户端刻间隔分别为 391.25 和 57.42 毫秒。换包后另有一处 211.95 毫秒的长刻，结论只覆盖这个触发条件。

## 开发与边界

- [Skill 入口](SKILL.md)决定何时需要真人和前台。[Python 入口](scripts/cotick.py)负责启动及读取回执。[客户端探针](bridge/src/dev/cotick/)负责交接、输入和逐刻记录。[后台监测器](scripts/observer.py)负责告警和归档。
- [构建探针](references/bridge.md)使用本机 Java 和游戏库。脚本版本是 3.1.1，客户端探针仍为 `CoTick-3.0.0+26.2.jar`，Fabric ID 为 `cotick`。无需同时安装旧探针。
- 另有[载具及渲染专项说明](references/specialized.md)和[后台实验选择](references/background.md)。第三方项目、独立服及回放工具各自安装。
- [更新说明](references/update.md)包含禁用方法。维护者改动随包文件后，运行 `python -B -X utf8 tools/package.py` 并一起提交清单。可用 `python -B -X utf8 -m unittest discover -s tests` 离线检查更新与观测逻辑。
- 只在可信的单人测试环境中使用。观察可记录游戏按键、相对鼠标增量、世界位置和画面。手柄槽位需要主动指定。后台记录在本机运行，Agent 通过调用工具读取，响应速度取决于实际调用。

## 致谢

本项目延续 `mc-client-debug` 的独立实例调试经验，参考了 Hgent 整理的 `mc-agent-lab` 中关于后台实验、逐刻测试和录制分工的思路。感谢参与试用、反馈切窗和载具操控问题的玩家与开发者。

同刻是独立的开发调试工具，与 Mojang、Microsoft 或 Fabric 项目没有隶属关系。
