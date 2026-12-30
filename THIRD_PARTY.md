# 依赖来源与使用范围

本仓库保存 Ark-Auto 的源代码与脱敏研究记录。应用图标和页面示例用于展示客户端。游戏名称、角色、图像和数据归各自权利人所有。仓库未附带游戏客户端、角色图片或完整卡池。

| 依赖 | 在项目中的用途 | 版本与原始说明 |
| --- | --- | --- |
| [Stronghold Protocol](https://github.com/sganggs/Stronghold-Protocol/tree/a75e4b7e358dc9be0f88ace0d1a406c08422e791) | 本地生成卡池、离线模拟 | `setup.py` 固定提交。参见[上游许可证副本](docs/third-party/Stronghold-Protocol-LICENSE.txt)及[资源声明](https://github.com/sganggs/Stronghold-Protocol/blob/a75e4b7e358dc9be0f88ace0d1a406c08422e791/NOTICE.md) |
| [ArkHarness 0.4.0](https://github.com/ArkStrongholdRL/ArkHarness/releases/tag/v0.4.0) | 屏幕识别、控制与运行时接口 | [上游 GPL 第 3 版许可证](docs/third-party/ArkHarness-LICENSE.txt)。使用本地完整包时保留原包的 `NOTICE` 和 `licenses` |
| [MaaFramework](https://github.com/MaaXYZ/MaaFramework) | 通过本地运行时读取识别与动作回执 | 框架与识别资源由本机环境提供，各自声明见对应发行包 |
| [AlphaArk 0.4.0](https://github.com/Archettto/alpha-ark/releases/tag/v0.4.0) | 完整本地构建默认经济模型、站位、两套叠层表及 Rust 引擎 | Archettto 提供原始权重，按 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) 使用，五个附件未修改。[固定引擎源码](https://github.com/Archettto/alpha-ark/tree/74913c77c39fb62aa1d7f22954b843c08bc1e6d1)及[本地适配](client/alpha040)采用 GPL-3.0-or-later。适配内容为相对路径和本地推理接口。游戏与衍生数据的权利另见[上游声明](https://github.com/Archettto/alpha-ark/blob/v0.4.0/NOTICE.md) |
| AlphaArk [0.3.2](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.2) 和 [0.3.0](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.0) | 完整本地构建保留两个可选旧版本 | 作者 Archettto。两份 CPU 经济权重和配置均保持原样，[权重许可为 CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)。本地构建保留上游声明与已有站位网络 |

[桌面进程适配器](tools/desktop_candidates.py) 的进程启动和通信初始化源自 ArkHarness 0.4.0 的 `harness/sidecar.py`，沿用其 GPL-3.0-only 许可。Ark-Auto 于 2026-12-26 在此版本中保留上游参数约定，加入本机 Node 路径、候选过滤、多人回执核对和隐藏控制台设置。

各上游许可仅适用于对应内容。教程索引保留原作者链接与核对范围。第三方程序、训练权重和资源是否可再分发，需在提供任何完整安装包之前单独复核。
