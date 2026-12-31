# 同刻 CoTick

**Agent 可以在后台静音运行 Minecraft，你说“我来”就能接手同一局。** 适用于 Windows 上的 Minecraft Java 版单人调试。可以从一份崩溃日志开始，也可以观察正在运行的游戏，等你复现后一起查哪一步出了问题。

[下载 CoTick 4.1.1](https://github.com/RSEGordon/cotick/releases/download/v4.1.1/CoTick-4.1.1.zip) · [给 Agent 的入口](SKILL.md) · [不同宿主怎么装](references/portable.md) · [实测和限制](docs/validation-41.md)

## 一分钟上手

1. 解压到宿主的技能目录，确保 `cotick/SKILL.md` 和 `cotick/scripts/agent.py` 同时存在。Windows x64，Python 3.11 或以上。只分析日志或 F3+L 文件不需要游戏开发环境。
2. 对 Agent 说一句具体的问题，例如“用同刻看这份 F3+L，第一次转向时顿了一下”。首次使用会让你选择模式，之后同一台电脑的同一用户可以沿用。
3. 想自己试就说“我来”。Agent 核对目标窗口，停止自动操作，在后台观察。你明确说“交还”再切换控制权。普通切窗不会被当成归还。

### 让 Agent 后台跑一局

- “先在后台进世界，我等下接手。” 用 `background`。游戏从创建窗口起隐藏，Agent 看日志和遥测。“我来”时显示同一个窗口。“交还”后重新隐藏。
- “后台走一秒，截个图，录完性能就退。” 用 `smoke --trace --walk 1`。它在独立桌面测试，保存退出，不需要你配合。这个桌面的窗口不能搬到当前桌面。
- “先把环境备好，别开。” 用 `prepare`。只看现成日志或 F3+L 就直接读文件。

新局在启动前关闭首次无障碍引导、朗读器和快捷键，游戏音频使用 OpenAL 空输出。接手同一测试局也保持静音。只读接入已有客户端不会改设置。后台的鼠标保护在本局临时目录适配本机 LWJGL 3.3.3 或 3.4.1 的已验证绑定。常驻交接需要匹配的 JDK，一次性测试需要 `pywin32`。详见[启动和验收](references/plain.md)。

## 两种模式

| 选择 | 能做什么 | 日常更新 |
|---|---|---|
| 纯脚本 `plain` | 日志、F3+L、F2 标记、进程与窗口观察、独立副本、可选的原版轨迹数据包 | 只查 [plain.json](channels/plain.json) |
| 完整版 `full` | 先用上述脚本。缺少特定内部信号时才在本地生成、编译和验证探针 | 只查 [full.json](channels/full.json) |

两个发行包均不含 CoTick Mod、预编译 JAR、完整 Java 工程或游戏。上方推荐包包含本地生成脚本。另有[精简包](https://github.com/RSEGordon/cotick/releases/download/v4.1.0/CoTick-4.1.0-Plain.zip)供纯脚本通道使用。下载哪个包都不能替你选择模式。

偏好只记在本机。告诉 Agent “切到纯脚本”或“改用完整版”即可改选。每个新任务只检查一次对应的小清单，无更新就结束，超时沿用本机版。接手和报警处理无需等待检查。详见[更新与旧版迁移](references/update.md)。

## 怎么调试

| 你遇到的情况 | 第一项证据 | 对应说明 |
|---|---|---|
| “刚才怎么突然卡了一下” | F2 标记、F3+L 记录、客户端和服务端周期 | [脚本操作](references/plain.md) |
| “我切走了，鼠标还被框住” | 当前裁剪区域、对应窗口、前台进程、记录时间 | [鼠标活动范围](references/plain.md#鼠标活动范围) |
| “飞行器向哪里偏了” | 单人副本的玩家与骑乘实体轨迹，确认是不是实际机体 | [载具与轨迹](references/plain.md#载具) |
| “我需要知道某个函数返回了多少” | 从真实目标 JAR 找到类和准确签名，只编译所选方法 | [本地探针说明](references/probe.md) |
| “想看逐刻手柄输入或重演旧记录” | 核实 26.2 兼容桥和本局记录的范围 | [旧版协作桥](references/bridge.md) · [输入重演](references/replay.md) |
| “Agent 不太会规划，能否照着走” | 运行一次入口，根据 ASK、READY、RELOAD、DONE、STOP 行动 | [短提示和例子](references/portable.md) |

### 一个按需探针的例子

用户想查“抬头的时候，模组究竟给了多少俯仰输入”。原版数据包能看到实体最后的角度，无法单独证明模组内部的输入值。完整版会先从指定的目标 Mod 搜索 `pitch`，核对方法语义和返回类型，再为这一个方法生成计时点，需要数值时才开启返回值采集。

生成的源码和构建缓存都在 Skill 外，同一输入不重复编译。用 `probe background` 留住现场，或用 `probe smoke` 做完短测并退出。若复现后没有目标方法的样本，结论是“这段时间没有观测到”，不能写成输入为零。

## 项目结构和维护

- [SKILL.md](SKILL.md) 是入口。[scripts/agent.py](scripts/agent.py) 负责引导，[scripts/cotick.py](scripts/cotick.py) 提供详细操作。命令返回结构化结果，不要求 Agent 读取整仓库。
- [探针配方](scripts/probe_target.py) 负责从本机客户端和映射表核实目标。[生成脚本](scripts/probe_source.py) 只展开所选监测点。[构建脚本](scripts/probe_build.py) 复用本机 JDK 与依赖。
- 新正式版按[版本核验步骤](references/probe.md#本地扩展和新正式版)更新。分别报告能否找到方法、能否编译、能否加载以及有没有样本。不会按游戏版本批量发布 JAR。
- [验证记录](docs/validation-41.md) 包含测试边界和踩坑。历史版本的源码和样例仍可从 [v3.1.1](https://github.com/RSEGordon/cotick/tree/v3.1.1) 查看。根目录的 `skill-manifest.json` 和一个旧版元数据文件用于迁移。
- 维护者可用 `python -B -X utf8 -m unittest discover -s tests -q` 运行离线测试。发布前按[打包说明](references/update.md#发布时的检查)校验通道和文件。

### 数据边界

CoTick 的更新只读取公开仓库，不上传会话、聊天或本地文件。宿主模型能看到哪些内容取决于你提供的上下文和工具权限。分享报告前检查路径、用户名、聊天与截图。只使用可信的目标 Mod 和已关闭世界的副本。
