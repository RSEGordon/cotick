# 专项调试

## 载具协作示例

按实际 `fabric.mod.json` 选取版本及依赖。装有前缀的 JAR 也按元数据识别。以下变量是明确核对过的本机文件路径。要交给用户才使用 `--take`。本示例只用于已备好 26.2 兼容桥且用户明确要求接手的情况。日常任务先看[脚本版载具验证](plain.md)。

```powershell
python -X utf8 $cli start $run --instance $versionDir --mod $fabricApi --mod $flyme --mod $hiore --mod $jagger --pack $dropletZip --flyme-dev --seat aerobatics:droplet --take
```

已有协作局如事先启用了开发指令，可以先执行 `vehicle $run aerobatics:droplet`，核对服务端的召唤回显、载具 ID、`vehicle.entity`、`server.vehicle.entity` 和 `flyme`。乘坐的底层代理可能是 happy_ghast，不能据此判断具体载具。若开发指令未开启或用户要求真实上车，保留操作现场，走游戏内流程。只验真实玩法时不要用开发命令替代关键步骤。

- 复现松杆、刹车或惯性滑行时，先采基线，标记输入开始和释放。对齐航向、俯仰、横滚、三轴速度、实际位移与服务端时间。区分世界速度和沿机头方向的投影。限流警告、速度不连贯、长帧分别取证。需要真实手柄时先核对设备和 Controlify，确认没有模拟驱动或后台读取硬件的干扰。协作端不会模拟真实手柄。
- 查 Jagger 按键时区分载具。航天器的肩键保留横滚，R3 查后视。固定翼、直升机和地面车的功能对照各自绑定，不要靠一条共享按键名称判断都已触发。模组键示例为 `move $run --bind key.mcoo_like_jagger.star_rise --ticks 20`。核实实际注册名后再使用。
- 若已有相应的载具开发环境，可查 `.sandbox/packs/droplet.zip`、`.sandbox/deps` 和目标版本 mods。以 `doctor` 和本轮启动日志为准。调试工具不会自动拷贝私人配置、存档、材质包和全部依赖。

## 独立项目回归

本机若有同级 `mc-client-debug`，读其 SKILL.md 和对应的 references。它的 `scripts/lab.py` 接受项目场景名，同刻的 `scripts/cotick.py` 接受 `start`、`take` 等子命令，使用不同的绝对路径。以下能力依赖各自项目，不随协作 Mod 提供。

- Jagger / FlyMe 自动回归先核对 `tools/probe/run.py` 与 Probe.java，按需要预检 `--check ship_ui droplet_pad`、`heli_feel`、`plane_pad`、`spin_lock`、`ship_coast` 或 `ship_fallback`。成功需正确 JAR、隐藏窗口、虚拟焦点、精确 `[LAB] complete <场景>`、无 `[LAB] FAILED` 和真实行为断言。模拟手柄结果要注明模拟。
- Clair / Iris / Vector3 的光束、折射与性能见旧 Skill 的 lighting.md。核对实际渲染器、相机、遮挡、曝光和灯具。保留从相机后方射入画面的光束。统计原始画面的区域变化和计时，区分 CPU 和 GPU。单一计数为零时先核对渲染模式。
- Flashback 时间轴、布光和导出见 flashback.md。逐刻核查编辑器灯光接管和录制数据，分开验预览与导出。OMT 机位、测光、HDR、暗房和导出核验见 omt.md。核对真实解码帧数、连续图片序列和相机 CSV，避免只数目录项目。
- 清理时读 cleanup.md。保留专用启动器、脚本、模板、探针、依赖、被引用的测试世界、回放和剪辑原件。
