# 第一次按下前进键时，究竟卡在哪里？

用两个仅供实验的客户端 Mod，验证一处可控的停顿。`slow` 第一次读到 `key.forward` 按下时，在客户端 `tick` 入口等待 340 ms。`fixed` 保留同一判断和日志，等待设为 0。两个构建的 Fabric ID 都是 `cotick_demo`，每局只用一个。源码见 [ForwardDelay.java](ForwardDelay.java) 和 [build_demo.py](build_demo.py)。

> 只在独立测试目录实验。等待是故障注入，不应写进正式 Mod。测试 JAR 不随同刻安装，不需要载具包、第三方 Mod 或修改日常存档。

## 1. 编译并录一段

在仓库根目录打开 PowerShell。需要 Windows x64、Python 3.11+、JDK 25、已安装的 Minecraft 26.2 和 Fabric Loader 0.19.3 或以上。如有多个实例，先把 `$env:COTICK_INSTANCE` 设为所选版本目录。以下路径每轮新建，保留变量供后续命令使用。

```powershell
$skill = (Get-Location).Path
$demo = Join-Path $skill 'examples/first-press'
$cli = Join-Path $skill 'scripts/cotick.py'
$lab = Join-Path $env:TEMP ('cotick-' + [guid]::NewGuid().ToString('N'))
python -B -X utf8 $cli doctor
python -B -X utf8 "$demo/build_demo.py" --skill $skill --out "$lab/build"
python -B -X utf8 $cli start "$lab/record" --mod "$lab/build/first-press-slow.jar" --size 1280 720 --fps 60 --timeout 300
```

等 `ready` 和 `monitor.online` 正常。为保留 F8 之前的完整 10 秒，站稳后等十余秒。准备好后执行下行。

```powershell
python -B -X utf8 $cli take "$lab/record"
```

进游戏后原地等两秒，按住前进约 1.5 秒再松开。遇到停顿按一次 F8，随后在 0.9 秒内连按两次 F9 交还。等后台补足标记后 5 秒。确认 `status` 中已回到 `AGENT`，`held` 为真。

```powershell
python -B -X utf8 $cli status "$lab/record"
python -B -X utf8 $cli incidents "$lab/record"
python -B -X utf8 $cli tape "$lab/record" --handoff-index 1
python -B -X utf8 $cli stop "$lab/record"
```

## 2. 同一份输入跑两次

两条命令都从 `record` 出发。`retest` 会在独立的新目录准备场景、重演、保存并退出。源目录须完整保留，不能用 F8 压缩包代替。

```powershell
python -B -X utf8 $cli retest "$lab/record" "$lab/slow" --handoff-index 1 --timeout 300 --html "$lab/slow.html"
python -B -X utf8 $cli retest "$lab/record" "$lab/fixed" --handoff-index 1 --timeout 300 --replace "$lab/build/first-press-fixed.jar" --html "$lab/fixed.html"
```

## 3. 按触发条件验收

先定位第一次按下 `key.forward` 的输入序号。查看这一项及其后四项，原构建应出现超过 200 ms 的客户端刻间隔，换包后这一段应没有。两次 `input_sha256` 应相等，`all_inputs_dispatched` 为真，`post_tick_key_differences` 为 0，换包组 `environment.changed_mods` 仅含 `cotick_demo`。找不到同一触发条件时，先查各局 `client.log` 中的 `[CoTickDemo] first forward`，不要拿全局最大值凑结论。

### 一次实测

在独立的 Windows 桌面上，测试脚本向本轮 Minecraft 窗口投递按键，经过 `USER` 路径录下 198 刻。其中 32 刻包含前进。该测试没有让真人接管日常桌面。初次前进是从 1 开始的第 123 项，比较文件中从 0 开始的 `index` 为 122。每次人工操作的序号和耗时都会变化。

| 样本 | 记录 | 原构建重演 | 换包重演 |
| --- | ---: | ---: | ---: |
| 对应的游戏刻 | 471 | 270 | 264 |
| 该刻与前一刻的间隔（ms） | 393.93 | 391.25 | 57.42 |
| 全段最大间隔（ms） | 393.93 | 391.25 | 211.95 |

换包后 211.95 ms 出现在第 1 项。它早于按键，仍需独立定位。实验只证明这次首次前进附近的等待消失。两次重演的按键差异均为 0。

- [198 项逐刻对照](measurements.csv)使用从 1 开始的输入序号。`record_max_frame_ms` 是该行记录的最长帧间隔。客户端第 471 刻的 `dtMs` 为 393.93，下一行才记录到 344.83 ms 的长帧。
- [服务端的 8 条记录](server-window.csv)按同一 JVM 的 `monoNs` 选取，范围为客户端第 470 刻结束之后、第 471 刻结束及以前。服务端第 364 至 371 刻均有独立记录，相邻间隔 49.11 至 51.58 ms。
- 原段输入指纹为 `882c4e9db2899f538454483a42df4377caf3dd0cac71bbcb6a806263df88bc1a`。CSV 供核对读数，不能直接作为重演输入。

分析其他问题时请换成自己的触发动作、允许阈值和实测数据。手感仍需本人判断。
