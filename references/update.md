# 选择与更新

## 只在开始新任务时检查一次

在 Skill 所在目录运行 `python -B -X utf8 scripts/agent.py`。用户离线时加 `--offline`。同一局、接手、交还、锁鼠标处理、采样或报告期间都不等待联网。没有偏好时只提问，不发请求。用户回答后单独运行下面符合其选择的命令。该命令包含本次检查，勿重复执行。

| 用户决定 | 执行 |
|---|---|
| 纯脚本 | `python -B -X utf8 scripts/agent.py --choose plain` |
| 完整版 | `python -B -X utf8 scripts/agent.py --choose full` |
| 只查偏好 | `python -B -X utf8 scripts/update.py --show` |
| 忘记选择 | `python -B -X utf8 scripts/update.py --reset` |
| 只检查不安装 | `python -B -X utf8 scripts/update.py --check-only` |

上次选过就继续，不反复询问。改选使用同一条 `--choose` 命令。只在用户明确改选后执行。偏好只存 `schema` 和 `mode`。默认在 `%LOCALAPPDATA%\CoTick\preferences.json`，其他环境回退到 `~/.cotick/preferences.json`。可用 `COTICK_HOME` 将本地数据放到独立目录，不要放入 Skill。相同账户、相同数据目录下的宿主共享选择。模式不授予启动、接手、上传或修改原实例的权限。

## 工作方式

1. 纯脚本版只查 [plain.json](https://github.com/RSEGordon/cotick/blob/main/channels/plain.json)，完整版只查 [full.json](https://github.com/RSEGordon/cotick/blob/main/channels/full.json)。一次例行请求，索引上限 2 KiB，最多等 2.5 秒。不会发送本机路径、存档、聊天、日志或探针内容。离线可用 `COTICK_NO_UPDATE=1`。
2. 版本没变就结束。确有变化或包与选择不同时，只取对应标签的发行 ZIP。上限 4 MiB、20 秒。检查来源、模式、大小、包与清单的 SHA-256，再逐文件校验。只写清单内的文件。两条通道可独立发布。变更模式时按目标通道选版本，同一通道不降级。
3. 替换前复查文件。遇到本地改动、额外文件冲突、重定向路径、校验错误、Git 工作树或联网失败就保留本地。文件替换异常时尝试回滚。出现 `RELOAD` 后只重读一次 SKILL.md。Git 工作树由开发者维护，不在任务中自动切分支或合并。
4. 偏好先在本机生效。离线改选纯脚本立即禁止新探针构建。离线改选完整版但没有构建脚本时，先做普通诊断，下次联网再补齐。已启动的会话仍可观察和交还。工程、构建缓存和偏好都在 Skill 外。

## 从 3.1.1 迁移

老安装器第一次会按旧协议读取仓库根 `skill-manifest.json`。保留 `bridge/resources/fabric.mod.json` 是为了让旧安装器认出完整的升级包。它只是兼容描述文件，没有对应的随包 JAR 或 Java 工程。旧脚本包升级后首次选择时会和所选通道重新对齐。旧版手改源码或 JAR 会触发保护，请保留副本并单独安装新版，不强行覆盖。旧实验数据留在原目录。若仍需旧版桥，见完整版的 `references/bridge.md`。

## 发布时的检查

在维护仓库运行 `python -B -X utf8 tools/package.py --dest <新的输出目录>`。打包只包含技能、脚本、说明与静态报告模板。`--check` 验证当前索引与包的一致性。只影响一个通道时可指定 `--only full` 或 `--only plain`，未选通道保持原清单和原资产。共享脚本与入口变更时同时发布两份。每个发布使用新的版本号和标签。不要在原标签下替换已发布文件。
