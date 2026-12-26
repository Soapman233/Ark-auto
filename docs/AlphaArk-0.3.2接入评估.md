# AlphaArk v0.3.2 在 Ark-Auto 中的接入评估

**优先引入四席训练环境。经济模型保留为候选版本。** 评估时的 v0.5.4 和[桌面 v0.5.5](多人计时与末轮保阵-v0.5.5.md) 均使用 AlphaArk 0.3.0，用户的 squad-10 与 alliance-13 权重均未替换。本次完成了离线接入和同开局对照，未启动游戏、接管设备或发起公开匹配。

本地离线包<sup>本机</sup><!-- ../dist/AlphaArk-v0.3.2-offline.zip --> · [一键离线对照](../离线对照AlphaArk.cmd) · 逐派表<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/styles.md --> · 逐项复核<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/verified.json -->

## 怎样使用

在项目目录双击「离线对照AlphaArk.cmd」。脚本使用内置 Python 和本机编译的 Rust 引擎，按相同的 8 个开局分别运行两个版本。控制台会显示中文结果和输出目录。目录内的「结果.txt」适合直接阅读，「report.json」记录每局的决策次数、层数、伤害和联防数据。重复运行会在新目录写报告，重复的种子不计为新样本。脚本要保留在本项目内运行。

[官方发布页](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.2)提供了 CPU 经济模型及配置、经济训练权重、两种格式的站位权重和校验清单。下载的源码固定在 v0.3.2 标签。本地整理包保留原始源码 ZIP、发布附件、许可和来源。6 个发布附件核对了 GitHub 摘要，5 个模型文件又核对了 SHA256SUMS。站位 PT 复用了本机已有的同摘要文件。校验明细<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/assets.json --> · 整理包摘要<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/archive.sha256 -->

## 推荐复用哪些部分

| 组件 | 本项目的用途 | 接入情况 |
|---|---|---|
| [四席模拟器](https://github.com/Archettto/alpha-ark/blob/v0.3.2/engine/src/coop.rs) | 让机器人轮流买卖，同场竞争卡池和装备，评估队伍卡、信标、联防和首领战 | 已编译<sup>本机</sup><!-- ../.runtime/upstream/alpha-ark-v0.3.2/target/release/sh_env.exe -->。[本地评测器](../tools/alpha_coop_eval.py)按每个种子汇总一局，拒绝缺席、错位、错误结算及站位回退 |
| [经济模型](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.2) | 比较购买、刷新、升本、上场和悬赏选择 | [离线桌面接口](../tests/compare_alpha032.py)已加载实权重。两版使用独立 Node 进程，避免首个模型缓存造成对照失真 |
| [队友输入](https://github.com/Archettto/alpha-ark/blob/v0.3.2/engine/src/econ/team.rs)和[模型扩展](https://github.com/Archettto/alpha-ark/blob/v0.3.2/training/econ/full/attn/model.py) | 让后续训练纳入三名队友、局面和共享池信息 | [初始化工具](../tools/alpha_team_init.py)已完成等价检查。新增参数尚未训练。实机无法可靠取得的队友手牌和库存不能直接当成输入 |
| [站位生成器](https://github.com/Archettto/alpha-ark/blob/v0.3.2/training/train/gen/export_gen_rs.py) | 以 v0.2.0 的站位作为离线对照 | Rust 使用官方 genrs。桌面仍使用原 ONNX 生成器与打分器，两者接口不同 |
| [联合站位训练](https://github.com/Archettto/alpha-ark/blob/v0.3.2/scripts/coop_alt.sh) | 在同一个整备局面替换本席站位，观察联防、漏怪和叠层 | 适合下一阶段的四合院与迅捷萨尔贡训练。本次没有更改实机站位模型 |
| [运行开关](https://github.com/Archettto/alpha-ark/blob/v0.3.2/env.sh) | 开启地图特征，避免使用会强制更换策略的投机骰子 | Rust 开启 SH_MAP_FEAT 与 SH_EQUIP_BAN。桌面多人继续使用既有候选过滤和动作校验。环境变量本身不能替代 JS 的动作过滤 |

## 13 派同开局比较

采用项目已有的 104 个四席终极模拟开局，每派 8 个，本席使用复奏，另三席沿用原模拟器机器人。新模型复用原地图、首领、盟约、指挥官、桌面 ONNX 站位、决策规则和估计耗时。逐一核对原始记录摘要和开局。仅替换本席经济权重。此组没有让 squad-10 或 alliance-13 改写动作。这里的成型以本席最后一次整备为准，主线和隐藏以全队结算为准。

| 104 个相同开局 | v0.3.0 | v0.3.2 | 新增成功 | 失去成功 |
|---|---:|---:|---:|---:|
| 主线通过 | 88 | 92 | 11 | 7 |
| 隐藏战通过 | 55 | 59 | 16 | 12 |
| 本席存活 | 93 | 95 | 8 | 6 |
| 成型且主线通过 | 7 | 7 | 1 | 1 |
| 目标盟约超过 500 层且主线通过 | 1 | 1 | 1 | 1 |

逐种子配对后，主线与隐藏的双侧精确符号检验 p 值分别约为 0.48 和 0.57。两者均不足以证明新模型稳定占优。旧开局用于诊断，后续上线前还需要全新种子验证。

- **迅捷萨尔贡**两版均为 8 局主线、5 局隐藏、0 局成型通关。复奏四合院主线从 5 局升到 8 局，成型通关仍是 0 局。
- **维多利亚 6222** 主线从 8 局变成 6 局，隐藏从 5 局变成 3 局。二本谢叙和二本叙拉古各少通过 1 局主线。
- 两版成型通关均只来自莱塔尼亚精灵 6 局和远见经济 1 局。此前的 alliance-13 试评<sup>本机</sup><!-- ../runs/desktop/assessment054/formations/README.md -->使用另一套干预条件。试评中 75 局通关未成型，65 局核心人数不足，另外 10 局缺指定人员。仅拦截同回合出售也没有提高最终成型通关数。

逐局结果<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/styles/summary-8.json --> · [重放代码](../tools/probe-alpha032-styles.mjs)

## 桌面决策接口

v0.5.5 已新增[按桌面可见信息筛选训练输入的组件](多人计时与末轮保阵-v0.5.5.md#训练时只提供桌面能取得的输入)。在 100 个有效开局上，筛选后重算的 v0.3.0 和 v0.3.2 各自复现了对应版本的两端离线动作与评分。原始权重、训练记录和默认底模不变。

104 个开局中，4 个没有原试评候选。对另外 100 个开局，各用 MuMu 和 PC 的决策入口，分别开关流派试评。另有 7 个 squad-10 固定状态，同样比较两端、两种开关和两个版本。合计 856 次离线调用。

- 100 个不同开局中，11 个动作发生变化。迅捷萨尔贡有一次换悬赏和一次换购卡目标。
- 打开 alliance-13 试评时，两端合计 200 次调用。有效评分从 196 次变成 180 次，建议改选从 110 次变成 100 次。两个版本都没有因记录评分而改变动作。
- 记录试评时推理耗时中位数从 28.9 毫秒变成 30.05 毫秒，第 95 百分位从 42.7 毫秒变成 43.4 毫秒。数值包含桌面决策路径，不含真实截屏、识别、拖动和网络。单次顺序测试不证明微小速度差异。
- 开启 squad-10 的 7 种固定状态中，四合院的一次保护动作从出售变成装备。两端均复现。原有 squad-10 的训练特征和采纳阈值不能据此认定对新底模完全适配。

桌面调用记录<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/desktop.json --> · 旧训练与桌面不一致的三处来源<sup>本机</sup><!-- ../runs/desktop/assessment054/parity/README.md -->

## 独立四席 Rust 引擎

另取 32 个相同开局。四席均由本地模型执行，依次使用复奏、阿米娅、华法琳、小贾斯汀。仅复奏席换经济权重，其余三席固定用 0.3.0。两侧都采用官方 placement-v0.2.0.genrs 和上游本版本的终极模拟增益表。两个版本的主线和隐藏均为 32/32。本席终局最高生效盟约的平均层数为 381.6→395.6，超过 500 层且通关为 3→5。层数在 16 局上升，另 16 局下降，不指向特定流派。

这是检验共享库存、联防和模型接入的测试。四席模型能连续快速操作，无法反映真人队友、读屏耗时、倒计时或网络波动。此组与上面的 104 局使用不同引擎、队友与站位，不能合并。另有 8 组一键脚本用例，调试版与正式版逐局复验一致。

32 组原始对照<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/four-seat-542600000-32/report.json --> · 8 组一键结果<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/four-seat-542602000-8/结果.txt -->

## 训练起点和部署决定

上游发布的 98.1% 来自单人规程 20、六种隐藏核心的平均通过率。其经济模型只训练了复奏。当前 Rust 入口支持单人规程 20 和多人终极模拟。四席引擎能模拟其他策略，公开权重在这些策略上仍缺专项训练。[发布说明](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.2) · [引擎支持范围](https://github.com/Archettto/alpha-ark/blob/v0.3.2/engine/src/bin/sh_env.rs)

已验证官方 PyTorch 经济权重与 CPU 权重逐参数一致。本地生成了多人训练初始权重<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/team-init/release/alpha032-team-pool-init.pt -->，增加队友特征层和卡池嵌入。对一局四席引擎的 1,130 次多候选决策，原模型和初始化模型的候选分数及价值完全相等，其中 1,105 次同时有非空队友和卡池输入。新增路径对初始结果没有影响，尚未学会利用这些信息。逐项验证<sup>本机</sup><!-- ../runs/desktop/assessment054/alpha032/team-init/release/summary.json -->

建议后续训练保留主线通过、本席存活、成型和目标层数四项单独统计。加入被出售核心的身份、持有时长和是否曾上场。上游[默认多人奖励](https://github.com/Archettto/alpha-ark/blob/v0.3.2/training/econ/full/real_reward.py)偏重本席对隐藏核心的伤害，单独使用时无法覆盖上述目标。训练中应遮蔽桌面看不到的库存、队友手牌和被奖励遮挡的商店。当前桌面 JS 缺少队友输入通路，因此本次不把新初始化模型或 0.3.2 设为正式包默认。

## 复现

在当前项目根目录运行。需要现有的本机模型、模拟器数据、ArkHarness、PyTorch 环境和源码归档。编译使用 Cargo.lock 和 v0.3.2 原始源码，本机编译器产生过非致命警告。重新运行对照会保留先前结果。逐派回放会按源文件摘要复用同一开局。

```powershell
$home032 = '.runtime/upstream/alpha-ark-v0.3.2'
cargo build --locked --manifest-path "$home032/alpha-ark-0.3.2/engine/Cargo.toml" --target-dir "$home032/target" --release --bin sh_env -j 3
& .runtime/ark-full/ArkHarness/runtime/python.exe -B -X utf8 tests/compare_alpha032.py
node tools/probe-alpha032-styles.mjs 8 4
python -B -X utf8 tools/alpha_coop_eval.py --games 32 --seed 542600000 --jobs 5
& .runtime/training-cuda/Scripts/python.exe -B -X utf8 tools/alpha_team_init.py
python -B -X utf8 runs/desktop/assessment054/alpha032/check.py
```

最后一条校验的是归档结果，包含本机调试构建的对照与文件摘要。新构建的 EXE 摘要可能不同。上游自编源码采用 GPL-3.0-or-later，权重和评估报告采用 CC BY-NC 4.0。游戏数据另有权利归属。详见[上游 NOTICE](https://github.com/Archettto/alpha-ark/blob/v0.3.2/NOTICE.md)。
