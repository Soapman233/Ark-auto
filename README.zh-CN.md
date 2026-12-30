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

**试试看**　搜索 `Mon3tr`，点开「复奏四合院」。前期先用低费对子守路。如果还缺两名以上核心，强凑四人容易削弱中期战力。想换打法可以看「转阵」，想看原视频可以点击「攻略来源」下的标题。

<p align="center">
  <img src="docs/assets/library-source.png" alt="只读流派库。左侧可搜索流派，右侧展示核心干员、各阶段打法、转阵条件和视频来源" width="848">
</p>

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
| [AlphaArk](docs/基础模型选择-v0.7.4.md) | 提供基础经济决策，每局可选择 0.3.2（默认）或 0.3.0。 |
| [squad-10](DEVELOPMENT.md) | 在符合条件的多人局面中，可以改变购卡选择。 |
| [alliance-13](docs/多人补给与刷新复核-v0.8.9.md) | 为 13 个流派的备选动作打分，仅记录建议供复盘。 |
| [录像训练](docs/录像识别训练.md) | 独立工具，用于标注本地录像，并用留出的录像检验界面识别效果。 |

## 多人进度

> [!WARNING]
> **多人实机验收尚未通过，暂不建议公开匹配。** 自动操作可能触发账号限制并影响队友。道具补给仍需手动处理，发生人工操作的对局不计入连续验收。正式发布前，须在同一构建、同类设备和同一模式下连续完成三局多人实测，从第一回合到结算全程无人工干预，并逐局通过人工复核。[查看验收条件](RELEASING.md)

[PC 回放报告](docs/多人就绪等待与中断提示-v0.9.3.md)记录了检查就绪按钮前的等待时间。并发负载下，36 个场景有 4 个复核超时。同一构建第二次运行时 36 项均通过。两轮都使用历史画面和模拟输入。若记录显示点击已发出、结果未确认，请先查看游戏画面，避免重复点击。

## 参与开发

可以先看[离线检查](CONTRIBUTING.md)、[更新记录](CHANGELOG.md)和[多人稳定性路线图](docs/多人稳定性路线图.md)。欢迎用中文或英文[提交异常](https://github.com/Soapman233/Ark-auto/issues/new?template=bug.md)或[补充流派与反例](https://github.com/Soapman233/Ark-auto/issues/new?template=strategy.md)。请移除账号信息、设备标识，不上传原始截图或完整日志。

Ark-Auto 是非官方社区项目。感谢 [Stronghold Protocol](https://github.com/sganggs/Stronghold-Protocol)、[ArkHarness](https://github.com/ArkStrongholdRL/ArkHarness)、[MaaFramework](https://github.com/MaaXYZ/MaaFramework) 和 [AlphaArk](https://github.com/Archettto/alpha-ark)。详见[第三方依赖说明](THIRD_PARTY.md)。
