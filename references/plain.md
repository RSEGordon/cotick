# 用脚本调试，不安装 CoTick Mod

**工作机不要后台启动 MC。** 先只读现有证据。普通客户端可以由用户照常启动，观察无需整套游戏开发环境。要复现时，再决定是新建纯原版世界，还是只放入正在调试的目标模组与依赖。

| 需要的证据 | 优先路径 | 可以证明的范围 |
|---|---|---|
| 已有日志或性能记录 | `follow`、`plain profile` | 日志中的事实，F3+L 记录的原版指标。无需重启 |
| 我操作，你帮我看 | `plain attach`、`plain take`、`plain watch` | 原进程、焦点、光标裁剪范围、工作集、CPU、错误事件、截图打标及新增性能文件 |
| 单独的测试机验证 | `plain smoke` | 须明确在单独的测试机或虚拟机。工作机禁用 |
| 我想接手独立客户端 | `plain prepare` 后按需 `plain take` | 准备时没有游戏进程。首次接手才启动，交还后可恢复同一窗口 |
| 玩家或载具如何移动 | 新建超平坦世界时加 `--trace` | 用原版数据包读集成服的游戏刻、位置、运动向量、偏航、俯仰、着地和可用的移动意图 |
| 专用测试机回归输入 | `plain smoke --trace --replay` | 同版本按约 50 毫秒/刻重演，单独核对实际收到的动作和差异 |

## 准备环境

Windows x64、Python 3.11 或更高版本。只分析已有 ZIP 用 Python 标准库。只读接入当前客户端需要 `psutil`，独立桌面测试需要 `pywin32`，复制世界需要 `nbtlib`。按需安装对应的 Python 依赖。游戏外的记录目录用新的空路径，和 Skill、原游戏、原世界分开。

```powershell
$skill = Join-Path $HOME '.codex/skills/cotick'
$cli = Join-Path $skill 'scripts/cotick.py'
$run = Join-Path (Get-Location) ('work/cotick-' + [guid]::NewGuid().ToString('N'))
python -B -X utf8 $cli plain list
```

新建客户端用本机已安装的正版游戏文件、匹配的 Java 和完整资源。按需传 `--jdk`、设置 `COTICK_JDK21` 或 `COTICK_JDK25`。选择列表中对应的 `source` 作为 `$instance`。支持同名 JSON 和 JAR 齐全的原版或合并 Fabric 版本目录。没有 `--mod` 时直接用原版入口和原版库，不启动 Fabric，不复制启动器选项、账号、日常配置或模组。不会自动下载游戏。合并配置不全时用已有客户端接入即可。

## 保留现有游戏

`$game` 是启动时使用的绝对 `--gameDir`，可能是版本隔离目录。不要指向 `mods` 或启动器程序。按 PID、进程创建时间、gameDir 和 GLFW 窗口核对，多开时加 `--pid`。只读观察不激活窗口。

```powershell
python -B -X utf8 $cli plain attach $run --game $game
python -B -X utf8 $cli plain status $run
```

若明确要求将 MC 切到前台，执行 `plain take $run`。没有需要监测的会话，只想找回普通客户端窗口时可直接用 `window $game --raise`。找不到可靠的窗口身份时不猜 PID，也可以用 `follow "$game/logs/latest.log" --seconds 12` 跟踪日志。

## 新建可以交给人的实例

```powershell
python -B -X utf8 $cli plain doctor --instance $instance
python -B -X utf8 $cli plain prepare $run --instance $instance
```

默认是离线单人、超平坦、窗口模式、失焦暂停。还可选 `--menu` 或 `--world $closedWorld`。只复制已关闭、版本号匹配、没有附加数据包的世界。副本会被游戏写入，请保留源文件。含自定义方块、实体的存档还需要相同的模组环境。没有核实环境就不加载副本。

只在用户明确接手时执行第一行，随后读状态。监测进程随游戏启动。普通客户端也可以沿用以下各步。

```powershell
python -B -X utf8 $cli plain take $run
python -B -X utf8 $cli plain watch $run --until-back --seconds 12
python -B -X utf8 $cli plain status $run
```

`USER` 表示操作权归用户。Windows 若拒绝激活，`foregroundVerified` 会是 false，保留操作权，请用户点一下窗口。进程创建与进世界是两个不同阶段，确认 `observer.totals.joined` 或当下的实际界面。监测器约每 0.5 秒采一次，检查 `observer.online` 和递增的 `samples`。需要时用 `plain monitor $run` 重连，断流期间没有记录。单次监测最长 8 小时，停止采样不会强杀游戏。

**切窗不会交还控制权。** 独立测试端见过本窗口在前台后，若另一进程获得前台，连续三次采样发现裁剪矩形仍匹配游戏，复核后请求一次无激活最小化。核对后续 `os.minimized` 和 `os.cursorScope`。这项保护不更改全局光标设置。Windows 没有提供裁剪矩形的所有者信息，无法保证识别所有限制。想一直保留窗口可见时，在 prepare 用 `--no-cursor-guard`。已有普通客户端只告警。

## 标记和出报告

- 在游戏中按 F2 保存截图，脚本只记录新文件出现的时间。换过键位时用实际截图键。既有截图不会补记。或者在用户说“刚才卡了”时运行 `plain mark`，文字标记时间以命令执行时为准。
- 按 F3+L 开始原版性能记录，默认约 10 秒后结束。等 ZIP 写入 `debug/profiling` 后监测器自动解析。着重看卡顿时，先开始采集，再做动作。重绑按键或某些客户端可能不生成文件。
- 不要把 F2 或聊天标记解释为交还。先保留足够的后续采样，查 `focus.complete`。用户接手期间可以直接出报告。

```powershell
python -B -X utf8 $cli plain mark $run "刚才转向时卡了一下"
python -B -X utf8 $cli plain report $run --before 10 --after 5 --html "$run/review.html" --csv "$run/readings.csv"
```

`--last 2` 可以选择倒数第二个标记。报告默认比较最近两份性能记录，`--profile 1` 可只看第一份。文件路径必须是新路径。HTML 在本机离线查看，可切换来源、拖动、跳到峰值和查看事件。CSV 以 signal 区分 client、server、process、player 和 vehicle。导出保留本次全部时序，focus 单列标记前后统计。观察器时间是文件和日志到达时间，允许约一个采样间隔的偏移，不能当作精确按键时间。

```powershell
python -B -X utf8 $cli plain profile $zipA --compare $zipB --html "$run/compare.html" --csv "$run/compare.csv"
```

单独分析可省略 `--compare`。B 减 A 的差值需要相同场景、限帧、视距和环境才有可比性。读取客户端和服务端各自的 `metrics/ticking.csv`，以纳秒换算毫秒。客户端周期可能含限帧等待，服务端周期可能含等待下一刻的时间，不能直接当成每刻运算耗时。缺一端时不补算。CPU 按整机逻辑核心数归一化。堆内存与进程工作集是两个指标。

## 明确交还和结束

```powershell
python -B -X utf8 $cli plain back $run --released
python -B -X utf8 $cli plain status $run
python -B -X utf8 $cli plain stop $run
```

独立游戏交还后最小化，继续采样。需要再次接手就 `plain take`。确认结束后才用 stop 请求正常关闭，核对保存记录。`plain attach` 的 back 不隐藏窗口，stop 只断开监测。只读接入未曾接手时可直接 stop。

## 鼠标活动范围

用 `python -B -X utf8 $cli plain cursor` 读取当前 DPI 下的物理像素区域，不启动客户端。`clip` 和 `desktop` 分别是当前限制与虚拟桌面的左、上、右、下。`desktop` 代表这一刻没有额外矩形限制。`other-bounds` 代表范围缩小，不能单凭此判定是哪个程序。查 `plain status` 还会对比本局 GLFW 客户区。

用户反映锁鼠标时先停止自动任务队列，防止退出后又拉起下一个进程。查看该局会话、创建时间、前台、`cursor_scope` 和事件，再查当前范围。仅对已核实、没有交给用户的本次实验局请求正常结束。不能结束时说明原因。不得全局释放光标、移动鼠标或批量结束 Java。另一应用的限制也可能有正当用途。

## 可选的原版数据包和近似重演

工作机可用 `plain prepare "$run" --instance "$instance" --trace`。准备后等用户明确接手。

`--trace` 只写入新建的 `game/saves/Lab/datapacks/cotick_trace`，拒绝对已存在的世界或只读客户端注入。函数按集成服游戏刻读取原版实体数据，使用本局专属前缀向本地单人游戏日志输出数值。开启该功能的隔离实例会隐藏聊天。不要将这个测试世界开放到局域网或用于正式游玩。数据包会增加命令、日志和采样开销，严谨的性能对照请关闭或两组保持相同条件。

在 1.21.7、1.21.10、1.21.11、26.2 上，原版玩家谓词提供前后左右、跳跃、潜行和疾跑的移动意图。1.21.1 只报告姿态与运动。输入来自服务端，不推断实体键位、鼠标增量、手柄原始轴或模组专用动作。已结束且连续的片段可按 `--from-tick` 指定起点，默认从首个动作开始，最长 160 刻。仅重放白名单中的七个动作，不执行记录中的命令，不自动导入源局的模组。按实际游戏接收的动作核对 `replay.sameActions`、`mismatchedTicks` 和 `firstDifference`。按首次有效动作对齐，忽略两端静止段。启动验收通过不代表输入或轨迹精确一致。

3.1.1 在重演片段包含潜行时，给本次新建的独立桌面测试实例临时指定 Y 键。普通客户端、准备交给人的新实例和没有潜行动作的重演不改键。这样处理是因为在非输入桌面用原生 Shift 投递动作时可能丢失整段潜行。查看 `replayBindings` 核对实际映射。目标模组也用 Y 时需检查冲突。若某种预期动作一次也没有收到，`missingActions` 会列出缺项，`verified` 为 false。少一两刻仍可能完成实验，要另查 `sameActions`。

### 载具

- 纯原版验收用 `--trace --seat minecraft:minecart`。有 `vehicle` 记录才说明实际乘坐。
- 调试 FlyMe 时允许明确指定可信的本地 Fabric 目标与依赖，例如 `--mod $fabricApi --mod $flyme --mod $hiore --mod $jagger --pack $dropletZip --flyme-dev --trace --seat aerobatics:droplet`。不加载 CoTick 探针，不自动复制日常 mods。目标模组本身仍然需要。载具轨迹是骑乘实体的结果，可能是代理，不能据此推导机体横滚、油门或自定义物理。
- 需要真实上车操作时去掉 `--seat`，让用户按真实流程完成。在原版谓词不够时先报告缺口，只有需求确实涉及专用信号且用户选了完整版时才读 `references/probe.md`。

运行记录、日志和性能原始文件留在本机。工具只汇总分类、白名单数值和手动标注。HTML/CSV 可能含测试位置与标注，分享前应检查。原始 ZIP 可能含设备、账号和环境细节，勿直接上传。


## 仅面向单独的测试机

Windows 的新桌面不能保证隔离全局鼠标裁剪。工作机一律不运行自动客户端。`plain smoke` 和 `probe smoke` 默认在准备之前退出。只有人工确认当前运行环境是单独的虚拟机或专用测试机，才可在该机器上明确指定本次 `--isolated-guest`。这个参数只是操作者声明，脚本无法凭参数隔离硬件。它不保存，不从完整版偏好推导。不要在用户办公的机器上添加该参数。

专用测试机还会在非输入桌面内复核进程、桌面与窗口。看到鼠标范围匹配游戏时，停止模拟输入并请求关闭本局，检查 `private-cursor-abort`。不自动重试。需要核实动作时用 `--trace`。重演只读取连续动作记录，核对 `missingActions` 与 `sameActions`。
