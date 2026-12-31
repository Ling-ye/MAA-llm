# 三款游戏的补充任务

参阅[四款日常中断处理](DAILY-RECOVERY.md)，包括芯片组周计划、回响取消、要务双图、监测续办、五仓和蓝原种子隔离。

**先读后做，按效果验收。** `daily.py plan`、`workflow.py plan` 和定时实际派发的 `supplemental_checks` 列出各游戏入口。保留[原派发、互斥和报告流程](SCHEDULED-DAILY.md)。此处不启动游戏，不扩大授权，也不改变蓝原或三款游戏已有的完成条件。

## 先查原账本

在原运行目录和配置下使用下面的只读命令。把游戏 ID 换为 `arknights`、`gf2` 或 `endfield`。Python 3.12 执行图片复核时需要 Pillow、NumPy、OpenCV 及 rapidocr-onnxruntime。沿用现有 OCR 环境。

```powershell
python scripts/daily_coverage.py plan --game gf2
python scripts/daily_coverage.py audit --game gf2
python scripts/daily_coverage.py read --game gf2 --page periodic --frame $png
python scripts/daily_coverage.py probe --game gf2 --page orders --evidence $probe
python scripts/daily_coverage.py verify-reward --game gf2 --page exercise --evidence $before $reward $after
```

- `read` 只识别一张本地原图。`probe` 对 MuMu 检查完整的 1920×1080 guest 回执、实例、时间与图片散列。云端只接受共享目录下五分钟内的 1280×720 原图。涉及输入还要重新抓取同窗口画面。
- `verify-reward` 接受同一少前 2 会话、同日、五分钟内的三份连续原回执，可回看历史。要求独立奖励层和对应变化。看不清动画标题或时间顺序不符就保留未确认。历史图不能提交。
- `audit` 单独审查新增回执。少前 2 前线召集令继续查 `mumu_daily.py status --game gf2`。空记录不证明游戏内没做过。未决、失败、STOP、换号、跨日或不一致均保留现场，禁止删记录重试或用文字覆盖验收。
- 仅当该项已授权，在私有 `MAA_CONFIG_DIR` 使用 [daily-coverage.json 示例](../config.example/daily-coverage.json) 设置对应开关。公开示例全部关闭。按计划给出的现有控制器命令填入刚复核的凭证，执行时另加 `--execute`。未配置的消耗、赠礼、自选、地区投放一律保留。配置和本机图片都不入库。

## 明日方舟

沿用 `ark_operations_v2.py`，不改变 [MAA 基建收取和无人机](MAA-NATIVE-DAILY.md)。先复核原基建与理智任务。周剿灭如获授权，排在可用自然理智的其他代理之前。

| 页面与参数 | 可做的事 | 成功条件 |
| --- | --- | --- |
| `--weekly-action annihilation --page-probe <probe>` | 在已通关 8/8 的指定委托页读取周进度。要求 `annihilation`、同名 `stage`、本周托管上限 `weekly_tickets` 和保留值 `reserve_sanity`。匹配原版全权委托、确认和结算模板 | 同关合成玉增加，委托券扣 1，理智净降 25 或自然恢复一点后的 24。按周一 04:00 换周。满额、保留值、票尽或读数异常时停止 |
| `--weekly-action reception --page-probe <probe>` | 查线索空位与自有库。快捷置入数量必须等于空位数。仅匹配原版 7/7 解锁控件时交流 | 同一会客室出现交流状态与有效倒计时。缺线索不移除、不转赠、不丢弃 |

未选 `--execute` 的两条命令只预览。逐次记录到 `state/ark-weekly`。保留原有代理和会客室记录，补充任务不补写基础日常。

## 少前 2

每日订单、危途见证、征程丰碑分别结算。活跃宝箱已领后，仍要复查订单行和两个成就页。若委托记住了周期订单标签，用 `gf2_cycle.py navigate --phase enter-daily --execute` 返回每日订单。

在私有配置开启 `achievements` 后，进入有提示的成就分类。先用 `daily_coverage.py read --game gf2 --page achievements --frame <截图>` 核对。当前页有满进度的「领取」行和「一键领取」才能运行 `workflow.py step --game gf2 --step achievements --mode execute --probe-proof <探针>`。按同一页的总进度增加和领取按钮消失验收。危途见证看里程碑数，征程丰碑看战勋分。不会进入荣誉商行。

使用固定 v2.8.6 MuMu 分支。原生阶段用该版本随附 Python，格式为 `scripts/gf2_native.py run --phase <阶段> --probe-proof <probe>`。保持旧 PC 版本门禁。先用 `orders` 和 `periodic` 分开看日指标、日活、周期进度与待领项。

先核对需要单独留凭据的休息室、浇水、烹调和班组任务。其余任务用 `workflow.py step --game gf2 --step earned-orders --mode execute --probe-proof <完整委托探针>`。当前页至少有一条满进度且有「领取」的订单时，才按一次右下角「一键领取」。任务数和活跃度都要增长。已完成订单可能重排，继续向下查看未覆盖的行。活动层两行分别检查烹调和浇水，半行不充当成功证据。

**日活宝箱独立验收**。达到 80 后用 `native-daily-rewards` 单独领取，核对四个勾和「已全部领取」。04 点至 05 点仍沿用上一轮日活防重，旧档和新档出现冲突时先查原记录。购买情报需要坍塌晶条，领取流程不代买，也不触发招募。

从当前页面查单项时，使用 `workflow.py step --game gf2 --step <步骤> --mode execute --probe-proof <完整页面探针>`。每次只处理选中的步骤。活动层的 `plant-rewards` 需在私有配置启用 `plant_rewards`，演习的 `exercise-chests` 沿用 `exercise_rewards`。公开示例均不启用。

| 页面 | 可执行阶段与限制 |
| --- | --- |
| `plant-rewards` | 按 7、30、60 天的计数、同一行按钮和绿勾判断。一次只领一行，领取后重新核对。这个奖励和浇水订单分开 |
| `simulation`、`attack-list` | 横向查看模拟作战两端的倒计时。进攻对手列表必须完整显示五张卡、胜利加分、当前积分和演习券。只读取列表，不修改布防 |
| `exercise-progress` | `exercise-chests` 检查 2、4、6 档的标记，只提交首个已达标的宝箱。结算后同一页已达标的箱子都须有绿勾，进度和券数不能变化 |
| `dispatch-level` | 同调数据读门槛和总上限。超过升级门槛属于正常状态。分别报告缺少的数据量和建材数。升级后按实际储备上限重新算体力空间 |
| `boss`、`boss-goals` | 先查待领奖励与可进阶状态。仅在常规挑战已有本层成绩时使用 `boss-sweep`。新层首次作战和升层均单独复核 |
| `boss-roster`、`boss-deployment`、`boss-score` | [首领组队和评级](GF2-WEEKLY.md#常规首领如何避免漏领)分别核实空队、实战人形和本场分数。分数预览不等于已确认结算 |
| `destiny-goals` | [奠基纪行](GF2-ANNIVERSARY-MODES.md#奠基纪行领奖)在独立挑战首通后还有一份任务奖励。核对三种道具各自的数量 |
| `relic-warehouse` | 核对仓库空格和背包负重，结合[每日补给的实际页面](MUMU-EVIDENCE.md#危区探遗每日补给)判断是否可领 |
| `drill` | `drill-battle` 一次只进入配置的 `drill_stage` 首通页。原队部署 5/5 后使用游戏内自动。按同关结算复核，目标金标与灰标逐项核对。普通和激化进度分别看周期页。同一游戏日按关号防重，原 `drill-battle.json` 仍占用对应关号。跨关须重新核对可首通页面、当前授权和配置 |
| `drill-rewards` | [普通实练奖励](GF2-WEEKLY.md#扩编实练结算)使用独立开关 `drill_rewards`。核实同一进度和已达标档位，收取后查看奖品总量和绿色勾选。胜利经验页、首通奖和周期档奖励分别验收 |
| `hunter-array`、`array-goals` | [协同阵列](#协同阵列)分开核对外围战场首通、考评总奖、阵列集结的引导任务。首次获得武装小组需核对独立展示页。后续已达标奖励由 `array_goals` 控制 |
| `peak`、`exercise`、`exercise-progress` | `peak-rewards`、`exercise-rewards` 仅领已达成的周期或参与奖励。撤离、拾取和战败停留复核。参与次数、剩余票、阶梯绿勾分别记录，无票不补 |
| `frontier` | `frontier-orders`、`frontier-milestones` 在拓荒期核验事务和势力奖励。地图移动、补给、战前预览与结算评分分开读。挖掘和勘探分开计，以每日事务三行核实达成。仅拓荒期 2 的 `frontier-invest` 允许双重配置 `frontier_invest` 和 `frontier_region`，须同地区出现今日已投放 |
| `frontier`、`frontier-bounty` | [征讨期](GF2-ANNIVERSARY-MODES.md#征讨期悬赏)的可领项单独用 `frontier-bounty`、`frontier-goals` 和 `frontier-raid-orders`。沿用 `frontier_rewards` 开关。逐战区、个人影响力进度和两项每日事务分别验收。已结束阶段的排名标记只读 |
| `frontline`、`frontline-full` | 末档 1,000 分后仍可能有每日任务可领。五个宝箱和任务行分开查。`mumu_guest.py frontline-claim` 默认只取首行。可用 `--max-rows 4` 核对四项。每次仅使用上笔已验收的返回帧继续，逐笔检查积分变化。遇到未确认、已处理或切换账号就停 |
| `cake`、`echo`、`orders` | 蛋糕继续走原免费入口，用到账差额验收。回响礼箱、契合度仅列出匹配 `echo_choice` 或 `gift` 的复核候选。保留人工确认，不代选或购买情报 |
| `cake-pickup`、`tea-level-rewards` | [寻宝时间](GF2-AUTONOMOUS.md#寻宝时间)核对单个交互目标，[美味等级礼盒](GF2-AUTONOMOUS.md#美味等级礼盒)使用独立的 `tea_level_rewards` 开关。只领取已经达标的档位，不自动分配蛋糕 |

原生任务按阶段在 `state/gf2-native` 防重。04:00 至 05:00 不新增提交。验收脚本重读原始图片。缺失或不一致时检查原记录和现场。核心 `verify-gf2` 通过也要单列这些结果。

### 游历记录

「活动 → 新手 → 游历、冒险与藏宝地」有两页。用 `--page travel` 分别读取。实际作战按授权核对困难关卡的关号、类别和首通结算。普通章节通关不能推断同章困难进度。

私有配置启用 `travel_rewards` 后，使用 `python scripts/workflow.py step --game gf2 --step <步骤> --mode execute --probe-proof <原图探针>`。

1. `travel-xp` 在冒险任务页收取已经达标的困难任务。每项 200 经验，每级 800。核对旧关号不再待领、晶条余额不变和新等级的经验差额。
2. `travel-free` 在寻宝奖励页只点居中显示的当前等级「浅层宝藏」，检查已获晶条数量、同一格绿勾和余额增长。不会触碰右侧「隐匿密宝」或「解锁」。其他布局和奖励需单独核对。

### 远航巡录

先检查「沿途行动」，再检查「远航巡录」。两处都有「一键领取」，作用不同。

| 页面 | 操作 | 验收 |
| --- | --- | --- |
| `voyage` 沿途行动 | 分别查看每日行动、每周行动和航标校准。私有配置启用 `voyage_mileage` 后，对有满进度可领行的列表执行一次 `voyage-mileage`。本次可能结算多个栏目 | 以等级和当前里程合计的增量、晶条余额未变和领取按钮消失核对。仅确认里程，继续看基础轨道 |
| `voyage-track` 远航巡录 | 私有配置启用 `voyage_resource` 后，`voyage-resource` 每次只点免费上排一份可核实数量的绿色材料 | 核对获得道具数量、原等级格的新勾、里程与晶条余额。每笔用新探针，不重放 |

使用 `python scripts/daily_coverage.py read --game gf2 --page <页面> --frame <原图>` 预览，核对后用 `python scripts/workflow.py step --game gf2 --step <步骤> --mode execute --probe-proof <完整探针>`。

轨道页一键领取可能强制连续选择补给包。单格步骤跳过自选、单件箱子、锁定档和付费行，不购买里程。取消自选后复查剩余标记。首页介绍卡、预览和里程增加都不能证明奖励到账。

### 连续战勋

「流亡战纪」可能在领奖后立刻出现同名下一档。单行情况下，核对原档道具数量、战勋总分增加值、已领数量增加一和更高的目标。两次的名称后缀必须不同。新档仍待领取，用新探针单独验证。原奖励已提交时只复核原回执，不能重复点击旧档。

### 模拟习练

从「活动 → 模拟习练」核对开放时间。用 `--page training` 读取五关星数，当前选中关卡的星数须与右侧三个目标相符。红点只提示复查。每个 LR 关卡分别核实费用、预设人形、部署人数和限制。仅在当次授权下挑战，保留同关的经验、结算和返回地图。已通关不自动重打。

打开「关卡奖励」，用 `--page training-rewards` 区分已领取、领取和未完成。私有配置启用 `training_rewards` 后，在左侧只有选中一关带橙标、三行均为「领取」、第二档为 50 晶条时，使用 `python scripts/workflow.py step --game gf2 --step training-rewards --mode execute --probe-proof <完整探针>`。复查 50 晶条和 10,000 金币，以及原页三枚绿勾。多关同时带标记、部分达标或奖励改版时保留原页，单独核对。此入口不会开战。

### 协同阵列

「战役推进 → 猎人评定 → 协同阵列 → 外围战场」是一次性考评。使用 `python scripts/daily_coverage.py read --game gf2 --page hunter-array --frame <原图>`。核对四张卡片与右下角进度。灰色锁定卡也有「挑战」字样，只有与进度衔接且已解锁的下一关才可考虑挑战。已标「回顾」的关卡跳过。四关完成后还要查右下角总奖是否变成「奖励已领取」。

以下打法适用于相同预设和目标。每关单独核对通关页与返回后的进度。

| 关卡 | 操作 |
| --- | --- |
| 烽火联调Ⅰ | 莉塔拉向前使用「可靠的掩护」，同时命中四名敌人。用充满的支援榴弹击破外围减伤装置，次回合再向前攻击。 |
| 烽火联调Ⅱ | 先用「狂热火箭」击破外围增伤装置，再用闪电、托洛洛和纳美西丝各击败一名敌人。 |
| 烽火联调Ⅲ | 先对外围目标使用火箭，核对被动支援触发。纳甘分两回合攻击左右两名冲锋兵。 |
| 烽火联调Ⅳ | 首先用支援切断外围增援。前两回合分别集火一名重刀圣盾，第三回合支援充满后打远端号令者。 |

从「活动 → 新手 → 阵列集结」查看引导任务。第一、二项首次获得武装小组会先展示新单位，核对最终奖励和各行绿勾。第五项的赋能元件可用于第四项。第三项先查看武装小组技能的属性门槛，阵列规模达标后仍需逐项检查。

私有配置启用 `array_goals` 后，在列表顶部用 `--page array-goals` 检查五行状态。前两项已勾选后，可执行 `python scripts/workflow.py step --game gf2 --step array-goals --mode execute --probe-proof <完整探针>`，只收取已达标的后三项。核对晶条总数并等待箱子快捷提示消失，按任务名查新勾及未变化的其余行。该步骤不执行战斗、开箱、编入或升级。

### 拟态觉醒

从「活动 → 新手 → 拟态觉醒」查看四个目标。养成人形至 55 级、给拟态核心装备生长数据、激活显像形态、把核心升至 20 级分别计数。形态激活还取决于已装配数据提供的因子。领取步骤不训练、不换装、不消耗材料。

在私有配置开启 `morph_goals` 后，先用 `--page morph-goals` 读取四行。使用 `python scripts/workflow.py step --game gf2 --step morph-goals --mode execute --probe-proof <完整探针>` 每次领一项。任务行会重排，按目标文字、进度和新勾核对。第一、三项的材料显示数量，第二、四项直接给带类别图标的生长数据卡。不能把卡片当成带数字的堆叠道具。

四行已勾选后，用新探针单独检查右下角金色总奖。领取后核对单张金色卡片和右下角「已领取」绿勾。若卡片不符，保留原记录和页面。仅使用 `gf2_earned.py --phase morph-goals --review-result <原编号> --probe-proof <新探针> --execute` 复核原单。

## 终末地

使用原 CloudWeb 环境及 `endfield_cloud.py`。先读[五仓、据点及尾款的执行顺序](ENDFIELD-DAILY-SIX.md)。

- `weekly-rewards --home-evidence <周事务原图>` 使用 MaaEnd WeeklyRoutine 的积分、档位和关闭节点。核对积分增量、获得奖励页和返回页。只领已达成报酬。已有日常领取后仍要核对当前页。
- `transfers` 区分五仓已发布与尾款状态，尾款另查原审计。`wallet` 读取两区精确余额与上限，`site` 读取六个不同据点余量。
- `daily_coverage.py trade-review --game endfield --evidence <两份钱包图> <六份据点图>` 先计 20% 额外收入和 `valley_reserve`，再检查原五仓凭证及交易授权。只在 `review_required` 时给出可供复核的 `review` 对象，仍由原交易命令提交。谷地不够时按原条件仅做武陵或停留，不为腾空间购买物品。
- `medicine-notice` 读取邮件数量和北京时间到期时间。用药另需当前恢复窗口、配置 `expiring_medication.enabled`、期限 `days`（1、3、7、10）和 `limit`（1、2）。`expiring-medication --home-evidence <未选药窗口>` 只匹配原版限时应急理智加强剂，按每支 40 补足一次 80 理智门槛。预计值与实际选择不符不确认。返回菜单后用 `verify-medication --home-evidence <菜单原图>` 验收精确增加值。在途记录不重放。
- `clue-storage` 只读容量。满仓不记为收取。配置 `clue_gift` 后仅提示指定受赠人与上限，保留现场。

## 验证范围

离线回归使用合成读数与隔离账本。历史原图回放可以验证识别、变化与拒绝条件，无法证明新控制器已在下一次运行中成功点击。首次执行后保留回执逐项复核。
