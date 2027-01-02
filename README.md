<p align="center">
  <img src="docs/assets/ark-auto.svg" width="100%" alt="Ark-Auto · Arknights · Stronghold Protocol">
</p>

<p align="center">
  <strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/Soapman233/Ark-auto/actions/workflows/offline.yml"><img src="https://github.com/Soapman233/Ark-auto/actions/workflows/offline.yml/badge.svg?branch=main" alt="Offline checks"></a>
  <img src="https://img.shields.io/badge/Windows-x64-196577?style=flat" alt="Windows x64">
  <img src="https://img.shields.io/badge/WPF-.NET%209-216157?style=flat" alt="WPF on .NET 9">
</p>

**Ark-Auto** is a Windows companion for **Stronghold Protocol** in *Arknights*. Look up a lineup, see which operators to keep, and find a fallback when the shop won't give you the cards you need.

[Quick start](#quick-start) · [Strategy notes](#strategy-notes) · [Model experiments](#model-experiments) · [Multiplayer status](#multiplayer-status) · [Contribute](#contribute)

> [!IMPORTANT]
> **Source only.** A fresh build opens the read-only strategy library. The desktop UI and most strategy notes are in Simplified Chinese. There is no official installer yet.

## Quick start

For a quick look without installing anything, open the [lineup catalog](client/data/styles.json) or [tutorial index](training/skills/SOURCES.md).

To run the desktop library, install Git and the .NET 9 SDK on Windows x64. Open PowerShell and run the following commands. You can leave the game and emulator closed.

```powershell
git clone https://github.com/Soapman233/Ark-auto.git
Set-Location Ark-auto
.\client\build.cmd
.\.runtime\native-client\ArkAuto.exe
```

Keep the executable inside the checkout. You can reopen it without rebuilding. The library needs no model weights, Python environment, or web server.

On Windows, [启动卫戍助手.cmd](启动卫戍助手.cmd) opens the desktop app. The [command guide](DEVELOPMENT.md#windows-常用入口) lists the training, replay and verification tools.

**Try it** — Search for `Mon3tr` and select `复奏四合院`. The guide recommends keeping low-cost pairs to defend your lanes early. If you're still missing two or more core operators by midgame, consider switching lineups.

<p align="center">
  <img src="docs/assets/library-source.png" alt="The desktop library with a searchable lineup list on the left and core operators, stage-by-stage advice, risks and sources on the right" width="848">
</p>

<details>
<summary>Reading the Chinese interface</summary>

| On screen | What to look for |
| --- | --- |
| 流派、干员或别名 | Search by lineup, operator, or alias. Try `Mon3tr`. |
| 核心 · 替补 | The operators to build around and who can stand in for them. |
| 开局 · 中期 · 关底 | Advice for the opening, midgame, and final fight. |
| 转阵 | When to switch lineups and which operators to keep. |
| 攻略来源 | Links to the original video guides. |

</details>

## Strategy notes

| Question | Where to look |
| --- | --- |
| What should I buy in the first few rounds? | [Opening decisions](training/notes/opening.md) covers when to preserve health and when to save gold. |
| When can the economy loop sustain itself? | [Economy conditions](training/notes/economy.md) and [two outcomes from the same opening](training/notes/reverse.md) show how free refreshes and action limits affect the result. |
| Where did a recommendation come from? | The [knowledge base](training/skills/KNOWLEDGE.md) separates guide claims, experiments, and counterexamples. The [source index](training/skills/SOURCES.md) links to individual video parts. |

With Python 3.12, you can search the saved notes from the repository root. This example looks up the economy loop by its Chinese name.

```powershell
python -B -X utf8 tools/ark_knowledge.py query 电表倒转
```

<details>
<summary>Optional setup for the local card pool</summary>

With Python 3.12 and Node.js 24 installed, close the client, run both commands, then reopen it.

```powershell
python setup.py
node client/build-data.mjs
```

The setup script downloads a pinned simulator archive and checks its SHA-256 digest. You can also pass the archive path to `setup.py`. This step builds local card data. Live controls require a separate runtime and model weights, which are excluded from the repository.

</details>

## Model experiments

The library has **15 entries**. With the full local runtime, **13** can help break ties between cards that cost the same when the selected mode and available alliances allow it. The other two are research notes. The automated economy loop is a separate solo experiment for N10–N20.

| Component | What it does in a full local build |
| --- | --- |
| [AlphaArk](docs/AlphaArk-0.4.0-v0.9.7.md) | Defaults to 0.4.0 for economy, swaps and placement. Choose 0.3.2 or 0.3.0 before starting a run. |
| [squad-10](DEVELOPMENT.md) | Can change a purchase decision in supported multiplayer setups. |
| [alliance-13](docs/多人补给与刷新复核-v0.8.9.md) | Scores alternative choices across 13 lineups and records suggestions for review. |
| [Replay training](docs/录像识别训练.md) | A separate tool for labeling local footage and testing screen recognition on held-out recordings. |

## Multiplayer status

> [!WARNING]
> **Avoid public matchmaking.** Automation can put your account at risk and affect teammates. Supply picks still require manual input.

| Check | Status for the 0.13.9 test build |
| --- | --- |
| [PC upgrade confirmation](docs/付费升本与确认重读-v0.13.9.md) | The client checks the tier and looks for a second prompt before confirming. In 47 offline scenarios, 13 completed and 34 stopped as expected. One replay missed the prompt at measured capture speed. Live acceptance remains at 0/3. |
| [Predicting resale after a withdrawal](docs/撤回核心卡与转售预测-163-164.md) | The model flagged 37 of 47 quick resales with 16 false alarms. The guarded policy made no changes and tied AlphaArk at 479 hidden wins in 500 development games. The model remains offline. |
| [PC shop and free upgrades](docs/免费升本动画与商店耗时-v0.13.8.md) | A flash over the tier badge triggers one read without another keypress. Four sequences from one recording completed both upgrades. The assistant stopped on all 16 fault cases and on a real-time gap that skipped ahead to tier III. Live acceptance remains at 0/3. |
| [When the policy tries to sell the same card again](docs/核心卡再次出售-161-162.md) | Across 500 development starts, the guarded model changed nine decisions and tied AlphaArk at 479 hidden wins. Raw predictions gained one hidden win and lost one main win. The new model stays offline. |
| [Choosing when to sell](docs/逐笔筹款与交还决策-159-160.md) | On 500 development starts, raw predictions changed four games and won one extra hidden fight. The guarded policy kept all original choices, tying AlphaArk at 479 wins. AlphaArk 0.4.0 remains the default. |
| [PC shop and free upgrades](docs/深蓝商店与免费升本-v0.13.6.md) | The client checks whether a free upgrade already took effect before sending a second input. All seven difficult, unmodified video sequences still stopped before the first key. Live acceptance remains at 0/3. |
| [Selling cards to fund a merge](docs/升本筹款与合成-157-158.md) | The model trained on 391 alternatives. Across 500 development openings, its raw scores led to 481 hidden wins against AlphaArk’s 479, with one fewer main win. With timing and risk checks enabled it kept every original choice. AlphaArk 0.4.0 remains the default. |
| [Shop orders and upgrades](docs/购买报价与升本核对-v0.13.5.md) | The client checks the original price and balance before confirming a purchase. A stale frame after an upgrade can trigger one more read. Live multiplayer checks remain at 0/3. |
| [Upgrade or merge first](docs/先升本还是先合成-155-156.md) | Across 500 development games, the candidate won 480 hidden fights with a simulated ADB time budget and 479 with the PC budget. AlphaArk won 479. Always upgrading first when eligible won 482. AlphaArk 0.4.0 remains the default. |
| [Timing after a shop substitution](docs/同价替购计时与中断恢复-v0.13.3.md) | After a verified purchase, the client now uses measured time to budget the next one. Six slow scenarios switched to Ready in offline replay. Live timing remains unverified. |
| [Card identity after a sale](docs/同名换格与开发对照-v0.13.2.md) | In six offline PC and MuMu cases, the client blocked four repeat sales with uncertain identities and allowed two known copies. In 500 development games the new policy tied a simple bond rule at 472 hidden wins. AlphaArk 0.4.0 remains the default. |
| [Purchase confirmation and delivery](docs/购买确认和到账核对-v0.13.1.md) | The client withheld confirmation when two columns showed a prompt. Pending delivery checks took precedence over early Ready in all 24 offline scenarios. [Training results](docs/第十回合两步决策-147.md) kept AlphaArk 0.4.0 as the default. |
| [Keeping deployed summons](docs/保阵与召唤物-v0.13.0.md) | In six offline cases the client kept every deployed summon when the model abandoned a layout. The other 18 cases were unchanged. All 65 inconsistent session logs failed review. Live multiplayer acceptance remains at 0 of 3 games. |
| [Hand sales and missing teammates](docs/手牌出售与缺席预演-v0.12.9.md) | The client checks six recognition scores before selling a card. Across the PC and emulator replays, it blocked all 32 injected faults and kept the six expected sales. The tests used no device input. The [4,100-pair trial](docs/四人终极模拟独立复赛-135.md) evaluates one positioning decision offline. |
| [Boss positioning and shop verification](docs/隐藏战预演与购卡复核-v0.12.8.md) | Across 300 development games, AlphaArk cleared 284 hidden battles. The learned policy cleared 285, and picking the most wins in six previews cleared 286. Both experiments remain offline. The desktop app now checks the operator’s full name before selecting a paid card. It rejected all five operators in one frozen shop image. |
| [Core protection and deployment](docs/核心保护与买后部署-v0.12.7.md) | The experimental model sold the last copy of a core operator 89 times across eligible games, down from 102. It won 189 hidden battles in 200 new development games, compared with 190 for AlphaArk. The desktop build now flags a mismatch between a shop slot and its predicted item type. |
| [Low-health decisions](docs/低生命运营与同帧识别-v0.12.6.md) | Two experimental policies and AlphaArk each cleared 194 hidden battles in 200 development games. With either new policy, the first player reached round 14 in 198 games instead of 199, and sales of the last copy of a core operator rose from one to two. AlphaArk 0.4.0 remains the default. |
| [Refresh receipts](docs/早期整备与误售风险-v0.12.5.md) | In offline PC and MuMu tests, a missing receipt blocked repeat input. A change from free to paid with the same offers did not count as a new shop. Across 500 paired openings, the offline policy cleared 479 hidden battles and AlphaArk cleared 480. It remains experimental. |
| [Purchase and refresh timing](docs/十二回合抓牌与商店时限-v0.12.4.md) | In offline PC and MuMu replays, a drop to 4.9 seconds blocked a new purchase or its confirmation. The PC client also stopped a repeated refresh after a missing key receipt. |
| [Full hand with summons](docs/满手召唤物保阵与连续换人-v0.12.3.md) | Of 393 offline states, 361 retained their layout plans and 32 kept their roster. This resolved the 3 previous stops. The client rejected all 60 injected faults before input. |
| [Roster checks](docs/收尾核对与换人成本-v0.12.2.md) | The client rechecks unit IDs, ranks and equipment before committing a layout. In offline tests it rejected 11 stale plans and stopped at a two-second deadline. |
| [Cost-aware decisions](docs/收尾核对与换人成本-v0.12.2.md) | Across 200 development openings the offline model made 24 round 13 substitutions versus 71 for AlphaArk. Both won 194 hidden battles. Keeping the roster unchanged also won 194. |
| [Round 13 substitutions](docs/第十三回合换人与独立复赛.md) | Over 480 fresh paired simulations the experimental policy cleared 462 hidden battles and AlphaArk 0.4.0 cleared 463. Both won 479 main battles. The new policy remains offline. |
| [PC boss deployment](docs/首领战站位与右侧部署-v0.12.1.md) | On the right side of map m06, the PC client avoids three tiles where the facing picker may be clipped. Two archived candidates changed destination in a 12-request comparison. Live placement remains unverified. |
| [Hidden battle layouts](docs/首领战站位与右侧部署-v0.12.1.md) | The new ranker changed 81 choices in 200 development games. It cleared 193 hidden battles against AlphaArk’s 194. The guarded version retained all 194 wins. The ranker remains offline. |
| [Reassigned IDs](docs/同格换号与转购决策-v0.12.0.md) | PC and ADB replays blocked 14 additional sale attempts involving unverified replacements. All 20 known or distinct targets still passed. A new session loses this history. |
| [Trade decisions](docs/同格换号与转购决策-v0.12.0.md) | Both offline models cleared 97 of 99 hidden battles. Unit attributes helped one team reach the hidden battle. The guarded selector kept the original policy throughout. |
| [Repeat sales](docs/卖牌防重与转购收益-v0.11.9.md) | In 50 offline PC and ADB cases, the client blocked all 24 duplicate requests before capture. The check covers a tracked ID within one game and worker. A rescan can assign a different ID. |
| [Hand sales](docs/配对收益训练与手牌回执-v0.11.7.md) | Both replay runs preserved all six valid submissions and blocked 14 unsafe cases. The next inventory check compares funds and deployed units. A balance match alone cannot confirm removal. |
| [Free rewards](docs/多人奖励确认与决策复盘-v0.11.5.md) | Across 15 PC and emulator replays, the new build stopped all five conflicting confirmations seen in the previous build. Both clean orders were submitted. Live inventory checks are pending. |
| [Equipment and Ready](docs/多人装备分派前就绪-v0.11.4.md) | In six offline tests where the timer shortened before an equipment action, the assistant skipped the item and confirmed Ready once. It stopped without input in 16 unsafe cases. |
| [Independent co-op trial](docs/独立复验与核心卡决策-v0.11.8.md) | In 480 new paired simulations the student cleared 456 hidden battles and full AlphaArk cleared 449. The 95% interval includes zero. AlphaArk 0.4.0 remains the default. |
| [Core operator retention](docs/核心卡跨步保护与转型试验.md) | The experimental selector cleared 75 of 80 hidden battles in a development check. The control cleared 76. The selector remains offline. |
| [Decision review](docs/独立复验与核心卡决策-v0.11.8.md) | The client records the top two options and a qualifying alternative from the same inference. The offline risk review separates recognition scores, time left and last-copy risk. |
| [AlphaArk 0.4.0](docs/AlphaArk-0.4.0-v0.9.7.md) | Across 100 multiplayer positions, warm decision latency at P95 fell from 48 to 12 ms. Median working set grew by 180 MiB. With three fixed model teammates, both versions cleared 32/32 simulated hidden bosses. |
| [PC replay tests](docs/多人回合识别与手牌出售-v0.9.6.md) | In 72 offline cases, the new round check blocked all 24 false Ready confirmations seen in the previous build. It also rejected two valid round 2 cases with heavy compression. |
| [Purchase checks](docs/多人扣款核对与四席强化学习-v0.10.4.md) | Of 36 past orders, 34 showed both the expected charge and a sold slot. Two ended during free recruitment. |
| [Operator delivery](docs/多人手牌到账核对-v0.10.5.md) | The assistant checks the empty slot before purchase and looks for the new operator there afterward. It rechecks existing copies in hand. Merges and upgrades require an inventory scan. |
| [Elite upgrades](docs/多人合成与精锐核对-v0.10.6.md) | After a paid merge the assistant checks both the elite gain and the copies consumed. In 24 offline cases it recovered six correct upgrades and stopped in 18 conflicting or time-limited cases. Live verification is pending. |
| [Equipment returns](docs/多人合成装备返还-v0.10.7.md) | Paid merges check all five equipment slots when an operator was carrying equipment. |
| [Free recruitment](docs/多人免费招募与装备返还-v0.10.8.md) | Each free pick has its own receipt. Version 0.10.8 blocked nine incorrect continuations and recovered three valid equipment returns in 23 offline cases. Boss-side equipment positions still need live verification. |
| [Equipment positions](docs/多人装备栏位置与按下检查-v0.10.9.md) | In 16 archived proposals, the guard kept ten ordinary equipment choices and redirected six boss-round choices to Ready. The client pauses if it cannot verify a required inventory scan. Live completion is unverified. |
| [Equipment receipts](docs/多人装备松手回执与就绪复核-v0.11.1.md) | After a drag, the assistant checks the source slot and the observed balance before updating its inventory. A delayed result gets at most one extra read. The assistant pauses if the evidence conflicts. A cleared slot alone cannot confirm which operator got the item. |
| [Equipment coupons](docs/多人促销券选取与入库-v0.11.3.md) | An elite coupon requires two distinct picks. The second pick keeps the original slot numbers and requires the first slot to be marked sold. The next inventory scan checks all five equipment slots. |
| [Beacon and reward checks](docs/多人信标保护与装备领奖-v0.11.2.md) | A beacon can consume an operator. The assistant excludes deployed operators and core cards, then verifies the free pick before updating inventory. A lingering reward page cannot trigger another pick. |
| [Equipment targets](docs/多人装备目标与倒计时-v0.11.0.md) | In the PC replay, the same highlight covered both an operator and an empty slot. The client now checks the recipient before picking up an item. It pauses when it cannot identify the operator or when 12 seconds or less remain. |
| [Four-seat training](docs/多人扣款核对与四席强化学习-v0.10.4.md) | Across 256 paired openings, both PPO variants won 251 main battles and cleared 226 hidden bosses. AlphaArk 0.4.0 won 249 and cleared 228. It remains the default. |
| [Full hand and final swaps](docs/多人满员与收尾保护-v0.10.2.md) | On 127 archived positions, the client kept the current board in 43 cases where facing was unknown. The remaining 84 plans were unchanged. Live multiplayer review is still pending. |
| [PC reconnect](docs/PC联合重连与持续核图-v0.10.1.md) | Offline replays stopped 18 conflicting map cases and 10 round regressions. Reconnecting still needs a readable timer. A heavily loaded PC missed an 11-second window. |
| [PC timer checks](docs/PC联合地图与同帧核对-v0.10.0.md) | The fallback read 206 of 222 unobstructed blue timers in the same regression set, up from 119. All 206 matched the labels. It abstained on 70 obstructed frames. |
| [15 lineup policies](docs/核心卡探索与复赛.md) | Across two Rust training runs with 160 paired openings, PPO won 159 main battles and cleared 145 hidden bosses. AlphaArk 0.4.0 won 157 and cleared 147. The client keeps AlphaArk. |
| [Training study](docs/AlphaArk训练与追赶实验.md) | The second candidate cleared 125 of 128 simulated hidden bosses. The original cleared 124 without teammate snapshots and 122 with them. The differences remain inconclusive. One placement fallback failed the acceptance check. |
| [Learning when to move](docs/扩充单移训练与分项对照-142.md) | After training on 7,048 moves, the policy changed four layouts in 300 new development games. Both strategies cleared 291 hidden battles. None of the 20 available moves could reverse the five hidden losses. [Timing and landing checks](docs/末轮单移与就绪凭据-143.md) use offline records. |
| [Independent trial](docs/四人终极模拟独立复赛-135.md) | Across 4,100 paired games, the learned final-round move cleared 3,922 hidden bosses versus 3,912 for full AlphaArk 0.4.0. The 95% interval for the improvement includes zero. One layout fell back. The candidate remains offline. |
| [Live multiplayer](RELEASING.md) | **0 of 3** consecutive runs verified. Each run must go from round one to results without intervention and pass human review. All three must use the same build, device type, mode and independently validated policy. |

If a log says a click was sent but the result is unknown, return to your own board and check your status before clicking again.

## Contribute

Start with the [offline checks](CONTRIBUTING.md), [changelog](CHANGELOG.md), or [multiplayer roadmap](docs/多人稳定性路线图.md). You can [report a bug](https://github.com/Soapman233/Ark-auto/issues/new?template=bug.md) or [share a strategy and a counterexample](https://github.com/Soapman233/Ark-auto/issues/new?template=strategy.md) in English or Chinese. Please omit account details, device identifiers, raw screenshots, and full logs.

Ark-Auto is an unofficial community project. Thanks to [Stronghold Protocol](https://github.com/sganggs/Stronghold-Protocol), [ArkHarness](https://github.com/ArkStrongholdRL/ArkHarness), [MaaFramework](https://github.com/MaaXYZ/MaaFramework), and [AlphaArk](https://github.com/Archettto/alpha-ark). See [third-party notices](THIRD_PARTY.md).
