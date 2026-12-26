# 参与开发

欢迎提交可复现的缺陷、流派资料或测试用例。请使用中文或英文，尽量一次只处理一个问题。

## 提交前

1. 注明客户端版本、PC 或 MuMu、单人或多人、回合和触发条件。把预期操作与实际结果分开写。
2. 给识别或决策变更配一组正常对照和一组错误输入。提交日志核验代码时，优先用合成会话复现，并确认缺失回执会中断计数。
3. 流派建议附上来源、分集、时间点、适用赛季、禁用盟约与反例。训练结果注明开局数、独立验证集、基线和失去的原胜局。
4. 请勿提交原始对局日志、实机截图、账号信息、设备地址、密钥、第三方资源、模型权重或本地编译产物。

## 离线检查

使用 Python 3.12 和 Node.js 24。在根目录执行以下命令，无需连接设备或安装第三方包。

```powershell
python -I -S -B -X utf8 tests/offline_joint.py
node --test tests/joint-resolution.test.mjs tests/joint-recruit.test.mjs tests/alpha-bandit.test.mjs tests/bond-tempo.test.mjs
python -B -X utf8 tools/index_tutorial_sources.py --check
python -B -X utf8 tools/ark_knowledge.py query 多人
```

完整的离线回放、训练复验和模型对照依赖本地运行环境与历史材料。请注明实际运行过的检查以及无法复核的部分。教程来源变化后，维护者需从完整训练存档刷新索引和知识库，确保两者来自同一批记录。

## 目录

| 目录 | 内容 |
| --- | --- |
| [client/shell](client/shell) | Windows WPF 窗口、流派入口、任务状态 |
| [tools](tools) | 识别、决策保护、回执审计和训练工具 |
| [lib](lib) | 经济、站位与候选策略 |
| [tests](tests) | 纯离线测试及依赖本机存档的扩展测试 |
| [training](training) | 教程索引、规则、历史对照 |
| [docs](docs) | 设计说明和版本实验记录 |

合并前请对照[验收条件](RELEASING.md)。代码审查和多人实机验收分别进行。
