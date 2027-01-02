# MuMu 实机与多人计时

逐级挑战和私人房已默认使用 [低延迟低占用版](MuMu低延迟低占用版.md)。使用 `--profile capture` 可恢复完整训练图采集，模拟器显示设置保持独立。

本工作区使用 0 号 MuMu、官服明日方舟和 MAA 自带的 ADB，地址为 `127.0.0.1:16384`。实机输入会影响游戏账号。请先了解游戏对第三方工具的限制，并在队友知情的私人房中使用。运行时保持游戏前台，关闭其他会点击同一模拟器的脚本。

## 私人房单局

1. 手动进入卫戍协议的联合模拟私人房。房主先选「不搜寻队友」。与队友说好何时开始。
2. 在项目根目录打开 PowerShell，运行下方命令。这会实际操作游戏。程序识别到私人房后只接管一局，会准备就绪或由房主发起本局，使用 AlphaArk 决策。运行过程中请保持窗口开启。

   ```powershell
   & '.\.runtime\vision-env\Scripts\python.exe' -u -X utf8 .\tools\ladder.py --private-room
   ```

3. 要停下，双击 [停止实机操作.cmd](../停止实机操作.cmd)。当前手势可能执行完，游戏内倒计时仍会继续。停止后可自行接手。
4. 确认原进程已退出、准备好再次运行时，在项目根目录的 PowerShell 中运行下方命令。它只解除停止标记，不会启动对局。

   ```powershell
   & '.\.runtime\vision-env\Scripts\python.exe' -X utf8 .\tools\ladder.py --unlock
   ```

私人房单局命令不负责随机匹配、邀请、发消息或重复开房。房主界面目前只识别「不搜寻队友」文字，勾选状态需要房主自行确认。真实多人会受同步、临时奖励与网络等待影响。单机的整备预算演练只提供时间参考。参见[控制技术栈、耗时与降负载计划](MuMu控制与性能复盘.md)。

## 计时方式

- 在同一局内常驻模型。使用 MuMu 增强截图和 MaaTouch。只在普通刷新或不触发合成的购买后尝试复用上一帧信息。重新核对商店、回合、余额和在场人数，异常时读完整画面。
- 多人使用当前玩法每回合配置时限及已识别的更早截止时间。时间紧张时优先让在场队伍就绪。AlphaArk 会为末段调阵预留时间，排不完的整套移动会跳过。Strong 自行分步布阵。最后 3 秒沿用框架操作保护。
- `--rehearse-clock` 在单人对局用终极模拟的整备时限演练。计时起点是框架首次进入该回合整备，截止于提交准备操作之前。断点、进入前的等待和服务器回执应另看。不能用模型单次推理时间代替全回合时间。
- 刷新 实机报告<sup>本机</sup><!-- ../runs/ladder/report.md --> 会重新汇总本机日志，排除断点回合的整备时长。不要公开未经处理的原始日志及结算截图。

## PowerShell

在项目根目录运行。默认只检查设备和模型，不发手势。

```powershell
$py = '.\.runtime\vision-env\Scripts\python.exe'
& $py -X utf8 tools/ladder.py --probe
& $py -X utf8 tools/ladder.py --private-room --probe
& $py -X utf8 tools/ladder_report.py
```

逐级模式从独立模拟规程选择页开始，可选当前等级或高一级。下面示例会实际操作游戏。先确认模拟器画面与起始规程一致。一次只运行一个入口。

```powershell
& $py -X utf8 tools/ladder.py --solo 16 --through 20 --strong --rehearse-clock
```

从同一模型的已有对局继续，可指定当前规程并加 `--resume`。程序在结算不明确、失败、规程未解锁或操作状态不一致时暂停，不自动放弃存档。单人选择 `--strong` 时使用完整版。AlphaArk 与 Strong 标注的目标规程是 N20，其他高规程按框架读取的当局规则运行。

## 来源与复现

- [ArkHarness v0.4.0](https://github.com/ArkStrongholdRL/ArkHarness/releases/tag/v0.4.0) 提供实机流程、模型适配和识别资源。[使用指南](https://github.com/ArkStrongholdRL/ArkHarness/blob/main/guide/README.md) 说明私人房和命令行用法。原版存于本地 `.runtime/ark-kit` 与 `.runtime/ark-full`，附带各自许可和权重说明。工作区的包装程序保留单局和前台限制。
- [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 提供设备操作与识别。[MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights) 的本机 ADB、识别模型和区域配置用于外部校验。[Strong](https://github.com/hyouv/strong) 提供另一套策略。套件运行环境与项目原有训练环境分离。
- 已准备好本地运行包。若要重新校验，运行 `& $py -X utf8 tools/setup_ladder.py`，校验固定版本的 SHA-256 和已安装文件。缺包时会从原仓库下载。它不安装 MuMu、MAA 或明日方舟。
- [fast_mumu.py](../tools/fast_mumu.py)、[fast_vision.py](../tools/fast_vision.py) 和 [fast_policy.mjs](../tools/fast_policy.mjs) 是独立的加速组件。实机局内策略使用 ArkHarness 的相应模型，组件单测的延迟不能直接当成实机成绩。
