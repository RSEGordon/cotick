# 完整版 · 只为缺少的数据编译

## 先决定是否值得加探针

只看与本轮相关的一行。用一句话写清“哪一侧、哪个事件、要读什么、单位、怎样判定”。日志、F3+L、数据包或现有遥测能回答就结束。选择 full 不要求每局编译。

| 问题 | 先用 | 仍然缺少时只选 |
|---|---|---|
| 服务端单刻执行有没有长尾 | 原版性能 ZIP 的 server 指标 | `--signals server`，集成服 tickServer 的正常返回耗时 |
| 玩家输入之后客户端更新慢吗 | 焦点、截图时间和轨迹 | `--signals client`，客户端 tick 的正常返回耗时 |
| 是渲染循环还是逻辑刻停住 | F3+L 两端周期 | `--signals frame,client`，帧循环包含等待，不能等同于 GPU 时间 |
| 飞行姿态、按键判定、某函数耗时 | 现有公开 API、目标 Mod 日志 | `--target` 加一个 `--hook`。数值返回再按需加 `--value` |
| 同进程冻结、手柄原始轴、逐刻输入重演 | 先确认是否确实需要协作桥 | 仅 26.2 的[兼容说明](bridge.md) |

## 内置计时点

在 Skill 根目录执行。`$instance` 是 `agent.py list` 的一个实际 `source`。下例只选服务端。`init` 自带预检，不必先运行 plan。每一步只读一次 JSON。错误时按提示纠正，保留已有工程。

```powershell
python -B -X utf8 scripts/agent.py init "$instance" --signals server
```

`result.points` 列出命中方法，`result.project` 是本地工程目录。核对后运行输出的 `command`。也可手动执行 `python -B -X utf8 scripts/agent.py build "$project"`。未修改同一份输入时，复用校验过的本地产物。编译通过只证明构建可用。

## 自定义方法

先按类名或关键字查实际 JAR。不要猜方法描述符，也不用把整个工程交给模型。第一条给出候选，已有准确类名才需要第二条。

```powershell
python -B -X utf8 scripts/agent.py inspect "$mod" --find pitch
python -B -X utf8 scripts/agent.py inspect "$mod" --class "$className" --find pitch
```

`kind=classes` 时选对类继续，`kind=methods` 才是可用签名。默认最多列 12 项。`truncated` 或 `partialScan` 为真时缩小范围。类名搜索无结果时只扫描最多 2048 个类、64 MiB 的方法表，不加载这些类。多个候选时先核对源码或接口含义。找不到就停，报告实际缺少的方法或映射。

例如查到 `demo.Flight#pitchInput(F)F`，且已通过源码确认它返回所需的俯仰输入。以下第一行只展示赋值格式，要换成实际命中的整条签名。PowerShell 用单引号保护 `$`、括号和分号。

```powershell
$signature = 'demo.Flight#pitchInput(F)F'
python -B -X utf8 scripts/agent.py init "$instance" --target "$mod" --hook "pitch=$signature" --value pitch
```

默认只记录调用时长。`--value pitch` 额外读取同一标签的基本数值或布尔返回值，不采集对象、聊天和账号数据。JVM 的 `Z` 是布尔，`F` 是浮点，`V` 无返回值。没有返回值时去掉 `--value`。同时看多个方法可重复 `--hook`，每个标签唯一。同一个工程只绑定一个待测 Mod，测试依赖另传。

## 后台实测与用户接手

`$project` 是刚才返回的工程路径，`$run` 是 Skill 与原游戏目录外的新路径。按意图选择一种启动方式，每次使用新的记录目录。三种方式都会校验缓存并只把探针放进本局。已通过 `--target` 声明的 JAR 自动加入，不再用 `--mod` 重复传入。依赖可逐项加 `--mod "$dep"`。

```powershell
$run = Join-Path $env:TEMP ("cotick-run-" + [guid]::NewGuid().ToString("N"))
python -B -X utf8 scripts/cotick.py probe background "$project" "$run"
python -B -X utf8 scripts/agent.py status "$run"
```

常驻局确认 `quiet.verified` 和 `observer.totals.joined`。只想做一轮自动测试可改用 `probe smoke "$project" "$run" --trace --walk 1`，它会保存退出并检查所选探针。仅准备则用 `probe prepare "$project" "$run"`，这时 `phase=READY`、`alive=false`。常驻局和待启动局可以直接交接。

用户明确要求接手才用 `agent.py take "$run" --user-requested`。用户操作期间只读 `agent.py watch "$run"` 与 `agent.py samples "$run"`。要看最近 5 秒可用 `cotick.py probe read "$run" --seconds 5`。交还要等用户明确说出，再 `agent.py back "$run" --released`。不要把 JAR 复制进日常 mods。

## 怎样判断结果

- `game/cotick-samples.csv` 只在专用会话标记相符时写入。每行含序号、完成时 Unix 毫秒、同 JVM 的开始纳秒、正常返回耗时纳秒、信号标签、线程 ID、可选数值、累计丢样数。两线程可按开始时间对齐，不能把两个入口间的差值当成网络延迟。异常抛出时没有正常返回样本。
- `n` 是观测次数，`p95_ms` 为第 95 百分位，`peakEnd_ms` 可用于对齐事件。启动、进世界和退出也会产生调用。优先选复现窗口并与对照组比较。数值范围不自动推断单位。填错标签或样本为空要写“未观测到”。
- 后台队列上限 4096 条，约每 200 ms 刷盘。25 万条封顶。检查 `missing`、`lost`、`invalid`、`stream`。`open` 只代表当前片段，退出后需 `closed`。封顶、缺失、损坏或掉样都不能报告完整覆盖。量测本身有开销。

## 本地扩展和新正式版

1. `cotick.py probe plan --instance "$instance" --signals server` 只读校验本机正式版客户端、Fabric Loader、JDK、映射与方法描述符。1.21 系列按本机 Tiny v1 映射核对字节码，再用 intermediary 名注入。新命名版本按实际类与签名核对。选中的方法没有命中就不编译。
2. `probe.json` 固定版本、依赖指纹、信号和目标。`src/dev/cotick/local/mixin/Point0.java` 对应第一个方法。若需自己读一个经过核对的字段，只在本地工程里修改这个回调，把第二个参数换成游戏线程已读取的数值。不要让写盘线程访问游戏对象。保留 `Recorder` 的会话限制。不要修改已安装 Skill 或上传本地工程。
3. `build` 调用现有 JDK 的 javac，关闭注解处理器。缓存键包括输入源码、资源、目标、环境和依赖指纹。相同失败不自动再编译。先修第一条诊断，变更输入后再构建。确有瞬时故障才允许一次 `cotick.py probe build "$project" --retry`。变更 MC 或目标 Mod 时建新工程，只迁移仍需要的少量逻辑。
4. 新正式版先看 [Fabric 移植资料](https://docs.fabricmc.net/develop/porting/)，再核本机。名称或参数变化只改维护仓库的 `scripts/probe_target.py` 对应配方。新版本未经验证的超平坦存档不能直接生成，可先用 `probe prepare ... --menu`。分别记录方法命中、编译、实际加载和有样本的版本。不能把一次成功推及全部版本。
5. 目前的起点为 Windows x64、Python 3.11+、本机完整 Fabric 客户端和相符 JDK。未知加载器、服务端插件或未合并的启动器配置先退回脚本。不要反复下载工具链或猜映射。
