# 在 MuMu 独立模拟中验证新训练的模型

当前实机策略用 Strong 提出基础动作，再用一份四合院策略评估可见局面。选定的权重在一局内固定。客户端画面、资源账本和剩余时间仍由 ArkHarness 校验。两份训练文件都依赖网页引擎中的基础策略，不能直接作为 Strong 的完整权重加载。

| 选项 | 使用的本地训练结果 | 实机生效范围 |
| --- | --- | --- |
| `--court-nine` | 第九轮保守版<sup>本机</sup><!-- ../runs/bond-training/court-09/confirm/policy.json --> | 第 9 回合记录层数，第 10 回合评估是否追叠或保阵。只有选中方案后才会尝试保牌、买牌或布阵。 |
| `--court-ten` | 第十轮综合策略<sup>本机</sup><!-- ../runs/bond-training/court-10/policy.json --> | 复奏开局，第 8 回合开始观察。第 9–11 回合遇到第一个可用方案时评分，选中后至第 13 回合每轮最多建议一次布阵。未选布阵时，第 15 回合可保护超过 500 层的关键盟约。 |

使用四合院模型开新局时，临时配置指定复奏。续局沿用场内指挥官。实机用连续两回合首次整备中观察到的层数变化近似上一战的增量，其中可能包含整备期的变化。布阵必须与当前已有的合法动作、位置和朝向完全一致。保牌时由 Strong 在不出售、不撤下的动作中重新选择。剩余整备时间不超过 24 秒时不改变原动作。模型运行中超时或出错时，该局余下动作交还 Strong。第十轮的装备方案依赖原版 AlphaArk 的原始打分和对局状态，实机保持默认装备操作。[装备分支对照测试](../tests/ladder-item.test.mjs)只使用离线构造场景。没有启用萨尔贡专项实验。

## 先看回放

以下命令只读取本地存档和策略，不向 MuMu 发指令。在项目根目录用 PowerShell 运行。需要本机完整运行包及 game00 至 game04 的历史记录。

```powershell
$runtime = '.runtime/ark-full/ArkHarness/runtime/python.exe'
& $runtime -B -X utf8 tests/test_ladder_court.py --replay
& $runtime -B -X utf8 tests/test_ladder_court.py --replay-ten
```

第九轮回放<sup>本机</sup><!-- ../runs/ladder/court09-replay.json -->中有一局选中莱塔尼亚方案。第十轮回放<sup>本机</sup><!-- ../runs/ladder/court10-replay.json -->中有一局助力候选得分约 −3.282，低于 0.30。两者都没有改变这五局的原动作。回放只检查已记录局面上的决策，不能据此估算换策略后的胜率。[第十轮网页实验](第十轮稀有盟约与升本训练.md)的 288 局使用了完整网页策略。

## 实机验收与停止

从已选好 N17 的单人难度页开始，以下命令会操作 MuMu 0 号机并在官服账号上产生对局记录。运行时请勿同时操作这台模拟器。只验收一局时将 `--through` 设为 17。

```powershell
$py = '.runtime/vision-env/Scripts/python.exe'
& $py -B -X utf8 tools/ladder_verify.py --start 17 --through 20 --court ten
```

如果电脑同时进行高负载训练，可在本次 PowerShell 会话中将 `$env:ARK_MUMU_PRIORITY='above'` 设在启动命令之前。低占用版会把这局控制进程的 Windows 优先级调到 AboveNormal，可能挤占其他程序的调度时间。默认沿用系统调度，可用 `Remove-Item Env:ARK_MUMU_PRIORITY` 取消这项设置。

随时运行项目根目录的「停止实机操作.cmd」即可请求停止。停止会保留客户端进度，程序不会自动放弃对局。方向选择框未出现或能确认商店没有发送购买输入时，程序可在同一整备期重新观察。每种故障每轮只恢复一次，恢复时保留原倒计时。界面不明、规程不符或采样中断时不自动升规程。

验收会重读结算截图，并比对规程、通过回合数、唯一开局、逐轮就绪回执和控制进程的采样连续性。主线通过 14 回合与隐藏核心通过 15 回合分别报告。接管、重连后另起进程和战败均不算无人通关。单人对照多人整备时限的结果另列，未测量多人同步和联防等待。

## 如何核对实机证据

每局的 报告目录<sup>本机</sup><!-- ../runs/ladder/n17-lean --> 中有 `report.md` 和 `acceptance.json`。以最新一局的编号替换下方的 gameNN 可重新审计已有存档。这个命令不向设备发指令。

```powershell
& $py -B -X utf8 tools/ladder_audit.py --game gameNN --level 17
```

| 记录 | 含义 |
| --- | --- |
| `unattendedClear`、`issues` | 连续无人通关是否通过，失败时列出原因 |
| `rehearsalWithinBudget`、`overBudget` | 所有可核对的整备回合是否在对照时限内，以及超时回合 |
| `court9` 或 `court10` | `calls` 含观察和未命中。旧局可能没有权重指纹。新局的 `sha256` 可用 Get-FileHash 对照权重文件。 |
| `courtOpeningMatched`、`firstScore` | 实际开局是否为复奏，以及模型首次给候选评分的回合、目标和分数。没有分数时不能据加载次数推断评分网络已参与。 |
| `selectedRounds`、`changed`、`applied` | 选中方案的回合，改变基础动作的次数，最终命令匹配且有非拒绝回执的次数。最后一项仍需结合下一帧判断实际效果。 |
| `timingMs`、`openingScanMs`、`refreshMs` | 额外模型分支、每轮初次观察和持有物重读各自的耗时。模型分支耗时不含基础模型和画面识别。 |
| `cpuMean` | 辅助进程占整机 CPU 的均值。模拟器和整组资源占用另见 report.md。 |
