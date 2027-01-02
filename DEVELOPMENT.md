# 开发与实验记录

本页保留早期实验、训练命令和本机构建说明。标为「本机」的文件保存在开发机，路径列在 Markdown 源码注释中。部分步骤需要本地运行时、数据和模型。当前版本状态请看[首页](README.md)与[验收条件](RELEASING.md)。

## Windows 常用入口

根目录保留五个双击入口。[启动卫戍助手](启动卫戍助手.cmd)打开桌面客户端，[停止实机操作](停止实机操作.cmd)请求停止控制。另三个入口是[复核多人进度](复核多人进度.cmd)、[复核高难训练](复核高难训练.cmd)和[录像识别训练](录像识别训练.cmd)。本机构建仍用 [client/build.cmd](client/build.cmd)。

其他操作在项目根目录用 PowerShell 运行。训练进度和模型仍在原目录。

| 任务 | 命令 |
| --- | --- |
| [专项运营训练](docs/专项运营训练.md) | `npm.cmd run train:special` 启动或继续，`npm.cmd run train:special:view` 查看，`npm.cmd run train:special:pause` 暂停 |
| [网页引擎训练](docs/网页版大规模多流派训练.md) | `npm.cmd run train:web` 启动或继续，`npm.cmd run train:web:view` 查看，`npm.cmd run train:web:pause` 暂停 |
| 小样本试跑和本地模拟页 | `npm.cmd run train:web:pilot` 试跑，`npm.cmd start -- --open` 打开已安装引擎的页面 |
| 历史对照和倒转演示 | `npm.cmd run compare:alpha032` 核对旧版，`npm.cmd run demo:reverse` 查看倒转 |

私人房与解除停止标记的操作见[实机说明](docs/MuMu实机与多人计时.md)。两项都需要明确手动执行。

## 实验记录

**[运营知识库](training/skills/KNOWLEDGE.md)**　[教程与分集索引](training/skills/SOURCES.md) · 高难训练与蒸馏结果<sup>本机</sup><!-- runs/desktop/assessment056/tutorial-training/README.md --> · [离线复核](复核高难训练.cmd)。本地知识库可按流派、干员和局面查询。高难训练默认 N20，候选权重尚未发布到桌面客户端。

[第 163 至 164 批 · 撤回核心卡与转售预测](docs/撤回核心卡与转售预测-163-164.md) · [付费升本确认](docs/付费升本与确认重读-v0.13.9.md) · [四席对照](tools/ark_bench_trial.py) · [回执检查](tools/ark_bench_audit.py) · [概率模型](tools/ark_bench_policy.py) · [训练与开发计分](tools/ark_bench_experiment.py)

[第 161 至 162 批 · 核心卡再次出售](docs/核心卡再次出售-161-162.md) · [免费升本动画与商店耗时](docs/免费升本动画与商店耗时-v0.13.8.md) · [四席采集](tools/ark_reoffer_collect.py) · [逐笔复核](tools/ark_reoffer_audit.py) · [分组训练](tools/ark_reoffer_experiment.py) · [开发复测](tools/ark_reoffer_trial.py)

[第 159 至 160 批 · 逐笔筹款与交还决策](docs/逐笔筹款与交还决策-159-160.md) · [PC 价签和连续升本](docs/PC零价与连续升本-v0.13.7.md) · [单步训练](tools/ark_prefix_experiment.py) · [开发组预测](tools/ark_prefix_trial.py) · [整局复核](tools/ark_prefix_review.py)

[第 157 至 158 批 · 升本筹款与合成](docs/升本筹款与合成-157-158.md) · [PC 商店与免费升本](docs/深蓝商店与免费升本-v0.13.6.md) · [离线引擎](tools/ark_fund.rs) · [训练](tools/ark_fund_experiment.py) · [开发对照](tools/ark_fund_trial.py) · [整局复核](tools/ark_fund_review.py)

[第 154 至 156 批 · 升本与合成顺序](docs/先升本还是先合成-155-156.md) · [购买和升本核对](docs/购买报价与升本核对-v0.13.5.md) · [训练](tools/ark_level_experiment.py) · [开发对照](tools/ark_level_trial.py) · [整局复核](tools/ark_level_review.py) · [时限和识别分数](tools/ark_level_stress.py)

[第 153 批 · 售后合成与直接部署](docs/售后合成与直接部署-153.md) · [售后复核与断线恢复](docs/售后复核与断线恢复-v0.13.4.md) · [选点](tools/ark_merge_point.py) · [四席对照](tools/ark_merge_collect.py) · [合成复核](tools/ark_merge_audit.py) · [胜负训练](tools/ark_merge_experiment.py)

[第 152 批 · 核心末张出售](docs/核心末张出售与同价替代-152.md) · [选点](tools/ark_sale_point.py) · [四席对照](tools/ark_sale_collect.py) · [身份与战果](tools/ark_sale_audit.py) · [风险模型](tools/ark_sale_policy.py)

[第 151 批 · 同价换购后的计时与中断](docs/同价替购计时与中断恢复-v0.13.3.md) · [整备预算](tools/desktop_clock.py) · [购买回执](tools/desktop_shop_debit.py)

[第 149–150 批 · 同名换格和开发对照](docs/同名换格与开发对照-v0.13.2.md) · [分组训练](tools/ark_course_groups.py) · [开局登记](tools/ark_course_trial.py) · [战果核对](tools/ark_course_audit.py) · [配对计分](tools/ark_course_score.py)

[第 147–148 批 · 两步决策](docs/第十回合两步决策-147.md) · [购买确认和到账核对](docs/购买确认和到账核对-v0.13.1.md) · [完整策略计分](tools/ark_course_experiment.py)<!-- runs/desktop/assessment147/README.md -->

[第 145–146 批 · 同价替购与回购](docs/第十回合同价替购与回购-145.md) · [收益与风险](tools/ark_equal_policy.py) · [留队检验](tools/ark_equal_experiment.py) · [第 144 批满手转向](docs/满手转向与同价选点-144.md)<!-- runs/desktop/assessment145/README.md -->

[第 143 批 · 末轮单移与就绪凭据](docs/末轮单移与就绪凭据-143.md) · [视觉落点](tools/ark_shift_receipt.py) · [截止时间](tools/ark_shift_budget.py) · [动作与结果绑定](tools/ark_shift_review.py)<!-- runs/desktop/assessment143/README.md -->

[第 142 批 · 扩充单移训练与分项对照](docs/扩充单移训练与分项对照-142.md) · [七路选择与计分](tools/ark_growth_experiment.py) · [候选风险与复读](tools/ark_move_review.py)<!-- runs/desktop/assessment142/README.md -->

[第 141 批 · 本人单移收益与风险复核](docs/本人单移收益与风险复核-141.md) · [本人分支](tools/ark_move.rs) · [三分类模型](tools/ark_move_policy.py) · [整局开发复核](tools/ark_move_experiment.py) · [新增开局](tools/ark_move_growth.py) · [隔离检查](tools/ark_growth_audit.py)<!-- runs/desktop/assessment141/README.md -->

[第 140 批 · 本人原阵与召唤物重建](docs/本人原阵与召唤物重建-140.md) · [本人进程](tools/ark_personal.rs) · [输入和等价性检查](tools/ark_personal.py)<!-- runs/desktop/assessment140/README.md -->

[第 139 批 · 独立复赛结果](docs/四人终极模拟独立复赛-135.md) · [配对计分](tools/ark_scout_score.py) · [双重复核](tools/ark_decision_progress.py)<!-- runs/desktop/assessment139/README.md -->

[第 138 批 · 桌面换位与全程预算](docs/桌面换位与全程预算-138.md) · [持有区与路径检查](tools/ark_route_cost.py) · [左侧和右侧复算](tools/ark_route_experiment.py) · [桌面关联对照](tools/ark_route_projection.py)<!-- runs/desktop/assessment138/README.md -->

[第 137 批 · 保阵与召唤物](docs/保阵与召唤物-v0.13.0.md) · [保阵检查](tools/desktop_end_guard.py) · [整局复核](tools/desktop_joint_audit.py) · [异常回放](tests/test_desktop_retained_summons.py) · [原生日志](tests/test_desktop_retained_native.py)<!-- runs/desktop/assessment137/README.md -->

[第 136 批 · 本人布局与换位排序](docs/本人布局与单次预演排序-136.md) · [布局特征](tools/ark_own_board.py) · [风险训练](tools/ark_own_experiment.py) · [收益排序](tools/ark_rescue.py) · [改选重跑](tools/ark_rescue_trial.py) · [限时预演](tools/ark_rescue_speed.py) · [操作复核](tools/ark_rescue_window.py)<!-- runs/desktop/assessment136/README.md -->

[第 135 批 · 手牌出售与缺席预演](docs/手牌出售与缺席预演-v0.12.9.md) · [售前核对](tools/desktop_sale_evidence.py) · [三局回归](tests/test_joint_sale_scores.py) · [空席与召唤物](tools/ark_scout_seats.py) · [Rust 预演](tools/ark_scout_seats.rs)

[第 135 批 · 独立复赛](docs/四人终极模拟独立复赛-135.md) · [预注册](tools/ark_scout_trial.py) · [大样本区间](tools/ark_paired.py) · [逐局复核](tools/ark_scout_score.py)<!-- runs/desktop/assessment135/README.md -->

[第 134 批 · 隐藏战预演与购卡复核](docs/隐藏战预演与购卡复核-v0.12.8.md) · [预演](tools/ark_scout.rs) · [训练](tools/ark_scout_fit.py) · [重跑](tools/ark_scout_review.py) · [单人移动](tools/ark_scout_single.py) · [时限](tools/ark_scout_budget.py) · [并行计算](tools/ark_scout_direct.rs) · [腾位代价](tools/ark_space.py) · [姓名](tools/ark_shop_name.py)<!-- runs/desktop/assessment134/README.md -->

[第 133 批 · 核心保护与买后部署](docs/核心保护与买后部署-v0.12.7.md) · [开局采集](tools/ark_guard_collect.py) · [连续动作](tools/ark_guard_field.rs) · [核心保护](tools/ark_shield.rs) · [收益模型](tools/ark_guard_fit.py) · [开发对照](tools/ark_guard_dev.py) · [收尾预警](tools/ark_guard_end.py) · [延迟出售](tools/ark_defer_audit.py)<!-- runs/desktop/assessment133/README.md -->

[第 132 批 · 低生命运营与同帧识别](docs/低生命运营与同帧识别-v0.12.6.md) · [干预与收据](tools/ark_life_labels.py) · [收益训练](tools/ark_life_fit.py) · [阵容特征](tools/ark_life_roster.py) · [跨组选卡](tools/ark_life_rank.py) · [拟态容量](tools/ark_mimic_review.py) · [同帧分数](tools/desktop_prep_evidence.py)<!-- runs/desktop/assessment132/README.md -->

[第 131 批 · 早期整备与误售风险](docs/早期整备与误售风险-v0.12.5.md) · [原始分支](tools/ark_early_pairs.py) · [成对训练](tools/ark_early_fit.py) · [决策规则](tools/ark_early_value.py) · [独立整局验收](tools/ark_early_score.py) · [清理风险](tools/ark_overflow_review.py)<!-- runs/desktop/assessment131/README.md -->

[第 130 批 · 第 12 回合抓牌与商店时限](docs/十二回合抓牌与商店时限-v0.12.4.md) · [三种运营选择](tools/ark_buy_pairs.py) · [追踪上场和后续出售](tools/ark_buy_follow.py) · [收益训练](tools/ark_buy_fit.py) · [开发对照](tools/ark_buy_dev.py) · [识别与余时扰动](tools/ark_buy_risk.py)<!-- runs/desktop/assessment130/README.md -->

[第 129 批 · 满手召唤物保阵与连续换人](docs/满手召唤物保阵与连续换人-v0.12.3.md) · [保阵检查](tools/desktop_end_guard.py) · [双步干预](tools/ark_swap_chain.py) · [停手模型](tools/ark_swap_stop_fit.py)<!-- runs/desktop/assessment129/README.md -->

[第 128 批 · 收尾核对与换人成本](docs/收尾核对与换人成本-v0.12.2.md) · [无队友观测](tools/ark_swap_snapshot.py) · [训练](tools/ark_swap_cost_fit.py) · [开发对照](tools/ark_swap_cost_dev.py) · [第二次换人](tools/ark_swap_second.py) · [证据扰动](tools/ark_swap_risk_grid.py)<!-- runs/desktop/assessment128/README.md -->

[第 127 批 · 第十三回合换人与独立复赛](docs/第十三回合换人与独立复赛.md) · [训练](tools/ark_swap_fit.py) · [决策保护](tools/ark_swap_context.py) · [独立整局](tools/ark_swap_trial.py) · [结果核验](tools/ark_swap_review.py) · [桌面输入核验](tools/ark_swap_probe.py)<!-- runs/desktop/assessment127/README.md -->

[第 126 批 · 首领战站位与右侧部署](docs/首领战站位与右侧部署-v0.12.1.md) · [Rust 同局分支](tools/ark_hidden.rs) · [训练](tools/ark_hidden_train.py) · [整局复核](tools/ark_hidden_replay.py) · [换人对照](tools/ark_hidden_swap.py) · [PC 历史回放](tools/desktop_boss_probe.py)<!-- runs/desktop/assessment126/README.md -->

[第 125 批 · 同格换号与转购决策](docs/同格换号与转购决策-v0.12.0.md) · [目标提取](tools/ark_trade_targets.py) · [Rust 操作](tools/ark_trade.rs) · [整局核验](tools/ark_trade_audit.py) · [目标评分](tools/ark_trade_value.py) · [开发验证](tools/ark_trade_validate.py)<!-- runs/desktop/assessment125/README.md -->

[第 124 批 · 卖牌防重与转购收益](docs/卖牌防重与转购收益-v0.11.9.md) · [训练标签](tools/ark_followup_labels.py) · [决策模型](tools/ark_followup_value.py) · [新开局对照](tools/ark_followup_validate.py) · [输入前核验](tools/desktop_sale_guard.py)<!-- runs/desktop/assessment124/README.md -->

[第 123 批 · 核心卡跨步保护与转型试验](docs/核心卡跨步保护与转型试验.md) · [离线试验](tools/ark_hold_trial.py) · [逐步核对](tools/ark_hold_audit.py) · [收益模型](tools/ark_hold_value.py) · [留出验证](tools/ark_hold_validate.py) · [桌面卖单复盘](tools/ark_sale_sequence.py)<!-- runs/desktop/assessment123/README.md -->

[0.11.8 独立复验与核心卡决策](docs/独立复验与核心卡决策-v0.11.8.md) · [试验计划](tools/ark_pair_confirm.py) · [逐步计分](tools/ark_confirm_score.py) · [排布后核对](tools/ark_confirm_board.py) · [核心卡来源](tools/ark_court_supply.py) · [末张出售分支](tools/ark_core_pairs.py) · [风险复核](tools/ark_desktop_shadow.py)<!-- runs/desktop/assessment122/README.md -->

[0.11.7 配对收益训练与手牌回执](docs/配对收益训练与手牌回执-v0.11.7.md) · [配对训练](tools/ark_pair_train.py) · [独立复赛](tools/ark_pair_match.py) · [逐步核验](tools/ark_pair_score.py) · [出售复核](tools/ark_sale_review.py)<!-- runs/desktop/assessment121/README.md -->

[0.11.6 低金决策与多人误售](docs/低金决策与多人误售-v0.11.6.md) · [自主决策与双重验收](docs/自主决策与双重验收.md) · [收益拟合](tools/ark_policy_fit.py) · [动作安全条件](tools/ark_policy.py)<!-- runs/desktop/assessment120/README.md -->

[0.11.5 免费奖励确认与复奏单步复盘](docs/多人奖励确认与决策复盘-v0.11.5.md) · [商店识别](tools/desktop_shop_gate.py) · [复盘脚本](tools/alpha040_branch.py) · [单步约束测试](tests/test_alpha040_branch.py)<!-- runs/desktop/assessment119/README.md -->

[0.11.4 装备分派与就绪](docs/多人装备分派前就绪-v0.11.4.md) · [复奏席团队奖励和对照](docs/复奏席团队奖励与独立复赛.md) · [分派测试](tests/test_desktop_shop_window.py) · [策略及切分测试](tests/test_alpha040_distill.py)<!-- runs/desktop/assessment118/README.md -->

[0.11.3 促销券选取与入库](docs/多人促销券选取与入库-v0.11.3.md) · [连续选取及五格盘点](tools/desktop_coupon.py) · [回执测试](tests/test_desktop_coupon.py)<!-- runs/desktop/assessment117/README.md -->

[0.11.2 信标保护与装备领奖](docs/多人信标保护与装备领奖-v0.11.2.md) · [核心手牌](tools/desktop_beacon.py) · [奖励提交](tools/desktop_equipment_reward.py) · [装备详情](tools/desktop_equipment_detail.py) · [离线测试](tests/test_desktop_equipment_reward.py)<!-- runs/desktop/assessment116/README.md -->

[0.11.1 装备松手回执与就绪复核](docs/多人装备松手回执与就绪复核-v0.11.1.md) · [松手后核对](tools/desktop_rack_receipt.py) · [就绪顺序](tools/desktop_pc_settle.py) · [离线测试](tests/test_desktop_rack_layout.py)<!-- runs/desktop/assessment115/README.md -->

[0.11.0 联合模拟装备目标和时限](docs/多人装备目标与倒计时-v0.11.0.md) · [PC 商店识别](tools/desktop_rack_pc.py) · [按下前核对](tools/desktop_rack_layout.py) · [离线测试](tests/test_desktop_rack_layout.py)<!-- runs/desktop/assessment114/README.md -->

[0.10.9 联合模拟装备栏校验](docs/多人装备栏位置与按下检查-v0.10.9.md) · [识别与操作检查](tools/desktop_rack_layout.py) · [离线测试](tests/test_desktop_rack_layout.py)<!-- runs/desktop/assessment113/README.md -->

[0.10.8 连续免费招募与装备返还](docs/多人免费招募与装备返还-v0.10.8.md) · [回执顺序与合成推演](tools/desktop_shop_cascade.py) · [离线测试](tests/test_desktop_shop_cascade.py)<!-- runs/desktop/assessment112/README.md -->

[0.10.7 联合模拟合成装备返还](docs/多人合成装备返还-v0.10.7.md) · [装备核对](tools/desktop_shop_gear.py) · [回执测试](tests/test_desktop_shop_gear.py)<!-- runs/desktop/assessment111/README.md -->

[0.10.6 联合模拟合成与精锐核对](docs/多人合成与精锐核对-v0.10.6.md) · [盘点保护](tools/desktop_shop_elite.py) · [离线测试](tests/test_desktop_shop_elite.py)<!-- runs/desktop/assessment110/README.md -->

[0.10.5 多人手牌到账核对](docs/多人手牌到账核对-v0.10.5.md) · [干员核验](tools/desktop_shop_hand.py) · [购买回执测试](tests/test_desktop_shop_hand.py)<!-- runs/desktop/assessment109/README.md -->

[0.10.4 四席强化学习与购买核对](docs/多人扣款核对与四席强化学习-v0.10.4.md) · [配对统计](tools/alpha040_paired_review.py) · [逐席重放](tools/alpha040_seat_replay.py) · [扣款检查](tools/desktop_shop_debit.py)<!-- runs/desktop/assessment107/README.md -->

[0.10.3 联合商店重单与四组强化学习](docs/多人商店重单与强化学习-v0.10.3.md) · [商店记录](tools/desktop_shop_orders.py) · [离线奖励](tools/alpha040_credit.py)<!-- runs/desktop/assessment106/README.md -->

[0.10.2 满员提示与收尾换人](docs/多人满员与收尾保护-v0.10.2.md) · [现阵核对](tools/desktop_end_guard.py) · [回归测试](tests/test_desktop_end_guard.py)<!-- runs/desktop/assessment105/README.md -->

[核心卡探索与复赛](docs/核心卡探索与复赛.md) · [四组并行采样和强化学习](tools/alpha040_explore_campaign.py) · [双核和主盟约留存](tools/alpha040_retention.py)<!-- runs/desktop/assessment104/README.md -->

[15 流派 Rust 整局与 PPO 更新](docs/四席Rust整局与强化学习.md) · [并行采样、训练与单席复赛](tools/alpha040_campaign.py) · [训练结果与错例](docs/四席Rust整局与强化学习.md#逐席看哪种变化值得复查)<!-- runs/desktop/assessment102/README.md -->

[0.10.1 断线重连和跨图检查](docs/PC联合重连与持续核图-v0.10.1.md) · [连续性检查](tools/desktop_pc_continuity.py) · [回归测试](tests/test_desktop_pc_continuity.py)<!-- runs/desktop/assessment101/client101.md -->

[第二轮四人复奏蒸馏与独立筛查](docs/AlphaArk训练与追赶实验.md) · 退步样本复盘、补给录像识别与跨图连续性预研<sup>本机</sup><!-- runs/desktop/assessment101/README.md -->

[0.10.0 接管地图与倒计时](docs/PC联合地图与同帧核对-v0.10.0.md) · [PC 地形与身份复核](tools/desktop_pc_stage.py) · [回放验证](tests/test_desktop_pc_stage.py)<!-- runs/desktop/assessment100/README.md -->

[0.9.9 联合模拟倒计时](docs/PC联合倒计时-v0.9.9.md) · [复奏席蒸馏与配对实验](docs/AlphaArk训练与追赶实验.md) · [动作头微调](tools/alpha040_distill.py) · [同局配对验证](tools/alpha040_pair.py)<!-- runs/desktop/assessment099/README.md -->

[0.9.8 计时牌与等待复核](docs/多人计时牌与等待复核-v0.9.8.md) · [AlphaArk 训练与追赶实验](docs/AlphaArk训练与追赶实验.md) · [四席训练数据校验](tools/alpha040_rollout.py)<!-- runs/desktop/assessment098/README.md -->

[AlphaArk 0.4.0 接入评估](docs/AlphaArk-0.4.0-v0.9.7.md)记录桌面 CPU 推理、上游 PyTorch 核对、原生整备收尾与三组高难模拟。[构建脚本](client/alpha040/build.py)适配上游固定提交。<!-- runs/desktop/assessment097/README.md -->

[多人回合识别与手牌出售](docs/多人回合识别与手牌出售-v0.9.6.md)记录 PC 联合短数字复核、就绪前后跨回合冲突、真实第 1 回合漏字与打开手牌菜单时的预期值回填。保留倾斜计时牌与真实信息面板的对照。<!-- runs/desktop/assessment096/README.md -->

[多人瞬时观战与就绪识别](docs/多人瞬时观战与就绪识别-v0.9.5.md)记录单帧观战误确认、PC 检查顺序与补给账本复核。已在两段青色界面录像中发现第 11 回合错读。<!-- runs/desktop/assessment095/README.md -->

[多人数字识别与观战回执](docs/多人数字识别与观战回执-v0.9.4.md)复查 PC 默认键盘资源、模拟器同回合观战原图与同名精英换位。用[双版本整备对照](tests/measure_joint_pc.py)分别统计首次和后续读取，保留输入图摘要、识别状态与累计 CPU 时间。<!-- runs/desktop/assessment094/README.md -->

[多人就绪等待与中断提示](docs/多人就绪等待与中断提示-v0.9.3.md)记录 PC 操作后的剩余等待、并发负载下的漏按、停止后保留的点击状态和二本谢叙的低金买牌对照。检查回执时应区分点击前停止、点击已发出和游戏已接受。<!-- runs/desktop/assessment093/README.md -->

[多人就绪双读与观战复核](docs/多人就绪双读与观战复核-v0.9.2.md)记录 PC 四种入口的读秒突降、模拟器回执与整局时间核对。五段终极录像抽取的 75 对相邻帧没有可用的时钟双读。水印和布局差异仍会影响读秒。<!-- runs/desktop/assessment092/README.md -->

[多人观战与场上操作](docs/多人观战与场上操作-v0.9.1.md)记录接管期间的画面切换、卖出和撤回的最后一次核对，以及灰色图标的局部识别。另附[原生离线任务](tests/replay_removal_dispatch.py)和[录像复核工具](tools/ark_spectator_review.py)。<!-- runs/desktop/assessment091/README.md -->

[多人读秒与回执](docs/多人读秒与回执-v0.9.0.md)记录 PC 首次整备的跨进程截止时间、六格战术识别、就绪归属和中断提示。二本谢叙的旧局对照显示，过滤两张拆阵卖牌之后仍会立刻卖回刚买到的伊桑。五段旧录像新增留片中仍有观战误判，候选识别器未部署。<!-- runs/desktop/assessment090/README.md -->

[多人补给与刷新复核](docs/多人补给与刷新复核-v0.8.9.md)记录复奏试评与补位、低金撤回同卡、同帧核价、补给交接和录像复训。四个作者组中的五段录像重复训练后，观战模型新增三张准备误拒。16 对新四人终极开局没有触发跨轮保阵，保留现有决策模型。[复训核对](tools/ark_ready_repeat.py) · [本地结果](docs/多人补给与刷新复核-v0.8.9.md#录像能反复训练什么)<!-- runs/desktop/assessment089/README.md -->

[多人确认与补位计时](docs/多人确认与补位计时-v0.8.8.md)记录四种规程的中断提示、PC 弹窗回放、刷新核价、补给记录归属和末轮延迟对照。五段旧录像补标 400 帧，按作者留出评估。[阶段识别复训](tools/ark_ready_video_refit.py) · [弹窗筛查](tools/ark_ready_prompts.py) · [二本谢叙换人后续对照](tools/alpha_bond_hold_review.py)

[多人首轮恢复与就绪回执](docs/多人首轮恢复与就绪回执-v0.8.7.md)记录 7 组部署回放、29 组商店复查、2,436 个收官条件与 145 个录像时间点。[就绪诊断](tools/desktop_ready_failure.py) · [阶段识别复训](tools/ark_ready_video_fit.py) · [配对换人审计与训练](tools/alpha_bond_exchange_fit.py)

[多人补给复核与部署恢复](docs/多人补给复核与部署恢复-v0.8.6.md)记录付费刷新保护、部署补读、采样中断恢复、录像复训和 64 对四人终极模拟。[商店保护](tools/desktop_shop_recovery.py) · [补给采样](tools/desktop_supply_capture.py) · [精简特征对照](tools/ark_supply_compact.py) · [二本谢叙前向验证](tools/alpha_bond_forward.py)

[多人核心卡保护与整备取舍](docs/多人核心卡保护与整备取舍-v0.8.5.md)记录预热停止保护、任务复核、补给采样和 85 个开局的三组对照。[出售保护](tools/joint_bond_keep.mjs) · [候选重选](tools/joint_bond_alternative.mjs) · [选择器训练](tools/alpha_bond_keep_fit.py) · [简报停止](client/shell/JointBriefing.cs)

[多人战术计时与双羁绊对照](docs/多人战术计时与双羁绊对照-v0.8.4.md)记录选牌时限、失败回执、录像朝向复核、异名成员补齐与保留。[购买与部署](tools/alpha_bond_pair.py) · [选择器训练](tools/alpha_bond_router.py) · [逐步复验](tools/alpha_bond_replay.py) · [回执测试](tests/test_desktop_tactic_dispatch.py)

[多人回执与倒计时对照](docs/多人回执与倒计时对照-v0.8.3.md)记录首领战计时、跨局去重、PC 朝向轮廓、作者隔离复训和 108 对终极模拟。[错例复训](tools/ark_supply_retrain.py) · [部署对照](tools/alpha_reward_field.py) · [就绪回执](tests/test_desktop_ready_dispatch.py) · [界面复核](tests/desktop_audit_summary.ps1)

[多人任务身份与谢拉格对照](docs/多人任务身份与谢拉格对照-v0.8.2.md)记录出售前后羁绊核对、启动编号、预检延迟、暗光识别与免费选取实验。[同开局模拟](tools/alpha_kjerag_series.py) · [选择条件](tools/joint_kjerag.mjs) · [桌面阵容保护](tools/desktop_core_guard.py) · [保护回执](tests/test_desktop_formation_audit.py)

[多人录像复训与连续性核验](docs/多人录像复训与连续性核验-v0.8.1.md)记录 1,007 张标注的四轮复训、开战动画反例与 38 局限时对照资料。界面模型不能触发操作。[查重](tools/ark_recording_inventory.py) · [训练](tools/ark_hud_replay.py) · [错例筛选](tools/ark_hud_review.py) · [阵容跟踪](tools/alpha_formation_trace.py)

[多人奖励预算与退出核验](docs/多人奖励预算与退出核验-v0.8.0.md)记载 [clock-1 训练](tools/alpha_clock_policy.py)、[限时同开局复测](tools/alpha_clock_series.py)与[满手待领奖励复现](tools/alpha_queue_probe.py)。192 对盲测未通过门槛，候选只保留在本机。

[多人限时经济模型与回执](docs/多人停止回执与限时训练-v0.7.9.md)记录两版 GPU 训练、配对检验与金色核心反例。脚本见 [训练](tools/alpha_tempo.py) 与 [复测](tools/alpha_joint_series.py)。实机证据单列，训练迭代不会自动替换客户端模型。

[四席终极经济模型训练](docs/四席终极经济模型训练.md)使用 0.3.2 初始权重、三条探索轨迹和独立开局验证。训练代码见 [alpha_challenger.py](tools/alpha_challenger.py)。[0.7.8 本地复核](docs/多人补位与观战保护-v0.7.8.md)同时记录补位、观战与模型适用范围。

[AlphaArk v0.3.2 接入评估](docs/AlphaArk-0.3.2接入评估.md) · 离线资料包<sup>本机</sup><!-- dist/AlphaArk-v0.3.2-offline.zip --> · `npm.cmd run compare:alpha032`　限本项目目录内运行，保留桌面版默认模型。

**Windows 桌面助手 v0.5.7 · 多人就绪与核心手牌**　双击单文件 EXE<sup>本机</sup><!-- dist/ArkAuto-Joint057-Alliance13-win-x64.exe -->或[启动卫戍助手](启动卫戍助手.cmd)。免安装 ZIP<sup>本机</sup><!-- dist/ArkAuto-Joint057-Alliance13-win-x64.zip -->需完整解压，再运行 `ArkAuto.exe`。打开窗口不会接管设备。缺少发布包时脚本会回到开发版，也可用 `--source` 指定开发版。

**单局试验**　在 MuMu 或 PC 独立模拟 N10–N20 的整备页读取本局，选择战斗流派，点「开始任务」，勾选「自动搭阵与电表倒转（试验）」。先凑阵容，投资人达 100 层、奇迹达 328 层后尝试启动。每回合倒转最多免费刷新 40 次。[使用条件与实测边界](docs/自动搭阵与倒转-v0.5.6.md) · `npm.cmd run demo:reverse` 离线重跑两种结局 · 倒转首版验收<sup>本机</sup><!-- runs/desktop/assessment056/bundle/summary.json -->

**公开匹配继续暂停。** 新版核对奖励目标、核心牌身份、就绪任务和点击预算。[本次离线验收](docs/多人就绪与核心手牌-v0.5.7.md) · 单文件验收摘要<sup>本机</sup><!-- runs/desktop/assessment057/bundle/summary.json --> · [复核多人进度](复核多人进度.cmd) · [各组分工与工期](docs/多人稳定性路线图.md) · 上一版 EXE<sup>本机</sup><!-- dist/ArkAuto-Joint056-Alliance13-win-x64.exe -->

本版继续使用 AlphaArk 0.3.0。在「流派库」查看 13 种打法的成型条件和终极模拟对照结果。搭配复奏时，alliance-13 只记录首次经济分歧的评分。104 个独立开局中，离线采纳建议后，成型且通关从 7 局增加到 11 局，主线通关从 88 局降到 86 局。逐流派对照<sup>本机</sup><!-- runs/desktop-lab/alliance-13/full/report.md --> · 未成型原因<sup>本机</sup><!-- runs/desktop/assessment054/formations/README.md -->

标准模拟的杰西卡配莱塔尼亚精灵、险境模拟的复奏配四合院，均可在整备页「开始任务」时选择 squad-10 经济决策。支持 MuMu 和 PC。[查看开关与限制](docs/卫戍助手使用说明.md#squad-10) · 接入版离线验收<sup>本机</sup><!-- runs/desktop/assessment052-squad/summary.json --> · 原版 EXE<sup>本机</sup><!-- dist/ArkAuto-Joint052-win-x64.exe -->

联合模拟尚无通过整局无人值守验收的记录。可先使用「运行记录」中的离线回放。入门协议辅助可尝试首次部署，第 2 回合提供商店信息，需要玩家在场操作。[使用说明](docs/卫戍助手使用说明.md) · 历史多人回执复核<sup>本机</sup><!-- runs/desktop/assessment054/audit/README.md --> · [任务书](docs/卫戍协议桌面客户端任务书.md) · [N17 修复与验收](docs/N17客户端修复与验收.md)

**MuMu 实机**　[训练模型接入与无人值守验收](docs/MuMu无人值守与训练模型.md) · [低延迟低占用版与实测数据](docs/MuMu低延迟低占用版.md) · [控制技术栈与基线](docs/MuMu控制与性能复盘.md) · [逐级挑战、私人房和时间预留](docs/MuMu实机与多人计时.md) · 本机逐回合记录<sup>本机</sup><!-- runs/ladder/report.md -->。网页模拟与实机操作使用不同入口。网页服务不会自动点击模拟器。

独立的网页训练工具调用 [Stronghold-Protocol 的网页模拟引擎](https://github.com/sganggs/Stronghold-Protocol/tree/a75e4b7e358dc9be0f88ace0d1a406c08422e791) 跑单人规程对局，比较开局策略，记录每回合的层数、生命、商店等级和在场干员。使用第三期下半的规则（`act3autochess@V3_1_1`）。

**规程 20 推荐复奏、经济模型与站位模型一起使用。** 64 个独立复验开局均通过主首领和隐藏核心，其中 37 局达到 1000 总层，中位数 1031 层。详见[执行计划与实验结果](docs/执行计划.md)。上述成绩来自本机网页模拟。

## 网页引擎并行训练

**当前使用[专项运营训练](docs/专项运营训练.md)。** 第 15 轮起训练桥接选牌、关键干员保护与跨回合接力。在项目根目录用 `npm.cmd run train:special` 续跑，用 `npm.cmd run train:special:view` 打开训练看板<sup>本机</sup><!-- runs/webtrain/special-brick/progress.html -->。每 8 轮自动切换阶段，满足停训条件后进行独立对照。用 `npm.cmd run train:special:pause` 可安全暂停当前任务。第 9 至 14 轮结果<sup>本机</sup><!-- runs/webtrain/special-next/progress.html --> · 前 8 轮结果<sup>本机</sup><!-- runs/webtrain/special/final.html -->。

### 原多流派实验

在项目根目录用 `npm.cmd run train:web` 开始或续训，用 `npm.cmd run train:web:view` 打开本地看板，用 `npm.cmd run train:web:pause` 保存并暂停。全程使用网页引擎，模拟对局不打开浏览器、MuMu 或实机。默认 8 个并行线程、2 个站位服务，自动逐轮训练并在满足停训条件或达到 10 万新开局预算后对照原版 AlphaArk。

[详细计划与参数](docs/网页版大规模多流派训练.md) · [正式配置](webtrain.config.json) · 小样本试运行结果<sup>本机</sup><!-- runs/webtrain/pilot/progress.html -->

## 直接开始

在项目根目录打开 PowerShell。尚未安装本地网页引擎时先运行 `npm.cmd run setup`，再用 `npm.cmd start -- --open` 打开[本地页面](http://127.0.0.1:8764/)。默认端口为 8764，已设置 `PORT` 时使用环境变量中的端口。点「载入 N20 通关方案 · 总层 1000」再点「开始模拟」，即可随机跑一局。想复现最高总层局，载入后将起始种子改为 9323。运行期间保持服务进程开启，页面可随时关闭重开。只绑定本机回环地址。

1. 选规程等级、起始种子和开局策略。只勾一个会重复测试该方案，勾多个则逐一比较。每个策略最多跑 64 局。
2. 想看整体发育，选「生效总层数」。想看单项爽局，直接选「叙拉古」「精准」或「远见」等盟约，再设目标层数。目标决定统计和排序，**不会指挥人机强行买某种牌**。
3. 点击「开始模拟」。对比按相同种子成组运行。策略受限或关键盟约不适用时，使用引擎自动选择，复盘菜单中以箭头标出实际选择。点击回合数字可检查阵容变化。
4. 在「新开局复验」填入局数，排名第一的开局方案会接着跑未参与比较的种子。设为 0 可以跳过。运行中可以停止，保留已结算局。历史记录位于 `runs/`，可从页面导出 JSON。
5. 在单局复盘点「最高总层数」或「最高单盟约」可直接查看相应通关局。图表上方可切换任一盟约，切换只影响复盘曲线。展开结果下方的千层对比可检查两组通关局在各回合的层数差距。

## MuMu 实机采样

[打开 MuMu 实机页](http://127.0.0.1:8764/#field)。MAA 文件夹名为 v6.9.2，实测运行版本为 6.23.5。程序使用其 ADB、PaddleOCR 识别模型和卫戍区域配置。没有启用 MAA 的极速模拟刷角标任务。请避免其他程序同时操控这个设备。

1. 在 MuMu 0 号设备的官服明日方舟中打开卫戍协议，点「采集一张」。只读取前台游戏，未确认页面会停止采样。自动采样默认关闭，每张完成后等待 8 秒，离开实机选项卡或隐藏浏览器后停止。已开始的单次截图可能完成。
2. 核对场景、回合、生命、商店和盟约。同局截图填相同编号，点「保存标注」，可对照候选策略和实际技能详情。点击「复制复核提示」可获得供 Skydive 使用的提示词。项目不会调用它或向它发送截图。
3. 复核至少两类画面后，点「训练场景识别」。模型根据颜色、边缘和画面布局学习各类中心。同一对局、同一场景的多次采样先求平均。模型只用于辅助复核新截图，不能决定点击、买牌或站位。战斗和结算仍缺实机校准。
4. [本轮记录与试算](docs/执行计划.md)列出了规程 15 的情况。`field/` 保存 PNG、索引、标注和动作日志，`.runtime/field-scenes.npz` 保存场景模型。策略和编队画面遮挡了玩家名片区域。截图仍可能包含个人信息，请勿直接分享整个目录。离线模拟记录另存于 `runs/`。

新环境运行 `npm run setup:field`。以 Windows、Python 3.12、16:9 横屏和 MuMu 0 号设备为目标，固定 ADB 回环端口 16384。可用环境变量 `ARK_MAA` 指定包含 adb 和 resource 的 MAA 目录，`ARK_MUMU_MANAGER` 指定 MuMuManager.exe。已验证 1920×1080 的官服界面、首回合四卡布局。其他布局仍需验证。

| 本地命令 | 用途 |
| --- | --- |
| `npm run field:report` | 校验截图与标注，统计场景一致性 |
| `npm run field:train` | 根据已核对标注重建场景分类模型，替换本地旧版 |
| `npm run field:check` | 在未用于当前模型训练的帧上输出场景建议，相似度不等于概率 |
| `npm run field:opening` | 复跑 N15-001 首回合 108 个离线情形，参数固定为本局截图所示的开局 |
| `npm run field:test` | 离线验证 OCR、前台与单步约束，测试不接触设备 |

网页没有实机点击接口。`tools/field.py` 另含命令行单步工具，使用项目的 vision-env Python。只读模式为 `capture` 和 `inspect <截图路径>`。下列 `step` 参数会向当前设备发送一次真实点击，未自动重试。仅在需要实机验证时使用。官方对第三方工具有[风险提示](https://ak.hypergryph.com/news/3079)。

| 单步参数 | 作用 |
| --- | --- |
| `step enter` | 从指定终端卡片进入卫戍协议 |
| `step solo` | 已确认个人模拟时进入独立模拟 |
| `step start15` | 只在两处等级均为 15 时点击开始，会创建官服对局并立即进入倒计时 |
| `step confirm-reprise` | 仅在已点开复奏、确认按钮可见、规程 15、倒计时充足时确认。只完成离线回放检查，尚未用新对局验证 |

如单步操作后的画面不符，请先核对游戏进度。识别失败不代表点击未生效。没有自动放弃或重开的步骤。

## 怎么判断策略

- 单条生效且可叠层的盟约，0–199 层为低层，200–500 层为中层，501–999 层为高层。999 层同时计入满层。通关局分档按终局最高单条盟约统计，多条高层另外记种数。
- 主首领胜利计为通关。隐藏核心有单独的进入与通过记录。主首领通过后输在隐藏核心，仍计主线通关。
- 层数按最后一次结算统计。生效总层数为在场生效盟约层数之和。指定单个盟约时，未激活计 0。终局总层数与该盟约层数分开显示。
- 首先比较完整种子组内的主线通关次数，其次看同时通关且达到设定层数的次数，再比较通关局层数中位数、隐藏通过数和改选次数。通关且达标率的分母含失败局。多候选全部失败时不选优。少量开局只适合发现问题。
- 普通规则策略可能自动改选，规程 15 和 20 的进阶方案固定复奏。相同的种子便于对照，但买牌和部署不同会让后续局面分化。出现改选时请看实际策略。

## 规程 20 实验记录

- [第十一阶段连续训练与 AlphaArk 对照](docs/第十一阶段连续训练与原版对照.md)使用 `npm run train:silver11` 自动续轮，连续三轮无策略晋级后停止。320 个相同新开局中，原版、第八轮和末轮候选的高层双通分别为 37、47、50 局，双通分别为 317、316、316 局。保留第八轮。逐局对照与筛选<sup>本机</sup><!-- runs/bond-training/court-11/report.html -->可查看 200222 的莱塔尼亚 682 和聚合 503。
- [第十轮聚合、助力与萨尔贡训练](docs/第十轮稀有盟约与升本训练.md)用 `npm run train:silver10` 复现。288 局综合对照<sup>本机</sup><!-- runs/bond-training/court-10/report.html -->双通维持 284 局，高层双通 42 → 43，新增的是精准。320 局萨尔贡专项<sup>本机</sup><!-- runs/bond-training/court-10/sargon/report.html -->达到 200 层且双通 21 → 25。事后复盘<sup>本机</sup><!-- runs/bond-training/court-10/near/report.html -->可查看 89703 升六本后助力 499 → 581 的操作，未计入独立成绩。
- [第九轮 B 站轮椅教程与多阵容训练](docs/轮椅教程与多阵容训练.md)用 `npm run train:silver9` 复现。三批共 800 个不同的新开局，提前补核心降低双通，保守版与第八轮打平，单独保牌也未提高高层成功率。保留原默认策略。第一版<sup>本机</sup><!-- runs/bond-training/court-09/report.html -->、保守版<sup>本机</sup><!-- runs/bond-training/court-09/confirm/report.html -->、关底保牌版<sup>本机</sup><!-- runs/bond-training/court-09/transfer/report.html -->可逐回合查看层数、生命、升本与开战站位。
- [第八轮精锐佩佩与次高盟约训练](docs/四合院精锐化与次高盟约训练.md)用 `npm run train:silver8` 复现。首批 320 个新开局中，两版均有 317 局双通，高层双通从 41 局增至 45 局，同局多项高层双通从 3 局降至 2 局。第八轮离线复盘<sup>本机</sup><!-- runs/bond-training/court-08/report.html -->可筛选稀有盟约、精锐登场和四合院连续实加。
- [第七轮并行采样与多盟约训练](docs/四合院续层与多盟约训练.md)用 `npm run train:silver7` 复现。同批 24 局采样从每分钟 27.26 局提升到 48.50 局。128 个连续开局全双通，高层双通由 14 局增至 15 局。第七轮离线复盘<sup>本机</sup><!-- runs/bond-training/court-07/report.html -->可按禁用组合和实际高层盟约筛选。
- [第六轮显卡训练](docs/四合院显卡训练.md)用 `npm run train:silver6` 自动选择 CUDA。本机 RTX 4070 Ti SUPER 预热后的模型拟合速度为单线程 CPU 的 2.28 倍。整局模拟仍用 CPU。连续组 64 局全部双通，四人同池组 96 局中 95 局双通，有效四合院最高灵巧 329 层。第六轮互动复盘<sup>本机</sup><!-- runs/bond-training/court-06/report.html -->
- [第五轮升本与首领战训练](docs/四合院升本与首领战训练.md)在 64 个连续开局和另 96 个四人同池开局中，双通、高层通关数均与基线持平。测试后另行搜索到 82794 的灵巧 569 层双通路线。第五轮互动复盘<sup>本机</sup><!-- runs/bond-training/court-05/report.html -->可按开局对照。

- [四合院两阶段训练](docs/四合院两阶段训练.md)将收牌和续阵分开判断。64 个连续新开局全部双通，9 局高层。另 96 个四人同池开局仍低于基线。测试后定向复跑 80512，先叠层再保输出，取得灵巧 505 层双通。离线互动复盘<sup>本机</sup><!-- runs/bond-training/court-04/report.html -->可按开局和路线查看成绩。

- [四合院转阵复验](docs/四合院转阵复验.md)记录第三轮训练。128 个连续新开局双通 127 局、高层通关 17 局，均与基线持平。另取四人都能入池的 64 局，双通多 1 局，高层通关少 1 局。新开局未复现灵巧 999，保留原默认策略。

- [四合院灵巧 999 层](docs/四合院灵巧999.md)在历史开局 61335 复现主线、隐藏双通关。第 10–15 回合连续保持佩佩、凛御银灰、阿米娅与 Mon3tr 的站位。逐回合对照<sup>本机</sup><!-- runs/bond-training/court-silver/replay.html -->可离线打开。网页默认策略不变。

- [首轮四合院与精准 999 层训练](docs/四合院999训练.md)记录单盟约分档、阵型判定、独立测试与历史开局复盘。四合院策略仅在离线实验中启用。

- [复奏转阵与留牌训练](docs/复奏转阵训练.md)比较第 13 至 15 回合保护高层盟约的时机。224 个新开局中，选择性保护让联合达标从 96 增至 98，隐藏通过从 222 降至 221。另 192 个开局只保护普通手牌，联合达标从 88 降至 87。两版均仅供离线实验。

- [复奏升本训练](docs/复奏升本训练.md)用 128 对开局训练模型，比较升四本和先合成。只允许立即合成的版本在新 128 对开局上，联合达标从 51 增至 52，主线通过均为 125 局。证据有限，保留为命令行实验。

- [高层多盟约实测](docs/高层多盟约实测.md)对比隐藏核心准备期的留牌决策。种子 43101–43164 上，通关且总层 ≥1000、至少 5 种盟约各 ≥50 层的局数从 19 提高到 30，两组均通过全部隐藏核心。用 `npm run benchmark:bonds -- --seed 43101 --count 64` 复现。实验只在命令行启用，网页默认策略保持原样。

- 四方案对照的逐局记录<sup>本机</sup><!-- runs/1797735609470-39071fd5-eff8-4458-87f8-cac80274587e.json -->覆盖种子 8201–8216。原规则、优先合成、仅经济模型、经济加站位模型分别通过 1、0、15、16 局。用 `npm run benchmark` 重跑。
- 选定方案的独立复验记录<sup>本机</sup><!-- runs/1797735756408-3469f62e-c86b-4110-b4f8-e7013ccfab38.json -->覆盖种子 9301–9364。终局生效总层数在 592 至 1700 之间，最高单盟约为莱塔尼亚 575 层。用 `npm run confirm` 重跑。重跑会新增一份历史记录。
- 两个脚本均保留原始 300 层目标，网页额外显示通关且达到 1000 总层的局数。历史记录只保存在当前工作区。

## 早期规则策略样本

下表来自本机网页模拟。同为规程 5，各策略比较种子 310–313，目标为生效总层数 200。未使用 AlphaArk 权重。

| 开局 | 主首领通关 | 通关且达标 | 通关总层数中位数 | 隐藏通过 / 进入 |
| --- | --- | --- | --- | --- |
| 贾维 | 4 / 4 | 4 / 4 | 468 | 3 / 3 |
| 复奏 | 4 / 4 | 4 / 4 | 374 | 1 / 2 |
| 坚雷 | 4 / 4 | 4 / 4 | 325.5 | 1 / 1 |

- 最高单局为种子 311 的复奏，终局总计 640 层，其中叙拉古 243、莱塔尼亚 195、聚合 122，其他生效盟约合计 80 层。
- 贾维方案复验种子 314–316，主首领 3 / 3，通关且达标 2 / 3，中位数 217 层。实际开局依次为森蚺、贾维、渡桥，只有一局用到贾维。
- 早期另试规程 20 种子 1701、1702，同样三个候选共 6 局，主首领通过 0 / 6，最远通过第 13 回合。这两个开局只作诊断，未计入后续独立复验。

## 自动化范围和资料

除网页引擎的 `adaptive` 规则人机外，规程 20 可选优先合成、[AlphaArk v0.3.1](https://github.com/Archettto/alpha-ark/releases/tag/v0.3.1) 经济决策、经济决策配合站位模型三种方案。模型在本地做推理，网页负责运行、筛选、复验和统计。规程 15 已实验性适配同一组策略。已接入 MuMu 采集与单步开局验证。实机只训练了场景分类器，未训练新买牌或站位权重。尚未接入官方 PC 客户端。

- [通关、经济、叠层与失败复盘](docs/攻略清单.md)
- [自动打卫、自动训练和实机方案](docs/自动化与训练.md)

后续先分析低层通关局，比较买牌、普通布阵、首领布阵对通关和叠层的影响，再用独立种子评估整局。继续验证 MuMu 的识别和操作反馈，之后再适配官方 PC。离线结果不能代替实机成绩。

## 在新目录安装

需要 Node.js 22 或 24。安装模拟引擎需要 Python 3.10+ 和网络。完整模型环境推荐 Python 3.12 和 uv。没有 npm 运行时依赖。

```powershell
python setup.py
python setup_alpha.py
npm test
npm start
```

首次安装从 GitHub 下载指定提交并校验 SHA-256。已有相同提交的 [tar.gz](https://codeload.github.com/sganggs/Stronghold-Protocol/tar.gz/a75e4b7e358dc9be0f88ace0d1a406c08422e791) 可运行 `python setup.py 文件路径`。引擎放在 `.runtime/engine/`，未安装网页版渲染客户端。不能把其他版本的规则数据直接替换进来。

`python setup_alpha.py` 等同于 `npm run setup:alpha`。脚本校验上游归档与模型文件，在 `.runtime/placement-env` 中安装 PyTorch 与 NumPy。仅用经济模型可执行 `python setup_alpha.py --economy-only`，仅用规则策略可跳过此步。本工作区留有已校验的模型源文件，重新安装时可用 `python setup_alpha.py --offline .runtime/eval`。此选项仅覆盖源码与权重，Python 依赖仍需缓存或网络。

AlphaArk 代码采用 GPL-3.0-or-later，模型权重和上游评估报告采用 CC BY-NC 4.0，仅供非商业使用，详见 [AlphaArk 许可声明](https://github.com/Archettto/alpha-ark/blob/v0.3.1/NOTICE.md)。网页引擎代码与素材权利范围见 [LICENSE](https://github.com/sganggs/Stronghold-Protocol/blob/a75e4b7e358dc9be0f88ace0d1a406c08422e791/LICENSE) 和 [NOTICE](https://github.com/sganggs/Stronghold-Protocol/blob/a75e4b7e358dc9be0f88ace0d1a406c08422e791/NOTICE.md)。本地依赖与运行记录默认不参与版本控制。
