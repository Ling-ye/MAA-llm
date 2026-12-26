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

使用固定 v2.8.6 MuMu 分支。原生阶段用该版本随附 Python，格式为 `scripts/gf2_native.py run --phase <阶段> --probe-proof <probe>`。保持旧 PC 版本门禁。先用 `orders` 和 `periodic` 分开看日指标、日活、周期进度与待领项。

| 页面 | 可执行阶段与限制 |
| --- | --- |
| `boss` | `boss-sweep` 仅常规自律。对照当前层、票数、准备次数和消耗值，见奖励后再查票数。歧路和击杀目标独立保留 |
| `drill` | `drill-battle` 只进入配置的 `drill_stage` 首通页。原队部署 5/5 后复用原版开战与自动战斗，只打一次。按同关结算复核，目标金标与灰标逐项核对。普通和激化进度分别看周期页 |
| `peak`、`exercise`、`exercise-progress` | `peak-rewards`、`exercise-rewards` 仅领已达成的周期或参与奖励。撤离、拾取和战败停留复核。参与次数、剩余票、阶梯绿勾分别记录，无票不补 |
| `frontier` | `frontier-orders`、`frontier-milestones` 在拓荒期核验事务和势力奖励。地图移动、补给、战前预览与结算评分分开读。挖掘和勘探分开计，以每日事务三行核实达成。仅拓荒期 2 的 `frontier-invest` 允许双重配置 `frontier_invest` 和 `frontier_region`，须同地区出现今日已投放 |
| `frontline` | `mumu_guest.py frontline-claim` 按原活动账本仅取首行。确认账号、历史与完整页面后才可用两个复核参数。用积分精确增量验收，累计七日签到保留一次性记录 |
| `cake`、`echo`、`orders` | 蛋糕继续走原免费入口，用到账差额验收。回响礼箱、契合度仅列出匹配 `echo_choice` 或 `gift` 的复核候选。保留人工确认，不代选或购买情报 |

原生任务按阶段在 `state/gf2-native` 防重。04:00 至 05:00 不新增提交。验收脚本重读原始图片。缺失或不一致时检查原记录和现场。核心 `verify-gf2` 通过也要单列这些结果。

## 终末地

使用原 CloudWeb 环境及 `endfield_cloud.py`。先读[五仓、据点及尾款的执行顺序](ENDFIELD-DAILY-SIX.md)。

- `weekly-rewards --home-evidence <周事务原图>` 使用 MaaEnd WeeklyRoutine 的积分、档位和关闭节点。核对积分增量、获得奖励页和返回页。只领已达成报酬。已有日常领取后仍要核对当前页。
- `transfers` 区分五仓已发布与尾款状态，尾款另查原审计。`wallet` 读取两区精确余额与上限，`site` 读取六个不同据点余量。
- `daily_coverage.py trade-review --game endfield --evidence <两份钱包图> <六份据点图>` 先计 20% 额外收入和 `valley_reserve`，再检查原五仓凭证及交易授权。只在 `review_required` 时给出可供复核的 `review` 对象，仍由原交易命令提交。谷地不够时按原条件仅做武陵或停留，不为腾空间购买物品。
- `medicine-notice` 读取邮件数量和北京时间到期时间。用药另需当前恢复窗口、配置 `expiring_medication.enabled`、期限 `days`（1、3、7、10）和 `limit`（1、2）。`expiring-medication --home-evidence <未选药窗口>` 只匹配原版限时应急理智加强剂，按每支 40 补足一次 80 理智门槛。预计值与实际选择不符不确认。返回菜单后用 `verify-medication --home-evidence <菜单原图>` 验收精确增加值。在途记录不重放。
- `clue-storage` 只读容量。满仓不记为收取。配置 `clue_gift` 后仅提示指定受赠人与上限，保留现场。

## 验证范围

离线回归使用合成读数与隔离账本。历史原图回放可以验证识别、变化与拒绝条件，无法证明新控制器已在下一次运行中成功点击。首次执行后保留回执逐项复核。
