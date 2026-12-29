<p align="center">
  <img src="docs/assets/ark-auto.svg" alt="Ark Auto · Stronghold Protocol" width="100%">
</p>

<h1 align="center">Ark-Auto · 卫戍助手</h1>

<p align="center">
  《明日方舟》卫戍协议的 Windows 桌面助手。查看流派、比较抓牌策略，逐回合核对决策和执行结果。
</p>

<p align="center">
  <a href="https://github.com/Soapman233/Ark-auto/actions/workflows/offline.yml"><img src="https://github.com/Soapman233/Ark-auto/actions/workflows/offline.yml/badge.svg?branch=main" alt="离线检查"></a>
  <img src="https://img.shields.io/badge/Windows-x64-2563a9?style=flat-square" alt="Windows x64">
  <img src="https://img.shields.io/badge/UI-WPF-116861?style=flat-square" alt="WPF">
  <img src="https://img.shields.io/badge/多人验收-待通过-a65b12?style=flat-square" alt="多人验收待通过">
</p>

<p align="center">
  <a href="#从源码启动">从源码启动</a> · <a href="training/skills/KNOWLEDGE.md">运营知识库</a> · <a href="training/skills/SOURCES.md">教程索引</a> · <a href="CHANGELOG.md">开发进度</a> · <a href="RELEASING.md">正式版验收条件</a>
</p>

> [!IMPORTANT]
> **当前仅提供开发源码。** [0.8.1 本地候选](docs/多人录像复训与连续性核验-v0.8.1.md)加强退出与战术回执核对，遇到回合冲突时提前停止。录像复训得到的界面模型仅用于离线识别。经济决策默认使用 AlphaArk 0.3.2，开局前可切换至 0.3.0。[自训练模型 clock-1](docs/多人奖励预算与退出核验-v0.8.0.md#模型在什么地方进步了)尚未通过独立盲测。道具补给仍需手动处理。多人实机连续验收为 **0/3**，暂不建议公开匹配。通过验收并复核原始记录后才会发布正式版。

## 先看流派，再看证据

| 想了解什么 | 入口 |
| --- | --- |
| 禁用盟约、借用和指挥官改变时，哪些阵容还能玩？ | [流派目录](client/data/styles.json)收录复奏四合院、二本谢叙、迅捷萨尔贡、远见经济等 15 个条目，包含核心牌、转阵和风险 |
| 电表倒转什么时候能启动？ | [开局与保血](training/notes/opening.md) · [经济条件](training/notes/economy.md) · [同一开局的两种结局](training/notes/reverse.md) |
| 模型建议是否被执行，是否按时就绪？ | [多人回执核验](docs/多人就绪与核心手牌-v0.5.7.md) · [PC 机密商店](docs/机密商店与多人验收-v0.5.8.md) · [MuMu 道具补给](docs/MuMu整备与道具补给-v0.5.9.md) · [连续三局测试](tests/test_joint_review.py) |
| 整局录像能训练什么？ | [界面与轮次](docs/多人界面与轮次训练.md) · [从错例复训到开战转场核对](docs/多人录像复训与连续性核验-v0.8.1.md) |
| 攻略里的结论能否用于高难？ | [运营知识库](training/skills/KNOWLEDGE.md)区分教程主张、离线实验和失败反例，原视频可按分集追溯 |

<p align="center">
  <img src="docs/assets/library-source.png" alt="从源码启动的只读流派库，展示复奏四合院的核心干员、分阶段打法与攻略来源" width="848">
</p>

<details>
<summary>查看本地完整构建的模型选项与离线成绩</summary>

![0.5.9 完整构建中的流派试评和训练结果](docs/assets/library-059.png)

当前完整构建可[选择 AlphaArk 0.3.2 或 0.3.0](docs/基础模型选择-v0.7.4.md)，支持有条件地启用 squad-10。13 流派的 alliance-13 只记录经济候选评分。截图中的成绩来自离线模拟，各阵容的实机表现还需逐项验证。

</details>

## 从源码启动

**只想看攻略**可以直接打开[教程索引](training/skills/SOURCES.md)。已克隆仓库的用户也可用 Python 3.12 查询随源码保存的知识库，无需连接游戏。

```powershell
python -B -X utf8 tools/ark_knowledge.py query 电表倒转
```

**打开只读流派库**需要 Windows x64、Git 和 .NET 9 SDK。在 PowerShell 中运行以下命令。无需安装模拟器、下载模型或启动网页服务。

```powershell
git clone https://github.com/Soapman233/Ark-auto.git
cd Ark-auto
.\client\build.cmd
.\启动卫戍助手.cmd --source
```

下次可直接双击 `.runtime\native-client\ArkAuto.exe`。新克隆默认打开只读流派库，支持搜索和查阅攻略来源，不生成本局推荐，也不接管游戏。

**可选的本地卡池**需要 Python 3.12 和 Node.js 24。按顺序运行 `python setup.py` 和 `node client/build-data.mjs`，然后重新打开客户端。前者会下载并校验固定版本的上游压缩包。已有对应压缩包时可用 `python setup.py 文件路径` 从本地安装。卡池生成后，若缺少实机引擎，客户端会显示「设置引擎目录」。

本仓库不附带实机引擎、游戏资源、个人训练权重或原始对局记录。

## 开发与复核

- [录像识别训练](docs/录像识别训练.md)支持从本地整局录像筛选补给画面，逐帧标注后按录制者和对局分别验证。[公开视频候选](training/vision/多人整局录像候选.md)列出初筛资料，本机已有的五段录像用于独立的界面与轮次研究。
- [当前改动](CHANGELOG.md) 和 [多人稳定性路线图](docs/多人稳定性路线图.md) 记录已解决的问题、待验证场景与验收口径。
- [参与开发](CONTRIBUTING.md) 说明如何在没有模拟器的环境里运行测试。[实验记录](DEVELOPMENT.md)保留历次单人和多人对照，标注「本机」的文件需要本地存档。
- [提交异常](https://github.com/Soapman233/Ark-auto/issues/new?template=bug.md) 或 [补充流派与反例](https://github.com/Soapman233/Ark-auto/issues/new?template=strategy.md) 时，请移除账号、设备标识和原始日志。

## 项目与依赖

本项目为非官方研究工具，与游戏运营方无隶属关系。自动操作可能触发游戏限制并影响队友。请遵守游戏规则，优先使用离线环境。

感谢 [Stronghold Protocol](https://github.com/sganggs/Stronghold-Protocol) 的模拟引擎、[ArkHarness](https://github.com/ArkStrongholdRL/ArkHarness) 的桌面控制接口、[MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的识别与输入框架，以及 [AlphaArk](https://github.com/Archettto/alpha-ark) 的策略研究。参见[依赖来源与使用范围](THIRD_PARTY.md)。
