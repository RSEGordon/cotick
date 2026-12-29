# 26.2 旧版协作桥

## 何时使用

普通同局交接用 `plain background` 即可。需要冻结现场、旧协议回归、手柄轴或输入带时再用兼容桥。其他问题先用脚本或[按需探针](probe.md)。旧记录仍能只读分析。兼容桥与 `cotick_local` 不能一起加载。

兼容桥没有随包 JAR。旧版用户若需要离线保留兼容桥，可以在升级前把 3.1.1 的 `bridge` 目录复制到 Skill 外。升级后任选一种方法准备源码。第一种从本机导入，第二种只按固定提交取回 19 个源码和资源文件，各文件按 SHA-256 校验。只有明确需要该功能时才使用，不属于例行更新。

```powershell
python -B -X utf8 scripts/cotick.py probe legacy --source "$oldBridge"
```

没有旧目录时，可在允许联网的完整版执行 `python -B -X utf8 scripts/cotick.py probe legacy --fetch`。只缓存源码，不启动客户端。`build --instance "$instance" --out "$newJar"` 可以用 JDK 25 离线复编。`start` 复用校验过的本机构建，默认隐藏，只有用户明确接手时才用 `--take`。不要把兼容桥放进日常 mods。

缓存按历史提交固定，仅用于兼容。定制逻辑用新工程，避免手改兼容缓存。读取历史记录无需重命名目录或更改文件。对照报告会列出探针 ID 和哈希的变化。

## 历史实现索引

1. 先明确定义可观测量、单位和首次异常的判据。现有日志或 API 足够时直接读取。缺少载具内部量、光追阶段或回放状态时再加适配。
2. `Telemetry.capture` 在客户端刻末采样，`Telemetry.server` 在集成服线程取快照。可仿照可选 FlyMe 适配，把字段和来源作为独立对象附到每刻数据。不要在渲染线程等待服务端，也不要在写盘线程读取游戏对象。缺少依赖、尚未上车或不可读时留空，不能默认为零。
3. `Inputs` 记录操作，`Replay` 只在后台重演有限的游戏输入。每刻先处理优先接手槽，跨控制权周期的旧指令必须失效。新增键鼠、手柄模拟、路径队列和延迟任务都要在交接处清理。真人阶段不写游戏状态，不关闭不属于本轮的窗口或进程。`ClientHook` 在 `runTick` 调用 `Minecraft.tick` 的边界保留现场，避免部分模组在暂停时仍执行车辆预测。
4. 每次变动要核实初始隐藏、输入实效、动作中途接手、拒绝旧指令、标记、失焦保持、交还不粘键、同进程同世界继续和保存退出。需要真人体验时先说明具体动作和结束方式。显示、焦点与真人手感需要分别核实。

## 协议与读数

- 本机文件通信。`.cotick`、启动参数、`session.json` 和运行目录须匹配。客户端每刻先读 `bridge/take.json` 再读 `request.json`，校验会话、过期时间和控制权代次 epoch。回执在 `bridge/ack`。标记和交接在 `bridge/events.jsonl`。只通过 CLI 发命令，不写任意命令文本。
- `bridge/ticks-*.jsonl` 为客户端时序。`bridge/server-*.jsonl` 在单人集成服的 `tickServer` 返回时独立记录。两条队列独立写盘，各每 20,000 行换段，常规保留最近 6 段。各自的 `dropped` 表示累计丢样数。服务端按 `seq` 看漏采，按 `world` 区分换世界，按 `tick` 看逻辑刻。暂停时 `seq` 增长，`tick` 和 `game` 可以不变。3.0 暂停保留时客户端 `tick` 是探针循环序号，原本的客户端世界更新被跳过。
- 两端 `monoNs` 来自同 JVM 的单调时钟，可比较相对顺序。隔离端外部的日志按本地秒记录。`server_stream.independent=false` 表示窗口中缺少独立流，2.0 仅有内嵌快照，不能把空值当成零漏采。
- `ms` 为 Unix 毫秒，`tick` 为本进程客户端序号，`game` 为客户端世界时间。`server.ms/tick/game` 为同一条记录可读到的最新集成服样本，时差取 `ms - server.ms`。不要假定两端严格同时，比较位置先核对维度、实体编号和采样差。
- `dtMs` 为相邻客户端刻采集间隔。`maxFrameMs` 为该间隔观测到的最长渲染循环间隔，0 表示期间没有新帧。`fps` 是游戏的 FPS 读数。长间隔后的连续短刻可能是追赶，不能据此直接推断服务器掉刻、丢包或某个 Mod 的耗时。
- `keys` 表示按下的游戏映射，可能多个绑定共享一键。`movement` 是玩家移动输入，`player` 和 `vehicle` 是游戏实体位置和姿态，`flyme` 是可选的公开姿态接口。FlyMe 的三轴速度合成后乘 20 是按每秒 20 刻换算的方块/秒，实测速率需考虑实际刻长。画面证据应另取游戏内截图。
- `fresh` 由进程创建时间和最近样本年龄核验，`foregroundVerified` 还查原生窗口、进程、系统前台、GLFW 可见和焦点。`grabbed` 在隐藏模式可为真，系统鼠标锁看 `cursorLocked`。没有遥测不等于手感正常。
- `FocusGuard` 用 GLFW 和 JNA 比较实际 HWND 与系统前台，在失焦回调及渲染循环检查本窗口。`cursorLocked` 只表示游戏当前的 GLFW 光标模式。Windows 限制矩形另看 `os.cursorScope`，值为 `desktop`、`matches-game`、`other-bounds` 或 `unavailable`。系统不报告限制的所有者，不要对其他程序调用全局 `ClipCursor(NULL)`。
- `observer.py` 启动后只读游戏流、写本局分析文件，不发游戏动作。`bridge/observer.json` 的 `armed_ms`、`handoff_tick`、`handoff_read_ms`、`transfer_to_read_ms` 和 `pending` 用于复查观察覆盖。HUD 在线表示本地读数进程和客户端心跳可用，不能据此断言 Agent 已理解问题。
- `holds` 依照 `hold` 到 `resume` 或 `stop` 的时段，重新核对两端原始样本。`bridge/holds.jsonl` 另外保存每次结束的监测摘要，按控制权代次和暂停起点区分。若原始时序已轮换，只能把监测摘要作为历史线索。
