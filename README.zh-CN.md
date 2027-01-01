<p align="center">
  <img src="docs/assets/ark-auto.svg" width="100%" alt="Ark-Auto 卫戍助手 · 明日方舟 · 卫戍协议">
</p>

<p align="center">
  <a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong>
</p>

<p align="center">
  <a href="https://github.com/Soapman233/Ark-auto/actions/workflows/offline.yml"><img src="https://github.com/Soapman233/Ark-auto/actions/workflows/offline.yml/badge.svg?branch=main" alt="离线检查"></a>
  <img src="https://img.shields.io/badge/Windows-x64-196577?style=flat" alt="Windows x64">
  <img src="https://img.shields.io/badge/WPF-.NET%209-216157?style=flat" alt="WPF on .NET 9">
</p>

**Ark-Auto 卫戍助手**是《明日方舟》卫戍协议的 Windows 桌面工具。选一套阵容，看看前期该留谁、什么时候升本，商店一直不来核心牌时又能转哪条路线。

[快速开始](#快速开始) · [查攻略](#查攻略) · [模型实验](#模型实验) · [多人进度](#多人进度) · [参与开发](#参与开发)

> [!IMPORTANT]
> **当前仅提供源码，尚未发布正式安装包。** 首次从源码构建会打开只读流派库。桌面界面和大部分攻略使用简体中文。

## 快速开始

只想查打法，可以直接打开[流派目录](client/data/styles.json)和[教程索引](training/skills/SOURCES.md)。

要使用桌面版，请在 Windows x64 上安装 Git 和 .NET 9 SDK，然后在 PowerShell 运行以下命令。无需启动游戏或模拟器。

```powershell
git clone https://github.com/Soapman233/Ark-auto.git
Set-Location Ark-auto
.\client\build.cmd
.\.runtime\native-client\ArkAuto.exe
```

请将 EXE 保留在原目录。以后双击它即可打开，无需重复构建。只读流派库不依赖模型权重、Python 环境或网页服务。

**试试看**　搜索 `Mon3tr`，点开「复奏四合院」。前期先用低费对子守路。到了中期如果还缺两名以上核心，强凑四人容易丢失战力，可以考虑转阵。

<p align="center">
  <img src="docs/assets/library-source.png" alt="只读流派库。左侧可搜索流派，右侧展示核心干员、各阶段打法、转阵条件和视频来源" width="848">
</p>

<details>
<summary>怎样读一份流派攻略</summary>

| 界面区域 | 查看内容 |
| --- | --- |
| 流派、干员或别名 | 搜索阵容或已有干员，例如 `Mon3tr`。 |
| 核心 · 替补 | 优先留谁，缺牌时谁能临时补位。 |
| 开局 · 中期 · 关底 | 分阶段查看留牌、升本和站位建议。 |
| 转阵 | 何时换打法，现有的牌还能保留哪些。 |
| 攻略来源 | 点击标题，打开对应的视频教程。 |

</details>

## 查攻略

| 想解决的问题 | 推荐阅读 |
| --- | --- |
| 开局该买谁，什么时候需要保血？ | [开局与保血](training/notes/opening.md)整理了前几轮的留牌和攒钱取舍。 |
| 电表倒转什么时候能持续运转？ | [倒转经济条件](training/notes/economy.md)和[同一开局的两种结局](training/notes/reverse.md)说明免费刷新和操作次数上限如何影响战果。 |
| 某条建议从哪里来，有反例吗？ | [运营知识库](training/skills/KNOWLEDGE.md)区分教程观点、实验结果和失败反例，[来源索引](training/skills/SOURCES.md)可追溯到具体分集。 |

安装 Python 3.12 后，也可以在项目根目录用关键词查询本地笔记。

```powershell
python -B -X utf8 tools/ark_knowledge.py query 电表倒转
```

<details>
<summary>可选步骤 · 生成本地卡池</summary>

准备好 Python 3.12 和 Node.js 24，关闭客户端，依次运行以下命令后重新打开。

```powershell
python setup.py
node client/build-data.mjs
```

安装脚本会下载固定版本的对局模拟引擎并校验 SHA-256。已有对应压缩包时，也可以把文件路径作为参数传给 `setup.py`。这一步只生成本地卡池。实机接管还需要单独的运行时和模型权重，仓库未附带这些文件。

</details>

## 模型实验

流派库共 **15 条**。在完整的本地环境中，有 **13 条**可根据规程和可用盟约参与同价购卡决策，另外两条供研究。自动搭阵与电表倒转是独立模拟 N10–N20 的单独实验选项。

| 组件 | 在本地完整环境中的用途 |
| --- | --- |
| [AlphaArk](docs/AlphaArk-0.4.0-v0.9.7.md) | 默认使用 0.4.0 做经济决策、换人和站位。每局开始前可选 0.3.2 或 0.3.0。 |
| [squad-10](DEVELOPMENT.md) | 在符合条件的多人局面中，可以改变购卡选择。 |
| [alliance-13](docs/多人补给与刷新复核-v0.8.9.md) | 为 13 个流派的备选动作打分，仅记录建议供复盘。 |
| [录像训练](docs/录像识别训练.md) | 独立工具，用于标注本地录像，并用留出的录像检验界面识别效果。 |

## 多人进度

> [!WARNING]
> **暂不建议公开匹配。** 自动操作可能触发账号限制并影响队友。道具补给仍需手动处理。

| 验收项目 | 0.11.5 测试构建进度 |
| --- | --- |
| [免费领奖](docs/多人奖励确认与决策复盘-v0.11.5.md) | PC 和模拟器共回放 15 例。上版误提交的 5 例全部停止，2 例正常订单完成提交。实机入库仍待核对。 |
| [装备与就绪](docs/多人装备分派前就绪-v0.11.4.md) | 装备分派前余时突降的 6 条离线回放均跳过装备并确认一次就绪。另有 16 条在输入前停止。 |
| [多人模型训练](docs/复奏席团队奖励与独立复赛.md) | 128 个相同开局按最高分出牌，自训模型通过 122 场隐藏战，AlphaArk 通过 126 场。桌面端继续默认使用 0.4.0。 |
| [AlphaArk 0.4.0](docs/AlphaArk-0.4.0-v0.9.7.md) | 100 个多人局面预热后决策 P95 从 48 降至 12 毫秒，工作集中位数增加 180 MiB。固定三席模型队友时，两版模拟隐藏战均通过 32/32。 |
| [PC 离线回放](docs/多人回合识别与手牌出售-v0.9.6.md) | 72 条用例中，回合复核拦住了上版的 24 次错误就绪确认，也误拒了两条重度压缩的真实第 2 回合。 |
| [购买核对](docs/多人扣款核对与四席强化学习-v0.10.4.md) | 36 笔历史购买中，34 笔能确认准确扣款且原格已售，2 笔在奖励阶段中断。 |
| [干员到账](docs/多人手牌到账核对-v0.10.5.md) | 普通买入会先看空格，扣款后核对原格新卡和手牌中的同名旧卡。合成和升级会重读手牌。 |
| [精锐核对](docs/多人合成与精锐核对-v0.10.6.md) | 付费合成后核对精锐新增与普通卡消耗。24 个离线详情用例中，6 次纠错后继续，18 次证据冲突或余量不足时暂停。实机待验证。 |
| [装备返还](docs/多人合成装备返还-v0.10.7.md) | 原干员带装时，付费合成后核对全部五格。 |
| [连续招募](docs/多人免费招募与装备返还-v0.10.8.md) | 逐次核对免费选卡和带装合成。23 项离线回放中，0.10.8 拦截 9 次异常放行，恢复 3 次正常双返还。首领战的装备坐标仍需实机核实。 |
| [装备松手回执](docs/多人装备松手回执与就绪复核-v0.11.1.md) | 普通装备松手后先核对原格和实际余额，再更新库存。画面延迟时最多再读一次，不会重复拖动。原格变空仍无法单独证明具体干员已收到装备。 |
| [促销券与入库](docs/多人促销券选取与入库-v0.11.3.md) | 精锐券保留六格编号，只有首选格显示已售且其余五格未变时才选第二件。回到商店后核对全部五格装备。 |
| [信标与装备领奖](docs/多人信标保护与装备领奖-v0.11.2.md) | 信标会移除干员。助手排除在场干员与核心卡，领取免费奖励后核对提交回执再记账。奖励页滞留时不会重复选卡。 |
| [装备目标与倒计时](docs/多人装备目标与倒计时-v0.11.0.md) | PC 录像中，装备拖动高亮曾同时覆盖干员和空格。客户端现在会在拿起装备前核实手牌干员。目标不明或普通回合剩余时间不超过 12 秒时暂停该操作。 |
| [装备栏位置](docs/多人装备栏位置与按下检查-v0.10.9.md) | 回放 16 条历史建议，保留常规布局的 10 条，首领战的 6 条转为就绪建议。必须盘点但位置不明时会暂停。整局效果待实机验证。 |
| [四席强化学习](docs/多人扣款核对与四席强化学习-v0.10.4.md) | 256 个配对开局中，两套 PPO 均主线 251 胜、隐藏 226 胜。AlphaArk 0.4.0 分别为 249 和 228，仍为默认模型。 |
| [满员与收尾换人](docs/多人满员与收尾保护-v0.10.2.md) | 127 条历史局面中，43 条朝向未知的异常记录已能保留原阵，另 84 条计划不变。多人实机仍待验收。 |
| [PC 重连](docs/PC联合重连与持续核图-v0.10.1.md) | 离线回放拦住了 18 组明确跨图和 10 组回合倒退。重连后仍需读出倒计时。高负载下有一组未能在剩余 11 秒内恢复。 |
| [计时牌复核](docs/PC联合地图与同帧核对-v0.10.0.md) | 同批 222 张无遮挡青牌中，补读从 119 张增至 206 张，读数均与标注一致。另有 70 张遮挡画面全部拒读。 |
| [15 流派强化学习](docs/核心卡探索与复赛.md) | 两批 Rust 训练合计 160 对开局，PPO 主线 159 胜、隐藏战 145 胜，AlphaArk 0.4.0 主线 157 胜、隐藏战 147 胜。客户端保留原版。 |
| [模型训练研究](docs/AlphaArk训练与追赶实验.md) | 128 个新开局中，第二轮受限候选通过 125 次隐藏战，受限原版和完整原版分别通过 124、122 次。差异尚无定论，候选组出现一次站位回退，未通过验收。 |
| [多人实机](RELEASING.md) | 连续验收 **0/3**。正式发布前，须在同一构建、同类设备和同一模式下连续完成三局，从第一回合到结算全程无人工干预，并逐局通过人工复核。 |

若记录显示点击已发出、结果未确认，请先切回本人视角核对，避免重复点击。

## 参与开发

可以先看[离线检查](CONTRIBUTING.md)、[更新记录](CHANGELOG.md)和[多人稳定性路线图](docs/多人稳定性路线图.md)。欢迎用中文或英文[提交异常](https://github.com/Soapman233/Ark-auto/issues/new?template=bug.md)或[补充流派与反例](https://github.com/Soapman233/Ark-auto/issues/new?template=strategy.md)。请移除账号信息、设备标识，不上传原始截图或完整日志。

Ark-Auto 是非官方社区项目。感谢 [Stronghold Protocol](https://github.com/sganggs/Stronghold-Protocol)、[ArkHarness](https://github.com/ArkStrongholdRL/ArkHarness)、[MaaFramework](https://github.com/MaaXYZ/MaaFramework) 和 [AlphaArk](https://github.com/Archettto/alpha-ark)。详见[第三方依赖说明](THIRD_PARTY.md)。
